"""REST endpoints for streaming batch upload, preview, progress, and report export."""

from __future__ import annotations

import csv
import io
import json
import uuid
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import require_auth
from app.batch.parser import preview_file
from app.batch.worker import enqueue_batch_job
from app.config import get_settings
from app.db.config_resolver import get_namespace_by_code
from app.db.models import BatchJob, BatchJobItem
from app.db.session import get_db_session

router = APIRouter(prefix="/api/v1/batch", tags=["batch"])


def _get_upload_dir() -> Path:
    target = get_settings().resolved_upload_dir
    target.mkdir(parents=True, exist_ok=True)
    return target


async def _save_upload_streaming(upload: UploadFile) -> tuple[str, Path]:
    suffix = Path(upload.filename or "upload.csv").suffix.lower() or ".csv"
    if suffix not in (".csv", ".jsonl", ".ndjson", ".xlsx", ".xlsm"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unsupported file extension: {suffix}",
        )
    token = f"{uuid.uuid4().hex}{suffix}"
    dest = _get_upload_dir() / token
    with dest.open("wb") as out:
        while chunk := await upload.read(1024 * 1024):
            out.write(chunk)
    return token, dest


def _serialize_job(job: BatchJob) -> dict[str, Any]:
    return {
        "id": job.id,
        "namespace_id": job.namespace_id,
        "mode": job.mode,
        "filename": job.filename,
        "column_mapping": job.column_mapping,
        "total_count": job.total_count,
        "processed_count": job.processed_count,
        "summary": job.summary,
        "status": job.status,
        "error_message": job.error_message,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }


@router.post("/preview")
async def preview_batch_upload(
    file: UploadFile = File(...),
    _principal: str = Depends(require_auth),
) -> dict[str, Any]:
    token, dest = await _save_upload_streaming(file)
    try:
        preview = preview_file(dest)
    except Exception as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return {
        "file_token": token,
        "filename": file.filename or token,
        **preview,
    }


@router.post("/jobs", status_code=status.HTTP_202_ACCEPTED)
async def create_batch_job(
    namespace: str = Form(default="math"),
    mode: str = Form(default="check_only"),
    column_mapping: str = Form(default="{}"),
    file_token: str | None = Form(default=None),
    filename: str | None = Form(default=None),
    file: UploadFile | None = File(default=None),
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> dict[str, Any]:
    if mode not in ("check_only", "check_and_ingest"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="mode must be 'check_only' or 'check_and_ingest'",
        )
    ns = await get_namespace_by_code(session, namespace.strip().lower())
    if ns is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Namespace not found")

    try:
        parsed_mapping = json.loads(column_mapping) if column_mapping else {}
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="column_mapping must be valid JSON",
        ) from exc

    if file is not None:
        _token, dest = await _save_upload_streaming(file)
        display_name = file.filename or dest.name
    elif file_token:
        safe_name = Path(file_token).name
        dest = _get_upload_dir() / safe_name
        if not dest.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="file_token not found"
            )
        display_name = filename or safe_name
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide either file upload or file_token",
        )

    job = BatchJob(
        namespace_id=ns.id,
        mode=mode,
        filename=display_name[:255],
        file_path=str(dest),
        column_mapping=parsed_mapping,
        status="pending",
    )
    session.add(job)
    await session.commit()
    await session.refresh(job)

    enqueue_batch_job(job.id)
    return _serialize_job(job)


