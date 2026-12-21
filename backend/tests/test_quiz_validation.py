import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.llm.model_pool import ModelCapacityError
from backend.models.db import Chunk, Class, Document, DocumentStatus, QuestionDifficulty, Quiz, QuizQuestion, ReviewStatus
from backend.services import quiz_service
from backend.services.quiz_service import _normalize_answer, _validate_generated_question
from backend.services.topic_grounding_service import get_topic_grounding


def test_topic_grounding_excludes_unready_and_other_class_sources():
    engine = create_engine("sqlite://")
    for model in (Document, Chunk):
        model.__table__.create(engine)
    class_id, educator_id = uuid4(), uuid4()
    with Session(engine) as db:
        def add_material(owner_class, status, title, detail):
            document = Document(
                class_id=owner_class, uploaded_by_id=educator_id, title=title, filename=f"{title}.pdf", status=status,
            )
            db.add(document)
            db.flush()
            passage = f"Round Robin scheduling. {detail}"
            db.add(Chunk(
                document_id=document.id, text=passage, full_text=passage, topic="Round Robin",
                contextual_prefix="", embedding=[0.0] * Chunk.__table__.c.embedding.type.dim, chunk_index=0, token_count=20,
            ))
            return document.id

        chosen = add_material(class_id, DocumentStatus.ready, "Example", "A process executes for at most one time quantum.")
        alternate = add_material(class_id, DocumentStatus.ready, "Lesson", "The dispatcher moves the preempted task to the tail.")
        pending = add_material(class_id, DocumentStatus.review_required, "Draft", "The time slice affects response time.")
        other_class = add_material(uuid4(), DocumentStatus.ready, "Private", "Each runnable task gets a turn in order.")
        db.commit()

        for source, expected in [(None, {chosen, alternate}), (chosen, {chosen}), (pending, set()), (other_class, set())]:
            result = get_topic_grounding(
                db, class_id, "Operating Systems", None, "Round Robin", None,
                embedding_model=None, document_id=str(source) if source else None,
            )
            assert {chunk.document_id for chunk, _ in result.chunks} == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("question_count", [1, 20])
