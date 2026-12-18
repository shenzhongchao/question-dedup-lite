"""End-to-end tests for Lite mode (SQLite + local recall index)."""

from __future__ import annotations

import asyncio
from io import BytesIO
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from app.config import get_settings
from app.db.session import close_engine
from app.indexing.client import ensure_local_index
from app.indexing.local_index import reset_local_index
from openpyxl import load_workbook


@pytest_asyncio.fixture
async def lite_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Boot the full FastAPI app in Lite mode against a temporary SQLite directory."""
    monkeypatch.setenv("STORAGE_MODE", "lite")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv(
        "DATABASE_URL", f"sqlite+aiosqlite:///{(tmp_path / 'test.db').as_posix()}"
    )
    monkeypatch.setenv("ADMIN_PASSWORD", "lite-test-pass")
    monkeypatch.setenv("SESSION_SECRET", "change-me-session-secret-key-32-chars-min")

    get_settings.cache_clear()
    await close_engine()
    reset_local_index()

    from app.main import app

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            yield client, tmp_path

    await close_engine()
    reset_local_index()
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_lite_mode_full_lifecycle(lite_client):
    client, tmp_path = lite_client

    # 1. Auto-generated session secret persisted to data_dir
    secret_file = tmp_path / ".session_secret"
    assert secret_file.is_file()
    assert len(secret_file.read_text(encoding="utf-8").strip()) >= 32

    # 2. Health check passes with SQLite
    health = await client.get("/api/v1/health")
    assert health.status_code == 200
    health_data = health.json()
    assert health_data["status"] == "ok"
    assert health_data["storage_mode"] == "lite"
    assert health_data["sqlite"]["ok"] is True
    assert health_data["sqlite"]["namespaces_count"] >= 3
    assert health_data["index"]["backend"] == "local_memory"

    # 3. Admin login
    login = await client.post("/api/v1/auth/login", json={"password": "lite-test-pass"})
    assert login.status_code == 200

    # 4. Ingest first math question
    q1_text = r"已知关于 $x$ 的一元二次方程 $4x^2 - mx - 1 = 0$ 有两个不相等的实数根，求 $m$ 的取值范围。"
    r1 = await client.post(
        "/api/v1/questions/ingest",
        json={
            "namespace": "math",
            "external_id": "lite-q1",
            "raw_text": q1_text,
            "source": "错题本",
        },
    )
    assert r1.status_code == 201
    d1 = r1.json()
    assert d1["action"] == "created_group"
    assert d1["verdict"] == "unique"
    group_id = d1["group_id"]

    # 5. External ID idempotency
    r1_dup = await client.post(
        "/api/v1/questions/ingest",
        json={"namespace": "math", "external_id": "lite-q1", "raw_text": q1_text},
    )
    assert r1_dup.status_code == 201
    assert r1_dup.json()["action"] == "idempotent_hit"
    assert r1_dup.json()["group_id"] == group_id

    # 6. Exact/near-duplicate check (HTML wrapped + minor spacing difference)
    check_dup = await client.post(
        "/api/v1/dedup/check",
        json={
            "namespace": "math",
            "raw_text": f"<p>{q1_text}</p>",
            "include_tokens": True,
        },
    )
    assert check_dup.status_code == 200
    cd = check_dup.json()
    assert cd["verdict"] == "confirmed_duplicate"
    assert cd["max_score"] >= 0.95
    assert cd["tokens"] is not None
    assert len(cd["tokens"]["max"]) > 0

    # 7. Numeric constant change -> variant discovery (guardrail prevents false confirmed_duplicate)
    variant_text = r"已知关于 $x$ 的一元二次方程 $4x^2 - mx - 5 = 0$ 有两个不相等的实数根，求 $m$ 的取值范围。"
    check_var = await client.post(
        "/api/v1/dedup/check",
        json={"namespace": "math", "raw_text": variant_text},
    )
    assert check_var.status_code == 200
    cv = check_var.json()
    assert cv["verdict"] != "confirmed_duplicate"
    assert len(cv["variants"]) >= 1
    assert cv["variants"][0]["group_id"] == group_id

    # 8. Concurrent ingest of identical new question -> single group (SQLite local lock)
    q2_text = r"若函数 $f(x) = x^2 - 2ax + 3$ 在区间 $[1, +\infty)$ 上单调递增，求实数 $a$ 的取值范围。"
    c_res = await asyncio.gather(
        client.post(
            "/api/v1/questions/ingest", json={"namespace": "math", "raw_text": q2_text}
        ),
        client.post(
            "/api/v1/questions/ingest", json={"namespace": "math", "raw_text": q2_text}
        ),
    )
    assert all(resp.status_code == 201 for resp in c_res)
    group_ids = {resp.json()["group_id"] for resp in c_res}
    assert len(group_ids) == 1

    # 9. Ops status & local reindex
    ops = await client.get("/api/v1/ops/index-status")
    assert ops.status_code == 200
    ops_data = ops.json()
    assert ops_data["backend"] == "local_memory"

    reindex = await client.post("/api/v1/ops/reindex")
    assert reindex.status_code == 200
    assert reindex.json()["status"] == "completed"
    assert reindex.json()["indexed_docs"] >= 2

    # 10. Cold-start reload from SQLite restores recall
    reset_local_index()
    boot = await ensure_local_index()
    assert boot["indexed_docs"] >= 2
    check_after_reload = await client.post(
        "/api/v1/dedup/check",
        json={"namespace": "math", "raw_text": q1_text},
    )
    assert check_after_reload.status_code == 200
    assert check_after_reload.json()["verdict"] == "confirmed_duplicate"


@pytest.mark.asyncio
async def test_batch_export_and_review_without_external_services(lite_client):
    client, _ = lite_client
    assert (await client.get("/api/v1/ops/index-status")).status_code == 401
    login = await client.post("/api/v1/auth/login", json={"password": "lite-test-pass"})
    login.raise_for_status()
    data = "题干,来源\n求半径为五的圆的周长。,甲\n求半径为五的圆的周长。,乙\n"
    for mode in ("check_only", "check_and_ingest"):
        response = await client.post(
            "/api/v1/batch/jobs",
            data={"mode": mode},
            files={"file": ("sample.csv", data.encode(), "text/csv")},
        )
        response.raise_for_status()
        url = "/api/v1/batch/jobs/" + str(response.json()["id"])
        for _ in range(200):
            job = (await client.get(url)).raise_for_status().json()
            if job["status"] not in {"running", "pending"}:
                break
            await asyncio.sleep(0.025)
        assert job["status"] == "completed", job
        assert job["summary"]["total_count"] == 2
        assert job["summary"]["in_batch_duplicate_count"] == 1
        assert job["summary"]["unique_count"] == 1
        assert "top_matched_sources" not in job["summary"]
        report = await client.get(url + "/export?format=xlsx")
        workbook = load_workbook(
            BytesIO(report.raise_for_status().content), read_only=True
        )
        assert len(list(workbook["逐题查重明细"].values)) == 3
        workbook.close()
        overview = (
            (await client.get("/api/v1/analytics/overview")).raise_for_status().json()
        )
        assert "source_leaderboard" not in overview
        assert overview["summary"]["total_questions"] == (
            0 if mode == "check_only" else 2
        )
    group_id = overview["top_duplicate_groups"][0]["group_id"]
    group_url = f"/api/v1/groups/{group_id}"
    members = (await client.get(group_url)).raise_for_status().json()["members"]
    split = await client.post(
        group_url + "/split", json={"question_ids": [members[1]["id"]]}
    )
    new_id = split.raise_for_status().json()["new_group_id"]
    merge = await client.post(
        "/api/v1/groups/merge",
        json={"source_group_id": new_id, "target_group_id": group_id},
    )
    merge.raise_for_status()
    assert (await client.get(group_url)).json()["member_count"] == 2
    export = (
        await client.get("/api/v1/questions/export?format=csv")
    ).raise_for_status()
    assert "求半径为五的圆的周长" in export.content.decode("utf-8-sig")
