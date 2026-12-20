from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta
from time import perf_counter
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.models.db import Document, DocumentFile, DocumentStatus, IngestionJob, IngestionJobStatus

logger = logging.getLogger(__name__)

STALE_AFTER_SECONDS = 15 * 60
MAX_ATTEMPTS = 3


class ClaimLost(RuntimeError):
    pass


def _lock_claim(db: Session, job_id: str, attempt: int) -> IngestionJob:
    job = db.get(IngestionJob, job_id, populate_existing=True, with_for_update=True)
    if job is None or job.attempts != attempt or job.status != IngestionJobStatus.processing:
        raise ClaimLost()
    return job


def _renew_claim(session_factory, job_id: str, attempt: int, stop: threading.Event) -> None:
    while not stop.wait(STALE_AFTER_SECONDS / 3):
        try:
            with session_factory() as db:
                job = _lock_claim(db, job_id, attempt)
                job.claimed_at = datetime.utcnow()
                db.commit()
        except ClaimLost:
            return
        except Exception:
            logger.warning("Ingestion heartbeat failed for job %s", job_id)


def enqueue(db: Session, document_id) -> IngestionJob:
    job = IngestionJob(document_id=document_id, status=IngestionJobStatus.queued)
    db.add(job)
    db.flush()
    print(f"[INGESTION QUEUE] Enqueued job {job.id} for document {document_id}")
    return job


def _fail_document(db: Session, document_id) -> None:
    doc = db.get(Document, document_id)
    if doc is not None and not doc.deleted and not doc.is_indexed:
        doc.status = DocumentStatus.failed
    # PRESERVE ORIGINAL DOCUMENT: Never delete DocumentFile even on failure!


def claim_next(db: Session) -> IngestionJob | None:
    row = db.execute(
        text(
            """
            SELECT id FROM ingestion_jobs
            WHERE status = 'queued'
            AND (available_at IS NULL OR available_at <= :now)
            ORDER BY created_at
            FOR UPDATE SKIP LOCKED
            LIMIT 1
            """
        ), {"now": datetime.utcnow()},
    ).first()
    if row is None:
        return None

    job = db.get(IngestionJob, row[0])
    job.status = IngestionJobStatus.processing
    job.attempts += 1
    job.claimed_at = datetime.utcnow()
    job.available_at = None
    doc = db.get(Document, job.document_id)
    if doc is not None and not doc.deleted and not doc.is_indexed:
        doc.status = DocumentStatus.processing
    db.commit()
    db.refresh(job)
    print(f"[INGESTION QUEUE] Claimed job {job.id} (attempt {job.attempts})")
    return job


def _retry_locked_job(db: Session, job: IngestionJob, error: str | None = None) -> None:
    job_id = job.id
    if job.attempts >= MAX_ATTEMPTS:
        job.status = IngestionJobStatus.failed
        job.error = (error or "max attempts exceeded")[:2000]
        _fail_document(db, job.document_id)
        print(f"[INGESTION QUEUE] Job {job_id} failed permanently after {job.attempts} attempts")
    else:
        job.status = IngestionJobStatus.queued
        job.claimed_at = None
        job.available_at = datetime.utcnow() + timedelta(seconds=30 * 2 ** (job.attempts - 1))
        job.error = (error or "")[:2000]
        print(f"[INGESTION QUEUE] Job {job_id} re-queued (attempt {job.attempts})")


def sweep_stale(db: Session) -> int:
    cutoff = datetime.utcnow() - timedelta(seconds=STALE_AFTER_SECONDS)
    stale = (
        db.query(IngestionJob)
        .filter(
            IngestionJob.status == IngestionJobStatus.processing,
            IngestionJob.claimed_at < cutoff,
        )
        .with_for_update(skip_locked=True)
        .all()
    )
    for job in stale:
        _retry_locked_job(db, job, error="Processing was interrupted. The original upload is preserved.")
    db.commit()
    if stale:
        print(f"[INGESTION QUEUE] Swept {len(stale)} stale job(s) back to the queue")
    return len(stale)


def drain_once(session_factory, embedding_model: Any) -> bool:
    from backend.services.ingestion_service import process_job

    db: Session = session_factory()
    try:
        job = claim_next(db)
        if job is None:
            return False
        job_id = str(job.id)
        document_id = str(job.document_id)
        attempt = job.attempts
        initial_queue_seconds = (job.claimed_at - job.created_at).total_seconds() if attempt == 1 else None
    finally:
        db.close()

    work_db: Session = session_factory()
    stop = threading.Event()
    heartbeat = threading.Thread(target=_renew_claim, args=(session_factory, job_id, attempt, stop), daemon=True)
    heartbeat.start()
    started_at = perf_counter()
    try:
        result = process_job(
            work_db, document_id=document_id, embedding_model=embedding_model,
            before_publish=lambda: _lock_claim(work_db, job_id, attempt),
        )
        job = _lock_claim(work_db, job_id, attempt)
        job.status = IngestionJobStatus.done
        job.error = None
        job.chunk_count = result["chunk_count"]
        work_db.commit()
    except ClaimLost:
        work_db.rollback()
    except Exception as exc:
        work_db.rollback()
        logger.warning("Ingestion job %s failed (%s)", job_id, type(exc).__name__)
        try:
            job = _lock_claim(work_db, job_id, attempt)
            if isinstance(exc, ValueError):
                job.status = IngestionJobStatus.failed
                job.error = "The upload could not be processed. Check the original file and try again."
                _fail_document(work_db, document_id)
            else:
                _retry_locked_job(work_db, job, "Processing failed. The original upload is preserved.")
            work_db.commit()
        except ClaimLost:
            work_db.rollback()
    finally:
        logger.info(
            "Ingestion duration job=%s attempt=%d initial_queue_seconds=%s processing_seconds=%.2f",
            job_id, attempt, initial_queue_seconds, perf_counter() - started_at,
        )
        stop.set()
        work_db.close()
    return True


def status_payload(db: Session, job_id: str) -> dict | None:
    job = db.get(IngestionJob, job_id)
    if job is None:
        return None
    external = {
        IngestionJobStatus.queued: "processing",
        IngestionJobStatus.processing: "processing",
        IngestionJobStatus.done: "ready",
        IngestionJobStatus.failed: "failed",
    }[job.status]
    document = db.get(Document, job.document_id) if job.status == IngestionJobStatus.done else None
    return {
        "document_id": str(job.document_id),
        "status": external,
        "document_status": document.status.value if document is not None else None,
        "chunk_count": job.chunk_count or 0,
        "detail": (
            "The upload could not be processed. The original file is preserved."
            if job.status == IngestionJobStatus.failed
            else "Processing will retry automatically." if job.available_at else None
        ),
    }
