"""Pydantic request/response schemas for Legacy."""

from __future__ import annotations

from typing import Any, Optional
from pydantic import BaseModel, Field


class ProfileCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    avatar: str = "stethoscope"
    color: str = "#10b981"
    goal: str = ""
    theme: str = "dark"
    daily_minutes: int = Field(default=90, ge=15, le=720)
    study_days: str = "0,1,2,3,4"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-4-hydrogen"
    telegram_api_id: str = ""
    telegram_api_hash: str = ""
    telegram_phone: str = ""
    exam_category: str = "enem"  # 'enem' | 'vestibular' | 'militar'
    exam_categories: Optional[list[str]] = None
    exam_name: str = ""
    target_segment: str = ""  # 'Medicina' | 'Direito' | 'Psicologia' | 'ITA' | ...
    cutoff_level: Optional[str] = None
    study_only: str = "somente_estuda"


class ProfileUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    avatar: Optional[str] = None
    color: Optional[str] = None
    goal: Optional[str] = None
    theme: Optional[str] = None
    daily_minutes: Optional[int] = Field(default=None, ge=15, le=720)
    study_days: Optional[str] = None
    gemini_api_key: Optional[str] = None
    gemini_model: Optional[str] = None
    telegram_api_id: Optional[str] = None
    telegram_api_hash: Optional[str] = None
    telegram_phone: Optional[str] = None
    exam_category: Optional[str] = None
    exam_categories: Optional[list[str]] = None
    exam_name: Optional[str] = None
    target_segment: Optional[str] = None
    cutoff_level: Optional[str] = None
    exam_date: Optional[str] = None
    survey_completed: Optional[int] = None
    study_only: Optional[str] = None
    diagnostic: Optional[dict[str, Any]] = None
    diagnostic_completed: Optional[int] = None


class AreaCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    description: str = ""
    color: str = "#10b981"
    icon: str = "book"
    weekly_goal_min: int = Field(default=180, ge=15, le=3000)
    priority: int = Field(default=2, ge=1, le=3)
    source_type: str = "manual"
    telegram_chat_id: str = ""
    telegram_topic_id: Optional[int] = None
    telegram_chat_name: str = ""
    telegram_topic_name: str = ""


class AreaUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=160)
    description: Optional[str] = None
    color: Optional[str] = None
    icon: Optional[str] = None
    weekly_goal_min: Optional[int] = Field(default=None, ge=15, le=3000)
    priority: Optional[int] = Field(default=None, ge=1, le=3)
    position: Optional[int] = None


class ModuleCreate(BaseModel):
    area_id: int
    title: str = Field(..., min_length=1, max_length=160)
    description: str = ""
    position: Optional[int] = None


class ModuleUpdate(BaseModel):
    area_id: Optional[int] = None
    title: Optional[str] = Field(default=None, min_length=1, max_length=160)
    description: Optional[str] = None
    position: Optional[int] = None


class LessonCreate(BaseModel):
    area_id: int
    module_id: Optional[int] = None
    title: str = Field(..., min_length=1, max_length=240)
    description: str = ""
    estimated_minutes: int = Field(default=30, ge=5, le=600)
    video_source: str = ""
    video_chat_id: str = ""
    video_message_id: Optional[int] = None
    video_path: str = ""
    video_mime: str = "video/mp4"
    video_size: int = 0
    video_duration_sec: int = 0
    pdf_source: str = ""
    pdf_chat_id: str = ""
    pdf_message_id: Optional[int] = None
    pdf_path: str = ""
    pdf_title: str = ""
    pdf_size: int = 0


class LessonUpdate(BaseModel):
    area_id: Optional[int] = None
    module_id: Optional[int] = None
    title: Optional[str] = None
    description: Optional[str] = None
    position: Optional[int] = None
    estimated_minutes: Optional[int] = Field(default=None, ge=5, le=600)
    video_source: Optional[str] = None
    video_chat_id: Optional[str] = None
    video_message_id: Optional[int] = None
    video_path: Optional[str] = None
    video_mime: Optional[str] = None
    video_size: Optional[int] = None
    video_duration_sec: Optional[int] = None
    pdf_source: Optional[str] = None
    pdf_chat_id: Optional[str] = None
    pdf_message_id: Optional[int] = None
    pdf_path: Optional[str] = None
    pdf_title: Optional[str] = None
    pdf_size: Optional[int] = None
    completed: Optional[int] = Field(default=None, ge=0, le=1)
    video_position_sec: Optional[float] = Field(default=None, ge=0)
    pdf_page: Optional[int] = Field(default=None, ge=1)
    notes: Optional[str] = None


