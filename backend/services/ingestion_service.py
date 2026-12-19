import json
import logging
import os
import tempfile
from typing import Any, Callable
from pathlib import Path

from sqlalchemy.orm import Session

from backend.core.config import get_settings
from backend.models.db import Chunk, Class, ClassContext, Document, DocumentFile, DocumentStatus
from backend.pipeline.chunker import chunk_text
from backend.pipeline.embedder import embed_texts
from backend.pipeline.parser import extract_document_structure, extract_multi_image_structure
from backend.services import classification_service, curriculum_extraction_service, source_archive, topic_graph_service

logger = logging.getLogger(__name__)


def _resolve_subject(db: Session, doc: Document) -> tuple[Any, str | None]:
    subject_id = doc.subject_id
    subject_name = doc.subject

    if subject_id is None and doc.class_id:
        class_row = db.get(Class, doc.class_id)
        if class_row is not None:
            subject_id = class_row.subject_id
            subject_name = subject_name or class_row.subject

    if subject_id is not None:
        from backend.models.db import Subject

        subject_row = db.get(Subject, subject_id)
        if subject_row is not None:
            subject_name = subject_row.name
    return subject_id, subject_name


def _materialize_upload(db: Session, doc: Document) -> tuple[str, DocumentFile | None]:
    file_row = db.query(DocumentFile).filter(DocumentFile.document_id == doc.id).first()
    if file_row is not None:
        ext = os.path.splitext(doc.filename or "")[1].lower()
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=ext)
        try:
            tmp.write(file_row.data)
        finally:
            tmp.close()
        return tmp.name, file_row
    if doc.file_path and os.path.exists(doc.file_path):
        return doc.file_path, None
    raise ValueError("The uploaded file is no longer available. Please upload the document again.")


def process_job(
    db: Session, document_id: str, embedding_model: Any, *,
    before_publish: Callable[[], Any] | None = None,
) -> dict:
    print(f"[INGESTION] Starting pipeline for Document ID: {document_id}")

    doc: Document | None = db.get(Document, document_id)
    if doc is None or doc.deleted:
        raise ValueError("Document is unavailable.")

    filename = doc.filename
    if doc.is_indexed:
        return {"document_id": document_id, "chunk_count": doc.chunk_count, "status": doc.status.value}
    if before_publish is None:
        doc.status = DocumentStatus.processing
        db.commit()

    file_path, file_row = _materialize_upload(db, doc)
    try:
        subject_id, subject_name = _resolve_subject(db, doc)
        print(f"[INGESTION STEP 1/6] Structurally parsing '{filename}'...")
        if doc.mime_type == "application/zip" and (doc.processing_metadata or {}).get("original_pages_archived"):
            settings = get_settings()
            with tempfile.TemporaryDirectory() as scratch:
                image_paths = []
                for index, (name, content) in enumerate(source_archive.read_scan(
                    file_path, settings.max_document_pages, settings.max_upload_mb * 1024 * 1024,
                )):
                    image_path = Path(scratch) / f"page-{index}{Path(name).suffix}"
                    image_path.write_bytes(content)
                    image_paths.append((str(image_path), name))
                doc_structure = extract_multi_image_structure(image_paths)
        else:
            doc_structure = extract_document_structure(file_path=file_path, filename=filename)
        print(f"[INGESTION STEP 1 DONE] Parsed {doc_structure.page_count} pages, {len(doc_structure.full_text):,} chars.")

        # Update document checksum and metadata
        if not doc.file_hash_sha256:
            doc.file_hash_sha256 = doc_structure.sha256_hash
        if not doc.mime_type:
            doc.mime_type = doc_structure.mime_type
        if not doc.file_size_bytes:
            doc.file_size_bytes = doc_structure.file_size_bytes

        print("[INGESTION STEP 2/6] Chunking with page provenance...")
        chunks_data = chunk_text(
            text=doc_structure.full_text,
            subject=subject_name or "General",
            unit=doc.unit or 1,
            chapter=doc.chapter or 1,
            chapter_name=doc.chapter_name or "",
            document_title=doc.title,
            pages=doc_structure.pages,
        )
        print(f"[INGESTION STEP 2 DONE] {len(chunks_data)} chunks created with page-level provenance.")

        print(f"[INGESTION STEP 3/6] Embedding {len(chunks_data)} chunks...")
        full_texts = [c.full_text for c in chunks_data]
        embeddings = embed_texts(texts=full_texts, model=embedding_model)
        print(f"[INGESTION STEP 3 DONE] {len(embeddings)} vectors.")

        print("[INGESTION STEP 4/6] Assigning topics...")
        topic_by_index = _classify(db, subject_id, chunks_data, embeddings, doc, embedding_model)
        assigned = sum(1 for v in topic_by_index.values() if v)
        print(f"[INGESTION STEP 4 DONE] {assigned}/{len(chunks_data)} chunks tagged to a topic.")

        candidates = curriculum_extraction_service.extract_curriculum_hierarchy(
            doc_structure, subject_name=subject_name,
        )
        if before_publish is not None:
            before_publish()
            db.refresh(doc, with_for_update=True)
            if doc.deleted:
                raise ValueError("Document is unavailable.")
            if doc.is_indexed:
                return {"document_id": document_id, "chunk_count": doc.chunk_count, "status": doc.status.value}
            if db.query(Chunk.id).filter(Chunk.document_id == doc.id).first() is not None:
                raise ValueError("A partial index from an earlier run requires review.")
            # Refresh discards metadata changes prepared before the publishing lock.
            doc.file_hash_sha256 = doc.file_hash_sha256 or doc_structure.sha256_hash
            doc.mime_type = doc.mime_type or doc_structure.mime_type
            doc.file_size_bytes = doc.file_size_bytes or doc_structure.file_size_bytes
        for i, (chunk_data, vector) in enumerate(zip(chunks_data, embeddings)):
            db.add(
                Chunk(
                    document_id=document_id,
                    class_id=doc.class_id,
                    subject_id=subject_id,
                    topic=topic_by_index.get(i),
                    text=chunk_data.text,
                    contextual_prefix=chunk_data.contextual_prefix,
                    full_text=chunk_data.full_text,
                    embedding=vector,
                    subject=subject_name,
                    unit=doc.unit,
                    chapter=doc.chapter,
                    page_number=chunk_data.page_number,
                    section_heading=chunk_data.section_heading,
                    chunk_index=chunk_data.chunk_index,
                    token_count=chunk_data.token_count,
                )
            )

        print("[INGESTION STEP 6/6] Curriculum Extraction & Finalising...")
        # Extract curriculum candidates (Units, Topics, Subtopics, Learning Objectives)
        curriculum_stats = {}
        if candidates and doc.subject_id:
            curriculum_stats = curriculum_extraction_service.persist_curriculum_candidates(
                db, doc, candidates, commit=False
            )
            print(f"[INGESTION CURRICULUM] Extracted candidates: {curriculum_stats}")
            # If candidates were extracted, require faculty review
            doc.status = DocumentStatus.review_required if any(curriculum_stats.values()) else DocumentStatus.ready
        else:
            doc.status = DocumentStatus.ready

        doc.is_indexed = True
        doc.chunk_count = len(chunks_data)
        doc.processing_metadata = {
            **(doc.processing_metadata or {}),
            "page_count": doc_structure.page_count,
            "sha256": doc.file_hash_sha256,
            "mime_type": doc.mime_type,
            "file_size_bytes": doc.file_size_bytes,
            "ocr_used": any(p.is_ocr for p in doc_structure.pages),
            "headings_count": len(doc_structure.all_headings),
            "curriculum_extracted": curriculum_stats,
        }

        _auto_mark_chapter_taught(db, doc)
        _auto_mark_topics_taught(db, doc, [t for t in topic_by_index.values() if t])

        # PRESERVE ORIGINAL DOCUMENT: DocumentFile is never deleted after extraction!
        if before_publish is None:
            db.commit()
        print(f"[INGESTION SUCCESS] '{filename}' preserved, {len(chunks_data)} chunks stored. Status: {doc.status.value}")
        return {
            "document_id": document_id,
            "filename": filename,
            "chunk_count": len(chunks_data),
            "status": doc.status.value,
        }

    except Exception as e:
        db.rollback()
        if before_publish is not None:
            raise
        # Mark document failure and preserve error message without deleting DocumentFile
        try:
            doc_fail = db.get(Document, document_id)
            if doc_fail is not None:
                doc_fail.status = DocumentStatus.failed
                doc_fail.error_message = "The upload could not be processed."
                db.commit()
        except Exception:
            db.rollback()
        print(f"[INGESTION FAILED] '{filename}': {e}")
        logger.exception("Ingestion pipeline failed for document '%s'", document_id)
        raise

    finally:
        # Only cleanup temporary disk scratch file, NEVER the database DocumentFile
        if file_row is not None:
            try:
                os.remove(file_path)
            except OSError:
                logger.warning("Could not remove a temporary file for document %s", document_id)


