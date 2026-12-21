import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi import BackgroundTasks, HTTPException, Response
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.api import classes, progress, quizzes
from backend.core.tracking_constants import TOPIC_REVIEW_DUE_DAYS
from backend.models.db import Class, ClassEnrollment, Misconception, Quiz, QuizAttempt, QuizQuestion, ReviewStatus, TopicMastery, User
from backend.models.schemas import AssessmentDraftSave, QuizAttemptCreate
from backend.services import context_service, progress_service, recommendation_service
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


def test_class_recommendation_refreshes_after_scored_quiz_evidence(monkeypatch):
    engine = create_engine("sqlite://")
    for model in (Class, Quiz, QuizAttempt, TopicMastery, Misconception):
        model.__table__.create(engine)
    student = SimpleNamespace(id=uuid4())
    subject_id = uuid4()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    monkeypatch.setattr(progress_service, "load_topic_graph_db", lambda *_: {
        "Processes": {"requires": []},
        "Scheduling": {"requires": ["Processes"]},
        "Memory": {"requires": []},
    })
    monkeypatch.setattr(context_service, "assemble_class_context", lambda *_: {
        "subject_id": subject_id, "subject": "Operating Systems",
    })
    monkeypatch.setattr(context_service, "get_uploaded_topics", lambda *_: [])

    def student_context(db, student_id, class_id):
        return {"mastery": {
            row.topic: {"score": row.mastery_score, "attempts": row.attempt_count, "trend": row.trend.value}
            for row in db.query(TopicMastery).filter_by(student_id=UUID(str(student_id)), class_id=class_id)
        }}

    monkeypatch.setattr(context_service, "assemble_student_context", student_context)
    with Session(engine) as db:
        teacher_id = uuid4()
        classroom = Class(name="Systems", educator_id=teacher_id, subject_id=subject_id, join_code="SYSTEMS")
        db.add(classroom)
        db.flush()
        quiz = Quiz(class_id=classroom.id, title="Scheduling follow-up", status=ReviewStatus.approved, created_by_id=teacher_id)
        alternate_quiz = Quiz(class_id=uuid4(), title="Another class quiz", status=ReviewStatus.approved, created_by_id=teacher_id)
        db.add_all([quiz, alternate_quiz])
        db.flush()
        monkeypatch.setattr(progress.access, "student_class_id", lambda *_: classroom.id)
        monkeypatch.setattr(progress.access, "enrolled_class", lambda *_: classroom)

        def next_action():
            response = Response()
            result = progress.path(db, student, None, response, str(classroom.id))
            assert response.headers["Cache-Control"] == "no-store"
            return result["next_action"]

        def record(scores, completed_at, assistance):
            attempt = QuizAttempt(
                student_id=student.id, quiz_id=quiz.id, completed=True, completed_at=completed_at,
                topic_scores=json.dumps(scores), assessment_snapshot={"assistance": assistance, "questions": ["private"]},
            )
            db.add(attempt)
            progress_service.update_mastery_after_attempt(
                db, student.id, classroom.id, scores, {topic: score >= .7 for topic, score in scores.items()},
            )
            db.commit()
            return attempt

        assert (next_action()["kind"], next_action()["topic"]) == ("baseline", "Processes")
        first = record({"Processes": .5, "Scheduling": .25}, now, "reported_used")
        assert (next_action()["kind"], next_action()["topic"]) == ("prerequisite", "Processes")
        second = record({"Processes": 1, "Scheduling": 1}, now + timedelta(seconds=1), "reported_unassisted")
        assert (next_action()["kind"], next_action()["topic"]) == ("advance", "Memory")

        db.add_all([
            QuizAttempt(student_id=student.id, quiz_id=alternate_quiz.id, completed=True, topic_scores='{"Processes": 0.9}'),
            QuizAttempt(student_id=uuid4(), quiz_id=quiz.id, completed=True, topic_scores='{"Processes": 0.9}'),
        ])
        db.commit()
        response = Response()
        evidence = progress.topic_evidence(db, student, None, response, str(classroom.id), " processes ")["attempts"]
        assert response.headers["Cache-Control"] == "no-store"
        assert [attempt["attempt_id"] for attempt in evidence] == [str(second.id), str(first.id)]
        assert [(attempt["score"], attempt["assistance"]) for attempt in evidence] == [(1, "reported_unassisted"), (.5, "reported_used")]
        assert all("questions" not in attempt for attempt in evidence)