class ScheduleItemCreate(BaseModel):
    area_id: int
    lesson_id: Optional[int] = None
    title: str = Field(..., min_length=1, max_length=240)
    scheduled_date: str  # YYYY-MM-DD
    planned_minutes: int = Field(default=30, ge=5, le=600)
    item_type: str = "aula"
    status: str = "pendente"
    notes: str = ""
    position: int = 0


class ScheduleItemUpdate(BaseModel):
    area_id: Optional[int] = None
    lesson_id: Optional[int] = None
    title: Optional[str] = None
    scheduled_date: Optional[str] = None
    planned_minutes: Optional[int] = Field(default=None, ge=5, le=600)
    item_type: Optional[str] = None
    status: Optional[str] = None
    notes: Optional[str] = None
    position: Optional[int] = None


class ScheduleGenerateRequest(BaseModel):
    area_ids: list[int] = Field(default_factory=list)
    start_date: Optional[str] = None
    study_days: Optional[list[int]] = None  # 0=Mon .. 6=Sun
    daily_minutes: Optional[int] = Field(default=None, ge=15, le=720)
    replace_pending: bool = True
    include_reviews: bool = True
    interleave_areas: bool = True
    exam_category: Optional[str] = None
    exam_categories: Optional[list[str]] = None
    exam_name: Optional[str] = None
    cutoff_level: Optional[str] = None
    exam_date: Optional[str] = None


class StudySurveyRequest(BaseModel):
    exam_category: str = "enem"  # 'enem' | 'vestibular' | 'militar' | 'custom'
    exam_categories: Optional[list[str]] = None
    exam_name: str = "ENEM"
    target_segment: str = ""
    cutoff_level: str = "medio"  # 'baixo' | 'medio' | 'alto'
    exam_date: str = ""
    daily_minutes: int = Field(default=120, ge=15, le=720)
    study_days: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4])
    study_only: str = "somente_estuda"  # 'somente_estuda' | 'escola_faculdade' | 'trabalho_parcial' | 'trabalho_integral'
    preferred_shift: str = "manha"      # 'manha' | 'tarde' | 'noite' | 'madrugada'
    self_level: str = "intermediario"   # 'iniciante' | 'intermediario' | 'avancado'
    diagnostic_done: bool = False
    diagnostic_score_correct: Optional[int] = None
    diagnostic_score_total: Optional[int] = None
    diagnostic_notes: str = ""
    subject_difficulties: dict[str, str] = Field(default_factory=dict)  # {'Matemática': 'critico', 'Física': 'dificuldade', ...}
    blockers: list[str] = Field(default_factory=list)
    blockers_feeling: str = ""


class ReviewCompleteRequest(BaseModel):
    rating: str = "medio"  # 'facil' | 'medio' | 'dificil'


class FlashcardCreateRequest(BaseModel):
    course_id: Optional[int] = None
    lesson_id: Optional[int] = None
    front: str = Field(..., min_length=1, max_length=500)
    back: str = Field(..., min_length=1, max_length=1500)
    hint: str = ""
    source_type: str = "manual"
    source_label: str = ""


class FlashcardUpdateRequest(BaseModel):
    front: Optional[str] = Field(default=None, min_length=1, max_length=500)
    back: Optional[str] = Field(default=None, min_length=1, max_length=1500)
    hint: Optional[str] = None
    due_date: Optional[str] = None


class FlashcardGenerateRequest(BaseModel):
    lesson_id: int
    count: int = Field(default=8, ge=2, le=15)
    focus_notes: str = ""
    prefer_source: str = "auto"  # 'auto' | 'pdf' | 'aula'


class FlashcardReviewRequest(BaseModel):
    rating: str = "medio"  # 'errei' | 'dificil' | 'medio' | 'facil'


