import hashlib
import logging
import os
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy.orm import Session

from backend.api import access
from backend.api.dependencies import CurrentUser, RequireEducator
from backend.core.config import get_settings
from backend.core.database import get_db
from backend.core.rate_limit import rate_limit
from backend.models import schemas
from backend.models.db import (
    Document,
    DocumentFile,
    DocumentStatus,
    IngestionJob,
    IngestionJobStatus,
    LearningObjective,
    SyllabusSubtopic,
)
from backend.pipeline.parser import (
    IMAGE_EXTENSIONS,
    SUPPORTED_EXTENSIONS,
    validate_document_content,
)
from backend.services import curriculum_extraction_service, ingestion_jobs, ingestion_runner, source_archive

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/documents", tags=["documents"])
READ_CHUNK_BYTES = 1024 * 1024

DbDep = Annotated[Session, Depends(get_db)]
UploadRateLimit = Depends(rate_limit("documents-upload", max_requests=30, window_seconds=600))


def _read_capped(file: UploadFile, max_bytes: int) -> bytes:
    buffer = bytearray()
    while True:
        piece = file.file.read(READ_CHUNK_BYTES)
        if not piece:
            break
        buffer.extend(piece)
        if len(buffer) > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"File is larger than the {max_bytes // (1024 * 1024)} MB upload limit.",
            )
    if not buffer:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The uploaded file is empty (0 bytes).")
    return bytes(buffer)


