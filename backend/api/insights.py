from typing import Annotated
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.api import access
from backend.api.dependencies import CurrentUser, RequireEducator
from backend.core.database import get_db
from backend.models.db import Misconception
from backend.services import context_service, insights_service

router = APIRouter(prefix="/insights", tags=["insights"])

DbDep = Annotated[Session, Depends(get_db)]


class MisconceptionReview(BaseModel):
    rationale: str = Field(min_length=1, max_length=1000)


@router.get("/class/{class_id}/misconception-review")
def misconception_review_queue(
    class_id: UUID, db: DbDep, current_user: CurrentUser, _educator: Annotated[None, RequireEducator],
):
    classroom = access.owned_class(db, class_id, current_user)
    rows = db.query(Misconception).filter(
        Misconception.class_id == classroom.id, Misconception.resolved.is_(False),
    ).order_by(Misconception.detected_at, Misconception.id).limit(50).all()
    return [
        {"id": str(row.id), "topic": row.topic, "description": row.description,
         "source_attempt_id": str(row.source_quiz_attempt_id) if row.source_quiz_attempt_id else None}
        for row in rows
    ]


@router.post("/class/{class_id}/misconception-review/{item_id}")
def resolve_after_educator_review(
    class_id: UUID, item_id: UUID, payload: MisconceptionReview, db: DbDep,
    current_user: CurrentUser, _educator: Annotated[None, RequireEducator],
):
    classroom = access.owned_class(db, class_id, current_user)
    row = db.query(Misconception).filter_by(
        id=item_id, class_id=classroom.id,
    ).with_for_update().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Review item not found.")
    rationale = payload.rationale.strip()
    if not rationale:
        raise HTTPException(status_code=422, detail="Explain why the misconception is resolved.")
    if row.resolved:
        raise HTTPException(status_code=409, detail="This misconception is already resolved.")
    row.resolved = True
    row.reviewed_by_id = current_user.id
    row.reviewed_at = datetime.now(timezone.utc).replace(tzinfo=None)
    row.review_note = rationale
    db.commit()
    return {"resolved": True}


@router.get("/class/{class_id}")
def class_insights(
    class_id: str,
    db: DbDep,
    current_user: CurrentUser,
    _educator: Annotated[None, RequireEducator],
):
    class_row = access.owned_class(db, class_id, current_user)
    subject_id = str(class_row.subject_id) if class_row.subject_id else None
    metrics = insights_service.get_class_metrics(db, str(class_row.id), subject_id)
    return {
        "heatmap": insights_service.get_class_heatmap(db, str(class_row.id), subject_id),
        "misconceptions": insights_service.get_common_misconceptions(db, str(class_row.id), subject_id),
        "class_confusion": insights_service.get_class_confusion(db, str(class_row.id), subject_id),
        "class_average_mastery": metrics["class_average_mastery"],
        "assessed_student_count": metrics["assessed_student_count"],
        "enrolled_student_count": metrics["enrolled_student_count"],
        "metrics": metrics,
    }


@router.get("/students/at-risk")
def students_at_risk(
    class_id: str,
    db: DbDep,
    current_user: CurrentUser,
    _educator: Annotated[None, RequireEducator],
):
    class_row = access.owned_class(db, class_id, current_user)
    class_context = context_service.assemble_class_context(db, str(class_row.id))
    subject_id = str(class_row.subject_id) if class_row.subject_id else None
    return insights_service.get_at_risk_students(db, str(class_row.id), class_context, subject_id)


@router.get("/questions/trending")
def questions_trending(
    class_id: str,
    db: DbDep,
    current_user: CurrentUser,
    _educator: Annotated[None, RequireEducator],
):
    class_row = access.owned_class(db, class_id, current_user)
    subject_id = str(class_row.subject_id) if class_row.subject_id else None
    return insights_service.get_trending_topics(db, str(class_row.id), subject_id)


@router.get("/flags")
def flagged_responses(
    class_id: str,
    db: DbDep,
    current_user: CurrentUser,
    _educator: Annotated[None, RequireEducator],
    limit: int = 50,
    offset: int = 0,
):
    class_row = access.owned_class(db, class_id, current_user)
    return insights_service.get_flagged_messages(db, str(class_row.id), limit=limit, offset=offset)
