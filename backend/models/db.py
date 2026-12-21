import enum
import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import relationship

from backend.core.database import Base

EMBEDDING_DIM = 384


class UserRole(str, enum.Enum):
    student = "student"
    educator = "educator"
    admin = "admin"


class DocumentStatus(str, enum.Enum):
    pending = "pending"
    processing = "processing"
    ready = "ready"
    review_required = "review_required"
    failed = "failed"


class ReviewStatus(str, enum.Enum):
    draft = "draft"
    pending_review = "pending_review"
    approved = "approved"
    rejected = "rejected"
    archived = "archived"


class QuestionType(str, enum.Enum):
    single_choice = "single_choice"
    multiple_choice = "multiple_choice"
    true_false = "true_false"


class BloomLevel(str, enum.Enum):
    remember = "remember"
    understand = "understand"
    apply = "apply"
    analyze = "analyze"
    evaluate = "evaluate"
    create = "create"


class CoverageStatus(str, enum.Enum):
    not_covered = "not_covered"
    partially_covered = "partially_covered"
    covered = "covered"
    insufficient_evidence = "insufficient_evidence"


class ResourceType(str, enum.Enum):
    youtube = "youtube"
    notes = "notes"


class QuestionDifficulty(str, enum.Enum):
    easy = "easy"
    medium = "medium"
    hard = "hard"


class MasteryTrend(str, enum.Enum):
    improving = "improving"
    stable = "stable"
    declining = "declining"
    not_started = "not_started"


class SourceType(str, enum.Enum):
    curriculum = "curriculum"
    general_knowledge = "general_knowledge"


class SessionMode(str, enum.Enum):
    study = "study"
    revision = "revision"
    exam_focus = "exam_focus"
    socratic = "socratic"


class ContextTier(str, enum.Enum):
    strong = "strong"
    moderate_weak = "moderate_weak"
    significant_gaps = "significant_gaps"


class IngestionJobStatus(str, enum.Enum):
    queued = "queued"
    processing = "processing"
    done = "done"
    failed = "failed"


class Category(Base):
    __tablename__ = "categories"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    subjects = relationship("Subject", back_populates="category", cascade="all, delete-orphan")


class Subject(Base):
    __tablename__ = "subjects"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    category_id = Column(UUID(as_uuid=True), ForeignKey("categories.id"), nullable=False)
    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)

    category = relationship("Category", back_populates="subjects")
    topics = relationship("PrerequisiteMap", back_populates="subject_", cascade="all, delete-orphan")


class User(Base):
    __tablename__ = "users"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String(255), unique=True, nullable=False, index=True)
    hashed_password = Column(String(255), nullable=False)
    full_name = Column(String(255), nullable=False)
    role = Column(Enum(UserRole), nullable=False, default=UserRole.student)
    is_active = Column(Boolean, default=True, nullable=False)
    timezone = Column(String(64), nullable=False, default="UTC", server_default="UTC")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    engagement = relationship("Engagement", back_populates="student", cascade="all, delete-orphan")
    topic_masteries = relationship("TopicMastery", back_populates="student", cascade="all, delete-orphan")
    chat_sessions = relationship("ChatSession", back_populates="student", cascade="all, delete-orphan")
    quiz_attempts = relationship("QuizAttempt", back_populates="student", cascade="all, delete-orphan")
    uploaded_documents = relationship("Document", back_populates="uploaded_by", cascade="all, delete-orphan")
    taught_classes = relationship("Class", back_populates="educator", cascade="all, delete-orphan")


