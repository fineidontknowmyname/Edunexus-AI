from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend import main
from backend.api import documents, quizzes
from backend.models import schemas
from backend.models.db import Document, DocumentFile, DocumentStatus, IngestionJob, IngestionJobStatus
from backend.services import source_archive


def test_class_materials_report_latest_ingestion_job_after_reload(monkeypatch):
    engine = create_engine("sqlite://")
    for model in (Document, DocumentFile, IngestionJob):
        model.__table__.create(engine)
    class_id, educator_id = uuid4(), uuid4()
    monkeypatch.setattr(documents.access, "owned_class", lambda *_: SimpleNamespace(id=class_id))

    with Session(engine) as db:
        failed = Document(
            title="Failed", filename="failed.pdf", class_id=class_id,
            uploaded_by_id=educator_id, status=DocumentStatus.failed,
        )
        ready = Document(
            title="Ready", filename="ready.pdf", class_id=class_id, uploaded_by_id=educator_id,
            status=DocumentStatus.ready, is_indexed=True, chunk_count=3,
        )
        review = Document(
            title="Review", filename="review.pdf", class_id=class_id, uploaded_by_id=educator_id,
            status=DocumentStatus.review_required, is_indexed=True, chunk_count=3,
        )
        db.add_all([failed, ready, review])
        db.flush()
        attempt = IngestionJob(document_id=failed.id, status=IngestionJobStatus.failed)
        db.add_all([attempt, DocumentFile(document_id=failed.id, data=b"original", size_bytes=8)])
        db.commit()

        rows = {row["title"]: row for row in documents.list_documents(str(class_id), db, None, None)}
        assert rows["Failed"]["retry_job_id"] == str(attempt.id)
        assert rows["Ready"]["quiz_ready"] is True
        assert rows["Review"]["quiz_ready"] is False

        db.add(IngestionJob(
            document_id=failed.id, status=IngestionJobStatus.queued,
            created_at=attempt.created_at + timedelta(seconds=1),
        ))
        failed.status = DocumentStatus.pending
        db.commit()

    with Session(engine) as db:
        rows = {row["title"]: row for row in documents.list_documents(str(class_id), db, None, None)}
        assert rows["Failed"]["ingestion_status"] == "queued"
        assert rows["Failed"]["retry_job_id"] is None


@pytest.mark.asyncio
async def test_quiz_generation_requires_ready_source_and_uses_its_chapter(monkeypatch):
    class_id, document_id = uuid4(), uuid4()
    document = SimpleNamespace(
        class_id=class_id, status=DocumentStatus.review_required,
        is_indexed=True, chunk_count=3, unit=2, chapter=4,
    )
    monkeypatch.setattr(quizzes.access, "owned_class", lambda *_: SimpleNamespace(id=class_id))
    monkeypatch.setattr(quizzes.access, "owned_document", lambda *_: document)
    generate = AsyncMock(return_value=SimpleNamespace(
        id=uuid4(), title="Quiz", questions=[], status=SimpleNamespace(value="draft"),
    ))
    monkeypatch.setattr(quizzes.quiz_service, "generate_quiz", generate)
    payload = schemas.QuizGenerateRequest(
        class_id=str(class_id), document_id=str(document_id), title="Quiz", unit=1, chapter=1,
    )
    educator = SimpleNamespace(id=uuid4())

    with pytest.raises(HTTPException) as error:
        await quizzes.generate_quiz(payload, None, educator, None)
    assert error.value.status_code == 409
    generate.assert_not_awaited()

    document.status = DocumentStatus.ready
    await quizzes.generate_quiz(payload, None, educator, None)
    assert generate.await_args.kwargs["document_id"] == str(document_id)
    assert generate.await_args.kwargs["unit"] == 2
    assert generate.await_args.kwargs["chapter"] == 4


def test_readiness_distinguishes_liveness_and_worker_failure(monkeypatch):
    schema_available = True

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def execute(self, statement):
            if not schema_available and "ingestion_jobs" in str(statement):
                raise RuntimeError("missing ingestion table")

    monkeypatch.setattr(main, "engine", SimpleNamespace(connect=Connection))
    monkeypatch.setattr(main.app.state, "embedding_model", object(), raising=False)
    monkeypatch.setattr(main.settings, "run_ingestion_in_process", True)
    monkeypatch.setattr(main.settings, "llm_provider", "ollama")
    monkeypatch.setattr(main.settings, "environment", "test")
    monkeypatch.setattr(main.ingestion_runner, "worker_running", lambda: False)
    client = TestClient(main.app)
    assert client.get("/api/ping").status_code == 200
    failed = client.get("/api/ready")
    assert failed.status_code == 503
    assert failed.json()["ingestion_worker"] == "unavailable"
    assert len(failed.headers["x-request-id"]) == 32
    monkeypatch.setattr(main.ingestion_runner, "worker_running", lambda: True)
    assert client.get("/api/ready").status_code == 200
    schema_available = False
    failed = client.get("/api/ready")
    assert failed.status_code == 503
    assert failed.json()["schema"] == "unavailable"


def test_scan_archive_worker_preserves_order_and_enforces_total_bytes(tmp_path):
    import pytest

    path = tmp_path / "scan.zip"
    path.write_bytes(source_archive.pack_scan([("b.png", "image/png", b"first"), ("a.png", "image/png", b"second")]))
    assert list(source_archive.read_scan(str(path), 2, 11)) == [("b.png", b"first"), ("a.png", b"second")]
    with pytest.raises(ValueError, match="size"):
        list(source_archive.read_scan(str(path), 2, 10))