class PdfAnnotationSaveRequest(BaseModel):
    strokes: list[dict[str, Any]] = Field(default_factory=list)


class SimuladoCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=240)
    exam_type: str = "ENEM — Dia 1 (Ling. + Hum. + Redação)"
    exam_category: str = "enem"
    exam_color: str = "Única"
    total_questions: int = Field(default=90, ge=1, le=300)
    duration_minutes: int = Field(default=330, ge=10, le=720)
    pdf_source: str = ""
    pdf_chat_id: str = ""
    pdf_message_id: Optional[int] = None
    pdf_path: str = ""
    pdf_size: int = 0
    is_diagnostic: bool = False
    answer_key: dict[str, str] = Field(default_factory=dict)


class SimuladoStartRequest(BaseModel):
    force_new: bool = False


class SimuladoAttemptUpdateRequest(BaseModel):
    elapsed_seconds: Optional[int] = Field(default=None, ge=0)
    answers: Optional[dict[str, str]] = None
    flagged: Optional[list[int]] = None
    answer_key: Optional[dict[str, str]] = None
    exam_color: Optional[str] = None
    corrected: Optional[bool] = None
    notes: Optional[str] = None
    status: Optional[str] = None  # 'em_andamento' | 'finalizado'


class AnswerKeyImportRequest(BaseModel):
    source: str = "text"  # 'text' | 'url' | 'local' | 'telegram'
    text: str = ""
    url: str = ""
    local_path: str = ""
    chat_id: str = ""
    message_id: Optional[int] = None
    exam_color: Optional[str] = None
    apply: bool = True


class SimuladoErrorItem(BaseModel):
    question_num: int = Field(..., ge=1, le=300)
    user_answer: str = ""
    official_answer: str = ""
    subject: str = ""
    error_reason: str = "falta_conteudo"
    priority: str = "alta"  # 'alta' | 'media' | 'baixa'
    tactic: str = ""


class SimuladoErrorClassificationRequest(BaseModel):
    items: list[SimuladoErrorItem] = Field(default_factory=list)
    add_to_schedule: bool = True


class RescheduleOverdueRequest(BaseModel):
    start_date: Optional[str] = None
    study_days: Optional[list[int]] = None
    daily_minutes: Optional[int] = Field(default=None, ge=15, le=720)


class TelegramAuthStartRequest(BaseModel):
    api_id: Optional[str] = None
    api_hash: Optional[str] = None
    phone: str


class TelegramAuthVerifyRequest(BaseModel):
    code: str
    password: Optional[str] = None


class TelegramImportItem(BaseModel):
    chat_id: str
    message_id: int
    title: str
    filename: str = ""
    media_kind: str  # 'video' | 'pdf'
    mime_type: str = ""
    file_size: int = 0
    duration_sec: int = 0
    estimated_minutes: int = 30
    pair_with_lesson_id: Optional[int] = None


class TelegramImportRequest(BaseModel):
    area_id: Optional[int] = None
    module_id: Optional[int] = None
    course_name: Optional[str] = None
    chat_id: str = ""
    chat_name: str = ""
    topic_id: Optional[int] = None
    topic_name: str = ""
    color: str = "#10b981"
    pair_video_pdf: bool = True
    items: list[TelegramImportItem]


class TelegramImportSourceRequest(BaseModel):
    chat_id: str
    chat_name: str = ""
    topic_id: Optional[int] = None
    topic_name: str = ""
    course_name: Optional[str] = None
    color: str = "#10b981"
    topics_as_modules: bool = False
    pair_video_pdf: bool = True
    max_items: int = Field(default=10000, ge=1, le=20000)


class AgentChatRequest(BaseModel):
    message: str = Field(..., min_length=1)
    lesson_id: Optional[int] = None
    pdf_excerpt: Optional[str] = None
    reset_conversation: bool = False


class AgentChatResponse(BaseModel):
    reply: str
    actions: list[dict[str, Any]] = Field(default_factory=list)
    used_ai: bool = True
    model: str = ""


