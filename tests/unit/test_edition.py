"""Keep this distribution independently runnable with its intended storage engine."""

from pathlib import Path

import pytest
from app.cli import _build_parser
from app.config import Settings, get_settings
from pydantic import ValidationError


def test_only_lite_storage_is_supported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("STORAGE_MODE", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    assert Settings().storage_mode == "lite"
    assert Settings(database_url="sqlite+aiosqlite:///:memory:").storage_mode == "lite"
    with pytest.raises(ValidationError):
        Settings(storage_mode="pro")
    with pytest.raises(ValidationError):
        Settings(database_url="other://localhost/example")
    cli = _build_parser()
    assert cli.parse_args(["serve"]).mode == "lite"
    with pytest.raises(SystemExit):
        cli.parse_args(["serve", "--mode", "pro"])


def test_edition_routes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("STORAGE_MODE", "lite")
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    from app.main import app

    paths = set(app.openapi()["paths"])
    get_settings.cache_clear()
    assert "/api/v1/dedup/check" in paths
    assert "/api/v1/batch/jobs" in paths
    assert "/api/v1/ops/index-status" in paths
    assert not any("/eval/" in path or "by-external" in path for path in paths)
    assert {path for path in paths if "/ops/" in path} == {
        "/api/v1/ops/reindex",
        "/api/v1/ops/index-status",
    }


def test_same_group_ties_prefer_original_over_later_copy() -> None:
    from app.dedup.service import _rerank_candidates_sync
    from app.scoring import ScoringConfig

    stem = "Find the area of a circle with radius 5."
    original = (10, 7, "original.md", stem, stem, None, None, "kept", 0.9)
    copy = (12, 7, "copy.md", stem, stem, None, None, "pending", 1.5)
    for rows in ([copy, original], [original, copy]):
        hits = _rerank_candidates_sync(stem, rows, ScoringConfig(), 10, False, 1000)
        assert len(hits) == 1 and hits[0].question_id == 10