@router.get("/jobs")
async def list_batch_jobs(
    namespace: str = Query(default="math"),
    limit: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> list[dict[str, Any]]:
    ns = await get_namespace_by_code(session, namespace.strip().lower())
    if ns is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Namespace not found")
    rows = (
        await session.scalars(
            select(BatchJob)
            .where(BatchJob.namespace_id == ns.id)
            .order_by(BatchJob.created_at.desc())
            .limit(limit)
        )
    ).all()
    return [_serialize_job(r) for r in rows]


@router.get("/jobs/{job_id}")
async def get_batch_job(
    job_id: int,
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> dict[str, Any]:
    job = await session.get(BatchJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Batch job not found")
    return _serialize_job(job)


@router.get("/jobs/{job_id}/items")
async def get_batch_job_items(
    job_id: int,
    verdict: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> dict[str, Any]:
    stmt = select(BatchJobItem).where(BatchJobItem.job_id == job_id)
    if verdict and verdict != "all":
        stmt = stmt.where(BatchJobItem.verdict == verdict)

    total = int((await session.scalar(select(func.count()).select_from(stmt.subquery()))) or 0)
    items = (
        await session.scalars(
            stmt.order_by(BatchJobItem.row_index.asc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [
            {
                "id": it.id,
                "row_index": it.row_index,
                "external_id": it.external_id,
                "source": it.source,
                "raw_text": it.raw_text,
                "verdict": it.verdict,
                "score": it.score,
                "matched_question_id": it.matched_question_id,
                "matched_group_id": it.matched_group_id,
                "matched_source": it.matched_source,
                "in_batch_cluster_id": it.in_batch_cluster_id,
                "guardrail_reasons": it.guardrail_reasons,
                "ingested_question_id": it.ingested_question_id,
                "extra": it.extra,
            }
            for it in items
        ],
    }


@router.get("/jobs/{job_id}/export")
async def export_batch_job(
    job_id: int,
    fmt: str = Query(default="csv", alias="format", pattern="^(csv|jsonl|xlsx)$"),
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> StreamingResponse:
    job = await session.get(BatchJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Batch job not found")

    stmt = (
        select(BatchJobItem)
        .where(BatchJobItem.job_id == job_id)
        .order_by(BatchJobItem.row_index.asc())
    )
    headers = [
        "row_index",
        "external_id",
        "source",
        "verdict",
        "score",
        "matched_group_id",
        "matched_question_id",
        "matched_source",
        "in_batch_cluster_id",
        "ingested_question_id",
        "guardrail_reasons",
        "raw_text",
    ]

    if fmt == "xlsx":
        wb = Workbook(write_only=True)
        ws_sum = wb.create_sheet("查重结果汇总")
        ws_sum.append(["指标", "数值"])
        for k, v in (job.summary or {}).items():
            val = json.dumps(v, ensure_ascii=False) if isinstance(v, list | dict) else v
            ws_sum.append([k, val])

        ws_items = wb.create_sheet("逐题查重明细")
        ws_items.append(headers)
        rows = (await session.scalars(stmt)).all()
        for it in rows:
            ws_items.append(
                [
                    it.row_index,
                    it.external_id or "",
                    it.source or "",
                    it.verdict or "",
                    it.score if it.score is not None else "",
                    it.matched_group_id or "",
                    it.matched_question_id or "",
                    it.matched_source or "",
                    it.in_batch_cluster_id or "",
                    it.ingested_question_id or "",
                    json.dumps(it.guardrail_reasons, ensure_ascii=False),
                    it.raw_text,
                ]
            )
        bio = io.BytesIO()
        wb.save(bio)
        bio.seek(0)
        return StreamingResponse(
            iter([bio.getvalue()]),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="batch_report_{job_id}.xlsx"'},
        )

    async def _stream() -> AsyncGenerator[str, None]:
        result = await session.stream_scalars(stmt.execution_options(yield_per=500))
        if fmt == "csv":
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(headers)
            yield "\ufeff" + buf.getvalue()
            async for it in result:
                buf.seek(0)
                buf.truncate(0)
                writer.writerow(
                    [
                        it.row_index,
                        it.external_id or "",
                        it.source or "",
                        it.verdict or "",
                        it.score if it.score is not None else "",
                        it.matched_group_id or "",
                        it.matched_question_id or "",
                        it.matched_source or "",
                        it.in_batch_cluster_id or "",
                        it.ingested_question_id or "",
                        json.dumps(it.guardrail_reasons, ensure_ascii=False),
                        it.raw_text,
                    ]
                )
                yield buf.getvalue()
        else:
            async for it in result:
                yield (
                    json.dumps(
                        {
                            "row_index": it.row_index,
                            "external_id": it.external_id,
                            "source": it.source,
                            "verdict": it.verdict,
                            "score": it.score,
                            "matched_group_id": it.matched_group_id,
                            "matched_question_id": it.matched_question_id,
                            "matched_source": it.matched_source,
                            "in_batch_cluster_id": it.in_batch_cluster_id,
                            "ingested_question_id": it.ingested_question_id,
                            "guardrail_reasons": it.guardrail_reasons,
                            "raw_text": it.raw_text,
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )

    media = "text/csv; charset=utf-8" if fmt == "csv" else "application/x-ndjson; charset=utf-8"
    return StreamingResponse(
        _stream(),
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="batch_report_{job_id}.{fmt}"'},
    )
