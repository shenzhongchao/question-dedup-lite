"""Tests for Obsidian Markdown vault scanning, frontmatter writeback, and MCP server tools."""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio
from app.config import get_settings
from app.db.session import close_engine
from app.indexing.local_index import reset_local_index
from app.mcp_server import (
    check_question,
    ingest_question,
    list_namespaces,
    reset_mcp_bootstrap_state,
    scan_vault,
)
from app.obsidian.markdown import (
    parse_markdown_note,
    split_frontmatter,
    update_note_frontmatter,
)


@pytest_asyncio.fixture
async def isolated_lite_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir = tmp_path / "data"
    monkeypatch.setenv("STORAGE_MODE", "lite")
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv(
        "DATABASE_URL",
        f"sqlite+aiosqlite:///{(data_dir / 'question_dedup.db').as_posix()}",
    )

    get_settings.cache_clear()
    await close_engine()
    reset_local_index()
    reset_mcp_bootstrap_state()

    yield tmp_path

    await close_engine()
    reset_local_index()
    reset_mcp_bootstrap_state()
    get_settings.cache_clear()


def test_markdown_parser_and_safe_frontmatter_writeback(tmp_path: Path) -> None:
    note_file = tmp_path / "2026-03-12-二次方程.md"
    note_file.write_text(
        "---\n"
        "namespace: math\n"
        "tags:\n"
        "  - 二次方程\n"
        "  - 错题\n"
        "mistake_count: 2\n"
        "---\n\n"
        "# 2026-03-12 数学错题\n\n"
        "![[photo.png]]\n"
        "已知关于 $x$ 的一元二次方程 $4x^2 - mx - 1 = 0$ 有两个不相等的实数根，求 $m$ 的取值范围。\n\n"
        "## 参考答案\n"
        "判别式 $\\Delta = m^2 + 16 > 0$ 恒成立。\n",
        encoding="utf-8",
    )

    parsed = parse_markdown_note(note_file, tmp_path)
    assert parsed.namespace == "math"
    assert parsed.tags == ["二次方程", "错题"]
    assert "4x^2 - mx - 1 = 0" in parsed.question_text
    assert "photo.png" not in parsed.question_text
    assert "判别式" not in parsed.question_text
    assert parsed.answer is not None and "判别式" in parsed.answer

    update_note_frontmatter(
        note_file,
        {
            "dedup_group": "G-1",
            "variants": ["[[2026-03-15-二次方程变式]]"],
        },
    )
    fm, body = split_frontmatter(note_file.read_text(encoding="utf-8"))
    assert fm["mistake_count"] == 2
    assert fm["dedup_group"] == "G-1"
    assert fm["variants"] == ["[[2026-03-15-二次方程变式]]"]
    assert "4x^2 - mx - 1 = 0" in body
    assert "## 参考答案" in body


@pytest.mark.asyncio
async def test_mcp_tools_workflow(isolated_lite_env: Path) -> None:
    # 1. List namespaces
    ns_res = await list_namespaces()
    assert ns_res["storage_mode"] == "lite"
    codes = {n["code"] for n in ns_res["namespaces"]}
    assert {"math", "chinese", "english"}.issubset(codes)

    # 2. Check before ingest -> unique
    q1 = r"已知关于 $x$ 的一元二次方程 $4x^2 - mx - 1 = 0$ 有两个不相等的实数根，求 $m$ 的取值范围。"
    c1 = await check_question(raw_text=q1, namespace="math")
    assert c1["verdict"] == "unique"
    assert c1["matches"] == []

    # 3. Ingest first question
    i1 = await ingest_question(
        raw_text=q1,
        namespace="math",
        external_id="math/2026-03-01-方程.md",
        source="题库A",
        tags=["一元二次方程"],
    )
    assert i1["action"] == "created_group"
    gid = i1["group_id"]

    # 4. Check duplicate -> confirmed_duplicate
    c_dup = await check_question(raw_text=f"<p>{q1}</p>", namespace="math")
    assert c_dup["verdict"] == "confirmed_duplicate"
    assert c_dup["matches"][0]["group_id"] == gid

    # 5. Check numeric variant -> guardrail prevents confirmed_duplicate and returns in variants
    q_var = r"已知关于 $x$ 的一元二次方程 $4x^2 - mx - 9 = 0$ 有两个不相等的实数根，求 $m$ 的取值范围。"
    c_var = await check_question(raw_text=q_var, namespace="math")
    assert c_var["verdict"] != "confirmed_duplicate"
    assert len(c_var["variants"]) >= 1
    assert c_var["variants"][0]["group_id"] == gid


@pytest.mark.asyncio
async def test_obsidian_vault_scan_report_and_frontmatter(
    isolated_lite_env: Path,
) -> None:
    vault = isolated_lite_env / "my_vault"
    vault.mkdir()
    (vault / ".obsidian").mkdir()
    (vault / ".obsidian" / "ignored.md").write_text(
        "should be ignored", encoding="utf-8"
    )

    # Note 1: Original question
    (vault / "01-原题.md").write_text(
        "---\nsource: 周测1\n---\n\n"
        "已知关于 $x$ 的一元二次方程 $4x^2 - mx - 1 = 0$ 有两个不相等的实数根，求 $m$ 的取值范围。\n",
        encoding="utf-8",
    )
    # Note 2: Duplicate of Note 1
    (vault / "02-重复错题.md").write_text(
        "---\nsource: 月考\n---\n\n"
        "已知关于 $x$ 的一元二次方程 $4x^2 - mx - 1 = 0$ 有两个不相等的实数根，求 $m$ 的取值范围。\n\n"
        "## 解析\n又做错了！\n",
        encoding="utf-8",
    )
    # Note 3: Numeric variant of Note 1 (举一反三)
    (vault / "03-数字变式.md").write_text(
        "---\nsource: 练习册\n---\n\n"
        "已知关于 $x$ 的一元二次方程 $4x^2 - mx - 7 = 0$ 有两个不相等的实数根，求 $m$ 的取值范围。\n",
        encoding="utf-8",
    )

    res = await scan_vault(
        vault_dir=str(vault),
        namespace="math",
        write_report=True,
        write_frontmatter=True,
    )
    assert res["scanned_files"] == 3
    assert res["duplicate_count"] == 1
    assert res["variant_pairs_count"] >= 1
    assert res["frontmatter_updated_count"] == 3

    # Verify Obsidian report contains clickable [[wikilinks]]
    report_path = Path(res["report_path"])
    assert report_path.is_file()
    report_text = report_path.read_text(encoding="utf-8")
    assert "[[02-重复错题]]" in report_text
    assert "[[01-原题]]" in report_text
    assert "[[03-数字变式]]" in report_text

    # Verify frontmatter writeback preserved user fields and added wikilinks
    fm2, _ = split_frontmatter((vault / "02-重复错题.md").read_text(encoding="utf-8"))
    assert fm2["source"] == "月考"
    assert fm2["dedup_status"] == "duplicate"
    assert fm2["duplicate_of"] == "[[01-原题]]"

    fm3, _ = split_frontmatter((vault / "03-数字变式.md").read_text(encoding="utf-8"))
    assert fm3["source"] == "练习册"
    assert "[[01-原题]]" in fm3.get("variants", [])

    # Re-scanning the same vault is idempotent (no duplicate inflation)
    res2 = await scan_vault(
        vault_dir=str(vault),
        namespace="math",
        write_report=False,
        write_frontmatter=False,
    )
    assert res2["scanned_files"] == 3
    assert res2["idempotent_count"] == 3
    assert res2["duplicate_count"] == 0