@router.post("/upload", status_code=202, dependencies=[UploadRateLimit])
def upload_document(
    db: DbDep,
    current_user: CurrentUser,
    _educator: Annotated[None, RequireEducator],
    file: UploadFile = File(...),
    class_id: str = Form(...),
    title: str = Form(..., max_length=500),
    subject: str = Form("", max_length=255),
    subject_id: str = Form(""),
    unit: int = Form(1, ge=1, le=100),
    chapter: int = Form(1, ge=1, le=500),
    chapter_name: str = Form("", max_length=500),
):
    class_row = access.owned_class(db, class_id, current_user)
    resolved_subject_id = access.class_upload_subject_id(class_row, subject_id)

    filename = os.path.basename(file.filename or "upload")
    max_bytes = get_settings().max_upload_mb * 1024 * 1024
    content = _read_capped(file, max_bytes)

    # Deep content, extension, and magic bytes verification
    try:
        ext, mime_type, file_size, sha256_hash = validate_document_content(content, filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    # Duplicate detection: Check if an identical document already exists in this class
    existing_doc = (
        db.query(Document)
        .filter(
            Document.class_id == class_row.id,
            Document.file_hash_sha256 == sha256_hash,
            Document.deleted == False,  # noqa: E712
        )
        .first()
    )
    if existing_doc:
        return {
            "document_id": str(existing_doc.id),
            "status": existing_doc.status.value,
            "duplicate": True,
            "message": "An identical document has already been uploaded for this class.",
            "filename": existing_doc.filename,
        }

    doc = Document(
        title=title,
        filename=filename,
        file_path=None,
        subject=class_row.subject or None,
        subject_id=resolved_subject_id,
        unit=unit,
        chapter=chapter,
        chapter_name=chapter_name or None,
        class_id=class_row.id,
        status=DocumentStatus.pending,
        uploaded_by_id=current_user.id,
        file_hash_sha256=sha256_hash,
        mime_type=mime_type,
        file_size_bytes=file_size,
    )
    db.add(doc)
    db.flush()

    # Original Document Preservation: Store raw bytes in DocumentFile (never deleted)
    db.add(DocumentFile(document_id=doc.id, data=content, size_bytes=file_size))
    job = ingestion_jobs.enqueue(db, doc.id)
    db.commit()

    print(f"[API UPLOAD] '{filename}' ({file_size:,} bytes, sha256={sha256_hash[:8]}) preserved as doc {doc.id}, job {job.id}")
    ingestion_runner.notify_new_job()
    return {
        "document_id": str(doc.id),
        "job_id": str(job.id),
        "status": "processing",
        "file_hash_sha256": sha256_hash,
        "mime_type": mime_type,
        "file_size_bytes": file_size,
    }


@router.post("/syllabus-upload", status_code=202, dependencies=[UploadRateLimit])
def upload_syllabus_documents(
    db: DbDep,
    current_user: CurrentUser,
    _educator: Annotated[None, RequireEducator],
    class_id: str = Form(...),
    title: str = Form("Syllabus Notes", max_length=500),
    files: list[UploadFile] = File(...),
    subject_id: str = Form(""),
):
    """Supports single or multi-image/multi-file uploads for syllabi and lecture note sets.

    Preserves original documents and triggers structural curriculum extraction.
    """
    class_row = access.owned_class(db, class_id, current_user)
    if not files:
        raise HTTPException(status_code=400, detail="No files provided for syllabus upload.")

    max_bytes = get_settings().max_upload_mb * 1024 * 1024
    resolved_subject_id = access.class_upload_subject_id(class_row, subject_id)

    if len(files) > get_settings().max_document_pages:
        raise HTTPException(status_code=413, detail="Too many files in one upload.")
    bytes_remaining = max_bytes
    is_all_images = all(os.path.splitext(f.filename or "")[1].lower() in IMAGE_EXTENSIONS for f in files)

    if len(files) > 1 and is_all_images:
        originals: list[tuple[str, str, bytes]] = []
        for file in files:
            name = os.path.basename(file.filename or "scan.jpg")
            content = _read_capped(file, bytes_remaining)
            bytes_remaining -= len(content)
            try:
                _, mime_type, _, _ = validate_document_content(content, name)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            originals.append((name, mime_type, content))

        archive = source_archive.pack_scan(originals)
        doc = Document(
            title=title, filename=f"scanned_syllabus_{len(files)}_pages.zip",
            subject=class_row.subject, subject_id=resolved_subject_id,
            unit=1, chapter=1, class_id=class_row.id,
            status=DocumentStatus.pending, uploaded_by_id=current_user.id,
            file_hash_sha256=hashlib.sha256(archive).hexdigest(),
            mime_type="application/zip", file_size_bytes=len(archive),
            processing_metadata={"multi_page_scan": True, "pages_uploaded": len(files),
                                 "original_pages_archived": len(files)},
        )
        db.add(doc)
        db.flush()
        db.add(DocumentFile(document_id=doc.id, data=archive, size_bytes=len(archive)))
        job = ingestion_jobs.enqueue(db, doc.id)
        db.commit()
        ingestion_runner.notify_new_job()
        return {"document_id": str(doc.id), "job_id": str(job.id), "status": "processing",
                "pages_uploaded": len(files)}
    else:
        # Standard upload loop for individual documents
        uploaded_docs = []
        for f in files:
            clean_name = os.path.basename(f.filename or "upload")
            content = _read_capped(f, bytes_remaining)
            bytes_remaining -= len(content)
            try:
                _, mime_type, file_size, sha256_hash = validate_document_content(content, clean_name)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

            doc = Document(
                title=f"{title} - {clean_name}",
                filename=clean_name,
                subject=class_row.subject or None,
                subject_id=resolved_subject_id,
                unit=1,
                chapter=1,
                class_id=class_row.id,
                status=DocumentStatus.pending,
                uploaded_by_id=current_user.id,
                file_hash_sha256=sha256_hash,
                mime_type=mime_type,
                file_size_bytes=file_size,
            )
            db.add(doc)
            db.flush()
            db.add(DocumentFile(document_id=doc.id, data=content, size_bytes=file_size))
            job = ingestion_jobs.enqueue(db, doc.id)
            uploaded_docs.append({"document_id": str(doc.id), "filename": clean_name, "job_id": str(job.id)})

        db.commit()
        ingestion_runner.notify_new_job()
        return {"uploaded_count": len(uploaded_docs), "documents": uploaded_docs}


@router.get("/status/{job_id}")
def get_job_status(
    job_id: str,
    db: DbDep,
    current_user: CurrentUser,
    _educator: Annotated[None, RequireEducator],
):
    job = access.owned_job(db, job_id, current_user)
    return ingestion_jobs.status_payload(db, str(job.id))


@router.post("/status/{job_id}/retry", status_code=202, dependencies=[UploadRateLimit])
def retry_ingestion(
    job_id: str, db: DbDep, current_user: CurrentUser, _educator: Annotated[None, RequireEducator],
):
    job = access.owned_job(db, job_id, current_user)
    doc = access.owned_document(db, job.document_id, current_user)
    db.refresh(doc, with_for_update=True)
    if doc.deleted:
        raise HTTPException(status_code=404, detail="Document not found.")
    if job.status != IngestionJobStatus.failed or doc.is_indexed:
        raise HTTPException(status_code=409, detail="Only failed, unindexed uploads can be retried.")
    active = db.query(IngestionJob).filter(
        IngestionJob.document_id == doc.id,
        IngestionJob.status.in_([IngestionJobStatus.queued, IngestionJobStatus.processing]),
    ).first()
    if active is None:
        active = ingestion_jobs.enqueue(db, doc.id)
        doc.status = DocumentStatus.pending
        doc.error_message = None
    new_id = str(active.id)
    db.commit()
    ingestion_runner.notify_new_job()
    return {"job_id": new_id, "status": "processing"}


@router.get("/")
def list_documents(
    class_id: str,
    db: DbDep,
    current_user: CurrentUser,
    _educator: Annotated[None, RequireEducator],
):
    class_row = access.owned_class(db, class_id, current_user)
    latest_job_id = (
        db.query(IngestionJob.id)
        .filter(IngestionJob.document_id == Document.id)
        .order_by(IngestionJob.created_at.desc(), IngestionJob.id.desc())
        .limit(1)
        .correlate(Document)
        .scalar_subquery()
    )
    original_saved = db.query(DocumentFile.document_id).filter(DocumentFile.document_id == Document.id).exists()
    docs = (
        db.query(Document, IngestionJob, original_saved)
        .outerjoin(IngestionJob, IngestionJob.id == latest_job_id)
        .filter(Document.class_id == class_row.id, Document.deleted == False)  # noqa: E712
        .order_by(Document.created_at.desc())
        .all()
    )
    return [
        {
            "id": str(doc.id),
            "title": doc.title,
            "filename": doc.filename,
            "subject": doc.subject,
            "subject_id": str(doc.subject_id) if doc.subject_id else None,
            "unit": doc.unit,
            "chapter": doc.chapter,
            "chapter_name": doc.chapter_name,
            "status": doc.status.value,
            "ingestion_status": job.status.value if job else None,
            "retry_job_id": (
                str(job.id)
                if job and job.status == IngestionJobStatus.failed and not doc.is_indexed and has_original
                else None
            ),
            "quiz_ready": doc.status == DocumentStatus.ready and doc.is_indexed and (doc.chunk_count or 0) > 0,
            "chunk_count": doc.chunk_count,
            "file_hash_sha256": None if _legacy_partial_scan(doc) else doc.file_hash_sha256,
            "mime_type": doc.mime_type,
            "file_size_bytes": None if _legacy_partial_scan(doc) else doc.file_size_bytes,
            "error_message": "The upload could not be processed." if doc.status == DocumentStatus.failed else None,
            "processing_metadata": {**(doc.processing_metadata or {}), "legacy_partial_scan": _legacy_partial_scan(doc)},
            "created_at": doc.created_at.isoformat(),
        }
        for doc, job, has_original in docs
    ]


def _legacy_partial_scan(doc: Document) -> bool:
    metadata = doc.processing_metadata or {}
    return bool(metadata.get("multi_page_scan") and not metadata.get("original_pages_archived"))


@router.get("/{document_id}/file")
def get_original_file(
    document_id: str,
    db: DbDep,
    current_user: CurrentUser,
):
    """Retrieves the preserved original source document bytes for authorized educators and enrolled students."""
    doc = access.accessible_document(db, document_id, current_user)
    file_row = db.query(DocumentFile).filter(DocumentFile.document_id == doc.id).first()
    if file_row is None:
        raise HTTPException(status_code=404, detail="Original document binary is not found.")

    disposition = "attachment" if doc.mime_type == "application/zip" else "inline"
    return Response(
        content=file_row.data,
        media_type=doc.mime_type or "application/octet-stream",
        headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(doc.filename, safe='')}",
            "X-SHA256-Checksum": hashlib.sha256(file_row.data).hexdigest(),
        },
    )


