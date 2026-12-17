from datetime import datetime, timedelta
import hashlib
import json
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from backend.core.config import get_settings
from backend.models.db import Chunk, ContextTier, Document, ResponseCache, SourceType

SIMILARITY_THRESHOLD = 0.92
TTL_HOURS = 24


def source_versions(db: Session, class_id: str, chunk_ids: list[UUID]) -> dict:
    if not chunk_ids:
        return {}
    rows = db.query(Chunk.id, Chunk.text, Document.id, Document.version, Document.file_hash_sha256).join(
        Document, Chunk.document_id == Document.id
    ).filter(Document.class_id == class_id, Document.deleted.is_(False), Chunk.id.in_(chunk_ids)).all()
    return {
        str(chunk_id): (str(doc_id), version, checksum, hashlib.sha256(text.encode()).hexdigest())
        for chunk_id, text, doc_id, version, checksum in rows
    }


def evidence_key(prompt: str, system: str, sources: dict, task: str) -> str:
    settings = get_settings()
    payload = json.dumps([
        "verified-v1", task, settings.llm_provider, settings.groq_primary_model,
        settings.groq_secondary_model, system, prompt, sources,
    ], sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def compute_context_tier(student_context: dict[str, Any]) -> str:
    weak_count = len(student_context["weak_topics"])
    has_misconceptions = len(student_context["misconceptions"]) > 0

    if weak_count == 0 and not has_misconceptions:
        return ContextTier.strong.value
    if weak_count <= 2 and not has_misconceptions:
        return ContextTier.moderate_weak.value
    return ContextTier.significant_gaps.value


def _nullable_eq(column, value):
    return column.is_(None) if value is None else column == value


def check_cache(
    db: Session,
    query_vector: list[float],
    class_id: str,
    subject_id: str | None,
    context_tier: str,
    learning_tag: str | None,
    session_mode: str,
    evidence_key: str,
) -> ResponseCache | None:
    cutoff = datetime.utcnow() - timedelta(hours=TTL_HOURS)
    distance_expr = ResponseCache.query_embedding.cosine_distance(query_vector)
    row = (
        db.query(ResponseCache, distance_expr.label("distance"))
        .filter(
            ResponseCache.class_id == class_id,
            _nullable_eq(ResponseCache.subject_id, subject_id),
            ResponseCache.context_tier == ContextTier(context_tier),
            _nullable_eq(ResponseCache.learning_tag, learning_tag),
            ResponseCache.session_mode == session_mode,
            ResponseCache.evidence_key == evidence_key,
            ResponseCache.source_type == SourceType.curriculum,
            ResponseCache.created_at >= cutoff,
        )
        .order_by(distance_expr)
        .first()
    )
    if row is None:
        return None
    candidate, distance = row
    if 1 - distance < SIMILARITY_THRESHOLD:
        return None
    print(f"[CACHE HIT] similarity={1 - distance:.3f} cache_id={candidate.id}")
    return candidate


def store_cache(
    db: Session,
    query_vector: list[float],
    class_id: str,
    subject: str | None,
    subject_id: str | None,
    context_tier: str,
    learning_tag: str | None,
    session_mode: str,
    response_text: str,
    chunk_ids_used: list[UUID],
    source_type: str,
    evidence_key: str,
) -> None:
    db.add(
        ResponseCache(
            query_embedding=query_vector,
            class_id=class_id,
            subject=subject,
            subject_id=subject_id,
            context_tier=ContextTier(context_tier),
            learning_tag=learning_tag,
            session_mode=session_mode,
            response_text=response_text,
            chunk_ids_used=chunk_ids_used or None,
            source_type=SourceType(source_type),
            evidence_key=evidence_key,
        )
    )
    db.commit()


def invalidate_cache(
    db: Session,
    session_mode: str | None = None,
    class_id: str | None = None,
) -> int:
    query = db.query(ResponseCache)
    if session_mode:
        query = query.filter(ResponseCache.session_mode == session_mode)
    if class_id:
        query = query.filter(ResponseCache.class_id == class_id)
    count = query.delete(synchronize_session=False)
    db.commit()
    return count


def purge_question_only_cache(db: Session) -> int:
    rows = db.query(ResponseCache).all()
    count = 0
    for r in rows:
        text = (r.response_text or "").strip()
        if text.endswith("?") or "what aspect" in text.lower() or "which part" in text.lower():
            db.delete(r)
            count += 1
    if count:
        db.commit()
    return count
