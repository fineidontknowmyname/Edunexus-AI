import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

from fastapi import BackgroundTasks

from backend.api import quizzes
from backend.core.tracking_constants import TOPIC_REVIEW_DUE_DAYS
from backend.models.db import ReviewStatus
from backend.models.schemas import QuizAttemptCreate
from backend.services.routing_service import ADVANCE, REINFORCE, _label, review_due_at


def test_overdue_pass_returns_to_practice():
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    mastery = SimpleNamespace(
        last_quiz_passed=True, mastery_score=1.0, last_attempt_at=now,
    )
    assert _label(mastery) == ADVANCE
    mastery.last_attempt_at = now - timedelta(days=TOPIC_REVIEW_DUE_DAYS + 1)
    assert _label(mastery) == REINFORCE


def test_failed_or_undated_evidence_does_not_schedule_delayed_review():
    evidence = SimpleNamespace(last_quiz_passed=False, mastery_score=1.0, last_attempt_at=None)
    assert review_due_at(evidence) is None
    evidence.last_quiz_passed = True
    assert review_due_at(evidence) is None
    assert _label(evidence) == REINFORCE


def test_practice_retry_returns_saved_result_before_scoring(monkeypatch):
    student = SimpleNamespace(id=uuid4())
    quiz = SimpleNamespace(id=uuid4(), status=ReviewStatus.approved)
    attempt_id = uuid4()
    key = uuid4()
    monkeypatch.setattr(quizzes.access, "enrolled_quiz", lambda *_: quiz)

    def lookup(**scope):
        assert scope == {"quiz_id": quiz.id, "student_id": student.id, "submission_key": key}
        return SimpleNamespace(first=lambda: SimpleNamespace(id=attempt_id))

    db = SimpleNamespace(query=lambda *_: SimpleNamespace(
        filter=lambda *_: SimpleNamespace(with_for_update=lambda: SimpleNamespace(one=lambda: (student.id,))),
        filter_by=lookup,
    ))
    payload = QuizAttemptCreate(answers={"sample": "answer"}, submission_key=key)
    result = asyncio.run(quizzes.submit_attempt(str(quiz.id), payload, db, student, None, BackgroundTasks()))
    assert result == {"attempt_id": str(attempt_id)}