def test_timed_draft_survives_resume_and_submission_is_idempotent(monkeypatch):
    engine = create_engine("sqlite://")
    for model in (User, Class, ClassEnrollment, Quiz, QuizQuestion, QuizAttempt):
        model.__table__.create(engine)
    graded = []

    async def score(*_args, **_kwargs):
        graded.append(True)
        return {"score": 100.0, "topic_scores": {}, "results": []}

    monkeypatch.setattr(quizzes.quiz_service, "score_attempt", score)
    monkeypatch.setattr(quizzes.quiz_service, "build_answer_rows", lambda **_: [])
    monkeypatch.setattr(quizzes.progress_service, "update_mastery_after_attempt", lambda *_, **__: {})
    monkeypatch.setattr(quizzes.evidence_service, "update_engagement", lambda *_, **__: None)
    monkeypatch.setattr(recommendation_service, "link_quiz_attempt_to_recommendations", lambda *_, **__: None)
    with Session(engine) as db:
        educator = User(full_name="Educator", email="educator@example.test", hashed_password="unused", role="educator")
        student = User(full_name="Learner", email="student@example.test", hashed_password="unused")
        peer = User(full_name="Peer", email="peer@example.test", hashed_password="unused")
        db.add_all([educator, student, peer])
        db.flush()
        classroom = Class(name="Systems", educator_id=educator.id, join_code="SYSTEMS")
        db.add(classroom)
        db.flush()
        db.add_all([ClassEnrollment(class_id=classroom.id, student_id=user.id) for user in (student, peer)])
        quiz = Quiz(
            class_id=classroom.id, title="Timed quiz", status=ReviewStatus.approved,
            created_by_id=educator.id, time_limit_minutes=10,
        )
        db.add(quiz)
        db.flush()
        question = QuizQuestion(
            quiz_id=quiz.id, question_order=1, question_text="Which option?",
            options='["A", "B"]', correct_answer="A", status=ReviewStatus.approved, topic="Scheduling",
        )
        db.add(question)
        db.commit()

        roster = classes.class_roster(str(classroom.id), db, educator, None, Response())
        assert [item["name"] for item in roster] == ["Learner", "Peer"]
        with pytest.raises(HTTPException) as rejected_roster:
            classes.class_roster(str(classroom.id), db, peer, None, Response())
        assert rejected_roster.value.status_code == 404

        start = quizzes.start_controlled_attempt(str(quiz.id), db, student, None, Response())
        attempt_id = UUID(start["attempt_id"])
        assert start["draft"] == {"answers": {}, "revision": 0, "saved_at": None}
        assert "correct_answer" not in start["questions"][0]

        def save(answer, revision, actor=student):
            payload = AssessmentDraftSave(answers={question.id: answer}, revision=revision)
            return quizzes.save_assessment_draft(str(quiz.id), attempt_id, payload, db, actor, None, Response())

        saved = save("A", 0)
        assert saved["revision"] == 1 and saved["saved_at"]
        assert save("A", 0) == saved
        with pytest.raises(HTTPException) as stale:
            save("B", 0)
        assert stale.value.status_code == 409
        with pytest.raises(HTTPException) as other_student:
            save("B", 1, peer)
        assert other_student.value.status_code == 404

        with Session(engine) as reopened:
            resumed = quizzes.start_controlled_attempt(str(quiz.id), reopened, student, None, Response())
        assert resumed["attempt_id"] == str(attempt_id) and resumed["deadline_at"] == start["deadline_at"]
        assert resumed["draft"] == saved

        def submit(revision):
            payload = QuizAttemptCreate(attempt_id=attempt_id, answers={str(question.id): "A"}, draft_revision=revision)
            return asyncio.run(quizzes.submit_attempt(str(quiz.id), payload, db, student, None, BackgroundTasks()))

        with pytest.raises(HTTPException) as stale_submit:
            submit(0)
        assert stale_submit.value.status_code == 409
        assert submit(1)["attempt_id"] == str(attempt_id)
        assert submit(1) == {"attempt_id": str(attempt_id)}
        assert graded == [True]
        assert db.get(QuizAttempt, attempt_id).draft_answers is None
        assert quizzes.start_controlled_attempt(str(quiz.id), db, student, None, Response()) == {
            "completed": True, "attempt_id": str(attempt_id),
        }