@router.delete("/{document_id}", status_code=200)
def delete_document(
    document_id: str,
    db: DbDep,
    current_user: CurrentUser,
    _educator: Annotated[None, RequireEducator],
):
    doc = access.owned_document(db, document_id, current_user)
    doc.deleted = True
    db.commit()
    return {"message": "Document deleted."}


# --- CURRICULUM REVIEW & APPROVAL ENDPOINTS ---


@router.get("/{document_id}/curriculum")
def get_extracted_curriculum(
    document_id: str,
    db: DbDep,
    current_user: CurrentUser,
    _educator: Annotated[None, RequireEducator],
):
    """Retrieves AI-extracted Units -> Topics -> Subtopics -> Objectives awaiting review."""
    access.owned_document(db, document_id, current_user)
    try:
        return curriculum_extraction_service.get_document_curriculum(db, document_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/{document_id}/curriculum/approve")
def approve_curriculum(
    document_id: str,
    payload: schemas.CurriculumReviewApprovePayload,
    db: DbDep,
    current_user: CurrentUser,
    _educator: Annotated[None, RequireEducator],
):
    """Faculty reviews and approves extracted curriculum items into canonical topics."""
    doc = access.owned_document(db, document_id, current_user)
    if doc.subject_id is not None:
        access.owned_subject(db, doc.subject_id, current_user)
    try:
        return curriculum_extraction_service.approve_curriculum(
            db, document_id, topic_ids=payload.topic_ids
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{document_id}/curriculum/reject")
def reject_curriculum(
    document_id: str,
    payload: schemas.CurriculumReviewRejectPayload,
    db: DbDep,
    current_user: CurrentUser,
    _educator: Annotated[None, RequireEducator],
):
    """Faculty rejects extracted curriculum items."""
    doc = access.owned_document(db, document_id, current_user)
    if doc.subject_id is not None:
        access.owned_subject(db, doc.subject_id, current_user)
    try:
        return curriculum_extraction_service.reject_curriculum(
            db, document_id, topic_ids=payload.topic_ids
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.put("/curriculum/topics/{topic_id}")
def update_curriculum_topic(
    topic_id: str,
    payload: schemas.TopicUpdatePayload,
    db: DbDep,
    current_user: CurrentUser,
    _educator: Annotated[None, RequireEducator],
):
    """Faculty edits an extracted topic candidate."""
    topic = access.editable_curriculum_topic(db, topic_id, current_user)

    if payload.topic is not None:
        topic.topic = payload.topic[:500]
    if payload.unit is not None:
        topic.unit = payload.unit
    if payload.description is not None:
        topic.description = payload.description

    db.commit()
    return {"id": str(topic.id), "topic": topic.topic, "unit": topic.unit}


@router.put("/curriculum/subtopics/{subtopic_id}")
def update_curriculum_subtopic(
    subtopic_id: str,
    payload: schemas.SubtopicUpdatePayload,
    db: DbDep,
    current_user: CurrentUser,
    _educator: Annotated[None, RequireEducator],
):
    """Faculty edits an extracted subtopic candidate."""
    subtopic = db.get(SyllabusSubtopic, access.parse_uuid(subtopic_id, "Curriculum subtopic"))
    if subtopic is None:
        raise HTTPException(status_code=404, detail="Curriculum subtopic not found.")
    access.editable_curriculum_topic(db, subtopic.topic_id, current_user)
    if subtopic.source_document_id is not None:
        access.owned_document(db, subtopic.source_document_id, current_user)

    if payload.name is not None:
        subtopic.name = payload.name[:255]
    if payload.description is not None:
        subtopic.description = payload.description

    db.commit()
    return {"id": str(subtopic.id), "name": subtopic.name}


@router.put("/curriculum/objectives/{objective_id}")
def update_curriculum_objective(
    objective_id: str,
    payload: schemas.ObjectiveUpdatePayload,
    db: DbDep,
    current_user: CurrentUser,
    _educator: Annotated[None, RequireEducator],
):
    """Faculty edits an extracted learning objective candidate."""
    obj = db.get(LearningObjective, access.parse_uuid(objective_id, "Learning objective"))
    if obj is None:
        raise HTTPException(status_code=404, detail="Learning objective not found.")
    access.editable_curriculum_topic(db, obj.topic_id, current_user)
    if obj.source_document_id is not None:
        access.owned_document(db, obj.source_document_id, current_user)

    if payload.statement is not None:
        obj.statement = payload.statement
    if payload.code is not None:
        obj.code = payload.code[:50]
    if payload.bloom_level is not None:
        obj.bloom_level = payload.bloom_level[:50]

    db.commit()
    return {"id": str(obj.id), "statement": obj.statement, "bloom_level": obj.bloom_level}