class QuestionCreateRequest(BaseModel):
    code: str = ""
    exam_name: str = "ENEM"
    exam_year: int = Field(default=2024, ge=1980, le=2030)
    exam_category: str = "enem"  # 'enem' | 'vestibular' | 'militar'
    difficulty: str = "facil"    # 'facil' | 'medio' | 'dificil'
    subject: str = "Geral"
    topic: str = ""
    statement: str = Field(..., min_length=10)
    image_url: str = ""
    image_svg: str = ""
    options: dict[str, str]
    correct_option: str = Field(..., min_length=1, max_length=1)
    bizu_solution: str = ""
    detailed_solution: str = ""


class QuestionAttemptRequest(BaseModel):
    selected_option: str = Field(..., min_length=1, max_length=1)
    elapsed_seconds: int = Field(default=0, ge=0)
    add_to_error_notebook: Optional[bool] = None


class QuestionErrorToggleRequest(BaseModel):
    in_notebook: bool = True


class QuestionListCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    description: str = ""
    question_ids: list[int] = Field(default_factory=list)


class QuestionListItemAddRequest(BaseModel):
    question_id: int


class QuestionImportEnemRequest(BaseModel):
    year: int = Field(default=2023, ge=2009, le=2024)
    limit: int = Field(default=25, ge=5, le=90)


class QuestionImportPdfRequest(BaseModel):
    pdf_path: str
    exam_name: str = "Vestibular"
    exam_year: int = Field(default=2024, ge=1980, le=2030)
    exam_category: str = "vestibular"
    difficulty: str = "medio"
    subject: str = "Geral"


class StudyTimeXpRequest(BaseModel):
    minutes: int = Field(..., ge=1, le=300)
    label: str = ""


class HabitCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    category: str = "estudo"  # 'bem_estar' | 'estudo'
    icon: str = "check"
    weekly_target: int = Field(default=7, ge=1, le=7)


class HabitToggleRequest(BaseModel):
    log_date: str  # YYYY-MM-DD
    completed: bool = True


class MoodLogRequest(BaseModel):
    log_date: str  # YYYY-MM-DD
    mood_score: int = Field(..., ge=1, le=5)
    mood_label: str = ""
    notes: str = ""


class GoalCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    category: str = "estudo"
    target_value: int = Field(default=100, ge=1)
    current_value: int = Field(default=0, ge=0)
    unit: str = "%"
    deadline: str = ""


class GoalUpdateRequest(BaseModel):
    title: Optional[str] = None
    category: Optional[str] = None
    target_value: Optional[int] = Field(default=None, ge=1)
    current_value: Optional[int] = Field(default=None, ge=0)
    unit: Optional[str] = None
    deadline: Optional[str] = None
    status: Optional[str] = None


class CourseOrganizeRequest(BaseModel):
    apply: bool = True


class AppFeedbackCreate(BaseModel):
    profile_id: Optional[int] = None
    profile_name: str = Field(default="", max_length=100)
    rating: int = Field(..., ge=1, le=5)
    nps_score: Optional[int] = Field(default=None, ge=0, le=10)
    category: str = Field(default="melhoria", max_length=60)
    used_areas: list[str] = Field(default_factory=list)
    what_liked: str = Field(default="", max_length=2500)
    improvements: str = Field(default="", max_length=3000)
    bug_notes: str = Field(default="", max_length=2500)
    contact: str = Field(default="", max_length=160)


class FeedbackIntegrationsUpdate(BaseModel):
    feedback_webhook_url: Optional[str] = Field(default=None, max_length=600)
    jira_mode: Optional[str] = Field(default=None, max_length=20)
    jira_webhook_url: Optional[str] = Field(default=None, max_length=600)
    jira_webhook_secret: Optional[str] = Field(default=None, max_length=300)
    clear_jira_webhook_secret: bool = False
    jira_base_url: Optional[str] = Field(default=None, max_length=300)
    jira_email: Optional[str] = Field(default=None, max_length=200)
    jira_api_token: Optional[str] = Field(default=None, max_length=400)
    clear_jira_api_token: bool = False
    jira_project_key: Optional[str] = Field(default=None, max_length=40)
    jira_issue_type: Optional[str] = Field(default=None, max_length=60)
    jira_categories: Optional[list[str]] = None