def _classify(
    db: Session,
    subject_id: Any,
    chunks_data: list,
    embeddings: list[list[float]],
    doc: Document,
    embedding_model: Any,
) -> dict[int, str | None]:
    if subject_id is None:
        return {i: None for i in range(len(chunks_data))}

    names, anchor_vectors = topic_graph_service.topic_anchors(db, subject_id, embedding_model)
    if not names:
        print("[INGESTION] Subject has no confirmed Topic Graph yet — chunks left unclassified.")
        return {i: None for i in range(len(chunks_data))}

    meta = [
        {"unit": doc.unit, "chapter": doc.chapter, "chapter_name": doc.chapter_name or ""}
        for _ in chunks_data
    ]
    return classification_service.assign_topics(meta, embeddings, names, anchor_vectors)


def _auto_mark_chapter_taught(db: Session, doc: Document) -> None:
    if doc.chapter is None or doc.chapter <= 1 or not doc.class_id:
        return
    class_ctx = _class_context(db, doc.class_id)
    if class_ctx is None:
        return
    syllabus = _load_syllabus(class_ctx)
    syllabus[str(doc.chapter - 1)] = "taught"
    class_ctx.syllabus_json = json.dumps(syllabus)
    print(f"[INGESTION SYLLABUS] Auto-marked chapter {doc.chapter - 1} taught in class '{doc.class_id}'.")


def _auto_mark_topics_taught(db: Session, doc: Document, topics: list[str]) -> None:
    if not topics or not doc.class_id:
        return
    class_ctx = _class_context(db, doc.class_id)
    if class_ctx is None:
        return
    syllabus = _load_syllabus(class_ctx)
    for topic in set(topics):
        syllabus[topic] = "taught"
    class_ctx.syllabus_json = json.dumps(syllabus)
    print(f"[INGESTION SYLLABUS] Auto-marked {len(set(topics))} topic(s) taught in class '{doc.class_id}'.")


def _class_context(db: Session, class_id: str) -> ClassContext | None:
    return db.query(ClassContext).filter(ClassContext.class_id == class_id).first()


def _load_syllabus(class_ctx: ClassContext) -> dict:
    try:
        return json.loads(class_ctx.syllabus_json) if class_ctx.syllabus_json else {}
    except (json.JSONDecodeError, TypeError):
        return {}
