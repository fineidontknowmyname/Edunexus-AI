from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from backend.api import access
from backend.api.dependencies import CurrentUser, RequireEducator, RequireStudent
from backend.core.database import get_db
from backend.models import schemas
from backend.models.db import Quiz, QuizAttempt, TopicMastery
from backend.services import context_service, insights_service, progress_service, recommendation_service, routing_service

router = APIRouter(prefix="/progress", tags=["progress"])

DbDep = Annotated[Session, Depends(get_db)]


@router.get("/dashboard")
def dashboard(
    db: DbDep,
    current_user: CurrentUser,
    _student: Annotated[None, RequireStudent],
    class_id: str | None = None,
):
    resolved_class_id = access.student_class_id(db, current_user, class_id)
    return progress_service.get_dashboard(db, str(current_user.id), resolved_class_id)


@router.get("/path")
def path(
    db: DbDep,
    current_user: CurrentUser,
    _student: Annotated[None, RequireStudent],
    response: Response,
    class_id: str | None = None,
):
    resolved_class_id = access.student_class_id(db, current_user, class_id)
    response.headers["Cache-Control"] = "no-store"
    return progress_service.get_learning_path(db, str(current_user.id), resolved_class_id)


@router.get("/routing")
def routing(
    db: DbDep,
    current_user: CurrentUser,
    _student: Annotated[None, RequireStudent],
    class_id: str | None = None,
):
    resolved_class_id = access.student_class_id(db, current_user, class_id)
    return routing_service.get_routing_map(db, str(current_user.id), resolved_class_id)


@router.get("/evidence-export")
def export_learning_evidence(
    db: DbDep, current_user: CurrentUser, _student: Annotated[None, RequireStudent], class_id: str,
):
    classroom = access.enrolled_class(db, class_id, current_user)
    attempts = db.query(QuizAttempt).join(Quiz, Quiz.id == QuizAttempt.quiz_id).filter(
        Quiz.class_id == classroom.id, QuizAttempt.student_id == current_user.id, QuizAttempt.completed.is_(True),
    ).order_by(QuizAttempt.completed_at, QuizAttempt.id)
    mastery = db.query(TopicMastery).filter_by(
        class_id=classroom.id, student_id=current_user.id,
    ).order_by(TopicMastery.topic)
    return {
        "class_id": str(classroom.id),
        "mastery": [
            {"topic": row.topic, "estimate": row.mastery_score, "attempt_count": row.attempt_count}
            for row in mastery
        ],
        "completed_attempts": [
            {"id": str(row.id), "quiz_id": str(row.quiz_id), "score": row.score,
             "completed_at": row.completed_at, "assistance": (row.assessment_snapshot or {}).get("assistance", "unknown")}
            for row in attempts
        ],
    }


@router.get("/topic-evidence")
def topic_evidence(
    db: DbDep,
    current_user: CurrentUser,
    _student: Annotated[None, RequireStudent],
    response: Response,
    class_id: str,
    topic: Annotated[str, Query(min_length=1, max_length=500)],
):
    classroom = access.enrolled_class(db, class_id, current_user)
    response.headers["Cache-Control"] = "no-store"
    return {"attempts": progress_service.get_topic_evidence(db, current_user.id, classroom.id, topic)}


@router.get("/recommendations", response_model=schemas.ProgressRecommendationsResponse)
def progress_recommendations(
    db: DbDep,
    current_user: CurrentUser,
    _student: Annotated[None, RequireStudent],
    class_id: str | None = None,
):
    """
    Returns personalized learning recommendations directly on the student Progress page
    based on empirical assessment performance.
    """
    resolved_class_id = access.student_class_id(db, current_user, class_id)
    from backend.main import app

    return recommendation_service.get_progress_recommendations(
        db,
        str(current_user.id),
        resolved_class_id,
        getattr(app.state, "embedding_model", None),
    )


@router.get("/student/{student_id}")
def student_full_context(
    student_id: str,
    class_id: str,
    db: DbDep,
    current_user: CurrentUser,
    _educator: Annotated[None, RequireEducator],
):
    class_row = access.owned_student_in_class(db, student_id, class_id, current_user)
    student_context = context_service.assemble_student_context(db, student_id, str(class_row.id))
    notes = insights_service.get_educator_notes(db, student_id, str(class_row.id))
    learning_path = progress_service.get_learning_path(db, student_id, str(class_row.id))

    attempts = (
        db.query(QuizAttempt, Quiz.title)
        .join(Quiz, QuizAttempt.quiz_id == Quiz.id)
        .filter(QuizAttempt.student_id == student_id, Quiz.class_id == class_row.id)
        .order_by(QuizAttempt.started_at.desc())
        .limit(20)
        .all()
    )
    attempts_out = [
        {
            "id": str(att.id),
            "quiz_id": str(att.quiz_id),
            "quiz_title": title,
            "score": att.score,
            "score_ratio": round(att.score / 100.0, 4) if att.score is not None else None,
            "completed": att.completed,
            "started_at": att.started_at.isoformat() if att.started_at else None,
            "completed_at": att.completed_at.isoformat() if att.completed_at else None,
        }
        for att, title in attempts
    ]

    return {
        "context": student_context,
        "notes": notes,
        "learning_path": learning_path["path"],
        "attempts": attempts_out,
    }
