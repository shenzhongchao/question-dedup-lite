"""CLI entrypoint for launching Question Dedup Lite (Web / Obsidian Scan / MCP)."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

import uvicorn


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="qdedup",
        description="Question Dedup Lite — 题目查重与题库质量服务",
    )
    sub = parser.add_subparsers(dest="command")

    # 1. serve: start Web workbench + REST API
    serve = sub.add_parser("serve", help="Start the web workbench and API server")
    serve.add_argument(
        "--mode",
        choices=["lite"],
        default="lite",
        help=argparse.SUPPRESS,
    )
    serve.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    serve.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000)")
    serve.add_argument(
        "--data-dir",
        default="./data",
        help="Directory for SQLite database, uploads, and auto-generated secrets (Lite mode)",
    )
    serve.add_argument(
        "--password",
        default=None,
        help="Admin login password (overrides ADMIN_PASSWORD env var)",
    )
    serve.add_argument("--reload", action="store_true", help="Enable auto-reload for development")

    # 2. scan: scan an Obsidian Markdown vault folder
    scan = sub.add_parser("scan", help="Scan an Obsidian Markdown vault for duplicates & variants")
    scan.add_argument("vault_dir", help="Path to the Obsidian / Markdown question folder")
    scan.add_argument(
        "--namespace",
        default="math",
        help="Subject namespace code (default: math; built-ins: math, chinese, english)",
    )
    scan.add_argument(
        "--data-dir",
        default=None,
        help="SQLite data directory (default: <vault_dir>/.qdedup)",
    )
    scan.add_argument(
        "--no-report",
        action="store_true",
        help="Skip writing 题库查重报告.md into the vault",
    )
    scan.add_argument(
        "--write-frontmatter",
        action="store_true",
        help=(
            "Write dedup_group / duplicate_of / variants wikilinks back into note YAML frontmatter"
        ),
    )
    scan.add_argument("--json", action="store_true", help="Print scan result as JSON")

    # 3. mcp: run local stdio MCP server for AI agents
    mcp_cmd = sub.add_parser("mcp", help="Run local stdio MCP server for AI agents")
    mcp_cmd.add_argument(
        "--data-dir",
        default="./data",
        help="Directory for Lite SQLite database (default: ./data)",
    )
    return parser


async def _run_scan(args: argparse.Namespace) -> int:
    vault_path = Path(args.vault_dir).expanduser().resolve()
    data_dir = (
        Path(args.data_dir).expanduser().resolve() if args.data_dir else (vault_path / ".qdedup")
    )
    os.environ["DATA_DIR"] = str(data_dir)

    from app.config import get_settings
    from app.db.seed import seed_defaults
    from app.db.session import close_engine, ensure_sqlite_schema, get_session_factory
    from app.indexing.client import ensure_local_index
    from app.obsidian.vault import scan_obsidian_vault

    get_settings.cache_clear()
    await ensure_sqlite_schema()
    factory = get_session_factory()
    async with factory() as session:
        await seed_defaults(session)
    await ensure_local_index()

    try:
        async with factory() as session:
            result = await scan_obsidian_vault(
                session,
                vault_path,
                namespace_code=args.namespace,
                write_report=not args.no_report,
                write_frontmatter=args.write_frontmatter,
            )
    finally:
        await close_engine()

    if args.json:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        return 0

    print("=" * 64)
    print(f"  Obsidian Vault 扫描完成 ({result.namespace})")
    print(f"  目录     : {result.vault_dir}")
    print(f"  有效笔记 : {result.scanned_files} 篇（跳过 {result.skipped_files} 篇）")
    print(
        f"  结果统计 : 新题 {result.unique_count} | 重复 {result.duplicate_count} | "
        f"疑似 {result.suspected_count} | 变式关联 {result.variant_pairs_count} | "
        f"幂等跳过 {result.idempotent_count}"
    )
    if result.report_path:
        print(f"  双链报告 : {result.report_path}")
    if result.frontmatter_updated_count:
        print(f"  回写笔记 : {result.frontmatter_updated_count} 篇")
    print("=" * 64)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        args = parser.parse_args(["serve"])

    if args.command == "serve":
        data_dir = str(Path(args.data_dir).resolve())
        os.environ["DATA_DIR"] = data_dir
        if args.password:
            os.environ["ADMIN_PASSWORD"] = args.password

        from app.config import get_settings

        get_settings.cache_clear()
        if not get_settings().admin_password.strip():
            parser.error("Set ADMIN_PASSWORD in .env or pass --password to qdedup serve")
        print("=" * 64)
        print("  Question Dedup Lite")
        print(f"  Web UI : http://{args.host}:{args.port}/")
        print(f"  API Doc: http://{args.host}:{args.port}/docs")
        print(f"  Data   : {data_dir}")
        print("=" * 64)

        uvicorn.run(
            "app.main:app",
            host=args.host,
            port=args.port,
            workers=1,
            reload=args.reload,
        )
        return 0

    if args.command == "scan":
        return asyncio.run(_run_scan(args))

    if args.command == "mcp":
        from app.mcp_server import run_mcp_stdio

        run_mcp_stdio(data_dir=args.data_dir)
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