async def test_focused_faculty_quiz_validates_objective_and_keeps_source_provenance(monkeypatch, question_count):
    class_id, subject_id, topic_id, document_id, objective_id = (uuid4() for _ in range(5))
    topic = SimpleNamespace(id=topic_id, topic="Round Robin")
    objective = SimpleNamespace(id=objective_id, topic_id=uuid4(), review_status="approved", statement="Explain the time quantum")
    class_row = SimpleNamespace(id=class_id, subject="Operating Systems", subject_id=subject_id)
    db = MagicMock()
    db.get.side_effect = lambda model, _: class_row if model is Class else objective
    db.query.return_value.filter.return_value.order_by.return_value.first.return_value = topic

    chunk = SimpleNamespace(
        id=uuid4(), document_id=document_id, topic=topic.topic, section_heading="Time quantum",
        text="Round Robin scheduling gives each process a fixed time quantum.", contextual_prefix="", page_number=4,
    )
    grounding = MagicMock(return_value=SimpleNamespace(chunks=[(chunk, 1.0)]))
    monkeypatch.setattr(quiz_service, "get_topic_grounding", grounding)
    monkeypatch.setattr(quiz_service, "load_used_chunk_ids", lambda *_: set())
    monkeypatch.setattr(quiz_service, "load_existing_question_payloads", lambda *_, **__: [])
    monkeypatch.setattr(quiz_service, "match_objective_and_subtopic", lambda *_: (None, None, None))
    question = {
        "question_text": "What determines how long a process can run in Round Robin scheduling?",
        "options": ["A fixed time quantum", "A random timeout"],
        "correct_answer": "A fixed time quantum",
        "explanation": "Round Robin gives each process a fixed time quantum.",
        "chunk_index": 1,
    }
    first_batch = json.dumps([
        {**question, "difficulty": "easy"},
        {**question, "difficulty": "medium"},
    ])
    if question_count == 20:
        first_batch = first_batch[:-1] + ', {"question_text": "unfinished'
    provider = SimpleNamespace(generate=AsyncMock(side_effect=[first_batch, ModelCapacityError(56)]))
    monkeypatch.setattr(quiz_service.rag_service, "get_llm_provider", lambda _: (provider, 0))
    request = {
        "db": db, "class_id": str(class_id), "document_id": str(document_id), "unit": 2, "chapter": 4,
        "title": "Follow-up", "created_by_id": uuid4(), "embedding_model": None, "num_questions": question_count,
        "topic": "round robin", "objective_id": objective_id, "difficulty": QuestionDifficulty.medium, "purpose": "reteach",
    }

    with pytest.raises(ValueError, match="approved learning objective"):
        await quiz_service.generate_quiz(**request)
    grounding.assert_not_called()

    objective.topic_id = topic_id
    quiz = await quiz_service.generate_quiz(**request)
    assert isinstance(quiz, Quiz) and quiz.status == ReviewStatus.pending_review
    assert grounding.call_args.kwargs["document_id"] == str(document_id)
    assert grounding.call_args.kwargs["objective_statement"] == objective.statement
    prompt = provider.generate.await_args_list[0].args[0]
    assert provider.generate.await_count == (2 if question_count == 20 else 1)
    assert provider.generate.await_args_list[0].kwargs["max_tokens"] < 3000
    assert quiz._capacity_limited is (question_count == 20)
    assert topic.topic in prompt and objective.statement in prompt and "common misunderstandings" in prompt
    questions = [call.args[0] for call in db.add.call_args_list if isinstance(call.args[0], QuizQuestion)]
    assert len(questions) == 1
    assert questions[0].difficulty == QuestionDifficulty.medium
    assert questions[0].topic_id == topic_id
    assert questions[0].source_document_id == document_id
    assert questions[0].source_page_number == 4
    assert json.loads(questions[0].generation_meta)["requested_objective_id"] == str(objective_id)


def test_validate_valid_item():
    item = {
        "question": "What is the primary function of an OS?",
        "options": [
            "Manage hardware resources",
            "Compile source code",
            "Format word documents",
            "Browse websites",
        ],
        "correct_answer": "Manage hardware resources",
        "difficulty": "easy",
    }
    cleaned = _validate_generated_question(item)
    assert cleaned == {
        "question": "What is the primary function of an OS?",
        "options": [
            "Manage hardware resources",
            "Compile source code",
            "Format word documents",
            "Browse websites",
        ],
        "correct_answer": "Manage hardware resources",
        "difficulty": "easy",
    }


def test_validate_missing_keys():
    # Not a dict
    assert _validate_generated_question("not a dict") is None
    assert _validate_generated_question(None) is None
    assert _validate_generated_question([1, 2, 3]) is None

    # Missing question
    assert _validate_generated_question({
        "options": ["A", "B", "C", "D"],
        "correct_answer": "A",
    }) is None

    # Missing options
    assert _validate_generated_question({
        "question": "Q?",
        "correct_answer": "A",
    }) is None

    # Missing correct_answer
    assert _validate_generated_question({
        "question": "Q?",
        "options": ["A", "B", "C", "D"],
    }) is None


def test_validate_empty_question():
    base = {
        "options": ["A", "B", "C", "D"],
        "correct_answer": "A",
        "difficulty": "medium",
    }
    assert _validate_generated_question({**base, "question": ""}) is None
    assert _validate_generated_question({**base, "question": "   \n\t  "}) is None
    assert _validate_generated_question({**base, "question": 123}) is None
    assert _validate_generated_question({**base, "question": None}) is None