class Class(Base):
    __tablename__ = "classes"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(500), nullable=False)
    subject = Column(String(255), nullable=True)
    subject_id = Column(UUID(as_uuid=True), ForeignKey("subjects.id"), nullable=True)
    semester = Column(Integer, nullable=True)
    join_code = Column(String(10), nullable=False, unique=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    educator_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    educator = relationship("User", back_populates="taught_classes")
    enrollments = relationship("ClassEnrollment", back_populates="class_", cascade="all, delete-orphan")
    documents = relationship("Document", back_populates="class_", cascade="all, delete-orphan")
    context = relationship("ClassContext", back_populates="class_", uselist=False, cascade="all, delete-orphan")


class ClassEnrollment(Base):
    __tablename__ = "class_enrollments"
    __table_args__ = (
        UniqueConstraint("class_id", "student_id", name="uq_class_enrollments_class_student"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    class_id = Column(UUID(as_uuid=True), ForeignKey("classes.id"), nullable=False)
    student_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    enrolled_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    class_ = relationship("Class", back_populates="enrollments")
    student = relationship("User")


class Document(Base):
    __tablename__ = "documents"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    title = Column(String(500), nullable=False)
    filename = Column(String(500), nullable=False)
    file_path = Column(String(1000), nullable=True)
    subject = Column(String(255), nullable=True)
    subject_id = Column(UUID(as_uuid=True), ForeignKey("subjects.id"), nullable=True)
    unit = Column(Integer, nullable=True)
    chapter = Column(Integer, nullable=True)
    chapter_name = Column(String(500), nullable=True)
    status = Column(Enum(DocumentStatus), default=DocumentStatus.pending, nullable=False)
    is_indexed = Column(Boolean, default=False, nullable=False)
    chunk_count = Column(Integer, default=0)
    deleted = Column(Boolean, default=False, nullable=False)
    file_hash_sha256 = Column(String(64), nullable=True, index=True)
    mime_type = Column(String(100), nullable=True)
    file_size_bytes = Column(Integer, nullable=True)
    version = Column(Integer, default=1, nullable=False)
    error_message = Column(Text, nullable=True)
    processing_metadata = Column(JSON, default=dict, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    class_id = Column(UUID(as_uuid=True), ForeignKey("classes.id"), nullable=False)
    uploaded_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    class_ = relationship("Class", back_populates="documents")
    uploaded_by = relationship("User", back_populates="uploaded_documents")
    chunks = relationship("Chunk", back_populates="document", cascade="all, delete-orphan")
    file = relationship("DocumentFile", back_populates="document", uselist=False, cascade="all, delete-orphan")


class DocumentFile(Base):
    __tablename__ = "document_files"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    data = Column(LargeBinary, nullable=False)
    size_bytes = Column(Integer, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id"), nullable=False, unique=True)
    document = relationship("Document", back_populates="file")


class Chunk(Base):
    __tablename__ = "chunks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    text = Column(Text, nullable=False)
    contextual_prefix = Column(Text, nullable=False)
    full_text = Column(Text, nullable=False)
    embedding = Column(Vector(EMBEDDING_DIM), nullable=False)
    subject = Column(String(255), nullable=True)
    subject_id = Column(UUID(as_uuid=True), ForeignKey("subjects.id"), nullable=True)
    topic = Column(String(500), nullable=True)
    unit = Column(Integer, nullable=True)
    chapter = Column(Integer, nullable=True)
    page_number = Column(Integer, nullable=True)
    section_heading = Column(String(500), nullable=True)
    chunk_index = Column(Integer, nullable=False)
    token_count = Column(Integer, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id"), nullable=False)
    class_id = Column(UUID(as_uuid=True), ForeignKey("classes.id"), nullable=True)
    document = relationship("Document", back_populates="chunks")


class ResponseCache(Base):
    __tablename__ = "response_cache"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    query_embedding = Column(Vector(EMBEDDING_DIM), nullable=False)
    subject = Column(String(255), nullable=True)
    subject_id = Column(UUID(as_uuid=True), ForeignKey("subjects.id"), nullable=True)
    class_id = Column(UUID(as_uuid=True), ForeignKey("classes.id"), nullable=True, index=True)
    chapter = Column(Integer, nullable=True)
    context_tier = Column(Enum(ContextTier), nullable=False)
    learning_tag = Column(String(50), nullable=True)
    session_mode = Column(String(20), nullable=True)
    response_text = Column(Text, nullable=False)
    chunk_ids_used = Column(ARRAY(UUID(as_uuid=True)), nullable=True)
    source_type = Column(Enum(SourceType), nullable=True)
    evidence_key = Column(String(64), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class ClassContext(Base):
    __tablename__ = "class_context"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    class_id = Column(UUID(as_uuid=True), ForeignKey("classes.id"), unique=True, nullable=False)
    syllabus_json = Column(Text, nullable=True)
    assessments_json = Column(Text, nullable=True)
    teacher_emphasis = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    class_ = relationship("Class", back_populates="context")


class TopicMastery(Base):
    __tablename__ = "topic_mastery"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    topic = Column(String(500), nullable=False, index=True)
    unit = Column(Integer, nullable=True)
    mastery_score = Column(Float, default=0.0, nullable=False)
    attempt_count = Column(Integer, default=0, nullable=False)
    last_attempt_at = Column(DateTime, nullable=True)
    last_quiz_passed = Column(Boolean, nullable=True)
    trend = Column(Enum(MasteryTrend), default=MasteryTrend.not_started, nullable=False)
    mastery_v2 = Column(Text, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    student_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    class_id = Column(UUID(as_uuid=True), ForeignKey("classes.id"), nullable=False)
    subject_id = Column(UUID(as_uuid=True), ForeignKey("subjects.id"), nullable=True, index=True)
    student = relationship("User", back_populates="topic_masteries")

    __table_args__ = (
        UniqueConstraint("student_id", "class_id", "topic", name="uq_topic_mastery_student_class_topic"),
    )


class Misconception(Base):
    __tablename__ = "misconceptions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    topic = Column(String(500), nullable=False)
    description = Column(Text, nullable=False)
    detected_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    resolved = Column(Boolean, default=False, nullable=False)

    student_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    class_id = Column(UUID(as_uuid=True), ForeignKey("classes.id"), nullable=False)
    subject_id = Column(UUID(as_uuid=True), ForeignKey("subjects.id"), nullable=True, index=True)
    source_quiz_attempt_id = Column(UUID(as_uuid=True), ForeignKey("quiz_attempts.id", ondelete="SET NULL"), nullable=True)
    resolution_quiz_attempt_id = Column(UUID(as_uuid=True), ForeignKey("quiz_attempts.id", ondelete="SET NULL"), nullable=True)
    reviewed_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    review_note = Column(Text, nullable=True)


class Reflection(Base):
    __tablename__ = "reflections"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    text = Column(Text, nullable=False)
    topic = Column(String(500), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    student_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    class_id = Column(UUID(as_uuid=True), ForeignKey("classes.id"), nullable=False, index=True)
    subject_id = Column(UUID(as_uuid=True), ForeignKey("subjects.id"), nullable=True, index=True)


class ReflectionCluster(Base):
    __tablename__ = "reflection_clusters"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    representative_text = Column(Text, nullable=False)
    cluster_size = Column(Integer, nullable=False)
    computed_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    class_id = Column(UUID(as_uuid=True), ForeignKey("classes.id"), nullable=False, index=True)
    subject_id = Column(UUID(as_uuid=True), ForeignKey("subjects.id"), nullable=False, index=True)


class VideoRecommendationCache(Base):
    __tablename__ = "video_recommendation_cache"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    topic = Column(String(500), nullable=False)
    videos_json = Column(Text, nullable=False)
    fetched_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    subject_id = Column(UUID(as_uuid=True), ForeignKey("subjects.id"), nullable=False)

    __table_args__ = (UniqueConstraint("subject_id", "topic", name="uq_video_cache_subject_topic"),)


class MisconceptionRule(Base):
    __tablename__ = "misconception_rules"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    topic = Column(String(500), nullable=False)
    name = Column(String(255), nullable=True)
    description = Column(Text, nullable=False)
    wrong_answer_keywords = Column(ARRAY(Text), nullable=True)
    question_keywords = Column(ARRAY(Text), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    subject_id = Column(UUID(as_uuid=True), ForeignKey("subjects.id"), nullable=False)
    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)


class InteractionPattern(Base):
    __tablename__ = "interaction_patterns"
    __table_args__ = (
        UniqueConstraint("student_id", "class_id", "topic", name="uq_interaction_patterns_student_class_topic"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    topic = Column(String(500), nullable=False)
    questions_asked = Column(Integer, default=0, nullable=False)
    last_asked_at = Column(DateTime, default=datetime.utcnow)

    student_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    class_id = Column(UUID(as_uuid=True), ForeignKey("classes.id"), nullable=True, index=True)
    subject_id = Column(UUID(as_uuid=True), ForeignKey("subjects.id"), nullable=True, index=True)


class TopicBehavior(Base):
    __tablename__ = "topic_behavior"
    __table_args__ = (
        UniqueConstraint("student_id", "subject_id", "topic", name="uq_topic_behavior_student_subject_topic"),
        Index("uq_topic_behavior_null_subject", "student_id", "topic", unique=True, postgresql_where=text("subject_id IS NULL")),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    topic = Column(String(500), nullable=False)
    message_count = Column(Integer, default=0, nullable=False)
    follow_up_count = Column(Integer, default=0, nullable=False)
    qt_conceptual = Column(Integer, default=0, nullable=False)
    qt_example = Column(Integer, default=0, nullable=False)
    qt_direct = Column(Integer, default=0, nullable=False)
    learning_tag = Column(String(50), nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    student_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    subject_id = Column(UUID(as_uuid=True), ForeignKey("subjects.id"), nullable=True)


class Engagement(Base):
    __tablename__ = "engagement"
    __table_args__ = (
        UniqueConstraint("student_id", "class_id", name="uq_engagement_student_class"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    current_streak = Column(Integer, default=0, nullable=False)
    longest_streak = Column(Integer, default=0, nullable=False)
    last_interaction_date = Column(Date, nullable=True)
    staleness_flag = Column(Boolean, default=False, nullable=False)
    total_sessions = Column(Integer, default=0, nullable=False)
    total_messages = Column(Integer, default=0, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    student_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    class_id = Column(UUID(as_uuid=True), ForeignKey("classes.id", ondelete="CASCADE"), nullable=False, index=True)
    student = relationship("User", back_populates="engagement")
    class_ = relationship("Class")


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    subject = Column(String(255), nullable=True)
    subject_id = Column(UUID(as_uuid=True), ForeignKey("subjects.id"), nullable=True)
    mode = Column(Enum(SessionMode), default=SessionMode.study, nullable=False)
    socratic_state = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    student_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    class_id = Column(UUID(as_uuid=True), ForeignKey("classes.id"), nullable=True)
    student = relationship("User", back_populates="chat_sessions")
    messages = relationship("ChatMessage", back_populates="session", cascade="all, delete-orphan")


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    role = Column(String(20), nullable=False)
    content = Column(Text, nullable=False)
    source_type = Column(Enum(SourceType), nullable=True)
    verification_status = Column(String(16), nullable=True)
    chunk_ids_used = Column(ARRAY(UUID(as_uuid=True)), nullable=True)
    flagged_by_student = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    session_id = Column(UUID(as_uuid=True), ForeignKey("chat_sessions.id"), nullable=False)
    session = relationship("ChatSession", back_populates="messages")


class Quiz(Base):
    __tablename__ = "quizzes"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    title = Column(String(500), nullable=False)
    description = Column(Text, nullable=True)
    unit = Column(Integer, nullable=True)
    chapter = Column(Integer, nullable=True)
    generation_type = Column(String(50), default="standard", nullable=False)
    status = Column(Enum(ReviewStatus), default=ReviewStatus.pending_review, nullable=False)
    version = Column(Integer, default=1, nullable=False)
    time_limit_minutes = Column(Integer, nullable=True)
    passing_percentage = Column(Float, default=60.0, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    class_id = Column(UUID(as_uuid=True), ForeignKey("classes.id"), nullable=False)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id"), nullable=True)
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    reviewed_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)

    questions = relationship("QuizQuestion", back_populates="quiz", cascade="all, delete-orphan")
    attempts = relationship("QuizAttempt", back_populates="quiz", cascade="all, delete-orphan")
    coverage_reports = relationship("QuizCoverageReport", back_populates="quiz", cascade="all, delete-orphan")


class QuizQuestion(Base):
    __tablename__ = "quiz_questions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    question_type = Column(String(50), default="single_choice", nullable=False)
    question_order = Column(Integer, default=1, nullable=False)
    question_text = Column(Text, nullable=False)
    options = Column(Text, nullable=False)
    correct_answer = Column(Text, nullable=False)
    explanation = Column(Text, nullable=True)
    points = Column(Float, default=1.0, nullable=False)
    topic = Column(String(500), nullable=True)
    topic_id = Column(UUID(as_uuid=True), ForeignKey("prerequisite_map.id", ondelete="SET NULL"), nullable=True, index=True)
    source_page_number = Column(Integer, nullable=True)
    partial_credit_allowed = Column(Boolean, default=False, nullable=False)
    difficulty = Column(Enum(QuestionDifficulty), default=QuestionDifficulty.medium, nullable=False)
    status = Column(Enum(ReviewStatus), default=ReviewStatus.pending_review, nullable=False)
    version = Column(Integer, default=1, nullable=False)
    generation_meta = Column(Text, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    quiz_id = Column(UUID(as_uuid=True), ForeignKey("quizzes.id"), nullable=False)
    source_chunk_id = Column(UUID(as_uuid=True), ForeignKey("chunks.id"), nullable=True)
    source_document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True)
    quiz = relationship("Quiz", back_populates="questions")
    canonical_topic = relationship("PrerequisiteMap", back_populates="questions")
    source_document = relationship("Document", foreign_keys=[source_document_id])
    source_chunk = relationship("Chunk", foreign_keys=[source_chunk_id])
    curriculum_mappings = relationship("QuestionCurriculumMapping", back_populates="question", cascade="all, delete-orphan")
    reports = relationship("QuestionReport", back_populates="question", cascade="all, delete-orphan")


class QuestionCurriculumMapping(Base):
    __tablename__ = "question_curriculum_mappings"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    question_id = Column(UUID(as_uuid=True), ForeignKey("quiz_questions.id", ondelete="CASCADE"), nullable=False, index=True)
    topic_id = Column(UUID(as_uuid=True), ForeignKey("prerequisite_map.id", ondelete="CASCADE"), nullable=False, index=True)
    subtopic_id = Column(UUID(as_uuid=True), ForeignKey("syllabus_subtopics.id", ondelete="SET NULL"), nullable=True)
    objective_id = Column(UUID(as_uuid=True), ForeignKey("learning_objectives.id", ondelete="SET NULL"), nullable=True, index=True)
    bloom_level = Column(String(50), nullable=True)
    weight = Column(Float, default=1.0, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    question = relationship("QuizQuestion", back_populates="curriculum_mappings")
    learning_objective = relationship("LearningObjective", back_populates="question_mappings")


class QuizCoverageReport(Base):
    __tablename__ = "quiz_coverage_reports"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    quiz_id = Column(UUID(as_uuid=True), ForeignKey("quizzes.id", ondelete="CASCADE"), nullable=False, index=True)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    total_topics = Column(Integer, default=0, nullable=False)
    covered_topics = Column(Integer, default=0, nullable=False)
    partially_covered_topics = Column(Integer, default=0, nullable=False)
    missing_topics = Column(Integer, default=0, nullable=False)
    coverage_score = Column(Float, default=0.0, nullable=False)
    coverage_matrix = Column(Text, nullable=True)
    warnings = Column(Text, nullable=True)
    faculty_acknowledged = Column(Boolean, default=False, nullable=False)
    faculty_notes = Column(Text, nullable=True)
    generated_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    quiz = relationship("Quiz", back_populates="coverage_reports")
    document = relationship("Document")


class QuestionReport(Base):
    __tablename__ = "question_reports"
    __table_args__ = (
        UniqueConstraint("question_id", "reporter_id", "category", name="uq_question_reports_question_reporter_category"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    question_id = Column(UUID(as_uuid=True), ForeignKey("quiz_questions.id", ondelete="CASCADE"), nullable=False, index=True)
    quiz_id = Column(UUID(as_uuid=True), ForeignKey("quizzes.id", ondelete="CASCADE"), nullable=False, index=True)
    class_id = Column(UUID(as_uuid=True), ForeignKey("classes.id", ondelete="CASCADE"), nullable=True)
    reporter_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reporter_role = Column(String(20), nullable=False)
    category = Column(String(50), nullable=False)
    comment = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    question = relationship("QuizQuestion", back_populates="reports")
    quiz = relationship("Quiz")
    class_ = relationship("Class")
    reporter = relationship("User")


class QuizAttempt(Base):
    __tablename__ = "quiz_attempts"
    __table_args__ = (
        UniqueConstraint("student_id", "quiz_id", "submission_key", name="uq_quiz_attempt_submission_key"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    quiz_version = Column(Integer, default=1, nullable=False)
    score = Column(Float, nullable=True)
    points_earned = Column(Float, nullable=True)
    max_points = Column(Float, nullable=True)
    answers = Column(Text, nullable=True)
    topic_scores = Column(Text, nullable=True)
    completed = Column(Boolean, default=False)
    started_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    completed_at = Column(DateTime, nullable=True)
    deadline_at = Column(DateTime, nullable=True)
    assessment_snapshot = Column(JSON, nullable=True)
    submission_key = Column(UUID(as_uuid=True), nullable=True)
    draft_answers = Column(JSON, nullable=True)
    draft_revision = Column(Integer, server_default="0", nullable=False)
    draft_saved_at = Column(DateTime, nullable=True)

    student_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    quiz_id = Column(UUID(as_uuid=True), ForeignKey("quizzes.id"), nullable=False)
    student = relationship("User", back_populates="quiz_attempts")
    quiz = relationship("Quiz", back_populates="attempts")


class QuizAttemptAnswer(Base):
    __tablename__ = "quiz_attempt_answers"
    __table_args__ = (
        UniqueConstraint("attempt_id", "question_id", name="uq_quiz_attempt_answers_attempt_question"),
        Index("ix_quiz_attempt_answers_student_topic_key_answered", "student_id", "topic_key", "answered_at"),
        Index("ix_quiz_attempt_answers_student_class_topic_answered", "student_id", "class_id", "topic_key", "answered_at"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    attempt_id = Column(UUID(as_uuid=True), ForeignKey("quiz_attempts.id", ondelete="CASCADE"), nullable=False)
    student_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    class_id = Column(UUID(as_uuid=True), ForeignKey("classes.id"), nullable=True, index=True)
    question_id = Column(UUID(as_uuid=True), ForeignKey("quiz_questions.id"), nullable=False)
    topic = Column(String(500), nullable=True)
    topic_key = Column(String(500), nullable=True)
    is_correct = Column(Boolean, nullable=False)
    points_awarded = Column(Float, nullable=True)
    max_points = Column(Float, nullable=True)
    difficulty = Column(String(16), nullable=True)
    option_count = Column(Integer, nullable=True)
    selected_options = Column(Text, nullable=True)
    answered_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class EducatorNote(Base):
    __tablename__ = "educator_notes"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    note = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    educator_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    student_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    class_id = Column(UUID(as_uuid=True), ForeignKey("classes.id"), nullable=False)


class PrerequisiteMap(Base):
    __tablename__ = "prerequisite_map"
    __table_args__ = (
        UniqueConstraint("subject_id", "topic", name="uq_prerequisite_map_subject_topic"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    subject = Column(String(255), nullable=True)
    subject_id = Column(UUID(as_uuid=True), ForeignKey("subjects.id"), nullable=True)
    unit = Column(Integer, nullable=True)
    topic = Column(String(500), nullable=False)
    description = Column(Text, nullable=True)
    requires = Column(ARRAY(Text), nullable=True)
    related_concepts = Column(ARRAY(Text), nullable=True)
    order_index = Column(Integer, default=0, nullable=False)
    is_canonical = Column(Boolean, default=True, nullable=False)
    source_document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True)
    source_page_number = Column(Integer, nullable=True)
    review_status = Column(String(50), default="approved", nullable=False)
    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    subject_ = relationship("Subject", back_populates="topics")
    subtopics = relationship("SyllabusSubtopic", back_populates="topic", cascade="all, delete-orphan")
    learning_objectives = relationship("LearningObjective", back_populates="topic", cascade="all, delete-orphan")
    questions = relationship("QuizQuestion", back_populates="canonical_topic")


class SyllabusSubtopic(Base):
    __tablename__ = "syllabus_subtopics"
    __table_args__ = (
        UniqueConstraint("topic_id", "name", name="uq_subtopics_topic_name"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    topic_id = Column(UUID(as_uuid=True), ForeignKey("prerequisite_map.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    order_index = Column(Integer, default=0, nullable=False)
    source_document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    source_page_number = Column(Integer, nullable=True)
    review_status = Column(String(50), default="approved", nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    topic = relationship("PrerequisiteMap", back_populates="subtopics")
    source_document = relationship("Document", foreign_keys=[source_document_id])
    learning_objectives = relationship("LearningObjective", back_populates="subtopic", cascade="all, delete-orphan")


class LearningObjective(Base):
    __tablename__ = "learning_objectives"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    topic_id = Column(UUID(as_uuid=True), ForeignKey("prerequisite_map.id", ondelete="CASCADE"), nullable=False, index=True)
    subtopic_id = Column(UUID(as_uuid=True), ForeignKey("syllabus_subtopics.id", ondelete="SET NULL"), nullable=True, index=True)
    code = Column(String(50), nullable=True)
    statement = Column(Text, nullable=False)
    bloom_level = Column(String(50), nullable=True)
    order_index = Column(Integer, default=0, nullable=False)
    source_document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    source_page_number = Column(Integer, nullable=True)
    review_status = Column(String(50), default="approved", nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    topic = relationship("PrerequisiteMap", back_populates="learning_objectives")
    subtopic = relationship("SyllabusSubtopic", back_populates="learning_objectives")
    source_document = relationship("Document", foreign_keys=[source_document_id])
    question_mappings = relationship("QuestionCurriculumMapping", back_populates="learning_objective", cascade="all, delete-orphan")


class IngestionJob(Base):
    __tablename__ = "ingestion_jobs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    status = Column(Enum(IngestionJobStatus), default=IngestionJobStatus.queued, nullable=False, index=True)
    attempts = Column(Integer, default=0, nullable=False)
    claimed_at = Column(DateTime, nullable=True)
    available_at = Column(DateTime, nullable=True)
    error = Column(Text, nullable=True)
    chunk_count = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id"), nullable=False)


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    token_hash = Column(String(64), nullable=False, unique=True, index=True)
    expires_at = Column(DateTime, nullable=False)
    revoked_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)


class LearningResource(Base):
    __tablename__ = "learning_resources"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    topic = Column(String(500), nullable=False, index=True)
    title = Column(String(500), nullable=False)
    resource_type = Column(Enum(ResourceType), nullable=False)
    url = Column(Text, nullable=True)
    content = Column(Text, nullable=True)
    status = Column(Enum(ReviewStatus), default=ReviewStatus.pending_review, nullable=False, index=True)
    helpful_count = Column(Integer, default=0, nullable=False)
    report_count = Column(Integer, default=0, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    class_id = Column(UUID(as_uuid=True), ForeignKey("classes.id", ondelete="CASCADE"), nullable=False, index=True)
    uploaded_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)

    class_ = relationship("Class")
    uploaded_by = relationship("User")
    votes = relationship("ResourceVote", back_populates="resource", cascade="all, delete-orphan")
    reports = relationship("ResourceReport", back_populates="resource", cascade="all, delete-orphan")


class ResourceReport(Base):
    __tablename__ = "resource_reports"
    __table_args__ = (
        UniqueConstraint("resource_id", "student_id", name="uq_resource_reports_resource_student"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    resource_id = Column(UUID(as_uuid=True), ForeignKey("learning_resources.id", ondelete="CASCADE"), nullable=False)
    student_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)

    resource = relationship("LearningResource", back_populates="reports")
    student = relationship("User")


class ResourceVote(Base):
    __tablename__ = "resource_votes"
    __table_args__ = (
        UniqueConstraint("resource_id", "student_id", name="uq_resource_votes_resource_student"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    vote_type = Column(String(16), default="helpful", nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    resource_id = Column(UUID(as_uuid=True), ForeignKey("learning_resources.id", ondelete="CASCADE"), nullable=False)
    student_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)

    resource = relationship("LearningResource", back_populates="votes")
    student = relationship("User")


class RecommendationLog(Base):
    __tablename__ = "recommendation_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    topic = Column(String(500), nullable=False, index=True)
    mode = Column(String(64), nullable=False)
    reason = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    outcome_score_before = Column(Float, nullable=True)
    outcome_score_after = Column(Float, nullable=True)
    outcome_delta = Column(Float, nullable=True)
    started_at = Column(DateTime, nullable=True)
    dismissed_at = Column(DateTime, nullable=True)
    started_quiz_id = Column(UUID(as_uuid=True), ForeignKey("quizzes.id", ondelete="SET NULL"), nullable=True)

    student_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    class_id = Column(UUID(as_uuid=True), ForeignKey("classes.id", ondelete="CASCADE"), nullable=False, index=True)
    outcome_attempt_id = Column(UUID(as_uuid=True), ForeignKey("quiz_attempts.id", ondelete="SET NULL"), nullable=True)

    student = relationship("User")
    class_ = relationship("Class")
    outcome_attempt = relationship("QuizAttempt")

