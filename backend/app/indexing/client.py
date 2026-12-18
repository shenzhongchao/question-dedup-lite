"""Local index lifecycle and token inspection."""

from typing import Any

from app.db.session import get_session_factory
from app.indexing.local_index import bootstrap_local_index, get_local_index, tokenize_local


async def ensure_local_index() -> dict[str, Any]:
    return await bootstrap_local_index(get_session_factory())


def index_status() -> dict[str, Any]:
    return {"backend": "local_memory", **get_local_index().stats()}


def analyze_tokens(text: str) -> dict[str, list[str]]:
    return {"max": tokenize_local(text, mode="max"), "smart": tokenize_local(text, mode="smart")}