def test_validate_options_structure_and_types():
    base = {
        "question": "Valid Question?",
        "correct_answer": "Option A",
    }
    # Not a list
    assert _validate_generated_question({**base, "options": "A, B, C, D"}) is None
    assert _validate_generated_question({**base, "options": {"A": 1, "B": 2, "C": 3, "D": 4}}) is None

    # Length not 4
    assert _validate_generated_question({**base, "options": ["A", "B", "C"]}) is None
    assert _validate_generated_question({**base, "options": ["A", "B", "C", "D", "E"]}) is None

    # Non-string element
    assert _validate_generated_question({**base, "options": ["A", "B", "C", 4]}) is None
    assert _validate_generated_question({**base, "options": ["A", None, "C", "D"]}) is None

    # Empty or whitespace element
    assert _validate_generated_question({**base, "options": ["A", "", "C", "D"]}) is None
    assert _validate_generated_question({**base, "options": ["A", "   ", "C", "D"]}) is None


def test_validate_options_duplicates_and_normalization_collision():
    base = {
        "question": "Valid Question?",
        "correct_answer": "Option A",
    }
    # Exact duplicate
    assert _validate_generated_question({
        **base,
        "options": ["Option A", "Option A", "Option C", "Option D"],
    }) is None

    # Collision after normalization (different case / whitespace)
    assert _validate_generated_question({
        **base,
        "options": ["Option A", "option   a", "Option C", "Option D"],
    }) is None

    assert _validate_generated_question({
        **base,
        "options": ["CPU", "cpu", "Disk", "Memory"],
    }) is None


def test_validate_correct_answer_checks():
    base = {
        "question": "Valid Question?",
        "options": ["Option A", "Option B", "Option C", "Option D"],
    }
    # Not in options
    assert _validate_generated_question({**base, "correct_answer": "Option E"}) is None

    # Empty or whitespace
    assert _validate_generated_question({**base, "correct_answer": ""}) is None
    assert _validate_generated_question({**base, "correct_answer": "   "}) is None

    # Non-string
    assert _validate_generated_question({**base, "correct_answer": None}) is None
    assert _validate_generated_question({**base, "correct_answer": 1}) is None


def test_validate_difficulty_fallback_and_parsing():
    base = {
        "question": "Valid Question?",
        "options": ["Option A", "Option B", "Option C", "Option D"],
        "correct_answer": "Option A",
    }
    # Valid difficulties (case-insensitive and trimmed)
    res_easy = _validate_generated_question({**base, "difficulty": "easy"})
    assert res_easy["difficulty"] == "easy"

    res_med = _validate_generated_question({**base, "difficulty": "  MEDIUM  "})
    assert res_med["difficulty"] == "medium"

    res_hard = _validate_generated_question({**base, "difficulty": "Hard"})
    assert res_hard["difficulty"] == "hard"

    # Missing difficulty defaults to medium
    res_missing = _validate_generated_question(base)
    assert res_missing["difficulty"] == "medium"

    # Invalid / unrecognized difficulties default to medium
    res_invalid_str = _validate_generated_question({**base, "difficulty": "super_hard"})
    assert res_invalid_str["difficulty"] == "medium"

    res_none = _validate_generated_question({**base, "difficulty": None})
    assert res_none["difficulty"] == "medium"

    res_num = _validate_generated_question({**base, "difficulty": 5})
    assert res_num["difficulty"] == "medium"


def test_normalize_answer_characterization():
    # None returns None
    assert _normalize_answer(None) is None

    # Whitespace collapsing
    assert _normalize_answer("  hello   world  \t\n") == "hello world"

    # Unicode casefolding
    assert _normalize_answer("Python") == "python"
    assert _normalize_answer("STRAßE") == "strasse"

    # Punctuation is PRESERVED (current behavior: does NOT strip punctuation)
    assert _normalize_answer("Newton's law") == "newton's law"
    assert _normalize_answer("Wait, really?!") == "wait, really?!"
    assert _normalize_answer("e.g.") == "e.g."
