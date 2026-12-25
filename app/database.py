"""SQLite database layer with strict per-profile isolation and persistent Telegram progress memory."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import unicodedata
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Iterator

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "data" / "estudos.db"


def get_db_path() -> Path:
    env_path = os.getenv("DB_PATH")
    path = Path(env_path) if env_path else DEFAULT_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(str(get_db_path()), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.create_function("ULOWER", 1, lambda s: str(s).lower() if s is not None else "")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _ensure_questions_fts(conn: sqlite3.Connection) -> None:
    """Creates and keeps an accent-insensitive SQLite FTS5 index synced with `questions` for instant text search."""
    try:
        conn.executescript(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS questions_fts USING fts5(
                code,
                exam_name,
                subject,
                topic,
                subtopic,
                statement,
                options_json,
                content='questions',
                content_rowid='id',
                tokenize='unicode61 remove_diacritics 2'
            );
            CREATE TRIGGER IF NOT EXISTS questions_fts_ai AFTER INSERT ON questions BEGIN
                INSERT INTO questions_fts(rowid, code, exam_name, subject, topic, subtopic, statement, options_json)
                VALUES (new.id, new.code, new.exam_name, new.subject, new.topic, new.subtopic, new.statement, new.options_json);
            END;
            CREATE TRIGGER IF NOT EXISTS questions_fts_ad AFTER DELETE ON questions BEGIN
                INSERT INTO questions_fts(questions_fts, rowid, code, exam_name, subject, topic, subtopic, statement, options_json)
                VALUES ('delete', old.id, old.code, old.exam_name, old.subject, old.topic, old.subtopic, old.statement, old.options_json);
            END;
            CREATE TRIGGER IF NOT EXISTS questions_fts_au AFTER UPDATE ON questions BEGIN
                INSERT INTO questions_fts(questions_fts, rowid, code, exam_name, subject, topic, subtopic, statement, options_json)
                VALUES ('delete', old.id, old.code, old.exam_name, old.subject, old.topic, old.subtopic, old.statement, old.options_json);
                INSERT INTO questions_fts(rowid, code, exam_name, subject, topic, subtopic, statement, options_json)
                VALUES (new.id, new.code, new.exam_name, new.subject, new.topic, new.subtopic, new.statement, new.options_json);
            END;
            """
        )
        q_cnt = int(conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0])
        if q_cnt > 0:
            fts_cnt = int(conn.execute("SELECT COUNT(*) FROM questions_fts_docsize").fetchone()[0])
            if fts_cnt != q_cnt:
                conn.execute("INSERT INTO questions_fts(questions_fts) VALUES('rebuild')")
    except Exception:
        pass


_FTS_PT_STOPWORDS = {
    "de", "da", "do", "das", "dos", "em", "na", "no", "nas", "nos",
    "ao", "aos", "as", "os", "um", "uma", "uns", "umas", "que", "com",
    "por", "para", "se", "ou", "como", "mais", "sobre", "esse", "essa",
    "esses", "essas", "este", "esta", "estes", "estas", "isso", "isto",
    "pelo", "pela", "pelos", "pelas", "entre", "qual", "quais", "sua",
    "seu", "suas", "seus", "nosso", "nossa", "ser", "foi", "sao", "são",
}


def _build_fts5_match_query(raw_search: str) -> str:
    """Converts any user text or pasted question snippet into a safe, accent-insensitive FTS5 prefix query."""
    tokens = re.findall(r"[0-9A-Za-zÀ-ÿ]+", str(raw_search or ""))
    if not tokens:
        return ""
    meaningful = [t for t in tokens if len(t) >= 2]
    chosen = meaningful if meaningful else tokens
    # For longer pasted phrases, drop tiny Portuguese stopwords so minor preposition/OCR variations still match
    if len(chosen) >= 4:
        content_words = [t for t in chosen if t.lower() not in _FTS_PT_STOPWORDS]
        if len(content_words) >= 2:
            chosen = content_words
    # Deduplicate preserving order and cap to 14 tokens so even a full pasted paragraph is blazing fast
    dedup = list(dict.fromkeys(t.lower() for t in chosen))[:14]
    return " ".join(f'"{t}"*' for t in dedup)


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def init_db() -> None:
    with get_conn() as conn:
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS profiles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                avatar TEXT NOT NULL DEFAULT 'stethoscope',
                color TEXT NOT NULL DEFAULT '#10b981',
                goal TEXT NOT NULL DEFAULT '',
                theme TEXT NOT NULL DEFAULT 'dark',
                daily_minutes INTEGER NOT NULL DEFAULT 90,
                study_days TEXT NOT NULL DEFAULT '0,1,2,3,4',
                gemini_api_key TEXT NOT NULL DEFAULT '',
                gemini_model TEXT NOT NULL DEFAULT 'gemini-4-hydrogen',
                telegram_api_id TEXT NOT NULL DEFAULT '',
                telegram_api_hash TEXT NOT NULL DEFAULT '',
                telegram_phone TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            -- Courses table (kept as 'areas' for seamless backwards compatibility with existing DB files)
            CREATE TABLE IF NOT EXISTS areas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                color TEXT NOT NULL DEFAULT '#10b981',
                icon TEXT NOT NULL DEFAULT 'book',
                weekly_goal_min INTEGER NOT NULL DEFAULT 180,
                priority INTEGER NOT NULL DEFAULT 2,
                position INTEGER NOT NULL DEFAULT 0,
                source_type TEXT NOT NULL DEFAULT 'manual',
                telegram_chat_id TEXT NOT NULL DEFAULT '',
                telegram_topic_id INTEGER,
                telegram_chat_name TEXT NOT NULL DEFAULT '',
                telegram_topic_name TEXT NOT NULL DEFAULT '',
                last_synced_at TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS modules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                area_id INTEGER NOT NULL REFERENCES areas(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                position INTEGER NOT NULL DEFAULT 0,
                telegram_topic_id INTEGER,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS lessons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                area_id INTEGER NOT NULL REFERENCES areas(id) ON DELETE CASCADE,
                module_id INTEGER REFERENCES modules(id) ON DELETE SET NULL,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                position INTEGER NOT NULL DEFAULT 0,
                estimated_minutes INTEGER NOT NULL DEFAULT 30,
                video_source TEXT NOT NULL DEFAULT '',
                video_chat_id TEXT NOT NULL DEFAULT '',
                video_message_id INTEGER,
                video_path TEXT NOT NULL DEFAULT '',
                video_mime TEXT NOT NULL DEFAULT 'video/mp4',
                video_size INTEGER NOT NULL DEFAULT 0,
                video_duration_sec INTEGER NOT NULL DEFAULT 0,
                pdf_source TEXT NOT NULL DEFAULT '',
                pdf_chat_id TEXT NOT NULL DEFAULT '',
                pdf_message_id INTEGER,
                pdf_path TEXT NOT NULL DEFAULT '',
                pdf_title TEXT NOT NULL DEFAULT '',
                pdf_size INTEGER NOT NULL DEFAULT 0,
                completed INTEGER NOT NULL DEFAULT 0,
                video_position_sec REAL NOT NULL DEFAULT 0,
                pdf_page INTEGER NOT NULL DEFAULT 1,
                notes TEXT NOT NULL DEFAULT '',
                last_studied_at TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS schedule_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                area_id INTEGER NOT NULL REFERENCES areas(id) ON DELETE CASCADE,
                lesson_id INTEGER REFERENCES lessons(id) ON DELETE SET NULL,
                title TEXT NOT NULL,
                scheduled_date TEXT NOT NULL,
                planned_minutes INTEGER NOT NULL DEFAULT 30,
                item_type TEXT NOT NULL DEFAULT 'aula',
                status TEXT NOT NULL DEFAULT 'pendente',
                notes TEXT NOT NULL DEFAULT '',
                position INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                lesson_id INTEGER REFERENCES lessons(id) ON DELETE SET NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                actions_json TEXT NOT NULL DEFAULT '[]',
                interaction_id TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            -- Persistent progress memory keyed by Telegram (profile_id, chat_id, message_id)
            -- Survives removing and re-importing courses/lessons from Telegram!
            CREATE TABLE IF NOT EXISTS telegram_progress_memory (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                chat_id TEXT NOT NULL,
                message_id INTEGER NOT NULL,
                completed INTEGER NOT NULL DEFAULT 0,
                video_position_sec REAL NOT NULL DEFAULT 0,
                pdf_page INTEGER NOT NULL DEFAULT 1,
                notes TEXT NOT NULL DEFAULT '',
                last_studied_at TEXT,
                updated_at TEXT NOT NULL,
                UNIQUE(profile_id, chat_id, message_id)
            );

            CREATE INDEX IF NOT EXISTS idx_areas_profile ON areas(profile_id);
            CREATE INDEX IF NOT EXISTS idx_modules_area ON modules(area_id);
            CREATE INDEX IF NOT EXISTS idx_lessons_profile_area ON lessons(profile_id, area_id);
            CREATE INDEX IF NOT EXISTS idx_schedule_profile_date ON schedule_items(profile_id, scheduled_date);
            CREATE INDEX IF NOT EXISTS idx_chat_profile ON chat_messages(profile_id, id);
            CREATE INDEX IF NOT EXISTS idx_tg_mem_lookup ON telegram_progress_memory(profile_id, chat_id, message_id);
            """
        )

        # Seamless migrations for DBs created before Telegram-course linkage
        _ensure_column(conn, "areas", "source_type", "TEXT NOT NULL DEFAULT 'manual'")
        _ensure_column(conn, "areas", "telegram_chat_id", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "areas", "telegram_topic_id", "INTEGER")
        _ensure_column(conn, "areas", "telegram_chat_name", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "areas", "telegram_topic_name", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "areas", "last_synced_at", "TEXT")
        _ensure_column(conn, "modules", "telegram_topic_id", "INTEGER")
        _ensure_column(conn, "lessons", "video_duration_sec", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "lessons", "pdf_title", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "lessons", "pdf_mime", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "lessons", "completed_at", "TEXT")

        # Study survey / exam target & strategic diagnostic preferences per profile
        _ensure_column(conn, "profiles", "exam_category", "TEXT NOT NULL DEFAULT 'enem'")
        _ensure_column(conn, "profiles", "exam_categories_json", "TEXT NOT NULL DEFAULT '[]'")
        _ensure_column(conn, "profiles", "exam_name", "TEXT NOT NULL DEFAULT 'ENEM'")
        _ensure_column(conn, "profiles", "target_segment", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "profiles", "cutoff_level", "TEXT NOT NULL DEFAULT 'medio'")
        _ensure_column(conn, "profiles", "exam_date", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "profiles", "survey_completed", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "profiles", "study_only", "TEXT NOT NULL DEFAULT 'somente_estuda'")
        _ensure_column(conn, "profiles", "diagnostic_json", "TEXT NOT NULL DEFAULT '{}'")
        _ensure_column(conn, "profiles", "diagnostic_completed", "INTEGER NOT NULL DEFAULT 0")

        # New tables: spaced reviews (Ebbinghaus), PDF annotations, simulados & exam time memory
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS spaced_reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                course_id INTEGER NOT NULL REFERENCES areas(id) ON DELETE CASCADE,
                lesson_id INTEGER NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
                stage TEXT NOT NULL,            -- 'horas' | '24h' | '1_semana' | '1_mes'
                stage_order INTEGER NOT NULL DEFAULT 1,
                due_date TEXT NOT NULL,         -- YYYY-MM-DD
                status TEXT NOT NULL DEFAULT 'pendente',  -- 'pendente' | 'concluida'
                retention_rating TEXT NOT NULL DEFAULT '', -- 'facil' | 'medio' | 'dificil'
                has_pdf INTEGER NOT NULL DEFAULT 0,
                completed_at TEXT,
                created_at TEXT NOT NULL,
                UNIQUE(profile_id, lesson_id, stage)
            );

            CREATE TABLE IF NOT EXISTS pdf_annotations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                source_kind TEXT NOT NULL,      -- 'lesson' | 'simulado'
                source_id INTEGER NOT NULL,
                page_num INTEGER NOT NULL,
                strokes_json TEXT NOT NULL DEFAULT '[]',
                updated_at TEXT NOT NULL,
                UNIQUE(profile_id, source_kind, source_id, page_num)
            );

            CREATE TABLE IF NOT EXISTS simulados (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                exam_type TEXT NOT NULL DEFAULT 'ENEM Dia 1',
                exam_category TEXT NOT NULL DEFAULT 'enem', -- 'enem' | 'vestibular' | 'militar' | 'custom'
                total_questions INTEGER NOT NULL DEFAULT 90,
                duration_minutes INTEGER NOT NULL DEFAULT 330,
                pdf_source TEXT NOT NULL DEFAULT '',
                pdf_chat_id TEXT NOT NULL DEFAULT '',
                pdf_message_id INTEGER,
                pdf_path TEXT NOT NULL DEFAULT '',
                pdf_size INTEGER NOT NULL DEFAULT 0,
                answer_key_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS simulado_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                simulado_id INTEGER NOT NULL REFERENCES simulados(id) ON DELETE CASCADE,
                exam_type TEXT NOT NULL,
                planned_minutes INTEGER NOT NULL,
                elapsed_seconds INTEGER NOT NULL DEFAULT 0,
                answers_json TEXT NOT NULL DEFAULT '{}',
                flagged_json TEXT NOT NULL DEFAULT '[]',
                correct_count INTEGER NOT NULL DEFAULT 0,
                graded_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'em_andamento', -- 'em_andamento' | 'finalizado'
                notes TEXT NOT NULL DEFAULT '',
                started_at TEXT NOT NULL,
                finished_at TEXT
            );

            CREATE TABLE IF NOT EXISTS exam_time_memory (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                exam_type TEXT NOT NULL,
                exam_category TEXT NOT NULL DEFAULT 'enem',
                preferred_minutes INTEGER NOT NULL DEFAULT 300,
                default_questions INTEGER NOT NULL DEFAULT 90,
                attempts_count INTEGER NOT NULL DEFAULT 0,
                avg_elapsed_seconds REAL NOT NULL DEFAULT 0,
                best_accuracy_pct REAL NOT NULL DEFAULT 0,
                last_used_at TEXT NOT NULL,
                UNIQUE(profile_id, exam_type)
            );

            CREATE INDEX IF NOT EXISTS idx_reviews_profile_due ON spaced_reviews(profile_id, due_date, status);
            CREATE INDEX IF NOT EXISTS idx_pdf_annot_lookup ON pdf_annotations(profile_id, source_kind, source_id);
            CREATE INDEX IF NOT EXISTS idx_simulados_profile ON simulados(profile_id);
            CREATE INDEX IF NOT EXISTS idx_attempts_simulado ON simulado_attempts(profile_id, simulado_id);

            CREATE TABLE IF NOT EXISTS simulado_error_reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                simulado_id INTEGER NOT NULL REFERENCES simulados(id) ON DELETE CASCADE,
                attempt_id INTEGER NOT NULL REFERENCES simulado_attempts(id) ON DELETE CASCADE,
                question_num INTEGER NOT NULL,
                user_answer TEXT NOT NULL DEFAULT '',
                official_answer TEXT NOT NULL DEFAULT '',
                subject TEXT NOT NULL DEFAULT '',
                error_reason TEXT NOT NULL DEFAULT 'falta_conteudo',
                priority TEXT NOT NULL DEFAULT 'alta',  -- 'alta' | 'media' | 'baixa'
                tactic TEXT NOT NULL DEFAULT '',
                due_date TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pendente', -- 'pendente' | 'concluida'
                created_at TEXT NOT NULL,
                completed_at TEXT,
                UNIQUE(profile_id, attempt_id, question_num)
            );
            CREATE INDEX IF NOT EXISTS idx_sim_errors_profile ON simulado_error_reviews(profile_id, status, due_date);

            CREATE TABLE IF NOT EXISTS flashcards (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                course_id INTEGER REFERENCES areas(id) ON DELETE CASCADE,
                lesson_id INTEGER REFERENCES lessons(id) ON DELETE CASCADE,
                front TEXT NOT NULL,
                back TEXT NOT NULL,
                hint TEXT NOT NULL DEFAULT '',
                source_type TEXT NOT NULL DEFAULT 'aula', -- 'pdf' | 'aula' | 'manual'
                source_label TEXT NOT NULL DEFAULT '',
                ease_factor REAL NOT NULL DEFAULT 2.5,
                interval_days INTEGER NOT NULL DEFAULT 0,
                repetitions INTEGER NOT NULL DEFAULT 0,
                due_date TEXT NOT NULL,
                last_reviewed_at TEXT,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_flashcards_profile_due ON flashcards(profile_id, due_date);
            CREATE INDEX IF NOT EXISTS idx_flashcards_lesson ON flashcards(profile_id, lesson_id);

            CREATE TABLE IF NOT EXISTS questions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER REFERENCES profiles(id) ON DELETE CASCADE, -- NULL = acervo global
                code TEXT NOT NULL DEFAULT '',
                exam_name TEXT NOT NULL DEFAULT 'ENEM',
                exam_year INTEGER NOT NULL DEFAULT 2024,
                exam_category TEXT NOT NULL DEFAULT 'enem', -- 'enem' | 'vestibular' | 'militar'
                exam_edition TEXT NOT NULL DEFAULT '',      -- 'Tradicional' | 'PPL / 2ª Aplicação' | 'Libras' | 'Ledor / Acessível' | 'Digital'
                difficulty TEXT NOT NULL DEFAULT 'facil',   -- 'facil' | 'medio' | 'dificil'
                subject TEXT NOT NULL DEFAULT 'Geral',
                topic TEXT NOT NULL DEFAULT '',
                subtopic TEXT NOT NULL DEFAULT '',
                statement TEXT NOT NULL,
                image_url TEXT NOT NULL DEFAULT '',
                image_svg TEXT NOT NULL DEFAULT '',
                options_json TEXT NOT NULL DEFAULT '{}',
                correct_option TEXT NOT NULL DEFAULT 'A',
                bizu_solution TEXT NOT NULL DEFAULT '',
                detailed_solution TEXT NOT NULL DEFAULT '',
                source TEXT NOT NULL DEFAULT 'acervo',      -- 'acervo' | 'bsvaz' | 'enem_api' | 'pdf' | 'ia' | 'manual'
                source_url TEXT NOT NULL DEFAULT '',
                lesson_id INTEGER REFERENCES lessons(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_questions_filter ON questions(exam_category, difficulty, subject);
            CREATE INDEX IF NOT EXISTS idx_questions_code ON questions(code);
            CREATE INDEX IF NOT EXISTS idx_questions_subject_topic ON questions(subject, topic);
            CREATE INDEX IF NOT EXISTS idx_questions_exam_year ON questions(exam_name, exam_year);

            CREATE TABLE IF NOT EXISTS question_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
                selected_option TEXT NOT NULL,
                is_correct INTEGER NOT NULL DEFAULT 0,
                elapsed_seconds INTEGER NOT NULL DEFAULT 0,
                in_error_notebook INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_q_attempts_profile ON question_attempts(profile_id, question_id, id);

            CREATE TABLE IF NOT EXISTS question_error_reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
                stage TEXT NOT NULL DEFAULT 'horas',
                stage_index INTEGER NOT NULL DEFAULT 0,
                due_date TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pendente',
                error_count INTEGER NOT NULL DEFAULT 1,
                correct_streak INTEGER NOT NULL DEFAULT 0,
                last_selected_option TEXT NOT NULL DEFAULT '',
                last_error_at TEXT NOT NULL,
                last_reviewed_at TEXT,
                created_at TEXT NOT NULL,
                UNIQUE(profile_id, question_id)
            );
            CREATE INDEX IF NOT EXISTS idx_q_err_reviews_due ON question_error_reviews(profile_id, status, due_date);

            CREATE TABLE IF NOT EXISTS question_lists (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                is_error_notebook INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS question_list_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                list_id INTEGER NOT NULL REFERENCES question_lists(id) ON DELETE CASCADE,
                question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
                position INTEGER NOT NULL DEFAULT 0,
                UNIQUE(list_id, question_id)
            );

            CREATE TABLE IF NOT EXISTS xp_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                event_type TEXT NOT NULL,  -- 'daily_login' | 'question_correct' | 'question_wrong' | 'simulado' | 'study_time' | 'habit' | 'goal'
                xp_amount INTEGER NOT NULL DEFAULT 0,
                label TEXT NOT NULL DEFAULT '',
                ref_key TEXT NOT NULL DEFAULT '',
                event_date TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_xp_profile_date ON xp_events(profile_id, event_date);

            CREATE TABLE IF NOT EXISTS goals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'estudo', -- 'estudo' | 'bem_estar' | 'simulado'
                target_value INTEGER NOT NULL DEFAULT 100,
                current_value INTEGER NOT NULL DEFAULT 0,
                unit TEXT NOT NULL DEFAULT '%',
                deadline TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'ativa',    -- 'ativa' | 'concluida'
                created_at TEXT NOT NULL,
                completed_at TEXT
            );

            CREATE TABLE IF NOT EXISTS habits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'estudo', -- 'bem_estar' | 'estudo'
                icon TEXT NOT NULL DEFAULT 'check',
                weekly_target INTEGER NOT NULL DEFAULT 7,
                position INTEGER NOT NULL DEFAULT 0,
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS habit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                habit_id INTEGER NOT NULL REFERENCES habits(id) ON DELETE CASCADE,
                log_date TEXT NOT NULL,
                completed INTEGER NOT NULL DEFAULT 1,
                UNIQUE(profile_id, habit_id, log_date)
            );

            CREATE TABLE IF NOT EXISTS mood_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                log_date TEXT NOT NULL,
                mood_score INTEGER NOT NULL DEFAULT 3, -- 1..5
                mood_label TEXT NOT NULL DEFAULT 'Neutro',
                notes TEXT NOT NULL DEFAULT '',
                UNIQUE(profile_id, log_date)
            );
            CREATE TABLE IF NOT EXISTS app_migrations (
                key TEXT PRIMARY KEY,
                applied_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS app_feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER REFERENCES profiles(id) ON DELETE SET NULL,
                profile_name TEXT NOT NULL DEFAULT '',
                app_version TEXT NOT NULL DEFAULT '',
                rating INTEGER NOT NULL DEFAULT 5,
                nps_score INTEGER,
                category TEXT NOT NULL DEFAULT 'melhoria',
                used_areas_json TEXT NOT NULL DEFAULT '[]',
                what_liked TEXT NOT NULL DEFAULT '',
                improvements TEXT NOT NULL DEFAULT '',
                bug_notes TEXT NOT NULL DEFAULT '',
                contact TEXT NOT NULL DEFAULT '',
                forwarded_remote INTEGER NOT NULL DEFAULT 0,
                jira_issue_key TEXT NOT NULL DEFAULT '',
                jira_issue_url TEXT NOT NULL DEFAULT '',
                jira_status TEXT NOT NULL DEFAULT '',
                jira_error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS profile_editais (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                organ TEXT NOT NULL DEFAULT '',
                banca TEXT NOT NULL DEFAULT '',
                source_name TEXT NOT NULL DEFAULT '',
                basic_subjects_json TEXT NOT NULL DEFAULT '[]',
                roles_json TEXT NOT NULL DEFAULT '[]',
                selected_role TEXT NOT NULL DEFAULT '',
                selected_subjects_json TEXT NOT NULL DEFAULT '[]',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_editais_profile ON profile_editais(profile_id, is_active);

            CREATE TABLE IF NOT EXISTS study_cycles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                mode TEXT NOT NULL DEFAULT 'ciclo',
                phase TEXT NOT NULL DEFAULT 'annual',
                weekly_hours REAL NOT NULL DEFAULT 20.0,
                block_minutes INTEGER NOT NULL DEFAULT 60,
                content_end_date TEXT NOT NULL DEFAULT '',
                exam_date TEXT NOT NULL DEFAULT '',
                enable_post_date_review INTEGER NOT NULL DEFAULT 1,
                review_weekly_hours REAL NOT NULL DEFAULT 28.0,
                round_number INTEGER NOT NULL DEFAULT 1,
                config_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_study_cycles_profile ON study_cycles(profile_id, id);

            CREATE TABLE IF NOT EXISTS study_cycle_subjects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cycle_id INTEGER NOT NULL REFERENCES study_cycles(id) ON DELETE CASCADE,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                subject_name TEXT NOT NULL,
                course_id INTEGER REFERENCES areas(id) ON DELETE SET NULL,
                weight INTEGER NOT NULL DEFAULT 3,
                difficulty INTEGER NOT NULL DEFAULT 3,
                course_hours REAL NOT NULL DEFAULT 0.0,
                sessions_total INTEGER NOT NULL DEFAULT 1,
                sessions_completed INTEGER NOT NULL DEFAULT 0,
                is_mastered_deferred INTEGER NOT NULL DEFAULT 0,
                is_prioritized INTEGER NOT NULL DEFAULT 0,
                order_index INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_cycle_subjects_cycle ON study_cycle_subjects(cycle_id, order_index);

            CREATE TABLE IF NOT EXISTS feynman_notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                lesson_id INTEGER REFERENCES lessons(id) ON DELETE SET NULL,
                question_id INTEGER REFERENCES questions(id) ON DELETE SET NULL,
                concept_title TEXT NOT NULL,
                subject TEXT NOT NULL DEFAULT '',
                simple_explanation TEXT NOT NULL DEFAULT '',
                gaps_text TEXT NOT NULL DEFAULT '',
                analogy_text TEXT NOT NULL DEFAULT '',
                flashcards_generated INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_feynman_profile ON feynman_notes(profile_id, updated_at);

            CREATE TABLE IF NOT EXISTS pomodoro_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                context_kind TEXT NOT NULL DEFAULT 'methods',
                context_title TEXT NOT NULL DEFAULT '',
                focus_minutes INTEGER NOT NULL DEFAULT 25,
                completed_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_pomodoro_profile ON pomodoro_sessions(profile_id, completed_at);

            CREATE TABLE IF NOT EXISTS library_books (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                author TEXT NOT NULL DEFAULT 'Autor desconhecido',
                section TEXT NOT NULL DEFAULT 'estudos',
                category TEXT NOT NULL DEFAULT 'Geral',
                series_name TEXT NOT NULL DEFAULT '',
                chapter_number REAL NOT NULL DEFAULT 0,
                chapter_label TEXT NOT NULL DEFAULT '',
                file_format TEXT NOT NULL DEFAULT 'pdf',
                source_type TEXT NOT NULL DEFAULT 'local',
                local_path TEXT NOT NULL DEFAULT '',
                telegram_chat_id TEXT NOT NULL DEFAULT '',
                telegram_message_id INTEGER,
                telegram_topic_id INTEGER,
                file_size INTEGER NOT NULL DEFAULT 0,
                total_pages INTEGER NOT NULL DEFAULT 1,
                current_page INTEGER NOT NULL DEFAULT 1,
                current_chapter INTEGER NOT NULL DEFAULT 0,
                progress_percent REAL NOT NULL DEFAULT 0.0,
                last_read_at TEXT,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_library_profile_sec ON library_books(profile_id, section, category);
            CREATE INDEX IF NOT EXISTS idx_library_series ON library_books(profile_id, series_name, chapter_number);
            """
        )
        _ensure_column(conn, "flashcards", "card_type", "TEXT NOT NULL DEFAULT 'qa'")
        _ensure_column(conn, "lessons", "post_lesson_gaps", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "lessons", "thumb_path", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "library_books", "cover_path", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "library_books", "catalog_id", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "library_books", "remote_url", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "library_books", "cover_url", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "library_books", "release_tag", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "library_books", "is_shared", "INTEGER NOT NULL DEFAULT 0")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_library_catalog ON library_books(profile_id, catalog_id)")
        _ensure_column(conn, "simulados", "is_diagnostic", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "simulados", "exam_color", "TEXT NOT NULL DEFAULT 'Única'")
        _ensure_column(conn, "simulados", "kind", "TEXT NOT NULL DEFAULT 'simulado'")
        _ensure_column(conn, "simulados", "subject", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "simulado_attempts", "exam_color", "TEXT NOT NULL DEFAULT 'Única'")
        _ensure_column(conn, "simulado_attempts", "corrected", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "questions", "exam_edition", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "questions", "subtopic", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "questions", "source_url", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "app_feedback", "jira_issue_key", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "app_feedback", "jira_issue_url", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "app_feedback", "jira_status", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "app_feedback", "jira_error", "TEXT NOT NULL DEFAULT ''")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_questions_subject_subtopic ON questions(subject, topic, subtopic)")
        _ensure_questions_fts(conn)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_questions_exam_cat ON questions(exam_category, exam_name)")

        # Always remove 'Redação' from Question Bank on startup so it never reappears
        conn.execute("DELETE FROM questions WHERE ULOWER(subject) IN ('redação', 'redacao')")
        conn.execute(
            "UPDATE questions SET subject = 'Linguagens e Interpretação' WHERE ULOWER(subject) IN ('português', 'portugues', 'língua portuguesa', 'lingua portuguesa')"
        )

        # Automatic one-time migration on app update (e.g. after git pull from GitHub):
        # cleans accidental Telegram sticker lessons and orders ALL imported Telegram courses
        # across ALL profiles in exact top-to-bottom Telegram chronological order.
        mig_key = "telegram_order_v2_2_0"
        already = conn.execute("SELECT 1 FROM app_migrations WHERE key = ?", (mig_key,)).fetchone()
        if not already:
            conn.execute(
                """
                DELETE FROM lessons
                WHERE lower(title) LIKE '%sticker%'
                   OR lower(pdf_title) LIKE '%sticker%'
                   OR pdf_mime IN ('image/webp', 'application/x-tgsticker')
                """
            )
            tg_courses = conn.execute(
                "SELECT id, profile_id FROM areas WHERE telegram_chat_id != '' AND telegram_chat_id IS NOT NULL"
            ).fetchall()
            conn.execute(
                "INSERT OR IGNORE INTO app_migrations (key, applied_at) VALUES (?, ?)",
                (mig_key, utc_now()),
            )
        else:
            tg_courses = []

        mig_key2 = "telegram_structure_repair_v2_3_0"
        already2 = conn.execute("SELECT 1 FROM app_migrations WHERE key = ?", (mig_key2,)).fetchone()
        if not already2:
            tg_courses_v2 = conn.execute(
                "SELECT id, profile_id FROM areas WHERE telegram_chat_id != '' AND telegram_chat_id IS NOT NULL"
            ).fetchall()
            conn.execute(
                "INSERT OR IGNORE INTO app_migrations (key, applied_at) VALUES (?, ?)",
                (mig_key2, utc_now()),
            )
        else:
            tg_courses_v2 = []

    seen_repair: set[tuple[int, int]] = set()
    for row in list(tg_courses) + list(tg_courses_v2):
        key_pair = (int(row["profile_id"]), int(row["id"]))
        if key_pair in seen_repair:
            continue
        seen_repair.add(key_pair)
        try:
            repair_course_telegram_order(key_pair[0], key_pair[1])
        except Exception:
            pass


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return dict(row)


def rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


def _mask_secret(secret: str) -> str:
    if not secret:
        return ""
    if len(secret) <= 8:
        return "••••"
    return f"{secret[:4]}••••{secret[-4:]}"


# ---------------------------------------------------------------------------
# Telegram Persistent Progress Memory
# ---------------------------------------------------------------------------


def _upsert_progress_memory(
    conn: sqlite3.Connection,
    profile_id: int,
    chat_id: str,
    message_id: int | None,
    completed: int,
    video_position_sec: float,
    pdf_page: int,
    notes: str,
    last_studied_at: str | None,
) -> None:
    if not chat_id or not message_id:
        return
    conn.execute(
        """
        INSERT INTO telegram_progress_memory (
            profile_id, chat_id, message_id, completed, video_position_sec,
            pdf_page, notes, last_studied_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(profile_id, chat_id, message_id) DO UPDATE SET
            completed = excluded.completed,
            video_position_sec = excluded.video_position_sec,
            pdf_page = excluded.pdf_page,
            notes = excluded.notes,
            last_studied_at = COALESCE(excluded.last_studied_at, telegram_progress_memory.last_studied_at),
            updated_at = excluded.updated_at
        """,
        (
            profile_id,
            str(chat_id),
            int(message_id),
            int(completed or 0),
            float(video_position_sec or 0),
            max(1, int(pdf_page or 1)),
            notes or "",
            last_studied_at,
            utc_now(),
        ),
    )


def _snapshot_lesson_memory(conn: sqlite3.Connection, lesson: sqlite3.Row | dict[str, Any]) -> None:
    d = dict(lesson)
    pid = int(d["profile_id"])
    has_progress = bool(
        d.get("completed")
        or (d.get("video_position_sec") or 0) > 0
        or (d.get("pdf_page") or 1) > 1
        or (d.get("notes") or "").strip()
        or d.get("last_studied_at")
    )
    if not has_progress:
        return
    if d.get("video_source") == "telegram" and d.get("video_chat_id") and d.get("video_message_id"):
        _upsert_progress_memory(
            conn,
            pid,
            d["video_chat_id"],
            d["video_message_id"],
            d.get("completed", 0),
            d.get("video_position_sec", 0),
            d.get("pdf_page", 1),
            d.get("notes", ""),
            d.get("last_studied_at"),
        )
    if d.get("pdf_source") == "telegram" and d.get("pdf_chat_id") and d.get("pdf_message_id"):
        _upsert_progress_memory(
            conn,
            pid,
            d["pdf_chat_id"],
            d["pdf_message_id"],
            d.get("completed", 0),
            d.get("video_position_sec", 0),
            d.get("pdf_page", 1),
            d.get("notes", ""),
            d.get("last_studied_at"),
        )


def _fetch_progress_memory(
    conn: sqlite3.Connection,
    profile_id: int,
    video_chat_id: str = "",
    video_message_id: int | None = None,
    pdf_chat_id: str = "",
    pdf_message_id: int | None = None,
) -> dict[str, Any] | None:
    candidates: list[tuple[str, int]] = []
    if video_chat_id and video_message_id:
        candidates.append((str(video_chat_id), int(video_message_id)))
    if pdf_chat_id and pdf_message_id:
        candidates.append((str(pdf_chat_id), int(pdf_message_id)))
    if not candidates:
        return None

    merged: dict[str, Any] | None = None
    for cid, mid in candidates:
        row = conn.execute(
            """
            SELECT completed, video_position_sec, pdf_page, notes, last_studied_at
            FROM telegram_progress_memory
            WHERE profile_id = ? AND chat_id = ? AND message_id = ?
            """,
            (profile_id, cid, mid),
        ).fetchone()
        if not row:
            continue
        r = dict(row)
        if merged is None:
            merged = r
        else:
            merged["completed"] = max(int(merged["completed"]), int(r["completed"]))
            merged["video_position_sec"] = max(float(merged["video_position_sec"]), float(r["video_position_sec"]))
            merged["pdf_page"] = max(int(merged["pdf_page"]), int(r["pdf_page"]))
            if not merged["notes"] and r["notes"]:
                merged["notes"] = r["notes"]
            if r["last_studied_at"] and (not merged["last_studied_at"] or r["last_studied_at"] > merged["last_studied_at"]):
                merged["last_studied_at"] = r["last_studied_at"]
    return merged


# ---------------------------------------------------------------------------
# Profiles
# ---------------------------------------------------------------------------


def _parse_diagnostic(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        parsed = json.loads(str(raw))
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def _parse_exam_categories(raw: Any, primary_fallback: str = "enem") -> list[str]:
    valid = {"enem", "concurso", "vestibular", "militar"}
    items: list[str] = []
    if isinstance(raw, list):
        items = [str(x).strip().lower() for x in raw if str(x).strip().lower() in valid]
    elif isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                items = [str(x).strip().lower() for x in parsed if str(x).strip().lower() in valid]
        except json.JSONDecodeError:
            items = [x.strip().lower() for x in raw.split(",") if x.strip().lower() in valid]
    # Deduplicate preserving order
    dedup = list(dict.fromkeys(items))
    if not dedup:
        fb = (primary_fallback or "enem").strip().lower()
        dedup = [fb if fb in valid else "enem"]
    return dedup


def list_profiles() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT p.*,
                   (SELECT COUNT(*) FROM areas a WHERE a.profile_id = p.id) AS courses_count,
                   (SELECT COUNT(*) FROM areas a WHERE a.profile_id = p.id) AS areas_count,
                   (SELECT COUNT(*) FROM lessons l WHERE l.profile_id = p.id) AS lessons_count,
                   (SELECT COUNT(*) FROM lessons l WHERE l.profile_id = p.id AND l.completed = 1) AS completed_count
            FROM profiles p
            ORDER BY p.id ASC
            """
        ).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        d["diagnostic"] = _parse_diagnostic(d.pop("diagnostic_json", "{}"))
        d["exam_categories"] = _parse_exam_categories(
            d.pop("exam_categories_json", "[]"), d.get("exam_category", "enem")
        )
        d["has_gemini_key"] = bool(d.get("gemini_api_key") or os.getenv("GEMINI_API_KEY"))
        d["has_telegram_creds"] = bool(
            (d.get("telegram_api_id") and d.get("telegram_api_hash"))
            or (os.getenv("TELEGRAM_API_ID") and os.getenv("TELEGRAM_API_HASH"))
        )
        d["gemini_api_key_masked"] = _mask_secret(d.get("gemini_api_key", ""))
        d.pop("gemini_api_key", None)
        d.pop("telegram_api_hash", None)
        result.append(d)
    return result


def get_profile(profile_id: int, include_secrets: bool = False) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM profiles WHERE id = ?", (profile_id,)).fetchone()
    if not row:
        return None
    d = dict(row)
    d["diagnostic"] = _parse_diagnostic(d.pop("diagnostic_json", "{}"))
    d["exam_categories"] = _parse_exam_categories(
        d.pop("exam_categories_json", "[]"), d.get("exam_category", "enem")
    )
    d["has_gemini_key"] = bool(d.get("gemini_api_key") or os.getenv("GEMINI_API_KEY"))
    d["has_telegram_creds"] = bool(
        (d.get("telegram_api_id") and d.get("telegram_api_hash"))
        or (os.getenv("TELEGRAM_API_ID") and os.getenv("TELEGRAM_API_HASH"))
    )
    d["gemini_api_key_masked"] = _mask_secret(d.get("gemini_api_key", ""))
    if not include_secrets:
        d.pop("gemini_api_key", None)
        d.pop("telegram_api_hash", None)
    return d


def create_profile(data: dict[str, Any]) -> dict[str, Any]:
    now = utc_now()
    cats = _parse_exam_categories(data.get("exam_categories"), data.get("exam_category") or "enem")
    exam_cat = cats[0]
    default_exam = " + ".join(
        {"enem": "ENEM", "vestibular": "Vestibular", "militar": "Militar"}.get(c, c.upper()) for c in cats
    )
    target_segment = (data.get("target_segment") or "").strip()
    inferred_cutoff = data.get("cutoff_level")
    if not inferred_cutoff:
        seg_norm = _normalize_text(target_segment)
        if any(k in seg_norm for k in ("medicina", "ita", "ime", "afa", "ciencia da computacao")):
            inferred_cutoff = "alto"
        elif any(k in seg_norm for k in ("direito", "psicologia", "engenharia", "espcex", "efomm", "odontologia")):
            inferred_cutoff = "medio"
        else:
            inferred_cutoff = "medio"

    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO profiles (
                name, avatar, color, goal, theme, daily_minutes, study_days,
                gemini_api_key, gemini_model, telegram_api_id, telegram_api_hash,
                telegram_phone, exam_category, exam_categories_json, exam_name, target_segment,
                cutoff_level, exam_date, study_only, diagnostic_json, diagnostic_completed, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["name"].strip(),
                data.get("avatar", "stethoscope"),
                data.get("color", "#10b981"),
                data.get("goal", ""),
                data.get("theme", "dark"),
                int(data.get("daily_minutes", 90)),
                data.get("study_days", "0,1,2,3,4"),
                data.get("gemini_api_key", "").strip(),
                data.get("gemini_model", os.getenv("GEMINI_MODEL", "gemini-4-hydrogen")),
                str(data.get("telegram_api_id", "")).strip(),
                data.get("telegram_api_hash", "").strip(),
                data.get("telegram_phone", "").strip(),
                exam_cat,
                json.dumps(cats, ensure_ascii=False),
                (data.get("exam_name") or default_exam).strip(),
                target_segment,
                inferred_cutoff,
                (data.get("exam_date") or "").strip(),
                data.get("study_only", "somente_estuda"),
                json.dumps(data.get("diagnostic") or {}, ensure_ascii=False),
                int(data.get("diagnostic_completed", 0)),
                now,
            ),
        )
        profile_id = cur.lastrowid
    return get_profile(int(profile_id))  # type: ignore[return-value]


def update_profile(profile_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
    allowed = {
        "name",
        "avatar",
        "color",
        "goal",
        "theme",
        "daily_minutes",
        "study_days",
        "gemini_api_key",
        "gemini_model",
        "telegram_api_id",
        "telegram_api_hash",
        "telegram_phone",
        "exam_category",
        "exam_categories_json",
        "exam_name",
        "target_segment",
        "cutoff_level",
        "exam_date",
        "survey_completed",
        "study_only",
        "diagnostic_json",
        "diagnostic_completed",
    }
    prepared = dict(data)
    if "diagnostic" in prepared and prepared["diagnostic"] is not None:
        prepared["diagnostic_json"] = json.dumps(prepared.pop("diagnostic"), ensure_ascii=False)
    if "exam_categories" in prepared and prepared["exam_categories"] is not None:
        cats = _parse_exam_categories(prepared.pop("exam_categories"), prepared.get("exam_category") or "enem")
        prepared["exam_categories_json"] = json.dumps(cats, ensure_ascii=False)
        prepared["exam_category"] = cats[0]
    updates = {k: v for k, v in prepared.items() if k in allowed and v is not None}
    if not updates:
        return get_profile(profile_id)
    set_clause = ", ".join(f"{k} = ?" for k in updates)
    values = list(updates.values()) + [profile_id]
    with get_conn() as conn:
        conn.execute(f"UPDATE profiles SET {set_clause} WHERE id = ?", values)
    return get_profile(profile_id)


def delete_profile(profile_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Courses (stored in 'areas' table for compatibility)
# ---------------------------------------------------------------------------


def list_areas(profile_id: int) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT a.*,
                   (SELECT COUNT(*) FROM modules m WHERE m.area_id = a.id) AS modules_count,
                   (SELECT COUNT(*) FROM lessons l WHERE l.area_id = a.id) AS lessons_count,
                   (SELECT COUNT(*) FROM lessons l WHERE l.area_id = a.id AND l.completed = 1) AS completed_count,
                   (SELECT COALESCE(SUM(l.estimated_minutes), 0) FROM lessons l WHERE l.area_id = a.id) AS total_minutes,
                   (SELECT COALESCE(SUM(l.estimated_minutes), 0) FROM lessons l WHERE l.area_id = a.id AND l.completed = 1) AS completed_minutes
            FROM areas a
            WHERE a.profile_id = ?
            ORDER BY a.position ASC, a.id ASC
            """,
            (profile_id,),
        ).fetchall()
    return rows_to_dicts(rows)


def get_course(profile_id: int, course_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT a.*,
                   (SELECT COUNT(*) FROM modules m WHERE m.area_id = a.id) AS modules_count,
                   (SELECT COUNT(*) FROM lessons l WHERE l.area_id = a.id) AS lessons_count,
                   (SELECT COUNT(*) FROM lessons l WHERE l.area_id = a.id AND l.completed = 1) AS completed_count
            FROM areas a
            WHERE a.id = ? AND a.profile_id = ?
            """,
            (course_id, profile_id),
        ).fetchone()
    return row_to_dict(row)


def find_course_by_telegram(
    profile_id: int, chat_id: str, topic_id: int | None = None
) -> dict[str, Any] | None:
    with get_conn() as conn:
        if topic_id is None:
            row = conn.execute(
                """
                SELECT * FROM areas
                WHERE profile_id = ? AND telegram_chat_id = ? AND telegram_topic_id IS NULL
                ORDER BY id ASC LIMIT 1
                """,
                (profile_id, str(chat_id)),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT * FROM areas
                WHERE profile_id = ? AND telegram_chat_id = ? AND telegram_topic_id = ?
                ORDER BY id ASC LIMIT 1
                """,
                (profile_id, str(chat_id), int(topic_id)),
            ).fetchone()
    return row_to_dict(row)


def create_area(profile_id: int, data: dict[str, Any]) -> dict[str, Any]:
    with get_conn() as conn:
        max_pos = conn.execute(
            "SELECT COALESCE(MAX(position), -1) FROM areas WHERE profile_id = ?",
            (profile_id,),
        ).fetchone()[0]
        cur = conn.execute(
            """
            INSERT INTO areas (
                profile_id, name, description, color, icon, weekly_goal_min, priority, position,
                source_type, telegram_chat_id, telegram_topic_id, telegram_chat_name,
                telegram_topic_name, last_synced_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                profile_id,
                data["name"].strip(),
                data.get("description", ""),
                data.get("color", "#10b981"),
                data.get("icon", "book"),
                int(data.get("weekly_goal_min", 180)),
                int(data.get("priority", 2)),
                max_pos + 1,
                data.get("source_type", "manual"),
                str(data.get("telegram_chat_id", "")),
                data.get("telegram_topic_id"),
                data.get("telegram_chat_name", ""),
                data.get("telegram_topic_name", ""),
                data.get("last_synced_at"),
                utc_now(),
            ),
        )
        area_id = cur.lastrowid
        row = conn.execute("SELECT * FROM areas WHERE id = ?", (area_id,)).fetchone()
    return dict(row)


def update_area(profile_id: int, area_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
    allowed = {
        "name",
        "description",
        "color",
        "icon",
        "weekly_goal_min",
        "priority",
        "position",
        "source_type",
        "telegram_chat_id",
        "telegram_topic_id",
        "telegram_chat_name",
        "telegram_topic_name",
        "last_synced_at",
    }
    updates = {k: v for k, v in data.items() if k in allowed and v is not None}
    if not updates:
        with get_conn() as conn:
            row = conn.execute(
                "SELECT * FROM areas WHERE id = ? AND profile_id = ?", (area_id, profile_id)
            ).fetchone()
        return row_to_dict(row)
    set_clause = ", ".join(f"{k} = ?" for k in updates)
    with get_conn() as conn:
        conn.execute(
            f"UPDATE areas SET {set_clause} WHERE id = ? AND profile_id = ?",
            list(updates.values()) + [area_id, profile_id],
        )
        row = conn.execute(
            "SELECT * FROM areas WHERE id = ? AND profile_id = ?", (area_id, profile_id)
        ).fetchone()
    return row_to_dict(row)


def delete_area(profile_id: int, area_id: int, keep_progress_memory: bool = True) -> bool:
    """Removes a course from Meus Cursos; by default preserves Telegram study progress for future re-import."""
    with get_conn() as conn:
        if keep_progress_memory:
            lessons = conn.execute(
                "SELECT * FROM lessons WHERE profile_id = ? AND area_id = ?",
                (profile_id, area_id),
            ).fetchall()
            for lesson in lessons:
                _snapshot_lesson_memory(conn, lesson)
        else:
            lessons = conn.execute(
                "SELECT video_chat_id, video_message_id, pdf_chat_id, pdf_message_id FROM lessons WHERE profile_id = ? AND area_id = ?",
                (profile_id, area_id),
            ).fetchall()
            for l in lessons:
                if l["video_chat_id"] and l["video_message_id"]:
                    conn.execute(
                        "DELETE FROM telegram_progress_memory WHERE profile_id = ? AND chat_id = ? AND message_id = ?",
                        (profile_id, l["video_chat_id"], l["video_message_id"]),
                    )
                if l["pdf_chat_id"] and l["pdf_message_id"]:
                    conn.execute(
                        "DELETE FROM telegram_progress_memory WHERE profile_id = ? AND chat_id = ? AND message_id = ?",
                        (profile_id, l["pdf_chat_id"], l["pdf_message_id"]),
                    )

        cur = conn.execute("DELETE FROM areas WHERE id = ? AND profile_id = ?", (area_id, profile_id))
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Modules
# ---------------------------------------------------------------------------


def list_modules(profile_id: int, area_id: int | None = None) -> list[dict[str, Any]]:
    with get_conn() as conn:
        if area_id is not None:
            rows = conn.execute(
                """
                SELECT m.*,
                       (SELECT COUNT(*) FROM lessons l WHERE l.module_id = m.id) AS lessons_count,
                       (SELECT COUNT(*) FROM lessons l WHERE l.module_id = m.id AND l.completed = 1) AS completed_count
                FROM modules m
                WHERE m.profile_id = ? AND m.area_id = ?
                ORDER BY m.position ASC, m.id ASC
                """,
                (profile_id, area_id),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT m.*,
                       (SELECT COUNT(*) FROM lessons l WHERE l.module_id = m.id) AS lessons_count,
                       (SELECT COUNT(*) FROM lessons l WHERE l.module_id = m.id AND l.completed = 1) AS completed_count
                FROM modules m
                WHERE m.profile_id = ?
                ORDER BY m.area_id ASC, m.position ASC, m.id ASC
                """,
                (profile_id,),
            ).fetchall()
    return rows_to_dicts(rows)


def create_module(profile_id: int, data: dict[str, Any]) -> dict[str, Any]:
    area_id = int(data["area_id"])
    with get_conn() as conn:
        area = conn.execute(
            "SELECT id FROM areas WHERE id = ? AND profile_id = ?", (area_id, profile_id)
        ).fetchone()
        if not area:
            raise ValueError("Curso não encontrado para este perfil.")
        max_pos = conn.execute(
            "SELECT COALESCE(MAX(position), -1) FROM modules WHERE profile_id = ? AND area_id = ?",
            (profile_id, area_id),
        ).fetchone()[0]
        cur = conn.execute(
            """
            INSERT INTO modules (profile_id, area_id, title, description, position, telegram_topic_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                profile_id,
                area_id,
                data["title"].strip(),
                data.get("description", ""),
                int(data.get("position", max_pos + 1)),
                data.get("telegram_topic_id"),
                utc_now(),
            ),
        )
        row = conn.execute("SELECT * FROM modules WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


def find_or_create_topic_module(
    profile_id: int, course_id: int, topic_id: int, title: str
) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT * FROM modules
            WHERE profile_id = ? AND area_id = ? AND telegram_topic_id = ?
            LIMIT 1
            """,
            (profile_id, course_id, int(topic_id)),
        ).fetchone()
    if row:
        return dict(row)
    return create_module(
        profile_id,
        {
            "area_id": course_id,
            "title": title,
            "telegram_topic_id": int(topic_id),
        },
    )


def update_module(profile_id: int, module_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
    allowed = {"title", "description", "position", "area_id"}
    updates = {k: v for k, v in data.items() if k in allowed and v is not None}
    with get_conn() as conn:
        if updates:
            set_clause = ", ".join(f"{k} = ?" for k in updates)
            conn.execute(
                f"UPDATE modules SET {set_clause} WHERE id = ? AND profile_id = ?",
                list(updates.values()) + [module_id, profile_id],
            )
        row = conn.execute(
            "SELECT * FROM modules WHERE id = ? AND profile_id = ?", (module_id, profile_id)
        ).fetchone()
    return row_to_dict(row)


def delete_module(profile_id: int, module_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM modules WHERE id = ? AND profile_id = ?", (module_id, profile_id))
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Lessons + Smart Telegram Import & Progress Restoration
# ---------------------------------------------------------------------------


def list_lessons(
    profile_id: int,
    area_id: int | None = None,
    module_id: int | None = None,
    only_pending: bool = False,
) -> list[dict[str, Any]]:
    query = """
        SELECT l.*, a.name AS area_name, a.name AS course_name,
               a.color AS area_color, a.color AS course_color,
               a.icon AS area_icon, a.source_type AS course_source_type,
               m.title AS module_title
        FROM lessons l
        JOIN areas a ON a.id = l.area_id
        LEFT JOIN modules m ON m.id = l.module_id
        WHERE l.profile_id = ?
    """
    params: list[Any] = [profile_id]
    if area_id is not None:
        query += " AND l.area_id = ?"
        params.append(area_id)
    if module_id is not None:
        query += " AND l.module_id = ?"
        params.append(module_id)
    if only_pending:
        query += " AND l.completed = 0"
    query += " ORDER BY l.area_id ASC, COALESCE(m.position, 9999) ASC, l.position ASC, l.id ASC"
    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
    return rows_to_dicts(rows)


def get_lesson(profile_id: int, lesson_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT l.*, a.name AS area_name, a.name AS course_name,
                   a.color AS area_color, a.color AS course_color,
                   a.icon AS area_icon, a.source_type AS course_source_type,
                   m.title AS module_title
            FROM lessons l
            JOIN areas a ON a.id = l.area_id
            LEFT JOIN modules m ON m.id = l.module_id
            WHERE l.id = ? AND l.profile_id = ?
            """,
            (lesson_id, profile_id),
        ).fetchone()
    return row_to_dict(row)


def create_lesson(profile_id: int, data: dict[str, Any]) -> dict[str, Any]:
    area_id = int(data["area_id"])
    module_id = data.get("module_id")
    if module_id is not None:
        module_id = int(module_id)
    with get_conn() as conn:
        area = conn.execute(
            "SELECT id FROM areas WHERE id = ? AND profile_id = ?", (area_id, profile_id)
        ).fetchone()
        if not area:
            raise ValueError("Curso não encontrado para este perfil.")
        max_pos = conn.execute(
            "SELECT COALESCE(MAX(position), -1) FROM lessons WHERE profile_id = ? AND area_id = ?",
            (profile_id, area_id),
        ).fetchone()[0]

        v_src = data.get("video_source", "")
        v_chat = str(data.get("video_chat_id", ""))
        v_msg = data.get("video_message_id")
        p_src = data.get("pdf_source", "")
        p_chat = str(data.get("pdf_chat_id", ""))
        p_msg = data.get("pdf_message_id")

        # Restore any previously saved Telegram study progress automatically!
        mem = _fetch_progress_memory(
            conn,
            profile_id,
            video_chat_id=v_chat if v_src == "telegram" else "",
            video_message_id=v_msg if v_src == "telegram" else None,
            pdf_chat_id=p_chat if p_src == "telegram" else "",
            pdf_message_id=p_msg if p_src == "telegram" else None,
        )

        cur = conn.execute(
            """
            INSERT INTO lessons (
                profile_id, area_id, module_id, title, description, position,
                estimated_minutes, video_source, video_chat_id, video_message_id,
                video_path, video_mime, video_size, video_duration_sec,
                pdf_source, pdf_chat_id, pdf_message_id, pdf_path, pdf_title, pdf_mime, pdf_size,
                completed, video_position_sec, pdf_page, notes, last_studied_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                profile_id,
                area_id,
                module_id,
                data["title"].strip(),
                data.get("description", ""),
                int(data.get("position", max_pos + 1)),
                max(5, int(data.get("estimated_minutes", 30))),
                v_src,
                v_chat,
                v_msg,
                data.get("video_path", ""),
                data.get("video_mime", "video/mp4"),
                int(data.get("video_size", 0) or 0),
                int(data.get("video_duration_sec", 0) or 0),
                p_src,
                p_chat,
                p_msg,
                data.get("pdf_path", ""),
                data.get("pdf_title", ""),
                data.get("pdf_mime", ""),
                int(data.get("pdf_size", 0) or 0),
                int(mem["completed"]) if mem else 0,
                float(mem["video_position_sec"]) if mem else 0.0,
                int(mem["pdf_page"]) if mem else 1,
                mem["notes"] if mem else "",
                mem["last_studied_at"] if mem else None,
                utc_now(),
            ),
        )
        lesson_id = int(cur.lastrowid)
    return get_lesson(profile_id, lesson_id)  # type: ignore[return-value]


def update_lesson(profile_id: int, lesson_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
    allowed = {
        "area_id",
        "module_id",
        "title",
        "description",
        "position",
        "estimated_minutes",
        "video_source",
        "video_chat_id",
        "video_message_id",
        "video_path",
        "video_mime",
        "video_size",
        "video_duration_sec",
        "pdf_source",
        "pdf_chat_id",
        "pdf_message_id",
        "pdf_path",
        "pdf_title",
        "pdf_mime",
        "pdf_size",
        "completed",
        "video_position_sec",
        "pdf_page",
        "notes",
        "last_studied_at",
    }
    updates: dict[str, Any] = {}
    for k, v in data.items():
        if k not in allowed:
            continue
        if v is None and k not in {"module_id", "video_message_id", "pdf_message_id"}:
            continue
        updates[k] = v

    progress_touched = any(
        k in updates for k in ("completed", "video_position_sec", "pdf_page", "notes")
    )
    if progress_touched:
        updates.setdefault("last_studied_at", utc_now())

    just_completed = False
    with get_conn() as conn:
        prev_row = conn.execute(
            "SELECT completed FROM lessons WHERE id = ? AND profile_id = ?", (lesson_id, profile_id)
        ).fetchone()
        was_completed = int(prev_row["completed"]) if prev_row else 0

        if "completed" in updates and int(updates["completed"]) == 1 and not was_completed:
            updates["completed_at"] = utc_now()
            just_completed = True

        if updates:
            set_clause = ", ".join(f"{k} = ?" for k in updates)
            conn.execute(
                f"UPDATE lessons SET {set_clause} WHERE id = ? AND profile_id = ?",
                list(updates.values()) + [lesson_id, profile_id],
            )
            if "completed" in updates and int(updates["completed"]) == 1:
                conn.execute(
                    """
                    UPDATE schedule_items
                    SET status = 'concluida'
                    WHERE profile_id = ? AND lesson_id = ? AND item_type = 'aula'
                      AND status IN ('pendente', 'em_andamento')
                    """,
                    (profile_id, lesson_id),
                )
            if progress_touched:
                row = conn.execute(
                    "SELECT * FROM lessons WHERE id = ? AND profile_id = ?", (lesson_id, profile_id)
                ).fetchone()
                if row:
                    _snapshot_lesson_memory(conn, row)
                    if just_completed:
                        _create_spaced_reviews_for_lesson(conn, dict(row))
                        _create_daily_post_lesson_task(conn, dict(row))
                        _insert_xp_event(
                            conn,
                            profile_id,
                            "lesson",
                            25,
                            f"Aula concluída: {row['title'][:60]}",
                            ref_key=f"lesson_done:{lesson_id}",
                        )
    return get_lesson(profile_id, lesson_id)


def delete_lesson(profile_id: int, lesson_id: int, keep_progress_memory: bool = True) -> bool:
    with get_conn() as conn:
        if keep_progress_memory:
            row = conn.execute(
                "SELECT * FROM lessons WHERE id = ? AND profile_id = ?", (lesson_id, profile_id)
            ).fetchone()
            if row:
                _snapshot_lesson_memory(conn, row)
        cur = conn.execute("DELETE FROM lessons WHERE id = ? AND profile_id = ?", (lesson_id, profile_id))
        return cur.rowcount > 0


_STOP_WORDS = {
    "a", "o", "as", "os", "e", "de", "da", "do", "das", "dos", "em", "no", "na",
    "para", "por", "com", "um", "uma", "aula", "video", "pdf", "material", "slides",
    "slide", "apostila", "resumo", "lista", "tema", "parte",
}


def _normalize_text(text: str) -> str:
    """Normalizes Unicode (NFC/NFD), removes accents, document/video extensions, and punctuation."""
    s = unicodedata.normalize("NFKD", text or "")
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    s = re.sub(
        r"\.(mp4|mkv|webm|mov|avi|m4v|pdf|docx|doc|pptx|ppt|odp|odt|rtf|xlsx|xls|ods|csv|txt|md|epub|png|jpg|jpeg|webp|zip|rar|7z)$",
        "",
        s.strip(),
        flags=re.I,
    )
    s = re.sub(r"[^a-zA-Z0-9]+", " ", s).strip().lower()
    return s


def _extract_lesson_number_typed(text: str) -> tuple[int | None, bool]:
    """Returns (lesson_number, is_explicit_lesson_keyword)."""
    norm = _normalize_text(text)
    m = re.search(r"\b(?:aula|episodio|ep|licao|cap|capitulo)\s*0*(\d+)\b", norm)
    if m:
        return int(m.group(1)), True
    m2 = re.match(r"^0*(\d+)\b", norm)
    if m2:
        return int(m2.group(1)), False
    return None, False


def _extract_lesson_number(text: str) -> int | None:
    num, _ = _extract_lesson_number_typed(text)
    return num


def _meaningful_tokens(text: str) -> set[str]:
    norm = _normalize_text(text)
    return {t for t in norm.split() if len(t) > 1 and t not in _STOP_WORDS and not t.isdigit()}


def compute_media_match_score(
    title_a: str,
    title_b: str,
    msg_id_a: int | None = None,
    msg_id_b: int | None = None,
) -> float:
    """Returns similarity score in [0.0, 1.0] for pairing a video lesson with its companion PDF."""
    norm_a = _normalize_text(title_a)
    norm_b = _normalize_text(title_b)
    if not norm_a or not norm_b:
        return 0.0
    if norm_a == norm_b:
        return 1.0

    num_a, exp_a = _extract_lesson_number_typed(title_a)
    num_b, exp_b = _extract_lesson_number_typed(title_b)
    tokens_a = _meaningful_tokens(title_a)
    tokens_b = _meaningful_tokens(title_b)
    shared_tokens = tokens_a & tokens_b
    overlap = 0.0
    if tokens_a and tokens_b:
        overlap = len(shared_tokens) / min(len(tokens_a), len(tokens_b))

    # Guard against cross-module hijacking when two Telegram messages are far apart
    far_apart = (
        msg_id_a is not None
        and msg_id_b is not None
        and msg_id_a > 0
        and msg_id_b > 0
        and abs(int(msg_id_a) - int(msg_id_b)) > 40
    )

    if num_a is not None and num_b is not None:
        if num_a != num_b:
            return 0.0
        if exp_a and exp_b:
            # Both explicitly name "Aula N" (e.g. "AULA 2 - COMO LER..." vs "AULA 2_ COMO LER...pdf")
            if overlap >= 0.25 or (not far_apart and min(len(tokens_a), len(tokens_b)) <= 1):
                return 0.85 + (0.15 * overlap)
            return 0.0
        # At least one is only a bare leading number (e.g. "3) Período" vs "[ENEM] Guia - Aula 3"):
        # require real topic word overlap so sub-lessons never hijack unrelated module PDFs!
        if overlap >= 0.50 and len(shared_tokens) >= 1 and (not far_apart or overlap >= 0.70):
            return 0.82 + (0.18 * overlap)
        return 0.0

    ratio = SequenceMatcher(None, norm_a, norm_b).ratio()
    if overlap >= 0.65 and len(shared_tokens) >= 2:
        if far_apart and overlap < 0.75:
            return 0.0
        return max(0.80, 0.70 + 0.30 * overlap)
    if ratio >= 0.82 and (not far_apart or overlap >= 0.65):
        return ratio
    return 0.0


def _telegram_lesson_sort_key(lesson: dict[str, Any]) -> tuple[int, int, int]:
    """
    Preserves the exact top-to-bottom Telegram order (message_id ASC = Aula 1 at the top).
    Manual non-Telegram lessons keep their explicit (position, id) order.
    """
    v_msg = lesson.get("video_message_id")
    p_msg = lesson.get("pdf_message_id")
    msg_id = int(v_msg) if v_msg else (int(p_msg) if p_msg else None)
    if msg_id is not None and msg_id > 0:
        return (0, msg_id, int(lesson.get("id", 0)))
    return (1, int(lesson.get("position", 0)), int(lesson.get("id", 0)))


def auto_pair_course_pdfs(profile_id: int, course_id: int, reorder_naturally: bool = True) -> dict[str, Any]:
    """
    Finds standalone PDF lessons in a course and pairs them into their matching video lessons,
    preserving PDF title & progress, and keeps lessons in exact Telegram chronological order
    (Aula 1 at the top, never scrambling modules).
    """
    lessons = list_lessons(profile_id, area_id=course_id)
    video_only = [l for l in lessons if l.get("video_source") and not l.get("pdf_source")]
    pdf_only = [l for l in lessons if l.get("pdf_source") and not l.get("video_source")]

    paired_pairs: list[dict[str, Any]] = []
    used_videos: set[int] = set()

    # Pre-normalize titles once for O(1) exact-title lookup + O(N*window) proximity matching
    vid_norm_map: dict[int, str] = {v["id"]: _normalize_text(v.get("title", "")) for v in video_only}

    for pdf_l in pdf_only:
        best_vid = None
        best_score = 0.0
        p_msg = pdf_l.get("pdf_message_id")
        p_norm = _normalize_text(pdf_l.get("title", ""))
        for vid_l in video_only:
            if vid_l["id"] in used_videos:
                continue
            # Prefer matching inside the same module when modules are used
            if pdf_l.get("module_id") and vid_l.get("module_id") and pdf_l["module_id"] != vid_l["module_id"]:
                continue
            v_msg = vid_l.get("video_message_id")
            if p_msg is not None and v_msg is not None and abs(int(p_msg) - int(v_msg)) > 80:
                if p_norm != vid_norm_map.get(vid_l["id"], ""):
                    continue
            score = compute_media_match_score(
                vid_l["title"],
                pdf_l["title"],
                msg_id_a=v_msg,
                msg_id_b=p_msg,
            )
            if score > best_score:
                best_score = score
                best_vid = vid_l

        if best_vid is not None and best_score >= 0.78:
            used_videos.add(best_vid["id"])
            pdf_display_title = pdf_l.get("pdf_title") or pdf_l.get("title") or "Material em PDF"
            merged_notes = best_vid.get("notes", "")
            if pdf_l.get("notes") and pdf_l["notes"] not in merged_notes:
                merged_notes = (merged_notes + "\n\n" + pdf_l["notes"]).strip() if merged_notes else pdf_l["notes"]

            update_lesson(
                profile_id,
                best_vid["id"],
                {
                    "pdf_source": pdf_l["pdf_source"],
                    "pdf_chat_id": pdf_l.get("pdf_chat_id", ""),
                    "pdf_message_id": pdf_l.get("pdf_message_id"),
                    "pdf_path": pdf_l.get("pdf_path", ""),
                    "pdf_title": pdf_display_title,
                    "pdf_mime": pdf_l.get("pdf_mime", ""),
                    "pdf_size": int(pdf_l.get("pdf_size", 0) or 0),
                    "pdf_page": max(int(best_vid.get("pdf_page", 1) or 1), int(pdf_l.get("pdf_page", 1) or 1)),
                    "notes": merged_notes,
                },
            )
            # Re-point any schedule items referencing the standalone PDF lesson to the merged lesson
            with get_conn() as conn:
                conn.execute(
                    "UPDATE schedule_items SET lesson_id = ? WHERE profile_id = ? AND lesson_id = ?",
                    (best_vid["id"], profile_id, pdf_l["id"]),
                )
            delete_lesson(profile_id, pdf_l["id"], keep_progress_memory=True)
            paired_pairs.append(
                {
                    "video_lesson_id": best_vid["id"],
                    "video_title": best_vid["title"],
                    "pdf_title": pdf_display_title,
                    "score": round(best_score, 2),
                }
            )

    if reorder_naturally:
        remaining = list_lessons(profile_id, area_id=course_id)
        remaining.sort(key=_telegram_lesson_sort_key)
        with get_conn() as conn:
            for idx, l in enumerate(remaining):
                conn.execute(
                    "UPDATE lessons SET position = ? WHERE id = ? AND profile_id = ?",
                    (idx, l["id"], profile_id),
                )

    return {
        "course_id": course_id,
        "paired_count": len(paired_pairs),
        "pairs": paired_pairs,
    }


def repair_course_telegram_order(profile_id: int, course_id: int) -> dict[str, Any]:
    """
    Repairs an existing Telegram course:
    1) Detaches any wrongly-paired cross-module PDFs back into their own lesson rows at their true message_id
       (without losing any study progress);
    2) Re-runs strict PDF pairing;
    3) Re-indexes all lessons strictly in Telegram chronological order (message_id ASC = top-to-bottom).
    """
    lessons = list_lessons(profile_id, area_id=course_id)
    unpaired_count = 0

    for l in lessons:
        if not (l.get("video_source") == "telegram" and l.get("pdf_source") == "telegram"):
            continue
        pdf_title = (l.get("pdf_title") or "").strip()
        if not pdf_title:
            continue
        v_msg = l.get("video_message_id")
        p_msg = l.get("pdf_message_id")
        distance_too_far = bool(v_msg and p_msg and abs(int(v_msg) - int(p_msg)) > 25)
        score = compute_media_match_score(
            l.get("title", ""),
            pdf_title,
            msg_id_a=v_msg,
            msg_id_b=p_msg,
        )
        if distance_too_far or score < 0.78:
            # Detach wrongly-paired PDF back into its own standalone lesson at its true Telegram position
            create_lesson(
                profile_id,
                {
                    "area_id": course_id,
                    "module_id": l.get("module_id"),
                    "title": pdf_title or f"Material #{p_msg}",
                    "estimated_minutes": 25,
                    "pdf_source": "telegram",
                    "pdf_chat_id": l.get("pdf_chat_id", ""),
                    "pdf_message_id": p_msg,
                    "pdf_title": pdf_title,
                    "pdf_mime": l.get("pdf_mime", ""),
                    "pdf_size": int(l.get("pdf_size", 0) or 0),
                    "pdf_page": int(l.get("pdf_page", 1) or 1),
                },
            )
            update_lesson(
                profile_id,
                l["id"],
                {
                    "pdf_source": "",
                    "pdf_chat_id": "",
                    "pdf_message_id": None,
                    "pdf_path": "",
                    "pdf_title": "",
                    "pdf_mime": "",
                    "pdf_size": 0,
                    "pdf_page": 1,
                },
            )
            unpaired_count += 1

    pair_res = auto_pair_course_pdfs(profile_id, course_id, reorder_naturally=True)
    return {
        "course_id": course_id,
        "unpaired_count": unpaired_count,
        "paired_count": pair_res["paired_count"],
    }


def list_imported_telegram_refs(profile_id: int) -> dict[str, Any]:
    """Returns currently imported Telegram courses & message keys plus saved-progress counts."""
    with get_conn() as conn:
        course_rows = conn.execute(
            """
            SELECT a.id, a.name, a.telegram_chat_id, a.telegram_topic_id,
                   a.telegram_chat_name, a.telegram_topic_name, a.last_synced_at,
                   (SELECT COUNT(*) FROM lessons l WHERE l.area_id = a.id) AS lessons_count,
                   (SELECT COUNT(*) FROM lessons l WHERE l.area_id = a.id AND l.completed = 1) AS completed_count
            FROM areas a
            WHERE a.profile_id = ? AND a.telegram_chat_id != ''
            """,
            (profile_id,),
        ).fetchall()

        lesson_rows = conn.execute(
            """
            SELECT id, area_id, video_chat_id, video_message_id, pdf_chat_id, pdf_message_id
            FROM lessons
            WHERE profile_id = ? AND (video_source = 'telegram' OR pdf_source = 'telegram')
            """,
            (profile_id,),
        ).fetchall()

        mem_rows = conn.execute(
            """
            SELECT chat_id, message_id, completed, video_position_sec, pdf_page
            FROM telegram_progress_memory
            WHERE profile_id = ?
            """,
            (profile_id,),
        ).fetchall()

    imported_messages: dict[str, int] = {}
    for l in lesson_rows:
        if l["video_chat_id"] and l["video_message_id"]:
            imported_messages[f"{l['video_chat_id']}:{l['video_message_id']}"] = l["id"]
        if l["pdf_chat_id"] and l["pdf_message_id"]:
            imported_messages[f"{l['pdf_chat_id']}:{l['pdf_message_id']}"] = l["id"]

    progress_memory: dict[str, dict[str, Any]] = {}
    for m in mem_rows:
        progress_memory[f"{m['chat_id']}:{m['message_id']}"] = {
            "completed": bool(m["completed"]),
            "video_position_sec": m["video_position_sec"],
            "pdf_page": m["pdf_page"],
        }

    return {
        "courses": [dict(r) for r in course_rows],
        "imported_messages": imported_messages,
        "progress_memory": progress_memory,
    }


def import_telegram_items_into_course(
    profile_id: int,
    course_id: int,
    items: list[dict[str, Any]],
    module_id: int | None = None,
    pair_video_pdf: bool = True,
) -> dict[str, Any]:
    """
    Imports Telegram media items into a course without duplicating existing (chat_id, message_id),
    smartly pairing matching video + PDF files into one split-screen lesson (with PDF attached
    to the video description), and automatically restoring previously saved progress.
    """
    existing_lessons = list_lessons(profile_id, area_id=course_id)
    existing_msg_keys: set[tuple[str, int]] = set()
    candidate_lessons: list[dict[str, Any]] = list(existing_lessons)

    for l in existing_lessons:
        if l.get("video_source") == "telegram" and l.get("video_chat_id") and l.get("video_message_id"):
            existing_msg_keys.add((str(l["video_chat_id"]), int(l["video_message_id"])))
        if l.get("pdf_source") == "telegram" and l.get("pdf_chat_id") and l.get("pdf_message_id"):
            existing_msg_keys.add((str(l["pdf_chat_id"]), int(l["pdf_message_id"])))

    created_count = 0
    paired_count = 0
    skipped_duplicates = 0
    restored_progress_count = 0
    result_lessons: list[dict[str, Any]] = []

    # Process videos first (chronologically), then PDFs so PDFs pair cleanly onto their videos
    ordered = sorted(
        items,
        key=lambda x: (0 if x.get("media_kind", "video") == "video" else 1, int(x.get("message_id", 0))),
    )

    for item in ordered:
        chat_id = str(item["chat_id"])
        msg_id = int(item["message_id"])
        key = (chat_id, msg_id)

        if key in existing_msg_keys:
            skipped_duplicates += 1
            continue

        media_kind = item.get("media_kind", "video")
        title = (item.get("title") or item.get("filename") or f"Aula #{msg_id}").strip()
        raw_filename = (item.get("filename") or title).strip()

        target_lesson = None
        if item.get("pair_with_lesson_id"):
            target_lesson = get_lesson(profile_id, int(item["pair_with_lesson_id"]))
        elif pair_video_pdf:
            best_score = 0.0
            norm_title = _normalize_text(title)
            norm_fname = _normalize_text(raw_filename)
            for cand in candidate_lessons:
                if cand.get("module_id") != module_id:
                    continue
                if media_kind == "pdf" and cand.get("pdf_source"):
                    continue
                if media_kind == "video" and cand.get("video_source"):
                    continue
                cand_msg_id = (
                    cand.get("video_message_id")
                    if media_kind in ("pdf", "material", "doc", "slide")
                    else cand.get("pdf_message_id")
                )
                if cand_msg_id is not None and abs(int(cand_msg_id) - msg_id) > 80:
                    c_norm = cand.get("_norm_title")
                    if c_norm is None:
                        c_norm = _normalize_text(cand.get("title", ""))
                        cand["_norm_title"] = c_norm
                    if c_norm != norm_title and c_norm != norm_fname:
                        continue
                score = max(
                    compute_media_match_score(cand.get("title", ""), title, msg_id_a=cand_msg_id, msg_id_b=msg_id),
                    compute_media_match_score(cand.get("title", ""), raw_filename, msg_id_a=cand_msg_id, msg_id_b=msg_id),
                )
                if score > best_score:
                    best_score = score
                    target_lesson = cand
            if best_score < 0.78:
                target_lesson = None

        if target_lesson:
            upd_data: dict[str, Any] = {}
            if media_kind in ("pdf", "material", "doc", "slide"):
                upd_data.update(
                    {
                        "pdf_source": "telegram",
                        "pdf_chat_id": chat_id,
                        "pdf_message_id": msg_id,
                        "pdf_title": raw_filename,
                        "pdf_mime": item.get("mime_type") or "",
                        "pdf_size": int(item.get("file_size", 0) or 0),
                    }
                )
            else:
                upd_data.update(
                    {
                        "title": title,
                        "video_source": "telegram",
                        "video_chat_id": chat_id,
                        "video_message_id": msg_id,
                        "video_mime": item.get("mime_type") or "video/mp4",
                        "video_size": int(item.get("file_size", 0) or 0),
                        "video_duration_sec": int(item.get("duration_sec", 0) or 0),
                        "estimated_minutes": max(5, int(item.get("estimated_minutes", 30) or 30)),
                    }
                )
            updated = update_lesson(profile_id, target_lesson["id"], upd_data)
            if updated:
                existing_msg_keys.add(key)
                candidate_lessons = [updated if c["id"] == updated["id"] else c for c in candidate_lessons]
                paired_count += 1
                result_lessons.append(updated)
            continue

        lesson_payload: dict[str, Any] = {
            "area_id": course_id,
            "module_id": module_id,
            "title": title,
            "estimated_minutes": max(5, int(item.get("estimated_minutes", 30) or 30)),
        }
        if media_kind in ("pdf", "material", "doc", "slide"):
            lesson_payload.update(
                {
                    "pdf_source": "telegram",
                    "pdf_chat_id": chat_id,
                    "pdf_message_id": msg_id,
                    "pdf_title": raw_filename,
                    "pdf_mime": item.get("mime_type") or "",
                    "pdf_size": int(item.get("file_size", 0) or 0),
                }
            )
        else:
            lesson_payload.update(
                {
                    "video_source": "telegram",
                    "video_chat_id": chat_id,
                    "video_message_id": msg_id,
                    "video_mime": item.get("mime_type") or "video/mp4",
                    "video_size": int(item.get("file_size", 0) or 0),
                    "video_duration_sec": int(item.get("duration_sec", 0) or 0),
                }
            )

        created = create_lesson(profile_id, lesson_payload)
        existing_msg_keys.add(key)
        candidate_lessons.append(created)
        created_count += 1
        if (
            created.get("completed")
            or (created.get("video_position_sec") or 0) > 0
            or (created.get("pdf_page") or 1) > 1
            or (created.get("notes") or "").strip()
        ):
            restored_progress_count += 1
        result_lessons.append(created)

    if pair_video_pdf:
        pair_res = auto_pair_course_pdfs(profile_id, course_id, reorder_naturally=True)
        paired_count += pair_res["paired_count"]
    else:
        # Even without video/PDF pairing, preserve exact Telegram chronological order (Aula 1 at top)
        remaining = list_lessons(profile_id, area_id=course_id)
        remaining.sort(key=_telegram_lesson_sort_key)
        with get_conn() as conn:
            for idx, l in enumerate(remaining):
                conn.execute(
                    "UPDATE lessons SET position = ? WHERE id = ? AND profile_id = ?",
                    (idx, l["id"], profile_id),
                )

    update_area(profile_id, course_id, {"last_synced_at": utc_now()})

    return {
        "course_id": course_id,
        "imported_count": created_count + paired_count,
        "created_count": created_count,
        "paired_count": paired_count,
        "skipped_duplicates": skipped_duplicates,
        "restored_progress_count": restored_progress_count,
        "lessons": result_lessons,
    }


# ---------------------------------------------------------------------------
# Schedule
# ---------------------------------------------------------------------------


def list_schedule(
    profile_id: int,
    start_date: str | None = None,
    end_date: str | None = None,
    area_id: int | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    query = """
        SELECT s.*, a.name AS area_name, a.name AS course_name,
               a.color AS area_color, a.color AS course_color,
               a.icon AS area_icon, a.source_type AS course_source_type,
               l.title AS lesson_title, l.completed AS lesson_completed,
               l.video_source, l.pdf_source
        FROM schedule_items s
        JOIN areas a ON a.id = s.area_id
        LEFT JOIN lessons l ON l.id = s.lesson_id
        WHERE s.profile_id = ?
    """
    params: list[Any] = [profile_id]
    if start_date:
        query += " AND s.scheduled_date >= ?"
        params.append(start_date)
    if end_date:
        query += " AND s.scheduled_date <= ?"
        params.append(end_date)
    if area_id is not None:
        query += " AND s.area_id = ?"
        params.append(area_id)
    if status:
        query += " AND s.status = ?"
        params.append(status)
    query += " ORDER BY s.scheduled_date ASC, s.position ASC, s.id ASC"
    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
    return rows_to_dicts(rows)


def create_schedule_item(profile_id: int, data: dict[str, Any]) -> dict[str, Any]:
    area_id = int(data["area_id"])
    lesson_id = data.get("lesson_id")
    if lesson_id is not None:
        lesson_id = int(lesson_id)
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO schedule_items (
                profile_id, area_id, lesson_id, title, scheduled_date,
                planned_minutes, item_type, status, notes, position, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                profile_id,
                area_id,
                lesson_id,
                data["title"].strip(),
                data["scheduled_date"],
                max(5, int(data.get("planned_minutes", 30))),
                data.get("item_type", "aula"),
                data.get("status", "pendente"),
                data.get("notes", ""),
                int(data.get("position", 0)),
                utc_now(),
            ),
        )
        item_id = int(cur.lastrowid)
        row = conn.execute(
            """
            SELECT s.*, a.name AS area_name, a.name AS course_name,
                   a.color AS area_color, a.color AS course_color,
                   a.icon AS area_icon,
                   l.title AS lesson_title, l.completed AS lesson_completed
            FROM schedule_items s
            JOIN areas a ON a.id = s.area_id
            LEFT JOIN lessons l ON l.id = s.lesson_id
            WHERE s.id = ?
            """,
            (item_id,),
        ).fetchone()
    return dict(row)


def update_schedule_item(
    profile_id: int, item_id: int, data: dict[str, Any]
) -> dict[str, Any] | None:
    allowed = {
        "area_id",
        "lesson_id",
        "title",
        "scheduled_date",
        "planned_minutes",
        "item_type",
        "status",
        "notes",
        "position",
    }
    updates = {k: v for k, v in data.items() if k in allowed and v is not None}
    with get_conn() as conn:
        if updates:
            set_clause = ", ".join(f"{k} = ?" for k in updates)
            conn.execute(
                f"UPDATE schedule_items SET {set_clause} WHERE id = ? AND profile_id = ?",
                list(updates.values()) + [item_id, profile_id],
            )
            if updates.get("status") == "concluida":
                row_check = conn.execute(
                    "SELECT lesson_id FROM schedule_items WHERE id = ? AND profile_id = ?",
                    (item_id, profile_id),
                ).fetchone()
                if row_check and row_check["lesson_id"]:
                    conn.execute(
                        "UPDATE lessons SET completed = 1, last_studied_at = ? WHERE id = ? AND profile_id = ?",
                        (utc_now(), row_check["lesson_id"], profile_id),
                    )
                    lesson_row = conn.execute(
                        "SELECT * FROM lessons WHERE id = ? AND profile_id = ?",
                        (row_check["lesson_id"], profile_id),
                    ).fetchone()
                    if lesson_row:
                        _snapshot_lesson_memory(conn, lesson_row)
        row = conn.execute(
            """
            SELECT s.*, a.name AS area_name, a.name AS course_name,
                   a.color AS area_color, a.color AS course_color,
                   a.icon AS area_icon,
                   l.title AS lesson_title, l.completed AS lesson_completed
            FROM schedule_items s
            JOIN areas a ON a.id = s.area_id
            LEFT JOIN lessons l ON l.id = s.lesson_id
            WHERE s.id = ? AND s.profile_id = ?
            """,
            (item_id, profile_id),
        ).fetchone()
    return row_to_dict(row)


def delete_schedule_item(profile_id: int, item_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM schedule_items WHERE id = ? AND profile_id = ?", (item_id, profile_id)
        )
        return cur.rowcount > 0


def clear_pending_schedule(
    profile_id: int, area_id: int | None = None, from_date: str | None = None
) -> int:
    query = "DELETE FROM schedule_items WHERE profile_id = ? AND status IN ('pendente', 'em_andamento')"
    params: list[Any] = [profile_id]
    if area_id is not None:
        query += " AND area_id = ?"
        params.append(area_id)
    if from_date:
        query += " AND scheduled_date >= ?"
        params.append(from_date)
    with get_conn() as conn:
        cur = conn.execute(query, params)
        return cur.rowcount


# ---------------------------------------------------------------------------
# Chat history
# ---------------------------------------------------------------------------


def list_chat_messages(
    profile_id: int, lesson_id: int | None = None, limit: int = 50
) -> list[dict[str, Any]]:
    with get_conn() as conn:
        if lesson_id is not None:
            rows = conn.execute(
                """
                SELECT * FROM chat_messages
                WHERE profile_id = ? AND (lesson_id = ? OR lesson_id IS NULL)
                ORDER BY id DESC LIMIT ?
                """,
                (profile_id, lesson_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT * FROM chat_messages
                WHERE profile_id = ?
                ORDER BY id DESC LIMIT ?
                """,
                (profile_id, limit),
            ).fetchall()
    items = []
    for r in reversed(rows):
        d = dict(r)
        try:
            d["actions"] = json.loads(d.pop("actions_json", "[]"))
        except json.JSONDecodeError:
            d["actions"] = []
        items.append(d)
    return items


def add_chat_message(
    profile_id: int,
    role: str,
    content: str,
    lesson_id: int | None = None,
    actions: list[dict[str, Any]] | None = None,
    interaction_id: str = "",
) -> dict[str, Any]:
    now = utc_now()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO chat_messages (profile_id, lesson_id, role, content, actions_json, interaction_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                profile_id,
                lesson_id,
                role,
                content,
                json.dumps(actions or [], ensure_ascii=False),
                interaction_id,
                now,
            ),
        )
        msg_id = int(cur.lastrowid)
    return {
        "id": msg_id,
        "profile_id": profile_id,
        "lesson_id": lesson_id,
        "role": role,
        "content": content,
        "actions": actions or [],
        "interaction_id": interaction_id,
        "created_at": now,
    }


def clear_chat_messages(profile_id: int) -> int:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM chat_messages WHERE profile_id = ?", (profile_id,))
        return cur.rowcount


def get_last_interaction_id(profile_id: int) -> str:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT interaction_id FROM chat_messages
            WHERE profile_id = ? AND interaction_id != ''
            ORDER BY id DESC LIMIT 1
            """,
            (profile_id,),
        ).fetchone()
    return row["interaction_id"] if row else ""


# ---------------------------------------------------------------------------
# Sample Data Helper (opt-in for quick testing)
# ---------------------------------------------------------------------------


def seed_demo_data(profile_id: int) -> dict[str, Any]:
    """Creates sample courses, modules, lessons and schedule for immediate testing."""
    today = datetime.now().date()

    c1 = create_area(
        profile_id,
        {
            "name": "Clínica Médica — Cardiologia",
            "description": "Curso exemplo demonstrando módulos, aulas e cronograma.",
            "color": "#10b981",
            "icon": "heart",
            "weekly_goal_min": 240,
            "priority": 3,
            "source_type": "manual",
        },
    )
    c2 = create_area(
        profile_id,
        {
            "name": "Cirurgia Geral — Trauma",
            "description": "Revisão estruturada com aulas e blocos de prática.",
            "color": "#2563eb",
            "icon": "book",
            "weekly_goal_min": 150,
            "priority": 2,
            "source_type": "manual",
        },
    )

    m1 = create_module(profile_id, {"area_id": c1["id"], "title": "Módulo 1 — Fundamentos"})
    m2 = create_module(profile_id, {"area_id": c1["id"], "title": "Módulo 2 — Casos Clínicos"})
    m3 = create_module(profile_id, {"area_id": c2["id"], "title": "Módulo 1 — ATLS"})

    l1 = create_lesson(
        profile_id,
        {
            "area_id": c1["id"],
            "module_id": m1["id"],
            "title": "Aula 01 — Eletrocardiograma na prática",
            "description": "Interpretação sistemática e principais alterações.",
            "estimated_minutes": 35,
        },
    )
    l2 = create_lesson(
        profile_id,
        {
            "area_id": c1["id"],
            "module_id": m1["id"],
            "title": "Aula 02 — Insuficiência Cardíaca",
            "description": "Classificação, diagnóstico e manejo atualizado.",
            "estimated_minutes": 45,
        },
    )
    l3 = create_lesson(
        profile_id,
        {
            "area_id": c1["id"],
            "module_id": m2["id"],
            "title": "Aula 03 — Síndromes Coronarianas Agudas",
            "description": "Condutas imediatas na sala de emergência.",
            "estimated_minutes": 40,
        },
    )
    l4 = create_lesson(
        profile_id,
        {
            "area_id": c2["id"],
            "module_id": m3["id"],
            "title": "Aula 01 — Avaliação Inicial do Politraumatizado",
            "description": "ABCDE do trauma passo a passo.",
            "estimated_minutes": 30,
        },
    )
    l5 = create_lesson(
        profile_id,
        {
            "area_id": c2["id"],
            "module_id": m3["id"],
            "title": "Aula 02 — Choque Hemorrágico e Reposição",
            "description": "Classificação e protocolos de reposição volêmica.",
            "estimated_minutes": 25,
        },
    )

    create_schedule_item(
        profile_id,
        {
            "area_id": c1["id"],
            "lesson_id": l1["id"],
            "title": l1["title"],
            "scheduled_date": today.isoformat(),
            "planned_minutes": 35,
            "item_type": "aula",
        },
    )
    create_schedule_item(
        profile_id,
        {
            "area_id": c2["id"],
            "lesson_id": l4["id"],
            "title": l4["title"],
            "scheduled_date": today.isoformat(),
            "planned_minutes": 30,
            "item_type": "aula",
        },
    )
    create_schedule_item(
        profile_id,
        {
            "area_id": c1["id"],
            "lesson_id": l2["id"],
            "title": l2["title"],
            "scheduled_date": (today + timedelta(days=1)).isoformat(),
            "planned_minutes": 45,
            "item_type": "aula",
        },
    )
    create_schedule_item(
        profile_id,
        {
            "area_id": c1["id"],
            "lesson_id": l3["id"],
            "title": l3["title"],
            "scheduled_date": (today + timedelta(days=2)).isoformat(),
            "planned_minutes": 40,
            "item_type": "aula",
        },
    )
    create_schedule_item(
        profile_id,
        {
            "area_id": c2["id"],
            "lesson_id": l5["id"],
            "title": l5["title"],
            "scheduled_date": (today + timedelta(days=2)).isoformat(),
            "planned_minutes": 25,
            "item_type": "revisao",
        },
    )

    return {"courses": [c1, c2], "areas": [c1, c2], "lessons_created": 5}


# ---------------------------------------------------------------------------
# Ebbinghaus Spaced Repetition Reviews & Post-Lesson Daily Practice Tasks
# ---------------------------------------------------------------------------

EBBINGHAUS_STAGES = [
    ("horas", 1, 0, "Horas depois (hoje)"),
    ("24h", 2, 1, "24 horas depois"),
    ("1_semana", 3, 7, "1 semana depois"),
    ("1_mes", 4, 30, "1 mês depois"),
]


def _create_spaced_reviews_for_lesson(conn: sqlite3.Connection, lesson: dict[str, Any]) -> None:
    """Seeds the 4 Ebbinghaus spaced repetition checkpoints when a lesson is completed."""
    base_date = datetime.now().date()
    now_iso = utc_now()
    has_pdf = 1 if lesson.get("pdf_source") else 0
    for stage, order, delta_days, _label in EBBINGHAUS_STAGES:
        due = (base_date + timedelta(days=delta_days)).isoformat()
        conn.execute(
            """
            INSERT OR IGNORE INTO spaced_reviews (
                profile_id, course_id, lesson_id, stage, stage_order,
                due_date, status, has_pdf, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'pendente', ?, ?)
            """,
            (
                lesson["profile_id"],
                lesson["area_id"],
                lesson["id"],
                stage,
                order,
                due,
                has_pdf,
                now_iso,
            ),
        )


def _create_daily_post_lesson_task(conn: sqlite3.Connection, lesson: dict[str, Any]) -> None:
    """
    After a lesson is completed, automatically adds a daily follow-up task for today:
    - Recognizes if the lesson has a PDF -> adds PDF study + questions task
    - Otherwise -> adds active review + questions task on today's studied topic
    """
    today_str = datetime.now().date().isoformat()
    exists = conn.execute(
        """
        SELECT id FROM schedule_items
        WHERE profile_id = ? AND lesson_id = ? AND scheduled_date = ? AND item_type = 'exercicio'
        LIMIT 1
        """,
        (lesson["profile_id"], lesson["id"], today_str),
    ).fetchone()
    if exists:
        return

    has_pdf = bool(lesson.get("pdf_source"))
    pdf_name = lesson.get("pdf_title") or ""
    if has_pdf:
        title = f"Estudar PDF e fazer questões — {lesson['title']}"
        notes = (
            f"PDF detectado ({pdf_name}): faça leitura ativa/marcações no PDF e resolva questões de fixação hoje."
            if pdf_name
            else "PDF da aula detectado: revise o material e resolva questões de fixação hoje."
        )
        planned_min = 35
    else:
        title = f"Revisão ativa e questões — {lesson['title']}"
        notes = "Aula concluída hoje: consolide o aprendizado com revisão rápida e questões sobre o tema."
        planned_min = 25

    conn.execute(
        """
        INSERT INTO schedule_items (
            profile_id, area_id, lesson_id, title, scheduled_date,
            planned_minutes, item_type, status, notes, position, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, 'exercicio', 'pendente', ?, 90, ?)
        """,
        (
            lesson["profile_id"],
            lesson["area_id"],
            lesson["id"],
            title[:235],
            today_str,
            planned_min,
            notes,
            utc_now(),
        ),
    )


def list_spaced_reviews(
    profile_id: int, status: str | None = None, stage: str | None = None
) -> dict[str, Any]:
    today_str = datetime.now().date().isoformat()
    query = """
        SELECT r.*, a.name AS course_name, a.color AS course_color,
               l.title AS lesson_title, l.pdf_source, l.pdf_title, l.video_source,
               l.completed_at AS lesson_completed_at,
               (SELECT COUNT(*) FROM flashcards f WHERE f.profile_id = r.profile_id AND f.lesson_id = r.lesson_id) AS flashcards_count
        FROM spaced_reviews r
        JOIN areas a ON a.id = r.course_id
        JOIN lessons l ON l.id = r.lesson_id
        WHERE r.profile_id = ?
    """
    params: list[Any] = [profile_id]
    if status:
        query += " AND r.status = ?"
        params.append(status)
    if stage:
        query += " AND r.stage = ?"
        params.append(stage)
    query += " ORDER BY CASE WHEN r.status = 'pendente' THEN 0 ELSE 1 END, r.due_date ASC, r.stage_order ASC"

    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
    items = rows_to_dicts(rows)

    stage_labels = {s: lbl for s, _o, _d, lbl in EBBINGHAUS_STAGES}
    for it in items:
        it["stage_label"] = stage_labels.get(it["stage"], it["stage"])
        it["is_overdue"] = it["status"] == "pendente" and it["due_date"] < today_str
        it["is_due_today"] = it["status"] == "pendente" and it["due_date"] == today_str

    pending = [i for i in items if i["status"] == "pendente"]
    sim_errors = list_simulado_error_reviews(profile_id, status=status)
    sim_errors_pending = [e for e in sim_errors if e["status"] == "pendente"]
    sim_errors_due = sum(1 for e in sim_errors_pending if e["due_date"] <= today_str)
    q_errors = list_question_error_reviews(profile_id, status=status, stage=stage)
    q_errors_pending = [q for q in q_errors if q["status"] == "pendente"]
    q_errors_due = sum(1 for q in q_errors_pending if q["due_date"] <= today_str)
    lesson_due_now = sum(1 for i in pending if i["due_date"] <= today_str)
    flashcards = list_flashcards(profile_id)
    flashcards_due = sum(1 for f in flashcards if f["due_date"] <= today_str)

    summary = {
        "today": today_str,
        "due_now": lesson_due_now + sim_errors_due + q_errors_due + flashcards_due,
        "lesson_due_now": lesson_due_now,
        "overdue": sum(1 for i in pending if i["due_date"] < today_str) + sum(1 for q in q_errors_pending if q["due_date"] < today_str),
        "due_today": sum(1 for i in pending if i["due_date"] == today_str) + sum(1 for q in q_errors_pending if q["due_date"] == today_str),
        "upcoming": sum(1 for i in pending if i["due_date"] > today_str) + sum(1 for q in q_errors_pending if q["due_date"] > today_str),
        "completed": sum(1 for i in items if i["status"] == "concluida") + sum(1 for q in q_errors if q["status"] == "concluida"),
        "by_stage": {
            s: sum(1 for i in pending if i["stage"] == s) + sum(1 for q in q_errors_pending if q["stage"] == s)
            for s, _o, _d, _l in EBBINGHAUS_STAGES
        },
        "question_errors_total": len(q_errors_pending),
        "question_errors_due": q_errors_due,
        "question_errors_mastered": sum(1 for q in q_errors if q["status"] == "concluida"),
        "simulado_errors_total": len(sim_errors_pending),
        "simulado_errors_due": sim_errors_due,
        "simulado_errors_completed": sum(1 for e in sim_errors if e["status"] == "concluida"),
        "flashcards_total": len(flashcards),
        "flashcards_due": flashcards_due,
    }
    return {
        "summary": summary,
        "items": items,
        "question_errors": q_errors,
        "simulado_errors": sim_errors,
        "flashcards": flashcards,
    }


def complete_spaced_review(
    profile_id: int, review_id: int, rating: str = "medio"
) -> dict[str, Any] | None:
    now_iso = utc_now()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM spaced_reviews WHERE id = ? AND profile_id = ?", (review_id, profile_id)
        ).fetchone()
        if not row:
            return None
        d = dict(row)
        if rating == "dificil":
            # Reset due_date to tomorrow (+1 day) so Ebbinghaus retention gets reinforced
            tomorrow = (datetime.now().date() + timedelta(days=1)).isoformat()
            conn.execute(
                """
                UPDATE spaced_reviews
                SET due_date = ?, retention_rating = 'dificil', status = 'pendente'
                WHERE id = ? AND profile_id = ?
                """,
                (tomorrow, review_id, profile_id),
            )
        else:
            conn.execute(
                """
                UPDATE spaced_reviews
                SET status = 'concluida', retention_rating = ?, completed_at = ?
                WHERE id = ? AND profile_id = ?
                """,
                (rating, now_iso, review_id, profile_id),
            )
        updated = conn.execute(
            "SELECT * FROM spaced_reviews WHERE id = ?", (review_id,)
        ).fetchone()
    return row_to_dict(updated)


# ---------------------------------------------------------------------------
# Course Schedule Detection
# ---------------------------------------------------------------------------


def detect_course_schedule_info(profile_id: int, course_id: int) -> dict[str, Any]:
    """Analyzes an imported course's size, PDFs, and whether it contains an embedded schedule file."""
    course = get_course(profile_id, course_id)
    if not course:
        return {"found": False}
    lessons = list_lessons(profile_id, area_id=course_id)
    pending = [l for l in lessons if not l["completed"]]
    total_min = sum(int(l.get("estimated_minutes") or 30) for l in pending)
    pdf_count = sum(1 for l in lessons if l.get("pdf_source"))

    schedule_keywords = ("cronograma", "planejamento", "calendario", "roteiro", "guia de estudo", "grade")
    detected_files = []
    for l in lessons:
        norm = _normalize_text(f"{l.get('title', '')} {l.get('pdf_title', '')}")
        if any(k in norm for k in schedule_keywords):
            detected_files.append({"lesson_id": l["id"], "title": l["title"]})

    return {
        "found": True,
        "course_id": course_id,
        "course_name": course["name"],
        "lessons_total": len(lessons),
        "lessons_pending": len(pending),
        "pdf_count": pdf_count,
        "pending_minutes": total_min,
        "pending_hours": round(total_min / 60.0, 1),
        "has_schedule_document": len(detected_files) > 0,
        "schedule_documents": detected_files,
    }


# ---------------------------------------------------------------------------
# PDF Annotations (Freehand drawing, highlighter, text notes per page)
# ---------------------------------------------------------------------------


def get_pdf_annotations(
    profile_id: int, source_kind: str, source_id: int, page_num: int | None = None
) -> dict[str, Any]:
    with get_conn() as conn:
        if page_num is not None:
            row = conn.execute(
                """
                SELECT page_num, strokes_json FROM pdf_annotations
                WHERE profile_id = ? AND source_kind = ? AND source_id = ? AND page_num = ?
                """,
                (profile_id, source_kind, source_id, page_num),
            ).fetchone()
            strokes = json.loads(row["strokes_json"]) if row else []
            return {"page_num": page_num, "strokes": strokes}

        rows = conn.execute(
            """
            SELECT page_num, strokes_json FROM pdf_annotations
            WHERE profile_id = ? AND source_kind = ? AND source_id = ?
            ORDER BY page_num ASC
            """,
            (profile_id, source_kind, source_id),
        ).fetchall()
    pages: dict[str, list[Any]] = {}
    for r in rows:
        try:
            pages[str(r["page_num"])] = json.loads(r["strokes_json"])
        except json.JSONDecodeError:
            pages[str(r["page_num"])] = []
    return {"pages": pages}


def save_pdf_page_annotation(
    profile_id: int, source_kind: str, source_id: int, page_num: int, strokes: list[dict[str, Any]]
) -> dict[str, Any]:
    payload = json.dumps(strokes, ensure_ascii=False)
    now_iso = utc_now()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO pdf_annotations (profile_id, source_kind, source_id, page_num, strokes_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(profile_id, source_kind, source_id, page_num) DO UPDATE SET
                strokes_json = excluded.strokes_json,
                updated_at = excluded.updated_at
            """,
            (profile_id, source_kind, source_id, int(page_num), payload, now_iso),
        )
    return {"saved": True, "page_num": int(page_num), "count": len(strokes)}


# ---------------------------------------------------------------------------
# Simulados & Exam Time Memory (ENEM, FUVEST, UECE, Militar, Custom)
# ---------------------------------------------------------------------------

EXAM_PRESETS: list[dict[str, Any]] = [
    # ENEM
    {"exam_type": "ENEM — Dia 1 (Ling. + Hum. + Redação)", "exam_category": "enem", "duration_minutes": 330, "total_questions": 90, "keywords": ["enem dia 1", "enem 1", "linguagens", "humanas", "enem"]},
    {"exam_type": "ENEM — Dia 2 (Natureza + Matemática)", "exam_category": "enem", "duration_minutes": 300, "total_questions": 90, "keywords": ["enem dia 2", "enem 2", "natureza", "matematica"]},
    {"exam_type": "ENEM — Simulado Completo (Dia 1 + Dia 2)", "exam_category": "enem", "duration_minutes": 630, "total_questions": 180, "keywords": ["enem completo", "180"]},
    # Vestibulares Tradicionais do Brasil
    {"exam_type": "FUVEST (USP) — 1ª Fase", "exam_category": "vestibular", "duration_minutes": 300, "total_questions": 90, "keywords": ["fuvest", "usp"]},
    {"exam_type": "FUVEST (USP) — 2ª Fase (Dia 1 / Dia 2)", "exam_category": "vestibular", "duration_minutes": 240, "total_questions": 12, "keywords": ["fuvest 2", "fuvest segunda"]},
    {"exam_type": "UNICAMP — 1ª Fase", "exam_category": "vestibular", "duration_minutes": 300, "total_questions": 72, "keywords": ["unicamp", "comvest"]},
    {"exam_type": "UNICAMP — 2ª Fase (Dia 1 / Dia 2)", "exam_category": "vestibular", "duration_minutes": 300, "total_questions": 20, "keywords": ["unicamp 2", "unicamp segunda"]},
    {"exam_type": "UNESP — 1ª Fase", "exam_category": "vestibular", "duration_minutes": 300, "total_questions": 90, "keywords": ["unesp", "vunesp"]},
    {"exam_type": "UNESP — 2ª Fase", "exam_category": "vestibular", "duration_minutes": 300, "total_questions": 36, "keywords": ["unesp 2", "unesp segunda"]},
    {"exam_type": "UERJ — Exame de Qualificação (EQ)", "exam_category": "vestibular", "duration_minutes": 240, "total_questions": 60, "keywords": ["uerj", "qualificacao"]},
    {"exam_type": "UERJ — Exame Discursivo", "exam_category": "vestibular", "duration_minutes": 300, "total_questions": 20, "keywords": ["uerj discursivo", "uerj 2"]},
    {"exam_type": "UECE — 1ª Fase", "exam_category": "vestibular", "duration_minutes": 240, "total_questions": 85, "keywords": ["uece"]},
    {"exam_type": "UECE — 2ª Fase", "exam_category": "vestibular", "duration_minutes": 240, "total_questions": 60, "keywords": ["uece 2", "uece segunda"]},
    {"exam_type": "UFRGS — Prova por Dia", "exam_category": "vestibular", "duration_minutes": 330, "total_questions": 75, "keywords": ["ufrgs"]},
    {"exam_type": "UFPR — 1ª Fase", "exam_category": "vestibular", "duration_minutes": 330, "total_questions": 90, "keywords": ["ufpr"]},
    {"exam_type": "UFSC — Prova Dia 1 / Dia 2", "exam_category": "vestibular", "duration_minutes": 240, "total_questions": 40, "keywords": ["ufsc"]},
    {"exam_type": "UnB (Cebraspe) — Dia 1 / Dia 2", "exam_category": "vestibular", "duration_minutes": 300, "total_questions": 150, "keywords": ["unb", "cebraspe", "pas unb"]},
    {"exam_type": "UFU — 1ª Fase", "exam_category": "vestibular", "duration_minutes": 330, "total_questions": 88, "keywords": ["ufu"]},
    {"exam_type": "UEL — 1ª Fase", "exam_category": "vestibular", "duration_minutes": 240, "total_questions": 60, "keywords": ["uel"]},
    {"exam_type": "UEM — Prova Geral", "exam_category": "vestibular", "duration_minutes": 300, "total_questions": 50, "keywords": ["uem"]},
    {"exam_type": "UNEB — Dia 1 / Dia 2", "exam_category": "vestibular", "duration_minutes": 270, "total_questions": 60, "keywords": ["uneb"]},
    {"exam_type": "UEMA (PAES) — Etapa Única", "exam_category": "vestibular", "duration_minutes": 300, "total_questions": 60, "keywords": ["uema", "paes"]},
    {"exam_type": "UPE (SSA / Vestibular Seriado)", "exam_category": "vestibular", "duration_minutes": 270, "total_questions": 50, "keywords": ["upe", "ssa"]},
    {"exam_type": "FAMERP — Prova Objetiva (Dia 1)", "exam_category": "vestibular", "duration_minutes": 240, "total_questions": 80, "keywords": ["famerp"]},
    {"exam_type": "FAMEMA — Prova Geral", "exam_category": "vestibular", "duration_minutes": 300, "total_questions": 40, "keywords": ["famema"]},
    {"exam_type": "UNIFESP — Prova Complementar", "exam_category": "vestibular", "duration_minutes": 240, "total_questions": 45, "keywords": ["unifesp"]},
    {"exam_type": "Santa Casa (FCMSCSP) — Medicina", "exam_category": "vestibular", "duration_minutes": 240, "total_questions": 80, "keywords": ["santa casa", "fcmscsp"]},
    {"exam_type": "Albert Einstein — Medicina", "exam_category": "vestibular", "duration_minutes": 300, "total_questions": 50, "keywords": ["einstein", "albert einstein"]},
    {"exam_type": "PUC (PUC-SP / PUC-Rio / PUC-PR)", "exam_category": "vestibular", "duration_minutes": 240, "total_questions": 60, "keywords": ["puc", "puc-sp", "puc-rio", "puc-pr", "pucrs"]},
    {"exam_type": "Mackenzie — Prova Geral", "exam_category": "vestibular", "duration_minutes": 240, "total_questions": 60, "keywords": ["mackenzie"]},
    # Carreiras Militares
    {"exam_type": "Militar — EsPCEx (Dia 1 / Dia 2)", "exam_category": "militar", "duration_minutes": 270, "total_questions": 100, "keywords": ["espcex"]},
    {"exam_type": "Militar — AFA", "exam_category": "militar", "duration_minutes": 320, "total_questions": 64, "keywords": ["afa"]},
    {"exam_type": "Militar — ITA (1ª Fase)", "exam_category": "militar", "duration_minutes": 300, "total_questions": 48, "keywords": ["ita"]},
    {"exam_type": "Militar — IME (1ª Fase)", "exam_category": "militar", "duration_minutes": 240, "total_questions": 40, "keywords": ["ime"]},
    {"exam_type": "Militar — EFOMM (Dia 1 / Dia 2)", "exam_category": "militar", "duration_minutes": 240, "total_questions": 40, "keywords": ["efomm"]},
    {"exam_type": "Militar — Escola Naval (Dia 1 / Dia 2)", "exam_category": "militar", "duration_minutes": 300, "total_questions": 40, "keywords": ["escola naval"]},
    {"exam_type": "Militar — EPCAR", "exam_category": "militar", "duration_minutes": 320, "total_questions": 48, "keywords": ["epcar"]},
    {"exam_type": "Militar — Colégio Naval (Dia 1 / Dia 2)", "exam_category": "militar", "duration_minutes": 300, "total_questions": 40, "keywords": ["colegio naval"]},
    {"exam_type": "Militar — ESA", "exam_category": "militar", "duration_minutes": 240, "total_questions": 50, "keywords": ["esa"]},
    {"exam_type": "Militar — EEAR (CFS)", "exam_category": "militar", "duration_minutes": 260, "total_questions": 96, "keywords": ["eear", "cfs"]},
    # Concursos Públicos
    {"exam_type": "Concurso — Prova Objetiva (60 q.)", "exam_category": "concurso", "duration_minutes": 240, "total_questions": 60, "keywords": ["concurso", "tribunal", "tecnico", "analista", "fgv", "fcc"]},
    {"exam_type": "Concurso — Prova Objetiva (100 q.)", "exam_category": "concurso", "duration_minutes": 300, "total_questions": 100, "keywords": ["concurso 100", "fiscal", "auditor", "receita", "banco do brasil", "inss"]},
    {"exam_type": "Concurso — Cebraspe / CESPE (120 itens)", "exam_category": "concurso", "duration_minutes": 270, "total_questions": 120, "keywords": ["cebraspe", "cespe", "pf", "prf", "policia federal", "120"]},
]


ERROR_REASON_TACTICS: dict[str, dict[str, str]] = {
    "falta_conteudo": {
        "label": "Falta de conteúdo / teoria",
        "tactic": "Revisar a teoria-base do assunto, montar ficha-resumo de 1 página e resolver 5 questões similares em até 48h.",
    },
    "atencao_leitura": {
        "label": "Falta de atenção / pegadinha no enunciado",
        "tactic": "Sublinhar o comando final e palavras restritivas (NÃO, EXCETO, APENAS) antes de analisar as alternativas.",
    },
    "erro_calculo": {
        "label": "Erro de cálculo / unidade / álgebra",
        "tactic": "Anotar todas as unidades desde o início, estimar a ordem de grandeza e conferir a última operação antes de marcar.",
    },
    "interpretacao": {
        "label": "Erro de interpretação de texto / gráfico",
        "tactic": "Ler o comando antes do texto-base, checar eixos/legendas do gráfico e cortar alternativas extrapoladas.",
    },
    "falta_tempo": {
        "label": "Falta de tempo / chute estratégico",
        "tactic": "Aplicar a regra dos 3 minutos: travou, marque a bandeira e pule para garantir questões rápidas antes de voltar.",
    },
    "confusao_conceito": {
        "label": "Confusão entre conceitos parecidos",
        "tactic": "Montar quadro comparativo (conceito A × B) destacando o critério decisivo que diferencia cada caso na prova.",
    },
}

EXAM_COLORS: list[str] = ["Única", "Azul", "Amarela", "Branca", "Rosa", "Cinza", "Verde"]


def list_exam_time_memory(
    profile_id: int, categories: list[str] | None = None
) -> list[dict[str, Any]]:
    query = "SELECT * FROM exam_time_memory WHERE profile_id = ?"
    params: list[Any] = [profile_id]
    if categories:
        placeholders = ",".join("?" for _ in categories)
        query += f" AND exam_category IN ({placeholders})"
        params.extend(categories)
    query += " ORDER BY last_used_at DESC"
    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
    return rows_to_dicts(rows)


def upsert_exam_time_memory(
    profile_id: int,
    exam_type: str,
    exam_category: str,
    preferred_minutes: int,
    default_questions: int,
    elapsed_seconds: int | None = None,
    accuracy_pct: float | None = None,
) -> dict[str, Any]:
    now_iso = utc_now()
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT * FROM exam_time_memory WHERE profile_id = ? AND exam_type = ?",
            (profile_id, exam_type.strip()),
        ).fetchone()
        if existing:
            e = dict(existing)
            attempts = int(e["attempts_count"])
            avg_sec = float(e["avg_elapsed_seconds"])
            best_acc = float(e["best_accuracy_pct"])
            if elapsed_seconds is not None and elapsed_seconds > 0:
                avg_sec = ((avg_sec * attempts) + elapsed_seconds) / (attempts + 1)
                attempts += 1
            if accuracy_pct is not None:
                best_acc = max(best_acc, float(accuracy_pct))
            conn.execute(
                """
                UPDATE exam_time_memory
                SET exam_category = ?, preferred_minutes = ?, default_questions = ?,
                    attempts_count = ?, avg_elapsed_seconds = ?, best_accuracy_pct = ?,
                    last_used_at = ?
                WHERE id = ?
                """,
                (
                    exam_category,
                    int(preferred_minutes),
                    int(default_questions),
                    attempts,
                    avg_sec,
                    best_acc,
                    now_iso,
                    e["id"],
                ),
            )
            row = conn.execute("SELECT * FROM exam_time_memory WHERE id = ?", (e["id"],)).fetchone()
        else:
            attempts = 1 if (elapsed_seconds is not None and elapsed_seconds > 0) else 0
            avg_sec = float(elapsed_seconds or 0)
            best_acc = float(accuracy_pct or 0)
            cur = conn.execute(
                """
                INSERT INTO exam_time_memory (
                    profile_id, exam_type, exam_category, preferred_minutes, default_questions,
                    attempts_count, avg_elapsed_seconds, best_accuracy_pct, last_used_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    profile_id,
                    exam_type.strip(),
                    exam_category,
                    int(preferred_minutes),
                    int(default_questions),
                    attempts,
                    avg_sec,
                    best_acc,
                    now_iso,
                ),
            )
            row = conn.execute("SELECT * FROM exam_time_memory WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


def list_simulados(
    profile_id: int,
    categories: list[str] | None = None,
    kind: str = "simulado",
    subject: str | None = None,
) -> list[dict[str, Any]]:
    query = """
            SELECT s.*,
                   (SELECT COUNT(*) FROM simulado_attempts a WHERE a.simulado_id = s.id) AS attempts_count,
                   (SELECT MAX(a.id) FROM simulado_attempts a WHERE a.simulado_id = s.id) AS last_attempt_id,
                   (SELECT a.status FROM simulado_attempts a WHERE a.simulado_id = s.id ORDER BY a.id DESC LIMIT 1) AS last_status,
                   (SELECT a.corrected FROM simulado_attempts a WHERE a.simulado_id = s.id ORDER BY a.id DESC LIMIT 1) AS last_corrected,
                   (SELECT a.exam_color FROM simulado_attempts a WHERE a.simulado_id = s.id ORDER BY a.id DESC LIMIT 1) AS last_exam_color,
                   (SELECT a.elapsed_seconds FROM simulado_attempts a WHERE a.simulado_id = s.id ORDER BY a.id DESC LIMIT 1) AS last_elapsed_seconds,
                   (SELECT a.correct_count FROM simulado_attempts a WHERE a.simulado_id = s.id ORDER BY a.id DESC LIMIT 1) AS last_correct_count,
                   (SELECT a.graded_count FROM simulado_attempts a WHERE a.simulado_id = s.id ORDER BY a.id DESC LIMIT 1) AS last_graded_count,
                   (SELECT COUNT(*) FROM simulado_error_reviews e WHERE e.simulado_id = s.id AND e.profile_id = s.profile_id) AS errors_classified_count
            FROM simulados s
            WHERE s.profile_id = ? AND COALESCE(s.kind, 'simulado') = ?
    """
    params: list[Any] = [profile_id, kind or "simulado"]
    if categories and kind == "simulado":
        placeholders = ",".join("?" for _ in categories)
        query += f" AND s.exam_category IN ({placeholders})"
        params.extend(categories)
    if subject:
        query += " AND ULOWER(COALESCE(s.subject, '')) = ULOWER(?)"
        params.append(subject.strip())
    query += " ORDER BY s.id DESC"
    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        try:
            key = json.loads(d.pop("answer_key_json", "{}"))
        except json.JSONDecodeError:
            key = {}
        d["has_answer_key"] = bool(key)
        # Only expose official answer key after an attempt has been corrected
        d["answer_key"] = key if d.get("last_corrected") else {}
        items.append(d)
    return items


def get_simulado(
    profile_id: int, simulado_id: int, include_answer_key: bool = True
) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM simulados WHERE id = ? AND profile_id = ?", (simulado_id, profile_id)
        ).fetchone()
    if not row:
        return None
    d = dict(row)
    try:
        key = json.loads(d.pop("answer_key_json", "{}"))
    except json.JSONDecodeError:
        key = {}
    d["has_answer_key"] = bool(key)
    d["answer_key"] = key if include_answer_key else {}
    return d


def create_simulado(profile_id: int, data: dict[str, Any]) -> dict[str, Any]:
    kind = (data.get("kind") or "simulado").strip().lower()
    if kind not in ("simulado", "lista_exercicios"):
        kind = "simulado"
    subject = str(data.get("subject") or "").strip()[:120]
    exam_type = (
        data.get("exam_type")
        or (f"Lista — {subject}" if (kind == "lista_exercicios" and subject) else ("Lista de Exercícios" if kind == "lista_exercicios" else "ENEM — Dia 1 (Ling. + Hum. + Redação)"))
    ).strip()
    exam_category = (data.get("exam_category") or ("lista" if kind == "lista_exercicios" else "enem")).strip().lower()
    duration_min = max(10, int(data.get("duration_minutes", 90 if kind == "lista_exercicios" else 300)))
    total_q = max(1, int(data.get("total_questions", 20 if kind == "lista_exercicios" else 90)))
    exam_color = (data.get("exam_color") or "Única").strip() or "Única"
    answer_key = data.get("answer_key") or {}

    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO simulados (
                profile_id, title, exam_type, exam_category, total_questions, duration_minutes,
                pdf_source, pdf_chat_id, pdf_message_id, pdf_path, pdf_size, answer_key_json,
                is_diagnostic, exam_color, kind, subject, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                profile_id,
                data["title"].strip(),
                exam_type,
                exam_category,
                total_q,
                duration_min,
                data.get("pdf_source", ""),
                str(data.get("pdf_chat_id", "")),
                data.get("pdf_message_id"),
                data.get("pdf_path", ""),
                int(data.get("pdf_size", 0) or 0),
                json.dumps(answer_key, ensure_ascii=False),
                1 if data.get("is_diagnostic") else 0,
                exam_color,
                kind,
                subject,
                utc_now(),
            ),
        )
        sim_id = int(cur.lastrowid)

    # Remember preferred exam time only for formal Simulados
    if kind == "simulado":
        upsert_exam_time_memory(
            profile_id=profile_id,
            exam_type=exam_type,
            exam_category=exam_category,
            preferred_minutes=duration_min,
            default_questions=total_q,
        )
    return get_simulado(profile_id, sim_id, include_answer_key=False)  # type: ignore[return-value]


def update_simulado_metadata(
    profile_id: int,
    simulado_id: int,
    total_questions: int | None = None,
    subject: str | None = None,
    answer_key: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    sim = get_simulado(profile_id, simulado_id, include_answer_key=True)
    if not sim:
        return None
    updates: list[str] = []
    params: list[Any] = []
    if total_questions is not None and total_questions >= 1:
        updates.append("total_questions = ?")
        params.append(min(500, int(total_questions)))
    if subject is not None and subject.strip():
        updates.append("subject = ?")
        params.append(subject.strip()[:120])
        if sim.get("kind") == "lista_exercicios":
            updates.append("exam_type = ?")
            params.append(f"Lista — {subject.strip()[:80]}")
    if answer_key is not None and answer_key:
        cleaned = {
            str(k).strip(): str(v).strip().upper()[:1]
            for k, v in answer_key.items()
            if str(k).strip().isdigit() and str(v).strip()
        }
        if cleaned:
            updates.append("answer_key_json = ?")
            params.append(json.dumps(cleaned, ensure_ascii=False))
    if updates:
        params.extend([simulado_id, profile_id])
        with get_conn() as conn:
            conn.execute(
                f"UPDATE simulados SET {', '.join(updates)} WHERE id = ? AND profile_id = ?",
                params,
            )
    return get_simulado(profile_id, simulado_id, include_answer_key=False)


def update_simulado(
    profile_id: int,
    simulado_id: int,
    data: dict[str, Any],
) -> dict[str, Any] | None:
    """Edits an existing simulado's title, niche (exam_category), exam_type, color, total_questions, or duration."""
    sim = get_simulado(profile_id, simulado_id, include_answer_key=False)
    if not sim:
        return None
    updates: list[str] = []
    params: list[Any] = []
    if data.get("title") is not None and str(data["title"]).strip():
        updates.append("title = ?")
        params.append(str(data["title"]).strip()[:240])
    if data.get("exam_category") is not None:
        cat = str(data["exam_category"]).strip().lower()
        if cat in ("enem", "concurso", "vestibular", "militar"):
            updates.append("exam_category = ?")
            params.append(cat)
    if data.get("exam_type") is not None and str(data["exam_type"]).strip():
        updates.append("exam_type = ?")
        params.append(str(data["exam_type"]).strip()[:160])
    if data.get("exam_color") is not None and str(data["exam_color"]).strip():
        updates.append("exam_color = ?")
        params.append(str(data["exam_color"]).strip()[:40])
    if data.get("total_questions") is not None:
        tq = max(1, min(500, int(data["total_questions"])))
        updates.append("total_questions = ?")
        params.append(tq)
    if data.get("duration_minutes") is not None:
        dm = max(5, min(1440, int(data["duration_minutes"])))
        updates.append("duration_minutes = ?")
        params.append(dm)
    if updates:
        params.extend([simulado_id, profile_id])
        with get_conn() as conn:
            conn.execute(
                f"UPDATE simulados SET {', '.join(updates)} WHERE id = ? AND profile_id = ?",
                params,
            )
    return get_simulado(profile_id, simulado_id, include_answer_key=False)


def delete_simulado(profile_id: int, simulado_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM simulados WHERE id = ? AND profile_id = ?", (simulado_id, profile_id)
        )
        return cur.rowcount > 0


def _decode_attempt(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if not row:
        return None
    d = dict(row)
    try:
        d["answers"] = json.loads(d.pop("answers_json", "{}"))
    except json.JSONDecodeError:
        d["answers"] = {}
    try:
        d["flagged"] = json.loads(d.pop("flagged_json", "[]"))
    except json.JSONDecodeError:
        d["flagged"] = []
    return d


def get_or_start_simulado_attempt(
    profile_id: int,
    simulado_id: int,
    force_new: bool = False,
    clear_annotations: bool = False,
) -> dict[str, Any]:
    sim = get_simulado(profile_id, simulado_id)
    if not sim:
        raise ValueError("Simulado não encontrado.")
    with get_conn() as conn:
        if clear_annotations:
            conn.execute(
                "DELETE FROM pdf_annotations WHERE profile_id = ? AND source_kind = 'simulado' AND source_id = ?",
                (profile_id, simulado_id),
            )
        if not force_new:
            row = conn.execute(
                """
                SELECT * FROM simulado_attempts
                WHERE profile_id = ? AND simulado_id = ? AND status = 'em_andamento'
                ORDER BY id DESC LIMIT 1
                """,
                (profile_id, simulado_id),
            ).fetchone()
            if row:
                return _decode_attempt(row)  # type: ignore[return-value]
        cur = conn.execute(
            """
            INSERT INTO simulado_attempts (
                profile_id, simulado_id, exam_type, planned_minutes,
                elapsed_seconds, answers_json, flagged_json, status, exam_color, corrected, started_at
            ) VALUES (?, ?, ?, ?, 0, '{}', '[]', 'em_andamento', ?, 0, ?)
            """,
            (
                profile_id,
                simulado_id,
                sim["exam_type"],
                sim["duration_minutes"],
                sim.get("exam_color") or "Única",
                utc_now(),
            ),
        )
        row = conn.execute("SELECT * FROM simulado_attempts WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _decode_attempt(row)  # type: ignore[return-value]


def delete_simulado_attempt(profile_id: int, attempt_id: int) -> bool:
    """Deletes a specific simulado attempt (and its classified error reviews) while keeping the imported simulado PDF intact."""
    with get_conn() as conn:
        conn.execute(
            "DELETE FROM simulado_error_reviews WHERE profile_id = ? AND attempt_id = ?",
            (profile_id, attempt_id),
        )
        cur = conn.execute(
            "DELETE FROM simulado_attempts WHERE id = ? AND profile_id = ?",
            (attempt_id, profile_id),
        )
        return cur.rowcount > 0


def get_simulado_attempt(profile_id: int, attempt_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT a.*, s.title AS simulado_title, s.total_questions, s.exam_category
            FROM simulado_attempts a
            JOIN simulados s ON s.id = a.simulado_id
            WHERE a.id = ? AND a.profile_id = ?
            """,
            (attempt_id, profile_id),
        ).fetchone()
    return _decode_attempt(row)


def update_simulado_attempt(
    profile_id: int, attempt_id: int, data: dict[str, Any]
) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM simulado_attempts WHERE id = ? AND profile_id = ?",
            (attempt_id, profile_id),
        ).fetchone()
        if not row:
            return None
        current = _decode_attempt(row)
        assert current is not None
        sim = get_simulado(profile_id, current["simulado_id"], include_answer_key=True)
        assert sim is not None

        elapsed = int(data.get("elapsed_seconds", current["elapsed_seconds"]))
        answers = data.get("answers", current["answers"])
        flagged = data.get("flagged", current["flagged"])
        notes = data.get("notes", current.get("notes", ""))
        status = data.get("status", current["status"])
        exam_color = (data.get("exam_color") or current.get("exam_color") or sim.get("exam_color") or "Única").strip()
        answer_key = data.get("answer_key")

        if data.get("exam_color"):
            conn.execute(
                "UPDATE simulados SET exam_color = ? WHERE id = ? AND profile_id = ?",
                (exam_color, sim["id"], profile_id),
            )

        corrected = int(current.get("corrected", 0))
        if answer_key is not None:
            cleaned_key = {
                str(k).strip(): str(v).strip().upper()
                for k, v in answer_key.items()
                if str(k).strip().isdigit() and str(v).strip()
            }
            conn.execute(
                "UPDATE simulados SET answer_key_json = ? WHERE id = ? AND profile_id = ?",
                (json.dumps(cleaned_key, ensure_ascii=False), sim["id"], profile_id),
            )
            sim["answer_key"] = cleaned_key
            if cleaned_key:
                corrected = 1

        if data.get("corrected") is not None:
            corrected = 1 if data["corrected"] else 0

        effective_key = sim.get("answer_key") or {}
        correct = 0
        graded = 0
        if corrected and effective_key:
            for q_num, official in effective_key.items():
                if not official:
                    continue
                graded += 1
                if str(answers.get(str(q_num), "")).upper() == str(official).upper():
                    correct += 1

        finished_at = utc_now() if status == "finalizado" and not current.get("finished_at") else current.get("finished_at")
        conn.execute(
            """
            UPDATE simulado_attempts
            SET elapsed_seconds = ?, answers_json = ?, flagged_json = ?,
                correct_count = ?, graded_count = ?, status = ?, notes = ?,
                exam_color = ?, corrected = ?, finished_at = ?
            WHERE id = ? AND profile_id = ?
            """,
            (
                elapsed,
                json.dumps(answers, ensure_ascii=False),
                json.dumps(flagged, ensure_ascii=False),
                correct,
                graded,
                status,
                notes,
                exam_color,
                corrected,
                finished_at,
                attempt_id,
                profile_id,
            ),
        )
        updated_row = conn.execute(
            "SELECT * FROM simulado_attempts WHERE id = ?", (attempt_id,)
        ).fetchone()

    result = _decode_attempt(updated_row)
    if result and status == "finalizado":
        acc = (correct / graded * 100.0) if (corrected and graded > 0) else None
        was_finished = current["status"] == "finalizado"
        is_exercise_list = str(sim.get("kind") or "simulado") == "lista_exercicios"
        if not is_exercise_list:
            upsert_exam_time_memory(
                profile_id=profile_id,
                exam_type=sim["exam_type"],
                exam_category=sim["exam_category"],
                preferred_minutes=sim["duration_minutes"],
                default_questions=sim["total_questions"],
                elapsed_seconds=None if was_finished else elapsed,
                accuracy_pct=acc,
            )
        if not was_finished:
            base_xp = 60 if is_exercise_list else 120
            bonus = int(round((acc or 0) * (0.3 if is_exercise_list else 0.5))) if acc is not None else 0
            label_prefix = "Lista de Exercícios finalizada" if is_exercise_list else "Simulado finalizado"
            award_xp(
                profile_id,
                "simulado",
                base_xp + bonus,
                f"{label_prefix}: {sim['title'][:60]}",
                ref_key=f"simulado_finish:{attempt_id}",
            )
    return result


def list_simulado_attempts(
    profile_id: int,
    simulado_id: int | None = None,
    categories: list[str] | None = None,
    kind: str = "simulado",
) -> list[dict[str, Any]]:
    query = """
        SELECT a.*, s.title AS simulado_title, s.total_questions, s.exam_category,
               COALESCE(s.kind, 'simulado') AS simulado_kind, COALESCE(s.subject, '') AS simulado_subject
        FROM simulado_attempts a
        JOIN simulados s ON s.id = a.simulado_id
        WHERE a.profile_id = ? AND COALESCE(s.kind, 'simulado') = ?
    """
    params: list[Any] = [profile_id, kind or "simulado"]
    if simulado_id is not None:
        query += " AND a.simulado_id = ?"
        params.append(simulado_id)
    if categories and kind == "simulado":
        placeholders = ",".join("?" for _ in categories)
        query += f" AND s.exam_category IN ({placeholders})"
        params.extend(categories)
    query += " ORDER BY a.id DESC LIMIT 40"
    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
    return [_decode_attempt(r) for r in rows if r is not None]  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Flashcards (Active Recall + Ebbinghaus Spaced Repetition)
# ---------------------------------------------------------------------------


def list_flashcards(
    profile_id: int,
    lesson_id: int | None = None,
    course_id: int | None = None,
    due_only: bool = False,
) -> list[dict[str, Any]]:
    today_str = datetime.now().date().isoformat()
    query = """
        SELECT f.*,
               a.name AS course_name, a.color AS course_color,
               l.title AS lesson_title
        FROM flashcards f
        LEFT JOIN areas a ON a.id = f.course_id
        LEFT JOIN lessons l ON l.id = f.lesson_id
        WHERE f.profile_id = ?
    """
    params: list[Any] = [profile_id]
    if lesson_id is not None:
        query += " AND f.lesson_id = ?"
        params.append(int(lesson_id))
    if course_id is not None:
        query += " AND f.course_id = ?"
        params.append(int(course_id))
    if due_only:
        query += " AND f.due_date <= ?"
        params.append(today_str)
    query += " ORDER BY CASE WHEN f.due_date <= ? THEN 0 ELSE 1 END, f.due_date ASC, f.id DESC"
    params.append(today_str)

    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
    items = rows_to_dicts(rows)
    for it in items:
        it["is_due"] = it["due_date"] <= today_str
        it["is_overdue"] = it["due_date"] < today_str
    return items


def create_flashcard(profile_id: int, data: dict[str, Any]) -> dict[str, Any]:
    now_iso = utc_now()
    today_str = datetime.now().date().isoformat()
    course_id = data.get("course_id")
    lesson_id = data.get("lesson_id")
    if lesson_id and not course_id:
        lesson = get_lesson(profile_id, int(lesson_id))
        if lesson:
            course_id = lesson["area_id"]

    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO flashcards (
                profile_id, course_id, lesson_id, front, back, hint,
                card_type, source_type, source_label, ease_factor, interval_days,
                repetitions, due_date, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 2.5, 0, 0, ?, ?)
            """,
            (
                profile_id,
                int(course_id) if course_id else None,
                int(lesson_id) if lesson_id else None,
                str(data["front"]).strip(),
                str(data["back"]).strip(),
                str(data.get("hint") or "").strip(),
                str(data.get("card_type") or "qa").strip().lower() or "qa",
                str(data.get("source_type") or "manual").strip(),
                str(data.get("source_label") or "").strip(),
                str(data.get("due_date") or today_str),
                now_iso,
            ),
        )
        card_id = int(cur.lastrowid)
        row = conn.execute(
            """
            SELECT f.*, a.name AS course_name, a.color AS course_color, l.title AS lesson_title
            FROM flashcards f
            LEFT JOIN areas a ON a.id = f.course_id
            LEFT JOIN lessons l ON l.id = f.lesson_id
            WHERE f.id = ?
            """,
            (card_id,),
        ).fetchone()
    d = dict(row)
    d["is_due"] = d["due_date"] <= today_str
    d["is_overdue"] = d["due_date"] < today_str
    return d


def create_flashcards_bulk(profile_id: int, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Inserts generated flashcards while skipping exact duplicate fronts on the same lesson."""
    created: list[dict[str, Any]] = []
    seen_by_lesson: dict[int | None, set[str]] = {}
    with get_conn() as conn:
        existing_rows = conn.execute(
            "SELECT lesson_id, front FROM flashcards WHERE profile_id = ?", (profile_id,)
        ).fetchall()
    for r in existing_rows:
        seen_by_lesson.setdefault(r["lesson_id"], set()).add(_normalize_text(r["front"]))

    for it in items:
        front = str(it.get("front") or "").strip()
        back = str(it.get("back") or "").strip()
        if not front or not back:
            continue
        lid = int(it["lesson_id"]) if it.get("lesson_id") else None
        norm_f = _normalize_text(front)
        seen = seen_by_lesson.setdefault(lid, set())
        if norm_f in seen:
            continue
        seen.add(norm_f)
        created.append(create_flashcard(profile_id, it))
    return created


def update_flashcard(profile_id: int, card_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
    allowed = {"front", "back", "hint", "due_date", "card_type"}
    updates = {k: str(v).strip() for k, v in data.items() if k in allowed and v is not None}
    with get_conn() as conn:
        if updates:
            set_clause = ", ".join(f"{k} = ?" for k in updates)
            conn.execute(
                f"UPDATE flashcards SET {set_clause} WHERE id = ? AND profile_id = ?",
                list(updates.values()) + [card_id, profile_id],
            )
        row = conn.execute(
            """
            SELECT f.*, a.name AS course_name, a.color AS course_color, l.title AS lesson_title
            FROM flashcards f
            LEFT JOIN areas a ON a.id = f.course_id
            LEFT JOIN lessons l ON l.id = f.lesson_id
            WHERE f.id = ? AND f.profile_id = ?
            """,
            (card_id, profile_id),
        ).fetchone()
    if not row:
        return None
    d = dict(row)
    today_str = datetime.now().date().isoformat()
    d["is_due"] = d["due_date"] <= today_str
    d["is_overdue"] = d["due_date"] < today_str
    return d


def delete_flashcard(profile_id: int, card_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM flashcards WHERE id = ? AND profile_id = ?", (card_id, profile_id)
        )
        return cur.rowcount > 0


def review_flashcard(profile_id: int, card_id: int, rating: str = "medio") -> dict[str, Any] | None:
    """Applies Ebbinghaus-aligned spaced repetition intervals to a flashcard."""
    today = datetime.now().date()
    now_iso = utc_now()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM flashcards WHERE id = ? AND profile_id = ?", (card_id, profile_id)
        ).fetchone()
        if not row:
            return None
        c = dict(row)
        reps = int(c.get("repetitions") or 0)
        ef = float(c.get("ease_factor") or 2.5)
        r_low = (rating or "medio").strip().lower()

        if r_low in ("errei", "dificil"):
            reps = 0
            interval = 1
            ef = max(1.3, ef - 0.2)
        elif r_low == "facil":
            steps = [3, 14, 30, 60, 90]
            interval = steps[min(reps, len(steps) - 1)]
            reps += 1
            ef = min(3.0, ef + 0.1)
        else:
            # 'medio' / 'bom' -> classic Ebbinghaus curve (1d -> 7d -> 15d -> 30d -> 60d)
            steps = [1, 7, 15, 30, 60]
            interval = steps[min(reps, len(steps) - 1)]
            reps += 1

        next_due = (today + timedelta(days=interval)).isoformat()
        conn.execute(
            """
            UPDATE flashcards
            SET ease_factor = ?, interval_days = ?, repetitions = ?, due_date = ?, last_reviewed_at = ?
            WHERE id = ? AND profile_id = ?
            """,
            (round(ef, 2), interval, reps, next_due, now_iso, card_id, profile_id),
        )
        updated = conn.execute(
            """
            SELECT f.*, a.name AS course_name, a.color AS course_color, l.title AS lesson_title
            FROM flashcards f
            LEFT JOIN areas a ON a.id = f.course_id
            LEFT JOIN lessons l ON l.id = f.lesson_id
            WHERE f.id = ?
            """,
            (card_id,),
        ).fetchone()
    if not updated:
        return None
    d = dict(updated)
    d["is_due"] = d["due_date"] <= today.isoformat()
    d["is_overdue"] = d["due_date"] < today.isoformat()
    return d


# ---------------------------------------------------------------------------
# XP, Medals & Gamification (starting at Bronze)
# ---------------------------------------------------------------------------

MEDAL_TIERS: list[dict[str, Any]] = [
    {"key": "bronze_1", "name": "Bronze I", "tier": "bronze", "min_xp": 0, "color": "#cd7f32"},
    {"key": "bronze_2", "name": "Bronze II", "tier": "bronze", "min_xp": 150, "color": "#cd7f32"},
    {"key": "bronze_3", "name": "Bronze III", "tier": "bronze", "min_xp": 350, "color": "#cd7f32"},
    {"key": "prata_1", "name": "Prata I", "tier": "prata", "min_xp": 600, "color": "#94a3b8"},
    {"key": "prata_2", "name": "Prata II", "tier": "prata", "min_xp": 1000, "color": "#cbd5e1"},
    {"key": "prata_3", "name": "Prata III", "tier": "prata", "min_xp": 1500, "color": "#e2e8f0"},
    {"key": "ouro_1", "name": "Ouro I", "tier": "ouro", "min_xp": 2200, "color": "#eab308"},
    {"key": "ouro_2", "name": "Ouro II", "tier": "ouro", "min_xp": 3200, "color": "#f59e0b"},
    {"key": "ouro_3", "name": "Ouro III", "tier": "ouro", "min_xp": 4500, "color": "#fbbf24"},
    {"key": "platina", "name": "Platina", "tier": "platina", "min_xp": 6500, "color": "#38bdf8"},
    {"key": "diamante", "name": "Diamante", "tier": "diamante", "min_xp": 9500, "color": "#a855f7"},
    {"key": "lendario", "name": "Lendário", "tier": "lendario", "min_xp": 14000, "color": "#10b981"},
]


def _insert_xp_event(
    conn: sqlite3.Connection,
    profile_id: int,
    event_type: str,
    xp_amount: int,
    label: str = "",
    ref_key: str = "",
) -> bool:
    if xp_amount <= 0:
        return False
    today_str = datetime.now().date().isoformat()
    if ref_key:
        exists = conn.execute(
            "SELECT id FROM xp_events WHERE profile_id = ? AND ref_key = ? LIMIT 1",
            (profile_id, ref_key),
        ).fetchone()
        if exists:
            return False
    conn.execute(
        """
        INSERT INTO xp_events (profile_id, event_type, xp_amount, label, ref_key, event_date, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (profile_id, event_type, int(xp_amount), label[:180], ref_key[:120], today_str, utc_now()),
    )
    return True


def award_xp(
    profile_id: int,
    event_type: str,
    xp_amount: int,
    label: str = "",
    ref_key: str = "",
) -> dict[str, Any]:
    with get_conn() as conn:
        added = _insert_xp_event(conn, profile_id, event_type, xp_amount, label, ref_key)
    summary = get_xp_summary(profile_id)
    summary["awarded_now"] = int(xp_amount) if added else 0
    return summary


def record_daily_access_xp(profile_id: int) -> dict[str, Any]:
    today_str = datetime.now().date().isoformat()
    return award_xp(
        profile_id,
        "daily_login",
        15,
        f"Acesso diário à plataforma ({today_str})",
        ref_key=f"daily_login:{today_str}",
    )


DAILY_THINKERS: list[dict[str, str]] = [
    {
        "slug": "aristoteles",
        "name": "Aristóteles",
        "role": "Filósofo",
        "era": "384–322 a.C.",
        "photo": "/static/img/thinkers/aristoteles.jpg",
        "quote": "Nós somos aquilo que fazemos repetidamente. Excelência, portanto, não é um ato, mas um hábito.",
    },
    {
        "slug": "socrates",
        "name": "Sócrates",
        "role": "Filósofo",
        "era": "470–399 a.C.",
        "photo": "/static/img/thinkers/socrates.jpg",
        "quote": "Uma vida sem reflexão não merece ser vivida.",
    },
    {
        "slug": "platao",
        "name": "Platão",
        "role": "Filósofo",
        "era": "428–348 a.C.",
        "photo": "/static/img/thinkers/platao.jpg",
        "quote": "A primeira e a melhor vitória é conquistar a si mesmo.",
    },
    {
        "slug": "kant",
        "name": "Immanuel Kant",
        "role": "Filósofo",
        "era": "1724–1804",
        "photo": "/static/img/thinkers/kant.jpg",
        "quote": "Ousa saber! Tenha coragem de fazer uso do teu próprio entendimento.",
    },
    {
        "slug": "descartes",
        "name": "René Descartes",
        "role": "Filósofo",
        "era": "1596–1650",
        "photo": "/static/img/thinkers/descartes.jpg",
        "quote": "Não basta ter um bom espírito; o principal é aplicá-lo bem.",
    },
    {
        "slug": "nietzsche",
        "name": "Friedrich Nietzsche",
        "role": "Filósofo",
        "era": "1844–1900",
        "photo": "/static/img/thinkers/nietzsche.jpg",
        "quote": "Quem tem um porquê para viver pode suportar quase qualquer como.",
    },
    {
        "slug": "arendt",
        "name": "Hannah Arendt",
        "role": "Filósofa Política",
        "era": "1906–1975",
        "photo": "/static/img/thinkers/arendt.jpg",
        "quote": "A educação é o ponto em que decidimos se amamos o mundo o bastante para assumirmos a responsabilidade por ele.",
    },
    {
        "slug": "foucault",
        "name": "Michel Foucault",
        "role": "Filósofo",
        "era": "1926–1984",
        "photo": "/static/img/thinkers/foucault.jpg",
        "quote": "O saber é a única ferramenta capaz de nos fazer pensar de outro modo além daquilo que já sabemos.",
    },
    {
        "slug": "beauvoir",
        "name": "Simone de Beauvoir",
        "role": "Filósofa",
        "era": "1908–1986",
        "photo": "/static/img/thinkers/beauvoir.jpg",
        "quote": "Mude sua vida hoje. Não aposte no futuro, aja agora, sem demora.",
    },
    {
        "slug": "sartre",
        "name": "Jean-Paul Sartre",
        "role": "Filósofo",
        "era": "1905–1980",
        "photo": "/static/img/thinkers/sartre.jpg",
        "quote": "Não importa o que fizeram de nós; o que importa é o que fazemos com aquilo que fizeram de nós.",
    },
    {
        "slug": "durkheim",
        "name": "Émile Durkheim",
        "role": "Sociólogo",
        "era": "1858–1917",
        "photo": "/static/img/thinkers/durkheim.jpg",
        "quote": "A disciplina regulariza a vontade e é a própria condição da verdadeira liberdade.",
    },
    {
        "slug": "weber",
        "name": "Max Weber",
        "role": "Sociólogo",
        "era": "1864–1920",
        "photo": "/static/img/thinkers/weber.jpg",
        "quote": "O homem não teria alcançado o possível se, repetidas vezes, não tivesse tentado o impossível.",
    },
    {
        "slug": "marx",
        "name": "Karl Marx",
        "role": "Sociólogo e Filósofo",
        "era": "1818–1883",
        "photo": "/static/img/thinkers/marx.jpg",
        "quote": "Não há estrada real para a ciência, e só têm probabilidade de chegar aos seus cumes luminosos aqueles que não temem a fadiga de escalar suas trilhas íngremes.",
    },
    {
        "slug": "bourdieu",
        "name": "Pierre Bourdieu",
        "role": "Sociólogo",
        "era": "1930–2002",
        "photo": "/static/img/thinkers/bourdieu.jpg",
        "quote": "Compreender o mundo social é o primeiro passo para conquistar autonomia diante dele.",
    },
    {
        "slug": "bauman",
        "name": "Zygmunt Bauman",
        "role": "Sociólogo",
        "era": "1925–2017",
        "photo": "/static/img/thinkers/bauman.jpg",
        "quote": "Aprender continuamente não é um luxo; é a arte de permanecer lúcido em tempos de mudança.",
    },
    {
        "slug": "paulo_freire",
        "name": "Paulo Freire",
        "role": "Educador e Filósofo",
        "era": "1921–1997",
        "photo": "/static/img/thinkers/paulo_freire.jpg",
        "quote": "A educação não transforma o mundo. A educação muda as pessoas. Pessoas transformam o mundo.",
    },
    {
        "slug": "maquiavel",
        "name": "Nicolau Maquiavel",
        "role": "Filósofo Político",
        "era": "1469–1527",
        "photo": "/static/img/thinkers/maquiavel.jpg",
        "quote": "Onde há grande vontade, não pode haver grandes dificuldades.",
    },
    {
        "slug": "rousseau",
        "name": "Jean-Jacques Rousseau",
        "role": "Filósofo",
        "era": "1712–1778",
        "photo": "/static/img/thinkers/rousseau.jpg",
        "quote": "A paciência é amarga, mas o seu fruto é doce.",
    },
]


def get_daily_thinker(for_date: date | None = None) -> dict[str, str]:
    """Returns exactly 1 philosopher/sociologist and quote per calendar day (repeats cleanly across days)."""
    d = for_date or datetime.now().date()
    item = DAILY_THINKERS[d.toordinal() % len(DAILY_THINKERS)]
    return {**item, "date": d.isoformat()}


def get_xp_summary(profile_id: int) -> dict[str, Any]:
    today = datetime.now().date()
    today_str = today.isoformat()
    start_28 = (today - timedelta(days=27)).isoformat()
    with get_conn() as conn:
        total_xp = int(
            conn.execute(
                "SELECT COALESCE(SUM(xp_amount), 0) FROM xp_events WHERE profile_id = ? AND event_type != 'study_time'",
                (profile_id,),
            ).fetchone()[0]
        )
        today_xp = int(
            conn.execute(
                "SELECT COALESCE(SUM(xp_amount), 0) FROM xp_events WHERE profile_id = ? AND event_date = ? AND event_type != 'study_time'",
                (profile_id, today_str),
            ).fetchone()[0]
        )
        active_dates = [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT event_date FROM xp_events WHERE profile_id = ? AND event_type != 'study_time' ORDER BY event_date DESC LIMIT 365",
                (profile_id,),
            ).fetchall()
        ]
        daily_rows = conn.execute(
            """
            SELECT event_date, COALESCE(SUM(xp_amount), 0) AS xp, COUNT(*) AS actions
            FROM xp_events
            WHERE profile_id = ? AND event_date >= ? AND event_type != 'study_time'
            GROUP BY event_date
            """,
            (profile_id, start_28),
        ).fetchall()
        daily_map = {r[0]: {"xp": int(r[1]), "actions": int(r[2])} for r in daily_rows}

        q_total = int(
            conn.execute(
                "SELECT COUNT(*) FROM question_attempts WHERE profile_id = ?", (profile_id,)
            ).fetchone()[0]
        )
        q_correct = int(
            conn.execute(
                "SELECT COUNT(*) FROM question_attempts WHERE profile_id = ? AND is_correct = 1",
                (profile_id,),
            ).fetchone()[0]
        )
        sim_done = int(
            conn.execute(
                "SELECT COUNT(*) FROM simulado_attempts WHERE profile_id = ? AND status = 'finalizado'",
                (profile_id,),
            ).fetchone()[0]
        )
        goals_done = int(
            conn.execute(
                "SELECT COUNT(*) FROM goals WHERE profile_id = ? AND status = 'concluida'",
                (profile_id,),
            ).fetchone()[0]
        )
        recent = rows_to_dicts(
            conn.execute(
                "SELECT * FROM xp_events WHERE profile_id = ? AND event_type != 'study_time' ORDER BY id DESC LIMIT 12",
                (profile_id,),
            ).fetchall()
        )

    # Calculate current consecutive streak & best historical streak
    date_set = set(active_dates)
    streak = 0
    cursor = today
    while cursor.isoformat() in date_set:
        streak += 1
        cursor -= timedelta(days=1)

    best_streak = 0
    sorted_dates = sorted(date.fromisoformat(ds) for ds in date_set if ds)
    run = 0
    prev_d: date | None = None
    for d_obj in sorted_dates:
        if prev_d and (d_obj - prev_d).days == 1:
            run += 1
        else:
            run = 1
        if run > best_streak:
            best_streak = run
        prev_d = d_obj

    weekday_pt = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]
    days_28: list[dict[str, Any]] = []
    for offset_i in range(27, -1, -1):
        d_obj = today - timedelta(days=offset_i)
        d_iso = d_obj.isoformat()
        info = daily_map.get(d_iso, {"xp": 0, "actions": 0})
        studied = d_iso in date_set
        days_28.append(
            {
                "date": d_iso,
                "label": d_obj.strftime("%d/%m"),
                "weekday": weekday_pt[d_obj.weekday()],
                "xp": info["xp"],
                "actions": info["actions"],
                "studied": studied,
                "is_today": offset_i == 0,
            }
        )
    streak_chart = {
        "current_streak": streak,
        "best_streak": max(best_streak, streak),
        "active_days_28": sum(1 for x in days_28 if x["studied"]),
        "days": days_28,
    }

    current_medal = MEDAL_TIERS[0]
    next_medal = MEDAL_TIERS[1] if len(MEDAL_TIERS) > 1 else None
    for idx, tier in enumerate(MEDAL_TIERS):
        if total_xp >= tier["min_xp"]:
            current_medal = tier
            next_medal = MEDAL_TIERS[idx + 1] if idx + 1 < len(MEDAL_TIERS) else None

    if next_medal:
        span = max(1, next_medal["min_xp"] - current_medal["min_xp"])
        progress_pct = min(100, round(((total_xp - current_medal["min_xp"]) / span) * 100))
        xp_to_next = max(0, next_medal["min_xp"] - total_xp)
    else:
        progress_pct = 100
        xp_to_next = 0

    achievements = [
        {
            "key": "first_step",
            "title": "Primeiro Passo",
            "desc": "Acessou a plataforma e iniciou sua jornada",
            "tier": "bronze",
            "unlocked": total_xp >= 15,
        },
        {
            "key": "q_10",
            "title": "Aquecimento de Questões",
            "desc": "Resolveu 10+ questões no Banco de Questões",
            "tier": "bronze",
            "unlocked": q_total >= 10,
        },
        {
            "key": "q_50",
            "title": "Caçador de Questões",
            "desc": "Resolveu 50+ questões com constância",
            "tier": "prata",
            "unlocked": q_total >= 50,
        },
        {
            "key": "simulado_1",
            "title": "Fogo Real",
            "desc": "Concluiu pelo menos 1 simulado completo",
            "tier": "prata",
            "unlocked": sim_done >= 1,
        },
        {
            "key": "streak_7",
            "title": "Disciplina de Ferro",
            "desc": "Manteve 7 dias seguidos de estudo ativo",
            "tier": "ouro",
            "unlocked": streak >= 7,
        },
        {
            "key": "goals_3",
            "title": "Cumpridor de Metas",
            "desc": "Concluiu 3+ metas pessoais",
            "tier": "ouro",
            "unlocked": goals_done >= 3,
        },
    ]

    return {
        "total_xp": total_xp,
        "today_xp": today_xp,
        "streak_days": streak,
        "streak_chart": streak_chart,
        "current_medal": current_medal,
        "next_medal": next_medal,
        "progress_pct": progress_pct,
        "xp_to_next": xp_to_next,
        "medals_catalog": MEDAL_TIERS,
        "achievements": achievements,
        "stats": {
            "questions_answered": q_total,
            "questions_correct": q_correct,
            "accuracy_pct": round((q_correct / q_total) * 100, 1) if q_total else 0.0,
            "simulados_done": sim_done,
            "goals_done": goals_done,
        },
        "recent_events": recent,
    }


# ---------------------------------------------------------------------------
# Question Bank (Banco de Questões), Error Notebook & Lists
# ---------------------------------------------------------------------------

import html as _html

# Adobe Symbol / Wingdings PDF Private-Use Area (U+F000..U+F0FF & U+E000..U+E0FF) mapping
_PUA_SYMBOL_MAP: dict[str, str] = {
    "\uf020": " ",
    "\uf022": "∀",
    "\uf024": "∃",
    "\uf027": "∋",
    "\uf02a": "∗",
    "\uf02b": "+",
    "\uf02d": "−",
    "\uf03d": "=",
    "\uf040": "≅",
    "\uf041": "Α",
    "\uf042": "Β",
    "\uf043": "Χ",
    "\uf044": "Δ",
    "\uf045": "Ε",
    "\uf046": "Φ",
    "\uf047": "Γ",
    "\uf048": "Η",
    "\uf049": "Ι",
    "\uf04b": "Κ",
    "\uf04c": "Λ",
    "\uf04d": "Μ",
    "\uf04e": "Ν",
    "\uf04f": "Ο",
    "\uf050": "Π",
    "\uf051": "Θ",
    "\uf052": "Ρ",
    "\uf053": "Σ",
    "\uf054": "Τ",
    "\uf055": "Υ",
    "\uf057": "Ω",
    "\uf058": "Ξ",
    "\uf059": "Ψ",
    "\uf05a": "Ζ",
    "\uf05c": "∴",
    "\uf05e": "⊥",
    "\uf061": "α",
    "\uf062": "β",
    "\uf063": "γ",
    "\uf064": "δ",
    "\uf065": "ε",
    "\uf066": "φ",
    "\uf067": "γ",
    "\uf068": "η",
    "\uf069": "ι",
    "\uf06b": "κ",
    "\uf06c": "ℓ",
    "\uf06d": "μ",
    "\uf06e": "ν",
    "\uf06f": "ο",
    "\uf070": "π",
    "\uf071": "θ",
    "\uf072": "→",
    "\uf073": "σ",
    "\uf074": "τ",
    "\uf075": "υ",
    "\uf077": "ω",
    "\uf078": "ξ",
    "\uf079": "ψ",
    "\uf07a": "ζ",
    "\uf07e": "~",
    "\uf0a3": "≤",
    "\uf0a5": "∞",
    "\uf0a7": "•",
    "\uf0ab": "↔",
    "\uf0ac": "←",
    "\uf0ad": "↑",
    "\uf0ae": "→",
    "\uf0af": "↓",
    "\uf0b0": "°",
    "\uf0b1": "±",
    "\uf0b3": "≥",
    "\uf0b4": "×",
    "\uf0b5": "∝",
    "\uf0b6": "∂",
    "\uf0b7": "•",
    "\uf0b8": "÷",
    "\uf0b9": "≠",
    "\uf0ba": "≡",
    "\uf0bb": "≈",
    "\uf0bc": "…",
    "\uf0c5": "⊕",
    "\uf0c6": "∅",
    "\uf0c7": "∩",
    "\uf0c8": "∪",
    "\uf0c9": "⊃",
    "\uf0ca": "⊇",
    "\uf0cb": "⊄",
    "\uf0cc": "⊂",
    "\uf0cd": "⊆",
    "\uf0ce": "∈",
    "\uf0cf": "∉",
    "\uf0d0": "∠",
    "\uf0d1": "∇",
    "\uf0d6": "√",
    "\uf0d7": "·",
    "\uf0d8": "•",
    "\uf0d9": "∧",
    "\uf0da": "∨",
    "\uf0db": "⇔",
    "\uf0dc": "⇐",
    "\uf0de": "⇒",
    "\uf0e0": "◊",
    "\uf0e5": "∑",
    "\uf0e8": "→",
    "\uf0f2": "∫",
    "\ue000": " ",
    "\ue001": "−",
    "\ue002": "=",
    "\ue003": "+",
    "\ue004": "×",
    # Cambria Math shifted Greek digits (U+0372..U+037B -> 0..9) & Greek question mark
    **{chr(0x0372 + i): str(i) for i in range(10)},
    "\u037e": ";",
    # Cambria Math shifted punctuation & set symbols
    "\u01e1": ",",
    "\u01e2": ";",
    "\u01e4": "·",
    "\u0200": "/",
    "\u0522": "'",
    "\u0526": "⃗",
    "\u0539": "ℝ",
    "\u05d0": "∈",
    # Cambria Math shifted Syriac italic Latin letters (A-Z, a-z)
    **{chr(0x0723 + i): chr(ord("A") + i) for i in range(26)},
    **{chr(0x073d + i): chr(ord("a") + i) for i in range(26)},
    # Cambria Math shifted NKo Greek letters
    "\u07d9": "α", "\u07da": "β", "\u07db": "γ", "\u07dc": "δ", "\u07dd": "ε",
    "\u07de": "ζ", "\u07df": "η", "\u07e0": "θ", "\u07e1": "ι", "\u07e2": "κ",
    "\u07e3": "λ", "\u07e4": "μ", "\u07e5": "ν", "\u07e6": "ξ", "\u07e7": "ο",
    "\u07e8": "π", "\u07e9": "ρ", "\u07ea": "ς", "\u07eb": "σ", "\u07ec": "τ",
    "\u07ed": "υ", "\u07ee": "φ", "\u07ef": "χ", "\u07f0": "ψ", "\u07f1": "ω",
    # Cambria Math shifted Oriya/Tamil superscripts & subscripts
    **{chr(0x0b34 + i): ch for i, ch in enumerate("⁰¹²³⁴⁵⁶⁷⁸⁹")},
    "\u0b3e": "⁺", "\u0b3f": "⁻", "\u0b40": "=",
    **{chr(0x0b45 + i): chr(ord("A") + i) for i in range(26)},
    **{chr(0x0b5f + i): chr(ord("a") + i) for i in range(26)},
    **{chr(0x0bba + i): chr(ord("A") + i) for i in range(26)},
    "\u0b91": "α", "\u0b98": "θ", "\u0ba0": "π",
    # Cambria Math shifted Malayalam/Sinhala operators, roots & brackets
    "\u0d1e": "√", "\u0da5": "√", "\u0da7": "√", "\u0daa": "√",
    "\u0d45": "+", "\u0d46": "−", "\u0d47": "±", "\u0d48": "×",
    "\u0d4c": "=", "\u0d4d": "≠", "\u0d4e": "≈", "\u0d4f": "<",
    "\u0d50": ">", "\u0d51": "≤", "\u0d52": "≥", "\u0d57": "/",
    "\u0d5c": "{", "\u0d5d": "{", "\u0d5e": "{", "\u0d60": "}",
    "\u0d63": "[", "\u0d64": "[", "\u0d65": "[", "\u0d66": "[",
    "\u0d68": "]", "\u0d69": "]", "\u0d6a": "]",
    "\u0d6b": "(", "\u0d6c": "(", "\u0d6d": "(", "\u0d6e": "(",
    "\u0d6f": ")", "\u0d70": ")", "\u0d71": ")", "\u0d72": ")",
    # Cambria Math shifted Thai determinant/abs bars
    "\u0e2b": "|", "\u0e2c": "|", "\u0e2d": "|",
    # Cambria Math shifted Ethiopic math delimiters & accents
    "\u1218": "̂", "\u122c": "⃗", "\u122e": "→", "\u1231": "→",
    "\u123a": "(", "\u123b": ")", "\u123c": "{", "\u123d": "}",
    "\u123e": "[", "\u123f": "]", "\u1240": "(", "\u1241": ")",
    "\u1242": "[", "\u1243": "]", "\u1244": "{", "\u1245": "}",
    "\u1246": "(", "\u1247": ")", "\u1248": "[", "\u1249": "]",
    "\u124a": "{", "\u124e": "(", "\u124f": ")", "\u1250": "{",
    "\u125a": "|",
    # Supplementary PUA math glyphs (UFRJ / LaTeX PDF extraction)
    **{chr(0x10006d + i): ch for i, ch in enumerate("⁰¹²³⁴⁵⁶⁷⁸⁹")},
    "\U00100078": "²", "\U00100079": "²", "\U0010007a": "³",
    "\U001001f2": "∫", "\U001001f5": "∫", "\U001001f8": "∫", "\U00100227": "∫",
    "\U001001fc": "√", "\U0010025f": "|",
    "\U00100282": "[", "\U00100284": "[", "\U00100285": "]", "\U00100287": "]",
    "\U00100288": "{", "\U0010028b": "}",
    # Typography & box-drawing normalizations
    "\u2015": "—", "\u2500": "—", "\u2e3a": "—", "\u2550": "=", "\u2794": "→",
    "\u210e": "h", "\u22c5": "·", "\u23d0": "|", "\ua7f7": "-", "\u20dd": "",
}
_PUA_TRANS = str.maketrans(_PUA_SYMBOL_MAP)


def sanitize_question_text(text: str) -> str:
    """Clean PDF-scraped unadapted chars (Symbol PUA, Cambria Math CID, ¬, #####, U+FFFD, math italic, tall brackets) for crisp reading."""
    if not text:
        return ""
    s = _html.unescape(str(text))
    # Remove invisible control characters, soft hyphens, bidi/math invisible operators except \n and \t
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", s)
    s = re.sub(r"[\u00ad\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]", "", s)
    s = s.replace("\u00a0", " ")

    # Remove FUVEST / exam-scrape question delimiters ("#####") and soft line-break markers ("¬")
    s = re.sub(r"\s*#{3,}\s*", " ", s)
    s = re.sub(r"¬(?=\s|$)", "", s)
    s = s.replace("¬", "")

    # Strip duplicated leading question numbers/headers at start of statement ("{56}\n...", "10ª QUESTÃO\n...", "QUESTÃO 04\n...", "05\n...", "11.\n...")
    s = re.sub(r"^\s*\{\s*\d{1,3}\s*\}\s*\n+", "", s)
    s = re.sub(r"^\s*\d{1,3}\s*[ªº°a]\s*(?:QUEST[ÃA]O|Quest[ãa]o)\s*[-–.:)]?\s*\n+", "", s)
    s = re.sub(r"^\s*(?:QUEST[ÃA]O|Quest[ãa]o|Q\.)\s*\d{1,3}\s*[-–.:)]?\s*\n+", "", s)
    s = re.sub(r"^\s*\d{1,3}\.?\s*\n+(?=[A-ZÁÉÍÓÚÂÊÔÃÕÇ\"'“‘(])", "", s)

    # Vector arrow sitting on its own line above a single letter (\uf072\nF -> F⃗)
    s = re.sub(r"\uf072\s*\n\s*([A-Za-z])\b", r"\1⃗", s)
    # Collapse Cambria Math overline sequences (തതത -> ̄) before translation
    s = re.sub(r"\u0d24+", "\u0304", s)
    # Option bullet glyphs at start of line (\uf061..\uf064 followed by space/text, not Greek sequence)
    s = re.sub(r"(?m)^[\t ]*\uf061(?=\s*[A-Za-zÀ-ÿ])", "a) ", s)
    s = re.sub(r"(?m)^[\t ]*\uf062(?=\s*[A-Za-zÀ-ÿ])", "b) ", s)
    s = re.sub(r"(?m)^[\t ]*\uf063(?=\s*[A-Za-zÀ-ÿ])", "c) ", s)
    s = re.sub(r"(?m)^[\t ]*\uf064(?=\s*[A-Za-zÀ-ÿ])", "d) ", s)
    s = re.sub(r"(?m)^[\t ]*\uf065(?=\s*[A-Za-zÀ-ÿ])", "e) ", s)

    # Translate Adobe Symbol PUA & Cambria Math shifted glyphs
    s = s.translate(_PUA_TRANS)
    # Collapse duplicate combining vector arrows / overlines (E⃗⃗ -> E⃗, MN̅̅̅ -> MN̅)
    s = re.sub(r"\u20d7{2,}", "\u20d7", s)
    s = re.sub(r"\u0305{2,}", "\u0305", s)
    s = re.sub(r"\u0304{2,}", "\u0304", s)
    # Strip any remaining unknown PUA / Supplementary PUA boxes
    s = re.sub(r"[\ue000-\uf8ff\U000f0000-\U0010ffff]", "", s)

    # Recover 16-bit truncated Mathematical Alphanumeric Symbols stored in Hangul range (U+D400..U+D7FF -> U+1D400..U+1D7FF)
    s = re.sub(
        r"[\ud400-\ud7ff]",
        lambda m: unicodedata.normalize("NFKC", chr(ord(m.group(0)) + 0x10000)),
        s,
    )
    # Normalize Mathematical Alphanumeric Symbols (𝑥, 𝑎, 𝐴, 𝑓, etc.) to standard ASCII so PDFs never show tofu boxes
    s = re.sub(
        r"[\U0001d400-\U0001d7ff]",
        lambda m: unicodedata.normalize("NFKC", m.group(0)),
        s,
    )
    # Strip remaining unmapped CID scrape leaks from non-Latin scripts & ZapfDingbats noise
    s = re.sub(r"[\u06d6-\u0eff\u1200-\u137f\u260e\u2701-\u2727\u2729-\u274f\u2751-\u2757]", "", s)

    # Recover common replacement characters (U+FFFD) in Brazilian math/exam contexts
    if "\ufffd" in s:
        s = re.sub(r"(∈|∉|⊂|⊃|⊆|⊇|:|→|⇒)\s*\ufffd", r"\1 ℝ", s)
        s = re.sub(r"\ufffd(\s*(?:→|⇒|\+|\*|²|³|\^|\-))", r"ℝ\1", s)
        s = re.sub(r"\b([A-Za-z])\s*:\s*\ufffd", r"\1 : ℝ", s)
        s = s.replace("\ufffd", "")

    # Combine decomposed Portuguese diacritics (ç -> ç, ã -> ã) and fix acute-as-apostrophe (d´água -> d'água)
    s = unicodedata.normalize("NFC", s)
    s = re.sub(r"(?<=[A-Za-zÀ-ÿ])´(?=[A-Za-zÀ-ÿ])", "'", s)

    # Adapt degree circle (◦C -> °C, 30◦ -> 30°), em-dash bar (⎯ -> —), dot (∙ -> ·), [h] ellipsis
    s = re.sub(r"◦(?=[CFK\b])", "°", s)
    s = re.sub(r"(\d)\s*◦", r"\1°", s)
    s = s.replace("⎯", "—").replace("∙", "·")
    s = re.sub(r"\[h\]", "[...]", s)

    # Normalize fragmented PDF tall math parentheses/brackets/braces into clean standard delimiters
    s = re.sub(r"[⎛⎜⎝]+", "(", s)
    s = re.sub(r"[⎞⎟⎠]+", ")", s)
    s = re.sub(r"[⎡⎢⎣]+", "[", s)
    s = re.sub(r"[⎤⎥⎦]+", "]", s)
    s = re.sub(r"[⎧⎨⎩]+", "{", s)
    s = s.replace("⎪", "|")
    # Remove isolated redundant delimiter-only lines caused by tall multi-line PDF glyphs (e.g. "(", ")", "),", "].")
    s = re.sub(r"(?m)^[\t ]*[()\[\]{}|]{1,2}[\t ]*[,;:.]?[\t ]*$", "", s)

    # Clean broken whitespace & excessive blank lines
    s = re.sub(r"[ \t]+\n", "\n", s)
    s = re.sub(r"\n[ \t]+", "\n", s)
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)

    # Reflow broken mid-sentence soft PDF line wraps into clean prose while preserving lists/poems/math
    lines = s.strip().split("\n")
    if len(lines) > 1:
        merged: list[str] = [lines[0]]
        for cur in lines[1:]:
            prev = merged[-1]
            cur_s = cur.strip()
            prev_s = prev.strip()
            if (
                prev_s
                and cur_s
                and len(prev_s) >= 42
                and prev_s[-1] not in ".:?!;="
                and re.match(r"^[a-záéíóúâêôãõç,;]", cur_s)
                and not re.match(r"^[a-e]\)\s+", cur_s)
            ):
                merged[-1] = f"{prev_s} {cur_s}"
            else:
                merged.append(cur)
        s = "\n".join(merged)
    return s.strip()


_PLACEHOLDER_OPT_RE = re.compile(r"^alternativa\s+[a-e]\.?$", re.IGNORECASE)
_LINE_OPT_RE = re.compile(r"^[\t ]*(?:\(([A-Ea-e])\)|([A-Ea-e])\))[\t ]+(.+)$")
_INLINE_OPT_SPLIT_RE = re.compile(r"(?:^|\s)(?:\(([A-Ea-e])\)|([a-e])\))\s+")


def is_placeholder_options(options: dict[str, str] | None) -> bool:
    if not options or not isinstance(options, dict):
        return True
    vals = [str(v or "").strip() for v in options.values() if str(v or "").strip()]
    if not vals:
        return True
    return all(bool(_PLACEHOLDER_OPT_RE.match(v)) for v in vals)


_PHYSICS_CHEM_SYM_BEFORE_E_RE = re.compile(
    r"\b(?:carga|elementar|energia|el[ée]trica|el[ée]trico|campo|potencial|m[óo]dulo|"
    r"for[çc]a|el[ée]tron|vitamina|grupo|classe|classes|ponto|v[ée]rtice|plano|reta|"
    r"elemento|subst[âa]ncia|constante|n[úu]mero|base|logaritmo)\s*$",
    re.IGNORECASE,
)


def repair_merged_options(options: dict[str, str] | None) -> dict[str, str]:
    """
    Splits an option that was accidentally glued onto the end of the previous option
    (most commonly E glued onto D, e.g. 'I e II (E) I e III' or '5 e)7' or 'text. ( E) other')
    while preserving genuine 4-option (A-D) questions and avoiding physics/math false positives
    such as 'carga elementar (e) = ...' or 'energia elétrica (E) é ...'.
    """
    if not options or not isinstance(options, dict):
        return {}
    out: dict[str, str] = {str(k).strip().upper()[:1]: str(v or "").strip() for k, v in options.items() if str(k).strip()}

    for cur_l, nxt_l in (("A", "B"), ("B", "C"), ("C", "D"), ("D", "E")):
        cur_val = out.get(cur_l, "").strip()
        nxt_val = out.get(nxt_l, "").strip()
        nxt_missing = (not nxt_val) or bool(_PLACEHOLDER_OPT_RE.match(nxt_val))
        if not cur_val or not nxt_missing:
            continue

        # Match explicit option markers: "(E) text", "( E) text", "e) text", "E) text", or compact "5 e)7"
        # Deliberately avoid bare "E -" or "E." in prose (too many chemistry/social-class false positives).
        pat = re.compile(
            rf"(?P<sep>\s+|(?<=[.;,!?]))(?P<marker>\(\s*{nxt_l}\s*\)|{nxt_l}\)|{nxt_l.lower()}\))\s*(?P<rest>.+)$",
            re.DOTALL,
        )
        m = pat.search(cur_val)
        if not m:
            continue

        left = cur_val[: m.start()].strip(" ,;-–—\t\n")
        marker = m.group("marker").strip()
        right = m.group("rest").strip()
        if not left or not right:
            continue

        # False-positive guard for parenthesized scientific symbols like "(e) = 1,6..." or "energia elétrica (E) é..."
        if marker.startswith("("):
            if re.match(r"^[=<>≈≅±+\-×·/]", right):
                continue
            if _PHYSICS_CHEM_SYM_BEFORE_E_RE.search(left):
                continue
            if re.match(r"^(?:é|são|foi|eram|está|estão|tem|têm|pode|podem|representa|indica|corresponde|vale)\b", right, re.I):
                if len(left) < 40 and not re.search(r"[.!?]$", cur_val[: m.start()].strip()):
                    continue

        out[cur_l] = left
        out[nxt_l] = right

    return {k: out[k] for k in sorted(out.keys()) if out[k]}


def _extract_embedded_options(
    statement: str, options: dict[str, str]
) -> tuple[str, dict[str, str]]:
    """Recovers real options accidentally embedded in the tail of `statement` when `options` only has placeholders."""
    if not statement or not is_placeholder_options(options):
        return statement, repair_merged_options(options)

    lines = statement.split("\n")
    # Strategy A: Line-based option block near the end of statement (handles 1-col & 2-col scrambled order like a,c,b,d)
    first_a_idx = -1
    min_start = max(0, int(len(lines) * 0.25))
    for i in range(len(lines) - 1, min_start - 1, -1):
        m = _LINE_OPT_RE.match(lines[i].strip())
        if m and (m.group(1) or m.group(2)).upper() == "A":
            first_a_idx = i
            break

    if first_a_idx >= 0:
        extracted: dict[str, str] = {}
        cur_letter: str | None = None
        valid_block = True
        for ln in lines[first_a_idx:]:
            s_ln = ln.strip()
            if not s_ln:
                continue
            m = _LINE_OPT_RE.match(s_ln)
            if m:
                letter = (m.group(1) or m.group(2)).upper()
                val = m.group(3).strip()
                if letter in extracted:
                    valid_block = False
                    break
                extracted[letter] = val
                cur_letter = letter
            elif cur_letter:
                # Continuation line of previous option (skip garbage footer banners)
                if len(s_ln) > 12 and s_ln.isupper() and not any(ch.isdigit() for ch in s_ln):
                    continue
                extracted[cur_letter] = f"{extracted[cur_letter]} {s_ln}".strip()
            else:
                valid_block = False
                break

        if valid_block and len(extracted) >= 3 and "A" in extracted and "B" in extracted:
            ordered = repair_merged_options({k: extracted[k] for k in sorted(extracted.keys())})
            new_stmt = "\n".join(lines[:first_a_idx]).strip()
            if len(new_stmt) >= 20:
                return new_stmt, ordered

    # Strategy B: Single-line inline options on the last line (e.g. "a) -7 b) -1 c) 1 d) 2 e) 7")
    last_line = lines[-1].strip()
    matches = list(_INLINE_OPT_SPLIT_RE.finditer(last_line))
    if len(matches) >= 4:
        extracted_inline: dict[str, str] = {}
        for idx_m, m in enumerate(matches):
            letter = (m.group(1) or m.group(2)).upper()
            start_v = m.end()
            end_v = matches[idx_m + 1].start() if idx_m + 1 < len(matches) else len(last_line)
            val = last_line[start_v:end_v].strip()
            if val and letter not in extracted_inline:
                extracted_inline[letter] = val
        if len(extracted_inline) >= 4 and "A" in extracted_inline and "B" in extracted_inline:
            prefix = last_line[: matches[0].start()].strip()
            head_lines = lines[:-1]
            if prefix:
                head_lines.append(prefix)
            new_stmt = "\n".join(head_lines).strip()
            if len(new_stmt) >= 20:
                return new_stmt, repair_merged_options({k: extracted_inline[k] for k in sorted(extracted_inline.keys())})

    return statement, repair_merged_options(options)


def format_exam_edition(edition: str | None) -> str:
    """Converts raw scraped edition slugs (e.g. 'prova1fase2025objetiva', 'f1') into clean Brazilian labels."""
    raw = str(edition or "").strip()
    if not raw:
        return ""
    low = raw.lower()
    # Keep already-clean official labels
    clean_known = {
        "regular": "",
        "tradicional": "Tradicional",
        "2ª aplicação / ppl": "2ª Aplicação (PPL)",
        "ppl": "PPL",
        "digital": "Digital",
        "libras": "Libras",
        "ledor / acessível": "Acessível",
        "reaplicação": "Reaplicação",
        "primeira fase": "1ª Fase",
        "segunda fase": "2ª Fase",
        "1ª fase": "1ª Fase",
        "2ª fase": "2ª Fase",
        "f1": "1ª Fase",
        "f2": "2ª Fase",
        "dia1": "1º Dia",
        "dia2": "2º Dia",
        "1º dia": "1º Dia",
        "2º dia": "2º Dia",
    }
    if low in clean_known:
        return clean_known[low]
    if low in {"prova", "banco de questoes", "banco de questões", "questoes", "questões", "1s", "2s", "geral"}:
        return ""
    if re.search(r"(?:1\s*fase|fase\s*1|primeira\s*fase)", low):
        return "Simulado 1ª Fase" if "simulado" in low else "1ª Fase"
    if re.search(r"(?:2\s*fase|fase\s*2|segunda\s*fase)", low):
        return "Simulado 2ª Fase" if "simulado" in low else "2ª Fase"
    if re.search(r"\bdia\s*1\b", low):
        return "1º Dia"
    if re.search(r"\bdia\s*2\b", low):
        return "2º Dia"
    # Hide ugly unspaced filename slugs (e.g. "conhecimentos3", "provaobj2024v2")
    if " " not in raw and (len(raw) >= 12 or re.search(r"[a-z]\d", low)):
        return ""
    return raw


_OCR_GARBAGE_RE = re.compile(
    r"(?:"
    r"\(\s*\)\s*(?:e|ou|por|de|,|\.|é|\(\s*\))"
    r"|\b[A-E]\s*\(\s*\)\s*"
    r"|^(?:Il|IH|HI|l-|I-|\|-)\.\s*"
    r"|\b(?:çom|istó|mzn|ms<n|Ceilx|nj%|Bjtw|Ovalorde|Apenasle|mn=3'|a«)\b"
    r"|Processo\s+Seletivo\s+EFOMM|PROVA\s+DE\s+F[ÍI]SICA"
    r"|^RESPOSTA\s*\n\s*Rascunho\b"
    r"|[a-z]{22,}"
    r"|\bF\s*\(x\)\s*=\s*J\b"
    r"|f\(k\)\s*=\s*k\?"
    r")",
    re.MULTILINE,
)


def is_ocr_garbled_question(statement: str, options: dict[str, str] | None = None) -> bool:
    """Detects scanned-PDF OCR corruption or stripped math equations where the official PDF crop image is far cleaner."""
    blob = f"{statement or ''}\n" + "\n".join(str(v or "") for v in (options or {}).values())
    if _OCR_GARBAGE_RE.search(blob):
        return True
    # Multiple empty parenthesized math slots e.g. "então ( ) ." + "forma ( ) ,"
    if len(re.findall(r"\(\s*\)", statement or "")) >= 2:
        return True
    # Garbled symbol noise in options (e.g. "nj% a] |", "+ o dB] o)")
    for v in (options or {}).values():
        vs = str(v or "").strip()
        if vs and re.search(r"[\[\]|%]{2,}|\b[A-Z]{2,}\s+[A-Z]{2,}\s+[A-Z]{2,}\b", vs):
            return True
    return False


def _decode_question_row(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    d = dict(row)
    d["statement"] = sanitize_question_text(d.get("statement") or "")
    try:
        raw_opts = json.loads(d.pop("options_json", "{}"))
        if isinstance(raw_opts, dict):
            d["options"] = {k: sanitize_question_text(v) for k, v in raw_opts.items()}
        else:
            d["options"] = {}
    except json.JSONDecodeError:
        d["options"] = {}
    d["statement"], d["options"] = _extract_embedded_options(d["statement"], d["options"])
    d["options_are_placeholders"] = is_placeholder_options(d["options"])
    d["exam_edition_display"] = format_exam_edition(d.get("exam_edition"))
    img_u = str(d.get("image_url") or "").strip()
    # Every /api/question-images/bsvaz/ image is a complete official PDF crop (statement + equations + figures + options),
    # so rendering it directly avoids BOTH OCR corruption AND duplicated text+image blocks!
    d["prefer_image_render"] = bool(img_u.startswith("/api/question-images/bsvaz/"))
    if d.get("bizu_solution"):
        d["bizu_solution"] = sanitize_question_text(d["bizu_solution"])
    if d.get("detailed_solution"):
        d["detailed_solution"] = sanitize_question_text(d["detailed_solution"])
    return d


def count_questions() -> int:
    with get_conn() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0])


def insert_questions_bulk(items: list[dict[str, Any]], profile_id: int | None = None) -> int:
    """Inserts questions while skipping duplicates by code or identical statement prefix."""
    now_iso = utc_now()
    inserted = 0
    with get_conn() as conn:
        existing_codes = {
            r[0] for r in conn.execute("SELECT code FROM questions WHERE code != ''").fetchall()
        }
        existing_stmts = {
            _normalize_text(r[0])[:110] for r in conn.execute("SELECT statement FROM questions").fetchall()
        }
        for idx, q in enumerate(items):
            stmt = str(q.get("statement") or "").strip()
            if len(stmt) < 12:
                continue
            code = str(q.get("code") or "").strip()
            stmt_key = _normalize_text(stmt)[:110]
            if (code and code in existing_codes) or stmt_key in existing_stmts:
                continue
            if not code:
                prefix = {"enem": "EN", "vestibular": "VS", "militar": "ML"}.get(
                    str(q.get("exam_category") or "enem").lower(), "MI"
                )
                code = f"{prefix}{abs(hash(stmt_key)) % 9000 + 1000}"
            opts = q.get("options") or {}
            conn.execute(
                """
                INSERT INTO questions (
                    profile_id, code, exam_name, exam_year, exam_category, exam_edition, difficulty,
                    subject, topic, subtopic, statement, image_url, image_svg, options_json,
                    correct_option, bizu_solution, detailed_solution, source, lesson_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    profile_id,
                    code,
                    str(q.get("exam_name") or "ENEM").strip(),
                    int(q.get("exam_year") or 2024),
                    str(q.get("exam_category") or "enem").strip().lower(),
                    str(q.get("exam_edition") or "").strip(),
                    str(q.get("difficulty") or "facil").strip().lower(),
                    str(q.get("subject") or "Geral").strip(),
                    str(q.get("topic") or "").strip(),
                    str(q.get("subtopic") or "").strip(),
                    stmt,
                    str(q.get("image_url") or "").strip(),
                    str(q.get("image_svg") or "").strip(),
                    json.dumps(opts, ensure_ascii=False),
                    str(q.get("correct_option") or "A").strip().upper()[:1],
                    str(q.get("bizu_solution") or "").strip(),
                    str(q.get("detailed_solution") or "").strip(),
                    str(q.get("source") or "acervo").strip(),
                    int(q["lesson_id"]) if q.get("lesson_id") else None,
                    now_iso,
                ),
            )
            existing_codes.add(code)
            existing_stmts.add(stmt_key)
            inserted += 1
    return inserted


def create_question(profile_id: int | None, data: dict[str, Any]) -> dict[str, Any]:
    now_iso = utc_now()
    code = str(data.get("code") or "").strip()
    if not code:
        code = f"MI{abs(hash(data['statement'] + now_iso)) % 9000 + 1000}"
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO questions (
                profile_id, code, exam_name, exam_year, exam_category, exam_edition, difficulty,
                subject, topic, subtopic, statement, image_url, image_svg, options_json,
                correct_option, bizu_solution, detailed_solution, source, source_url, lesson_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                profile_id,
                code,
                str(data.get("exam_name") or "ENEM").strip(),
                int(data.get("exam_year") or 2024),
                str(data.get("exam_category") or "enem").strip().lower(),
                str(data.get("exam_edition") or "").strip(),
                str(data.get("difficulty") or "facil").strip().lower(),
                str(data.get("subject") or "Geral").strip(),
                str(data.get("topic") or "").strip(),
                str(data.get("subtopic") or "").strip(),
                str(data["statement"]).strip(),
                str(data.get("image_url") or "").strip(),
                str(data.get("image_svg") or "").strip(),
                json.dumps(data.get("options") or {}, ensure_ascii=False),
                str(data.get("correct_option") or "A").strip().upper()[:1],
                str(data.get("bizu_solution") or "").strip(),
                str(data.get("detailed_solution") or "").strip(),
                str(data.get("source") or "manual").strip(),
                str(data.get("source_url") or "").strip(),
                int(data["lesson_id"]) if data.get("lesson_id") else None,
                now_iso,
            ),
        )
        row = conn.execute("SELECT * FROM questions WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _decode_question_row(row)


def bulk_insert_questions(items: list[dict[str, Any]], profile_id: int | None = None) -> int:
    """Fast, low-RAM batch insertion deduplicated by question code."""
    if not items:
        return 0
    now_iso = utc_now()
    with get_conn() as conn:
        existing_codes = {
            r[0]
            for r in conn.execute("SELECT code FROM questions WHERE code != ''").fetchall()
        }
        batch: list[tuple[Any, ...]] = []
        for q in items:
            code = str(q.get("code") or "").strip()
            if code and code in existing_codes:
                continue
            if code:
                existing_codes.add(code)
            batch.append(
                (
                    profile_id,
                    code,
                    str(q.get("exam_name") or "ENEM").strip(),
                    int(q.get("exam_year") or 2024),
                    str(q.get("exam_category") or "enem").strip().lower(),
                    str(q.get("exam_edition") or "").strip(),
                    str(q.get("difficulty") or "medio").strip().lower(),
                    str(q.get("subject") or "Geral").strip(),
                    str(q.get("topic") or "").strip(),
                    str(q.get("subtopic") or "").strip(),
                    str(q["statement"]).strip(),
                    str(q.get("image_url") or "").strip(),
                    str(q.get("image_svg") or "").strip(),
                    json.dumps(q.get("options") or {}, ensure_ascii=False),
                    str(q.get("correct_option") or "").strip().upper()[:1],
                    str(q.get("bizu_solution") or "").strip(),
                    str(q.get("detailed_solution") or "").strip(),
                    str(q.get("source") or "acervo").strip(),
                    str(q.get("source_url") or "").strip(),
                    None,
                    now_iso,
                )
            )
        if batch:
            conn.executemany(
                """
                INSERT INTO questions (
                    profile_id, code, exam_name, exam_year, exam_category, exam_edition, difficulty,
                    subject, topic, subtopic, statement, image_url, image_svg, options_json,
                    correct_option, bizu_solution, detailed_solution, source, source_url, lesson_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                batch,
            )
    return len(batch)


def list_questions(
    profile_id: int,
    difficulty: str | None = None,
    exam_category: str | None = None,
    exam_name: str | None = None,
    exam_edition: str | None = None,
    exam_year: int | None = None,
    subject: str | None = None,
    topic: str | None = None,
    topics: list[str] | None = None,
    subtopics: list[str] | None = None,
    status: str | None = None,  # 'all' | 'unanswered' | 'correct' | 'wrong'
    code: str | None = None,
    search: str | None = None,
    only_errors: bool = False,
    only_unanswered: bool = False,
    list_id: int | None = None,
    lesson_id: int | None = None,
    random_order: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    where = ["(q.profile_id IS NULL OR q.profile_id = ?)", "ULOWER(q.subject) NOT IN ('redação', 'redacao')"]
    params: list[Any] = [profile_id]

    if difficulty:
        where.append("q.difficulty = ?")
        params.append(difficulty.strip().lower())
    if exam_category:
        where.append("q.exam_category = ?")
        params.append(exam_category.strip().lower())
    if exam_name:
        where.append("ULOWER(q.exam_name) = ?")
        params.append(exam_name.strip().lower())
    if exam_edition:
        where.append("ULOWER(q.exam_edition) LIKE ?")
        params.append(f"%{exam_edition.strip().lower()}%")
    if exam_year is not None:
        where.append("q.exam_year = ?")
        params.append(int(exam_year))
    if subject:
        where.append("ULOWER(q.subject) = ?")
        params.append(subject.strip().lower())
    if topic:
        where.append("ULOWER(q.topic) LIKE ?")
        params.append(f"%{topic.strip().lower()}%")

    raw_topics = [t.strip() for t in (topics or []) if t and t.strip()]
    paired_clauses: list[str] = []
    paired_params: list[Any] = []
    plain_topics: list[str] = []
    for entry in raw_topics:
        if "::" in entry:
            t_part, s_part = [p.strip().lower() for p in entry.split("::", 1)]
            if t_part and s_part:
                paired_clauses.append("(ULOWER(q.topic) = ? AND ULOWER(q.subtopic) = ?)")
                paired_params.extend([t_part, s_part])
            elif t_part:
                paired_clauses.append("(ULOWER(q.topic) = ?)")
                paired_params.append(t_part)
        else:
            plain_topics.append(entry.lower())

    clean_subtopics = [s.strip().lower() for s in (subtopics or []) if s and s.strip()]
    if paired_clauses:
        for pt in plain_topics:
            paired_clauses.append("(ULOWER(q.topic) = ?)")
            paired_params.append(pt)
        where.append("(" + " OR ".join(paired_clauses) + ")")
        params.extend(paired_params)
    elif plain_topics and clean_subtopics:
        t_conds = " OR ".join("ULOWER(q.topic) = ?" for _ in plain_topics)
        s_conds = " OR ".join("ULOWER(q.subtopic) = ?" for _ in clean_subtopics)
        where.append(f"(({t_conds}) AND ({s_conds}))")
        params.extend(plain_topics + clean_subtopics)
    elif plain_topics:
        t_conds = " OR ".join("ULOWER(q.topic) = ?" for _ in plain_topics)
        where.append(f"({t_conds})")
        params.extend(plain_topics)
    elif clean_subtopics:
        s_conds = " OR ".join("ULOWER(q.subtopic) = ?" for _ in clean_subtopics)
        where.append(f"({s_conds})")
        params.extend(clean_subtopics)

    join_extra = ""
    if list_id is not None:
        join_extra = "JOIN question_list_items qli ON qli.question_id = q.id AND qli.list_id = ?"
        params = [int(list_id)] + params

    fts_active = False
    if code:
        c_like = f"%{code.strip().lower()}%"
        where.append("ULOWER(q.code) LIKE ?")
        params.append(c_like)
    if search and search.strip():
        fts_query = _build_fts5_match_query(search)
        if fts_query:
            join_extra = f"{join_extra} JOIN questions_fts ON questions_fts.rowid = q.id".strip()
            where.append("questions_fts MATCH ?")
            params.append(fts_query)
            fts_active = True
        else:
            s_like = f"%{search.strip().lower()}%"
            where.append(
                "(ULOWER(q.statement) LIKE ? OR ULOWER(q.options_json) LIKE ? OR ULOWER(q.code) LIKE ? OR ULOWER(q.subject) LIKE ? OR ULOWER(q.topic) LIKE ? OR ULOWER(q.subtopic) LIKE ? OR ULOWER(q.exam_name) LIKE ?)"
            )
            params.extend([s_like, s_like, s_like, s_like, s_like, s_like, s_like])
    if lesson_id is not None:
        where.append("q.lesson_id = ?")
        params.append(int(lesson_id))

    eff_status = (status or "").strip().lower()
    if only_errors:
        where.append(
            """
            EXISTS (
                SELECT 1 FROM question_attempts qa
                WHERE qa.profile_id = ? AND qa.question_id = q.id AND qa.in_error_notebook = 1
                  AND qa.id = (SELECT MAX(id) FROM question_attempts qa2 WHERE qa2.profile_id = ? AND qa2.question_id = q.id)
            )
            """
        )
        params.extend([profile_id, profile_id])
    elif only_unanswered or eff_status == "unanswered":
        where.append(
            "NOT EXISTS (SELECT 1 FROM question_attempts qa WHERE qa.profile_id = ? AND qa.question_id = q.id)"
        )
        params.append(profile_id)
    elif eff_status == "correct":
        where.append(
            """
            EXISTS (
                SELECT 1 FROM question_attempts qa
                WHERE qa.profile_id = ? AND qa.question_id = q.id AND qa.is_correct = 1
                  AND qa.id = (SELECT MAX(id) FROM question_attempts qa2 WHERE qa2.profile_id = ? AND qa2.question_id = q.id)
            )
            """
        )
        params.extend([profile_id, profile_id])
    elif eff_status == "wrong":
        where.append(
            """
            EXISTS (
                SELECT 1 FROM question_attempts qa
                WHERE qa.profile_id = ? AND qa.question_id = q.id AND qa.is_correct = 0
                  AND qa.id = (SELECT MAX(id) FROM question_attempts qa2 WHERE qa2.profile_id = ? AND qa2.question_id = q.id)
            )
            """
        )
        params.extend([profile_id, profile_id])

    where_sql = " AND ".join(where)
    with get_conn() as conn:
        total = int(
            conn.execute(
                f"SELECT COUNT(*) FROM questions q {join_extra} WHERE {where_sql}",
                params,
            ).fetchone()[0]
        )
        order_sql = (
            "RANDOM()"
            if random_order
            else ("bm25(questions_fts) ASC, q.exam_year DESC, q.id ASC" if fts_active else "q.exam_year DESC, q.id ASC")
        )
        rows = conn.execute(
            f"""
            SELECT q.*
            FROM questions q
            {join_extra}
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT ? OFFSET ?
            """,
            params + [int(limit), int(offset)],
        ).fetchall()

        q_ids = [int(r["id"]) for r in rows]
        latest_attempts: dict[int, dict[str, Any]] = {}
        list_memberships: dict[int, list[int]] = {}
        if q_ids:
            ph = ",".join("?" for _ in q_ids)
            att_rows = conn.execute(
                f"""
                SELECT qa.*
                FROM question_attempts qa
                WHERE qa.profile_id = ? AND qa.question_id IN ({ph})
                  AND qa.id IN (
                      SELECT MAX(id) FROM question_attempts
                      WHERE profile_id = ? AND question_id IN ({ph})
                      GROUP BY question_id
                  )
                """,
                [profile_id] + q_ids + [profile_id] + q_ids,
            ).fetchall()
            for ar in att_rows:
                latest_attempts[int(ar["question_id"])] = dict(ar)

            mem_rows = conn.execute(
                f"""
                SELECT qli.question_id, qli.list_id
                FROM question_list_items qli
                JOIN question_lists ql ON ql.id = qli.list_id
                WHERE ql.profile_id = ? AND qli.question_id IN ({ph})
                """,
                [profile_id] + q_ids,
            ).fetchall()
            for mr in mem_rows:
                list_memberships.setdefault(int(mr["question_id"]), []).append(int(mr["list_id"]))

    items = []
    for r in rows:
        d = _decode_question_row(r)
        att = latest_attempts.get(d["id"])
        d["last_attempt"] = att
        d["in_error_notebook"] = bool(att and att.get("in_error_notebook"))
        d["list_ids"] = list_memberships.get(d["id"], [])
        items.append(d)

    return {"total": total, "items": items}


def get_question_bank_facets(profile_id: int) -> dict[str, Any]:
    with get_conn() as conn:
        subj_rows = conn.execute(
            """
            SELECT subject, COUNT(*) AS cnt
            FROM questions
            WHERE (profile_id IS NULL OR profile_id = ?)
              AND subject != ''
              AND ULOWER(subject) NOT IN ('redação', 'redacao')
            GROUP BY subject
            ORDER BY cnt DESC, subject ASC
            """,
            (profile_id,),
        ).fetchall()
        subjects = [r[0] for r in subj_rows]
        subject_counts = {r[0]: int(r[1]) for r in subj_rows}

        exam_rows = conn.execute(
            """
            SELECT exam_name, exam_category, COUNT(*) AS cnt
            FROM questions
            WHERE (profile_id IS NULL OR profile_id = ?) AND exam_name != ''
            GROUP BY exam_name, exam_category
            ORDER BY cnt DESC, exam_name ASC
            """,
            (profile_id,),
        ).fetchall()
        exams = list(dict.fromkeys(r[0] for r in exam_rows))
        exam_details = [{"name": r[0], "category": r[1], "count": int(r[2])} for r in exam_rows]

        raw_editions = [
            r[0]
            for r in conn.execute(
                """
                SELECT DISTINCT exam_edition
                FROM questions
                WHERE (profile_id IS NULL OR profile_id = ?) AND exam_category = 'enem' AND exam_edition != ''
                ORDER BY exam_edition ASC
                """,
                (profile_id,),
            ).fetchall()
        ]
        editions = list(dict.fromkeys(raw_editions))
        years = [
            int(r[0])
            for r in conn.execute(
                """
                SELECT DISTINCT exam_year
                FROM questions
                WHERE (profile_id IS NULL OR profile_id = ?) AND exam_year > 0
                ORDER BY exam_year DESC
                """,
                (profile_id,),
            ).fetchall()
        ]
        tax_rows = conn.execute(
            """
            SELECT subject, topic, subtopic, COUNT(*) AS cnt
            FROM questions
            WHERE (profile_id IS NULL OR profile_id = ?) AND subject != '' AND topic != ''
            GROUP BY subject, topic, subtopic
            ORDER BY subject ASC, cnt DESC
            """,
            (profile_id,),
        ).fetchall()
        taxonomy: dict[str, dict[str, list[str]]] = {}
        for tr in tax_rows:
            s_name, t_name, st_name = tr[0], tr[1], tr[2]
            t_map = taxonomy.setdefault(s_name, {})
            st_list = t_map.setdefault(t_name, [])
            if st_name and st_name not in st_list:
                st_list.append(st_name)

        by_diff = {
            r[0]: int(r[1])
            for r in conn.execute(
                "SELECT difficulty, COUNT(*) FROM questions WHERE (profile_id IS NULL OR profile_id = ?) GROUP BY difficulty",
                (profile_id,),
            ).fetchall()
        }
        by_cat = {
            r[0]: int(r[1])
            for r in conn.execute(
                "SELECT exam_category, COUNT(*) FROM questions WHERE (profile_id IS NULL OR profile_id = ?) GROUP BY exam_category",
                (profile_id,),
            ).fetchall()
        }
        error_count = int(
            conn.execute(
                """
                SELECT COUNT(*) FROM question_attempts qa
                WHERE qa.profile_id = ? AND qa.in_error_notebook = 1
                  AND qa.id = (SELECT MAX(id) FROM question_attempts qa2 WHERE qa2.profile_id = ? AND qa2.question_id = qa.question_id)
                """,
                (profile_id, profile_id),
            ).fetchone()[0]
        )
    return {
        "subjects": subjects,
        "subject_counts": subject_counts,
        "exams": exams,
        "exam_details": exam_details,
        "editions": editions,
        "years": years,
        "taxonomy": taxonomy,
        "by_difficulty": {
            "facil": by_diff.get("facil", 0),
            "medio": by_diff.get("medio", 0),
            "dificil": by_diff.get("dificil", 0),
        },
        "by_category": {
            "enem": by_cat.get("enem", 0),
            "vestibular": by_cat.get("vestibular", 0),
            "militar": by_cat.get("militar", 0),
        },
        "total": sum(by_diff.values()),
        "error_notebook_count": error_count,
    }


def _sync_question_error_review(
    conn: sqlite3.Connection,
    profile_id: int,
    question_id: int,
    is_correct: int,
    selected_option: str,
) -> dict[str, Any] | None:
    """
    Automatic Ebbinghaus spaced-repetition engine for every missed question:
    - Any wrong answer enters/resets at stage 0 ('horas' / today) so the student must redo it.
    - Each correct redo advances along the Ebbinghaus graph:
      horas (0d) -> 24h (+1d) -> 1_semana (+7d) -> 1_mes (+30d) -> concluida (Dominada!).
    """
    now_iso = utc_now()
    today = datetime.now().date()
    today_str = today.isoformat()
    existing = conn.execute(
        "SELECT * FROM question_error_reviews WHERE profile_id = ? AND question_id = ?",
        (profile_id, question_id),
    ).fetchone()

    if not is_correct:
        first_stage, _order, first_days, first_label = EBBINGHAUS_STAGES[0]
        due_str = (today + timedelta(days=first_days)).isoformat()
        if existing:
            conn.execute(
                """
                UPDATE question_error_reviews
                SET stage = ?, stage_index = 0, due_date = ?, status = 'pendente',
                    error_count = error_count + 1, correct_streak = 0,
                    last_selected_option = ?, last_error_at = ?, last_reviewed_at = ?
                WHERE id = ?
                """,
                (first_stage, due_str, selected_option, now_iso, now_iso, existing["id"]),
            )
            err_cnt = int(existing["error_count"]) + 1
        else:
            conn.execute(
                """
                INSERT INTO question_error_reviews (
                    profile_id, question_id, stage, stage_index, due_date, status,
                    error_count, correct_streak, last_selected_option, last_error_at, created_at
                ) VALUES (?, ?, ?, 0, ?, 'pendente', 1, 0, ?, ?, ?)
                """,
                (profile_id, question_id, first_stage, due_str, selected_option, now_iso, now_iso),
            )
            err_cnt = 1
        return {
            "action": "scheduled",
            "stage": first_stage,
            "stage_index": 0,
            "stage_label": first_label,
            "due_date": due_str,
            "status": "pendente",
            "error_count": err_cnt,
            "message": f"Erro salvo na Revisão Espaçada ({first_label}) — refaça esta questão na aba Revisão para avançar na Curva de Ebbinghaus.",
        }

    # Correct answer: advance if this question was scheduled in spaced error review!
    if existing and existing["status"] == "pendente":
        cur_idx = int(existing["stage_index"] or 0)
        next_idx = cur_idx + 1
        new_streak = int(existing["correct_streak"] or 0) + 1
        if next_idx < len(EBBINGHAUS_STAGES):
            next_stage, _order, next_days, next_label = EBBINGHAUS_STAGES[next_idx]
            next_due = (today + timedelta(days=next_days)).isoformat()
            conn.execute(
                """
                UPDATE question_error_reviews
                SET stage = ?, stage_index = ?, due_date = ?, status = 'pendente',
                    correct_streak = ?, last_selected_option = ?, last_reviewed_at = ?
                WHERE id = ?
                """,
                (next_stage, next_idx, next_due, new_streak, selected_option, now_iso, existing["id"]),
            )
            return {
                "action": "advanced",
                "stage": next_stage,
                "stage_index": next_idx,
                "stage_label": next_label,
                "due_date": next_due,
                "status": "pendente",
                "correct_streak": new_streak,
                "message": f"Acertou na revisão! Avançou na Curva de Ebbinghaus → próximo marco: {next_label} ({next_due}).",
            }
        else:
            conn.execute(
                """
                UPDATE question_error_reviews
                SET stage = '1_mes', stage_index = 4, due_date = ?, status = 'concluida',
                    correct_streak = ?, last_selected_option = ?, last_reviewed_at = ?
                WHERE id = ?
                """,
                (today_str, new_streak, selected_option, now_iso, existing["id"]),
            )
            return {
                "action": "mastered",
                "stage": "concluida",
                "stage_index": 4,
                "stage_label": "Dominada",
                "due_date": today_str,
                "status": "concluida",
                "correct_streak": new_streak,
                "message": "Questão dominada em todos os 4 marcos da Curva de Ebbinghaus (Horas → 24h → 1 Sem → 1 Mês)!",
            }
    return None


def rate_question_error_review(
    profile_id: int,
    question_id: int,
    rating: str,
) -> dict[str, Any]:
    """
    Anki-style spaced-repetition scheduling for missed questions in 'Banco de questões - erros':
    - 'errei'   -> resets to 'horas' (today, 0d)
    - 'dificil' -> schedules '24h' (+1d)
    - 'medio'   -> schedules '1_semana' (+7d)
    - 'facil'   -> schedules '1_mes' (+30d), or marks 'concluida' (Dominada) if already at '1_mes'
    """
    r = (rating or "medio").strip().lower()
    if r not in ("errei", "dificil", "medio", "facil"):
        r = "medio"

    now_iso = utc_now()
    today = datetime.now().date()
    today_str = today.isoformat()

    with get_conn() as conn:
        existing = conn.execute(
            "SELECT * FROM question_error_reviews WHERE profile_id = ? AND question_id = ?",
            (profile_id, question_id),
        ).fetchone()
        if not existing:
            conn.execute(
                """
                INSERT INTO question_error_reviews (
                    profile_id, question_id, stage, stage_index, due_date, status,
                    error_count, correct_streak, last_selected_option, last_error_at, created_at
                ) VALUES (?, ?, 'horas', 0, ?, 'pendente', 1, 0, '', ?, ?)
                """,
                (profile_id, question_id, today_str, now_iso, now_iso),
            )
            existing = conn.execute(
                "SELECT * FROM question_error_reviews WHERE profile_id = ? AND question_id = ?",
                (profile_id, question_id),
            ).fetchone()

        cur_idx = int(existing["stage_index"] or 0)
        cur_streak = int(existing["correct_streak"] or 0)

        if r == "errei":
            stage, s_idx, days, label, status = "horas", 0, 0, "Horas depois (Refazer Hoje)", "pendente"
            new_streak = 0
        elif r == "dificil":
            stage, s_idx, days, label, status = "24h", 1, 1, "24 horas", "pendente"
            new_streak = cur_streak + 1
        elif r == "medio":
            stage, s_idx, days, label, status = "1_semana", 2, 7, "1 semana", "pendente"
            new_streak = cur_streak + 1
        else:  # 'facil'
            if cur_idx >= 3:
                stage, s_idx, days, label, status = "1_mes", 4, 0, "Dominada", "concluida"
            else:
                stage, s_idx, days, label, status = "1_mes", 3, 30, "1 mês", "pendente"
            new_streak = cur_streak + 1

        due_str = (today + timedelta(days=days)).isoformat()
        conn.execute(
            """
            UPDATE question_error_reviews
            SET stage = ?, stage_index = ?, due_date = ?, status = ?,
                correct_streak = ?, last_reviewed_at = ?
            WHERE id = ?
            """,
            (stage, s_idx, due_str, status, new_streak, now_iso, existing["id"]),
        )
        updated = conn.execute("SELECT * FROM question_error_reviews WHERE id = ?", (existing["id"],)).fetchone()

    if r != "errei":
        try:
            award_xp(profile_id, "question_error_review", 12, f"Revisão de erro ({label})")
        except Exception:
            pass

    return {
        "review": dict(updated),
        "rating": r,
        "stage": stage,
        "stage_index": s_idx,
        "stage_label": label,
        "due_date": due_str,
        "status": status,
        "message": (
            "Questão dominada na revisão espaçada!"
            if status == "concluida"
            else f"Agendada para revisão: {label} ({due_str})."
        ),
    }


def list_question_error_reviews(
    profile_id: int,
    status: str | None = None,
    stage: str | None = None,
) -> list[dict[str, Any]]:
    """
    Lists all missed questions tracked in Ebbinghaus spaced repetition.
    Automatically backfills any historical missed questions from `question_attempts`
    that were recorded before this table existed.
    """
    today_str = datetime.now().date().isoformat()
    now_iso = utc_now()
    with get_conn() as conn:
        # Backfill historical unresolved wrong answers (latest attempt is_correct = 0)
        missing = conn.execute(
            """
            SELECT qa.question_id, qa.selected_option, qa.created_at
            FROM question_attempts qa
            INNER JOIN (
                SELECT question_id, MAX(id) AS max_id
                FROM question_attempts
                WHERE profile_id = ?
                GROUP BY question_id
            ) latest ON latest.max_id = qa.id
            LEFT JOIN question_error_reviews qer
                   ON qer.profile_id = qa.profile_id AND qer.question_id = qa.question_id
            WHERE qa.profile_id = ? AND qa.is_correct = 0 AND qer.id IS NULL
            """,
            (profile_id, profile_id),
        ).fetchall()
        for m in missing:
            conn.execute(
                """
                INSERT OR IGNORE INTO question_error_reviews (
                    profile_id, question_id, stage, stage_index, due_date, status,
                    error_count, correct_streak, last_selected_option, last_error_at, created_at
                ) VALUES (?, ?, 'horas', 0, ?, 'pendente', 1, 0, ?, ?, ?)
                """,
                (profile_id, m["question_id"], today_str, m["selected_option"] or "", m["created_at"] or now_iso, now_iso),
            )

        query = """
            SELECT qer.id AS review_id, qer.stage, qer.stage_index, qer.due_date, qer.status,
                   qer.error_count, qer.correct_streak, qer.last_selected_option,
                   qer.last_error_at, qer.last_reviewed_at,
                   q.*
            FROM question_error_reviews qer
            JOIN questions q ON q.id = qer.question_id
            WHERE qer.profile_id = ?
        """
        params: list[Any] = [profile_id]
        if status:
            query += " AND qer.status = ?"
            params.append(status)
        if stage:
            query += " AND qer.stage = ?"
            params.append(stage)
        query += " ORDER BY CASE WHEN qer.status = 'pendente' THEN 0 ELSE 1 END, qer.due_date ASC, qer.stage_index ASC, qer.error_count DESC"
        rows = conn.execute(query, params).fetchall()

    stage_labels = {s: lbl for s, _o, _d, lbl in EBBINGHAUS_STAGES}
    out: list[dict[str, Any]] = []
    for r in rows:
        d = _decode_question_row(r)
        d["question_id"] = int(d["id"])
        d["review_id"] = int(d["review_id"])
        d["stage_label"] = "Dominada" if d["status"] == "concluida" else stage_labels.get(d["stage"], d["stage"])
        d["is_overdue"] = d["status"] == "pendente" and d["due_date"] < today_str
        d["is_due_today"] = d["status"] == "pendente" and d["due_date"] == today_str
        d["is_due"] = d["status"] == "pendente" and d["due_date"] <= today_str
        out.append(d)
    return out


def record_question_attempt(
    profile_id: int,
    question_id: int,
    selected_option: str,
    elapsed_seconds: int = 0,
    add_to_error_notebook: bool | None = None,
) -> dict[str, Any] | None:
    sel = str(selected_option or "").strip().upper()[:1]
    with get_conn() as conn:
        q_row = conn.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone()
        if not q_row:
            return None
        q = _decode_question_row(q_row)
        is_correct = 1 if sel == str(q["correct_option"]).upper() else 0
        in_err = (1 if add_to_error_notebook else 0) if add_to_error_notebook is not None else (0 if is_correct else 1)

        cur = conn.execute(
            """
            INSERT INTO question_attempts (
                profile_id, question_id, selected_option, is_correct, elapsed_seconds, in_error_notebook, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (profile_id, question_id, sel, is_correct, max(0, int(elapsed_seconds)), in_err, utc_now()),
        )
        attempt_id = int(cur.lastrowid)

        spaced_review = _sync_question_error_review(conn, profile_id, question_id, is_correct, sel)

        # Differentiated XP: correct pays higher by difficulty, wrong still gives effort XP!
        diff = str(q.get("difficulty") or "facil").lower()
        xp_map_correct = {"facil": 20, "medio": 30, "dificil": 40}
        xp_gain = xp_map_correct.get(diff, 20) if is_correct else 5
        ev_type = "question_correct" if is_correct else "question_wrong"
        ev_label = (
            f"Acerto ({diff.capitalize()}) • {q['exam_name']} {q['exam_year']}"
            if is_correct
            else f"Treino/Erro ({diff.capitalize()}) • {q['exam_name']} {q['exam_year']}"
        )
        _insert_xp_event(conn, profile_id, ev_type, xp_gain, ev_label)
        att_row = conn.execute("SELECT * FROM question_attempts WHERE id = ?", (attempt_id,)).fetchone()

    return {
        "attempt": dict(att_row),
        "is_correct": bool(is_correct),
        "correct_option": q["correct_option"],
        "bizu_solution": q["bizu_solution"],
        "detailed_solution": q["detailed_solution"],
        "in_error_notebook": bool(in_err),
        "spaced_review": spaced_review,
        "xp_gained": xp_gain,
        "xp_summary": get_xp_summary(profile_id),
    }


def toggle_question_error_notebook(
    profile_id: int, question_id: int, in_notebook: bool
) -> dict[str, Any]:
    with get_conn() as conn:
        last = conn.execute(
            "SELECT id FROM question_attempts WHERE profile_id = ? AND question_id = ? ORDER BY id DESC LIMIT 1",
            (profile_id, question_id),
        ).fetchone()
        if last:
            conn.execute(
                "UPDATE question_attempts SET in_error_notebook = ? WHERE id = ?",
                (1 if in_notebook else 0, last["id"]),
            )
        elif in_notebook:
            conn.execute(
                """
                INSERT INTO question_attempts (profile_id, question_id, selected_option, is_correct, elapsed_seconds, in_error_notebook, created_at)
                VALUES (?, ?, '', 0, 0, 1, ?)
                """,
                (profile_id, question_id, utc_now()),
            )
    return {"question_id": question_id, "in_error_notebook": in_notebook}


def list_question_lists(profile_id: int) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT ql.*,
                   (SELECT COUNT(*) FROM question_list_items qli WHERE qli.list_id = ql.id) AS items_count
            FROM question_lists ql
            WHERE ql.profile_id = ?
            ORDER BY ql.id DESC
            """,
            (profile_id,),
        ).fetchall()
    return rows_to_dicts(rows)


def create_question_list(
    profile_id: int, name: str, description: str = "", question_ids: list[int] | None = None
) -> dict[str, Any]:
    now_iso = utc_now()
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO question_lists (profile_id, name, description, is_error_notebook, created_at) VALUES (?, ?, ?, 0, ?)",
            (profile_id, name.strip(), description.strip(), now_iso),
        )
        lid = int(cur.lastrowid)
        for pos, qid in enumerate(question_ids or []):
            conn.execute(
                "INSERT OR IGNORE INTO question_list_items (list_id, question_id, position) VALUES (?, ?, ?)",
                (lid, int(qid), pos),
            )
        row = conn.execute(
            """
            SELECT ql.*, (SELECT COUNT(*) FROM question_list_items qli WHERE qli.list_id = ql.id) AS items_count
            FROM question_lists ql WHERE ql.id = ?
            """,
            (lid,),
        ).fetchone()
    return dict(row)


def add_question_to_list(profile_id: int, list_id: int, question_id: int) -> dict[str, Any]:
    with get_conn() as conn:
        own = conn.execute(
            "SELECT id FROM question_lists WHERE id = ? AND profile_id = ?", (list_id, profile_id)
        ).fetchone()
        if not own:
            raise ValueError("Lista não encontrada.")
        max_pos = conn.execute(
            "SELECT COALESCE(MAX(position), -1) FROM question_list_items WHERE list_id = ?", (list_id,)
        ).fetchone()[0]
        conn.execute(
            "INSERT OR IGNORE INTO question_list_items (list_id, question_id, position) VALUES (?, ?, ?)",
            (list_id, int(question_id), int(max_pos) + 1),
        )
    return {"added": True, "list_id": list_id, "question_id": question_id}


def remove_question_from_list(profile_id: int, list_id: int, question_id: int) -> bool:
    with get_conn() as conn:
        own = conn.execute(
            "SELECT id FROM question_lists WHERE id = ? AND profile_id = ?", (list_id, profile_id)
        ).fetchone()
        if not own:
            return False
        cur = conn.execute(
            "DELETE FROM question_list_items WHERE list_id = ? AND question_id = ?",
            (list_id, int(question_id)),
        )
        return cur.rowcount > 0


def delete_question_list(profile_id: int, list_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM question_lists WHERE id = ? AND profile_id = ?", (list_id, profile_id)
        )
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Goals, Habits & Mood Tracker ("Metas")
# ---------------------------------------------------------------------------

DEFAULT_HABITS: list[tuple[str, str, str, int]] = [
    ("Água (8+ copos)", "bem_estar", "droplet", 7),
    ("Sono (7h+)", "bem_estar", "moon", 7),
    ("Exercício físico (30min+)", "bem_estar", "activity", 5),
    ("Mindfulness / Meditação", "bem_estar", "sun", 5),
    ("Alimentação saudável", "bem_estar", "heart", 7),
    ("Meta diária cumprida", "estudo", "target", 6),
    ("Flashcards feitos", "estudo", "layers", 6),
    ("Questões feitas", "estudo", "check_square", 6),
]


def ensure_default_habits(profile_id: int) -> None:
    with get_conn() as conn:
        count = int(
            conn.execute("SELECT COUNT(*) FROM habits WHERE profile_id = ?", (profile_id,)).fetchone()[0]
        )
        if count > 0:
            return
        now_iso = utc_now()
        for pos, (title, cat, icon, target) in enumerate(DEFAULT_HABITS):
            conn.execute(
                """
                INSERT INTO habits (profile_id, title, category, icon, weekly_target, position, active, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (profile_id, title, cat, icon, target, pos, now_iso),
            )


def get_metas_week(profile_id: int, week_start_str: str | None = None) -> dict[str, Any]:
    ensure_default_habits(profile_id)
    today = datetime.now().date()
    if week_start_str:
        try:
            ref_day = date.fromisoformat(week_start_str)
        except ValueError:
            ref_day = today
    else:
        ref_day = today
    monday = ref_day - timedelta(days=ref_day.weekday())
    days = [(monday + timedelta(days=i)) for i in range(7)]
    day_isos = [d.isoformat() for d in days]
    wd_names = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]

    with get_conn() as conn:
        habits = rows_to_dicts(
            conn.execute(
                "SELECT * FROM habits WHERE profile_id = ? AND active = 1 ORDER BY CASE category WHEN 'bem_estar' THEN 0 ELSE 1 END, position ASC, id ASC",
                (profile_id,),
            ).fetchall()
        )
        h_logs = conn.execute(
            """
            SELECT habit_id, log_date, completed FROM habit_logs
            WHERE profile_id = ? AND log_date >= ? AND log_date <= ? AND completed = 1
            """,
            (profile_id, day_isos[0], day_isos[-1]),
        ).fetchall()
        mood_rows = conn.execute(
            """
            SELECT log_date, mood_score, mood_label, notes FROM mood_logs
            WHERE profile_id = ? AND log_date >= ? AND log_date <= ?
            """,
            (profile_id, day_isos[0], day_isos[-1]),
        ).fetchall()
        goals = rows_to_dicts(
            conn.execute(
                "SELECT * FROM goals WHERE profile_id = ? ORDER BY CASE status WHEN 'ativa' THEN 0 ELSE 1 END, id DESC",
                (profile_id,),
            ).fetchall()
        )

    done_map: dict[int, set[str]] = {}
    for hl in h_logs:
        done_map.setdefault(int(hl["habit_id"]), set()).add(hl["log_date"])

    mood_map = {r["log_date"]: dict(r) for r in mood_rows}

    for h in habits:
        h_days = done_map.get(h["id"], set())
        h["days"] = {iso: (iso in h_days) for iso in day_isos}
        h["completed_count"] = len(h_days)

    total_habits = max(1, len(habits))
    chart_series = []
    for idx, d in enumerate(days):
        iso = d.isoformat()
        day_done = sum(1 for h in habits if h["days"].get(iso))
        habit_pct = round((day_done / total_habits) * 100)
        m = mood_map.get(iso)
        chart_series.append(
            {
                "date": iso,
                "label": wd_names[idx],
                "day_num": d.day,
                "is_today": iso == today.isoformat(),
                "habits_done": day_done,
                "habits_total": len(habits),
                "habit_pct": habit_pct,
                "mood_score": int(m["mood_score"]) if m else None,
                "mood_label": m["mood_label"] if m else "",
            }
        )

    return {
        "week_start": day_isos[0],
        "week_end": day_isos[-1],
        "days": [
            {"date": d.isoformat(), "weekday": wd_names[i], "day_num": d.day, "is_today": d == today}
            for i, d in enumerate(days)
        ],
        "habits": habits,
        "chart": chart_series,
        "goals": goals,
        "xp": get_xp_summary(profile_id),
    }


def toggle_habit_log(profile_id: int, habit_id: int, log_date: str, completed: bool) -> dict[str, Any]:
    with get_conn() as conn:
        h = conn.execute(
            "SELECT * FROM habits WHERE id = ? AND profile_id = ?", (habit_id, profile_id)
        ).fetchone()
        if not h:
            raise ValueError("Hábito não encontrado.")
        if completed:
            conn.execute(
                """
                INSERT INTO habit_logs (profile_id, habit_id, log_date, completed)
                VALUES (?, ?, ?, 1)
                ON CONFLICT(profile_id, habit_id, log_date) DO UPDATE SET completed = 1
                """,
                (profile_id, habit_id, log_date),
            )
            _insert_xp_event(
                conn,
                profile_id,
                "habit",
                15,
                f"Hábito cumprido: {h['title']}",
                ref_key=f"habit:{habit_id}:{log_date}",
            )
        else:
            conn.execute(
                "DELETE FROM habit_logs WHERE profile_id = ? AND habit_id = ? AND log_date = ?",
                (profile_id, habit_id, log_date),
            )
    return {"habit_id": habit_id, "log_date": log_date, "completed": completed, "xp": get_xp_summary(profile_id)}


def create_habit(profile_id: int, data: dict[str, Any]) -> dict[str, Any]:
    with get_conn() as conn:
        max_pos = conn.execute(
            "SELECT COALESCE(MAX(position), -1) FROM habits WHERE profile_id = ?", (profile_id,)
        ).fetchone()[0]
        cur = conn.execute(
            """
            INSERT INTO habits (profile_id, title, category, icon, weekly_target, position, active, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                profile_id,
                str(data["title"]).strip(),
                str(data.get("category") or "estudo").strip(),
                str(data.get("icon") or "check").strip(),
                max(1, min(7, int(data.get("weekly_target") or 7))),
                int(max_pos) + 1,
                utc_now(),
            ),
        )
        row = conn.execute("SELECT * FROM habits WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


def delete_habit(profile_id: int, habit_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM habits WHERE id = ? AND profile_id = ?", (habit_id, profile_id))
        return cur.rowcount > 0


def set_mood_log(
    profile_id: int, log_date: str, mood_score: int, mood_label: str = "", notes: str = ""
) -> dict[str, Any]:
    score = max(1, min(5, int(mood_score)))
    default_labels = {1: "Estressado", 2: "Cansado", 3: "Neutro", 4: "Bem", 5: "Ótimo"}
    lbl = mood_label.strip() or default_labels.get(score, "Neutro")
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO mood_logs (profile_id, log_date, mood_score, mood_label, notes)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(profile_id, log_date) DO UPDATE SET
                mood_score = excluded.mood_score,
                mood_label = excluded.mood_label,
                notes = excluded.notes
            """,
            (profile_id, log_date, score, lbl, notes.strip()),
        )
    return {"log_date": log_date, "mood_score": score, "mood_label": lbl, "notes": notes.strip()}


def create_goal(profile_id: int, data: dict[str, Any]) -> dict[str, Any]:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO goals (profile_id, title, category, target_value, current_value, unit, deadline, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'ativa', ?)
            """,
            (
                profile_id,
                str(data["title"]).strip(),
                str(data.get("category") or "estudo").strip(),
                max(1, int(data.get("target_value") or 100)),
                max(0, int(data.get("current_value") or 0)),
                str(data.get("unit") or "%").strip(),
                str(data.get("deadline") or "").strip(),
                utc_now(),
            ),
        )
        row = conn.execute("SELECT * FROM goals WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


def update_goal(profile_id: int, goal_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
    allowed = {"title", "category", "target_value", "current_value", "unit", "deadline", "status"}
    updates = {k: v for k, v in data.items() if k in allowed and v is not None}
    with get_conn() as conn:
        prev = conn.execute(
            "SELECT * FROM goals WHERE id = ? AND profile_id = ?", (goal_id, profile_id)
        ).fetchone()
        if not prev:
            return None
        prev_d = dict(prev)
        new_curr = int(updates.get("current_value", prev_d["current_value"]))
        new_tgt = int(updates.get("target_value", prev_d["target_value"]))
        if new_curr >= new_tgt and updates.get("status") != "ativa":
            updates["status"] = "concluida"
        if updates.get("status") == "concluida" and prev_d["status"] != "concluida":
            updates["completed_at"] = utc_now()
            _insert_xp_event(
                conn,
                profile_id,
                "goal",
                50,
                f"Meta alcançada: {updates.get('title', prev_d['title'])[:60]}",
                ref_key=f"goal_done:{goal_id}",
            )
        if updates:
            set_clause = ", ".join(f"{k} = ?" for k in updates)
            conn.execute(
                f"UPDATE goals SET {set_clause} WHERE id = ? AND profile_id = ?",
                list(updates.values()) + [goal_id, profile_id],
            )
        row = conn.execute("SELECT * FROM goals WHERE id = ?", (goal_id,)).fetchone()
    return row_to_dict(row)


def delete_goal(profile_id: int, goal_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM goals WHERE id = ? AND profile_id = ?", (goal_id, profile_id))
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# App Experience & Improvements Feedback
# ---------------------------------------------------------------------------


def _decode_feedback_row(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    d = dict(row)
    try:
        d["used_areas"] = json.loads(d.pop("used_areas_json", "[]") or "[]")
    except (json.JSONDecodeError, TypeError):
        d["used_areas"] = []
    d["forwarded_remote"] = bool(d.get("forwarded_remote"))
    return d


def get_app_setting(key: str) -> str | None:
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    return str(row["value"]) if row else None


def set_app_setting(key: str, value: str) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO app_settings (key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (key, value, utc_now()),
        )


def create_app_feedback(data: dict[str, Any]) -> dict[str, Any]:
    used_areas = [str(a).strip() for a in (data.get("used_areas") or []) if str(a).strip()][:12]
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO app_feedback (
                profile_id, profile_name, app_version, rating, nps_score,
                category, used_areas_json, what_liked, improvements, bug_notes,
                contact, forwarded_remote, jira_issue_key, jira_issue_url,
                jira_status, jira_error, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data.get("profile_id"),
                str(data.get("profile_name") or "").strip()[:100],
                str(data.get("app_version") or "").strip()[:30],
                max(1, min(5, int(data.get("rating") or 5))),
                data.get("nps_score"),
                str(data.get("category") or "melhoria").strip()[:60],
                json.dumps(used_areas, ensure_ascii=False),
                str(data.get("what_liked") or "").strip()[:2500],
                str(data.get("improvements") or "").strip()[:3000],
                str(data.get("bug_notes") or "").strip()[:2500],
                str(data.get("contact") or "").strip()[:160],
                1 if data.get("forwarded_remote") else 0,
                str(data.get("jira_issue_key") or "").strip()[:80],
                str(data.get("jira_issue_url") or "").strip()[:400],
                str(data.get("jira_status") or "").strip()[:40],
                str(data.get("jira_error") or "").strip()[:400],
                utc_now(),
            ),
        )
        row = conn.execute("SELECT * FROM app_feedback WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _decode_feedback_row(row)


def get_app_feedback(feedback_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM app_feedback WHERE id = ?", (feedback_id,)).fetchone()
    return _decode_feedback_row(row) if row else None


def update_app_feedback_jira(
    feedback_id: int,
    *,
    jira_issue_key: str = "",
    jira_issue_url: str = "",
    jira_status: str = "",
    jira_error: str = "",
) -> dict[str, Any] | None:
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE app_feedback
            SET jira_issue_key = ?, jira_issue_url = ?, jira_status = ?, jira_error = ?
            WHERE id = ?
            """,
            (
                jira_issue_key[:80],
                jira_issue_url[:400],
                jira_status[:40],
                jira_error[:400],
                feedback_id,
            ),
        )
        row = conn.execute("SELECT * FROM app_feedback WHERE id = ?", (feedback_id,)).fetchone()
    return _decode_feedback_row(row) if row else None


def list_app_feedback(limit: int = 50) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM app_feedback ORDER BY id DESC LIMIT ?",
            (max(1, min(200, int(limit))),),
        ).fetchall()
    return [_decode_feedback_row(r) for r in rows]


def delete_app_feedback(feedback_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM app_feedback WHERE id = ?", (feedback_id,))
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Concurseiros: Profile Editais & Role-Filtered Subjects
# ---------------------------------------------------------------------------


def _decode_edital_row(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    d = dict(row)
    for src, dst in (
        ("basic_subjects_json", "basic_subjects"),
        ("roles_json", "roles"),
        ("selected_subjects_json", "selected_subjects"),
    ):
        try:
            d[dst] = json.loads(d.pop(src, "[]") or "[]")
        except (json.JSONDecodeError, TypeError):
            d[dst] = []
    d["is_active"] = bool(d.get("is_active"))
    return d


def save_profile_edital(profile_id: int, data: dict[str, Any]) -> dict[str, Any]:
    roles = data.get("roles") or []
    first_role = roles[0] if roles else {}
    sel_role = str(data.get("selected_role") or first_role.get("name") or "").strip()
    sel_subjs = data.get("selected_subjects") or first_role.get("subjects") or []
    with get_conn() as conn:
        conn.execute("UPDATE profile_editais SET is_active = 0 WHERE profile_id = ?", (profile_id,))
        cur = conn.execute(
            """
            INSERT INTO profile_editais (
                profile_id, title, organ, banca, source_name,
                basic_subjects_json, roles_json, selected_role,
                selected_subjects_json, is_active, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                profile_id,
                str(data.get("title") or "Edital de Concurso").strip()[:160],
                str(data.get("organ") or "").strip()[:140],
                str(data.get("banca") or "").strip()[:80],
                str(data.get("source_name") or "").strip()[:140],
                json.dumps(data.get("basic_subjects") or [], ensure_ascii=False),
                json.dumps(roles, ensure_ascii=False),
                sel_role[:140],
                json.dumps(sel_subjs, ensure_ascii=False),
                utc_now(),
            ),
        )
        row = conn.execute("SELECT * FROM profile_editais WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _decode_edital_row(row)


def list_profile_editais(profile_id: int) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM profile_editais WHERE profile_id = ? ORDER BY is_active DESC, id DESC",
            (profile_id,),
        ).fetchall()
    return [_decode_edital_row(r) for r in rows]


def get_active_edital(profile_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM profile_editais WHERE profile_id = ? AND is_active = 1 ORDER BY id DESC LIMIT 1",
            (profile_id,),
        ).fetchone()
    return _decode_edital_row(row) if row else None


def select_edital_role(
    profile_id: int,
    edital_id: int,
    role_name: str,
    custom_subjects: list[str] | None = None,
) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM profile_editais WHERE id = ? AND profile_id = ?",
            (edital_id, profile_id),
        ).fetchone()
        if not row:
            return None
        ed = _decode_edital_row(row)
        chosen_role = role_name.strip()
        subjects: list[str] = []
        if custom_subjects is not None and len(custom_subjects) > 0:
            subjects = list(dict.fromkeys(str(s).strip() for s in custom_subjects if str(s).strip()))
        else:
            for r in ed.get("roles") or []:
                if r.get("name") == chosen_role:
                    subjects = list(r.get("subjects") or [])
                    break
            if not subjects:
                subjects = list(ed.get("selected_subjects") or [])

        conn.execute("UPDATE profile_editais SET is_active = 0 WHERE profile_id = ?", (profile_id,))
        conn.execute(
            """
            UPDATE profile_editais
            SET selected_role = ?, selected_subjects_json = ?, is_active = 1
            WHERE id = ? AND profile_id = ?
            """,
            (chosen_role[:140], json.dumps(subjects, ensure_ascii=False), edital_id, profile_id),
        )
        updated_row = conn.execute("SELECT * FROM profile_editais WHERE id = ?", (edital_id,)).fetchone()
    return _decode_edital_row(updated_row)


def delete_profile_edital(profile_id: int, edital_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM profile_editais WHERE id = ? AND profile_id = ?",
            (edital_id, profile_id),
        )
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Lesson Post-Class Gaps Comment
# ---------------------------------------------------------------------------


def save_lesson_post_gaps(profile_id: int, lesson_id: int, gaps_text: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE lessons SET post_lesson_gaps = ? WHERE id = ? AND profile_id = ?",
            (str(gaps_text or "").strip(), lesson_id, profile_id),
        )
    return get_lesson(profile_id, lesson_id)


# ---------------------------------------------------------------------------
# Study Cycles (1h Blocks) + Routine Phase Persistence
# ---------------------------------------------------------------------------


def _decode_cycle(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    try:
        d["config"] = json.loads(d.pop("config_json", "{}") or "{}")
    except json.JSONDecodeError:
        d["config"] = {}
    d["enable_post_date_review"] = bool(d.get("enable_post_date_review", 1))
    subj_rows = conn.execute(
        """
        SELECT s.*, a.name AS course_name, a.color AS course_color
        FROM study_cycle_subjects s
        LEFT JOIN areas a ON a.id = s.course_id
        WHERE s.cycle_id = ?
        ORDER BY s.is_mastered_deferred ASC, s.order_index ASC, s.id ASC
        """,
        (d["id"],),
    ).fetchall()
    subjects: list[dict[str, Any]] = []
    active_total = 0
    active_done = 0
    for sr in subj_rows:
        sd = dict(sr)
        sd["is_mastered_deferred"] = bool(sd.get("is_mastered_deferred"))
        sd["is_prioritized"] = bool(sd.get("is_prioritized"))
        st = max(0, int(sd.get("sessions_total") or 0))
        sc = max(0, min(st, int(sd.get("sessions_completed") or 0)))
        sd["sessions_total"] = st
        sd["sessions_completed"] = sc
        sd["progress_percent"] = round((sc / st) * 100) if st > 0 else 0
        if not sd["is_mastered_deferred"] or d.get("phase") == "review":
            active_total += st
            active_done += sc
        subjects.append(sd)
    d["subjects"] = subjects
    d["total_sessions"] = active_total
    d["completed_sessions"] = active_done
    d["progress_percent"] = round((active_done / active_total) * 100) if active_total > 0 else 0
    return d


def get_active_study_cycle(profile_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM study_cycles WHERE profile_id = ? ORDER BY id DESC LIMIT 1",
            (profile_id,),
        ).fetchone()
        if not row:
            return None
        return _decode_cycle(conn, row)


def save_study_cycle(
    profile_id: int,
    cycle_meta: dict[str, Any],
    subjects: list[dict[str, Any]],
) -> dict[str, Any]:
    now_iso = utc_now()
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT id, round_number FROM study_cycles WHERE profile_id = ? ORDER BY id DESC LIMIT 1",
            (profile_id,),
        ).fetchone()
        if existing:
            cycle_id = int(existing["id"])
            round_num = int(cycle_meta.get("round_number") or existing["round_number"] or 1)
            conn.execute(
                """
                UPDATE study_cycles
                SET mode = ?, phase = ?, weekly_hours = ?, block_minutes = ?,
                    content_end_date = ?, exam_date = ?, enable_post_date_review = ?,
                    review_weekly_hours = ?, round_number = ?, config_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    str(cycle_meta.get("mode") or "ciclo"),
                    str(cycle_meta.get("phase") or "annual"),
                    float(cycle_meta.get("weekly_hours") or 20.0),
                    int(cycle_meta.get("block_minutes") or 60),
                    str(cycle_meta.get("content_end_date") or ""),
                    str(cycle_meta.get("exam_date") or ""),
                    1 if cycle_meta.get("enable_post_date_review", True) else 0,
                    float(cycle_meta.get("review_weekly_hours") or 28.0),
                    round_num,
                    json.dumps(cycle_meta.get("config") or {}, ensure_ascii=False),
                    now_iso,
                    cycle_id,
                ),
            )
            conn.execute("DELETE FROM study_cycle_subjects WHERE cycle_id = ?", (cycle_id,))
        else:
            cur = conn.execute(
                """
                INSERT INTO study_cycles (
                    profile_id, mode, phase, weekly_hours, block_minutes,
                    content_end_date, exam_date, enable_post_date_review,
                    review_weekly_hours, round_number, config_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    profile_id,
                    str(cycle_meta.get("mode") or "ciclo"),
                    str(cycle_meta.get("phase") or "annual"),
                    float(cycle_meta.get("weekly_hours") or 20.0),
                    int(cycle_meta.get("block_minutes") or 60),
                    str(cycle_meta.get("content_end_date") or ""),
                    str(cycle_meta.get("exam_date") or ""),
                    1 if cycle_meta.get("enable_post_date_review", True) else 0,
                    float(cycle_meta.get("review_weekly_hours") or 28.0),
                    int(cycle_meta.get("round_number") or 1),
                    json.dumps(cycle_meta.get("config") or {}, ensure_ascii=False),
                    now_iso,
                    now_iso,
                ),
            )
            cycle_id = int(cur.lastrowid)

        for idx, s in enumerate(subjects):
            conn.execute(
                """
                INSERT INTO study_cycle_subjects (
                    cycle_id, profile_id, subject_name, course_id, weight, difficulty,
                    course_hours, sessions_total, sessions_completed,
                    is_mastered_deferred, is_prioritized, order_index
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cycle_id,
                    profile_id,
                    str(s.get("subject_name") or "Matéria").strip()[:120],
                    int(s["course_id"]) if s.get("course_id") else None,
                    max(1, min(5, int(s.get("weight") or 3))),
                    max(1, min(5, int(s.get("difficulty") or 3))),
                    round(float(s.get("course_hours") or 0.0), 1),
                    max(0, int(s.get("sessions_total") or 0)),
                    max(0, int(s.get("sessions_completed") or 0)),
                    1 if s.get("is_mastered_deferred") else 0,
                    1 if s.get("is_prioritized") else 0,
                    idx,
                ),
            )
        row = conn.execute("SELECT * FROM study_cycles WHERE id = ?", (cycle_id,)).fetchone()
        return _decode_cycle(conn, row)


def toggle_cycle_subject_session(
    profile_id: int,
    subject_id: int,
    session_index: int | None = None,
) -> dict[str, Any] | None:
    now_iso = utc_now()
    with get_conn() as conn:
        sr = conn.execute(
            "SELECT * FROM study_cycle_subjects WHERE id = ? AND profile_id = ?",
            (subject_id, profile_id),
        ).fetchone()
        if not sr:
            return None
        total = max(0, int(sr["sessions_total"] or 0))
        cur_done = max(0, int(sr["sessions_completed"] or 0))
        if session_index is None:
            new_done = min(total, cur_done + 1)
        else:
            idx1 = max(1, min(total, int(session_index) + 1))
            # Clicking the last filled block unchecks it; clicking any other sets completed count to idx1
            new_done = idx1 - 1 if idx1 == cur_done else idx1
        conn.execute(
            "UPDATE study_cycle_subjects SET sessions_completed = ? WHERE id = ?",
            (new_done, subject_id),
        )
        conn.execute(
            "UPDATE study_cycles SET updated_at = ? WHERE id = ?",
            (now_iso, sr["cycle_id"]),
        )
        row = conn.execute("SELECT * FROM study_cycles WHERE id = ?", (sr["cycle_id"],)).fetchone()
        res = _decode_cycle(conn, row)
    if new_done > cur_done:
        try:
            award_xp(profile_id, "cycle_session", 15, f"Bloco de 1h concluído ({sr['subject_name']})")
        except Exception:
            pass
    return res


def advance_study_cycle_round(profile_id: int) -> dict[str, Any] | None:
    now_iso = utc_now()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM study_cycles WHERE profile_id = ? ORDER BY id DESC LIMIT 1",
            (profile_id,),
        ).fetchone()
        if not row:
            return None
        cycle_id = int(row["id"])
        next_round = int(row["round_number"] or 1) + 1
        conn.execute(
            "UPDATE study_cycles SET round_number = ?, updated_at = ? WHERE id = ?",
            (next_round, now_iso, cycle_id),
        )
        conn.execute(
            "UPDATE study_cycle_subjects SET sessions_completed = 0 WHERE cycle_id = ?",
            (cycle_id,),
        )
        updated = conn.execute("SELECT * FROM study_cycles WHERE id = ?", (cycle_id,)).fetchone()
        res = _decode_cycle(conn, updated)
    try:
        award_xp(profile_id, "cycle_round", 60, f"Volta #{next_round - 1} do Ciclo de Estudos concluída")
    except Exception:
        pass
    return res


# ---------------------------------------------------------------------------
# Methods: Feynman Notes & Pomodoro Sessions
# ---------------------------------------------------------------------------


def list_feynman_notes(profile_id: int, lesson_id: int | None = None) -> list[dict[str, Any]]:
    with get_conn() as conn:
        if lesson_id is not None:
            rows = conn.execute(
                "SELECT * FROM feynman_notes WHERE profile_id = ? AND lesson_id = ? ORDER BY updated_at DESC, id DESC",
                (profile_id, lesson_id),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM feynman_notes WHERE profile_id = ? ORDER BY updated_at DESC, id DESC LIMIT 60",
                (profile_id,),
            ).fetchall()
    return [dict(r) for r in rows]


def save_feynman_note(profile_id: int, data: dict[str, Any]) -> dict[str, Any]:
    now_iso = utc_now()
    note_id = data.get("id")
    with get_conn() as conn:
        if note_id:
            conn.execute(
                """
                UPDATE feynman_notes
                SET concept_title = ?, subject = ?, simple_explanation = ?,
                    gaps_text = ?, analogy_text = ?, flashcards_generated = ?, updated_at = ?
                WHERE id = ? AND profile_id = ?
                """,
                (
                    str(data.get("concept_title") or "Conceito").strip()[:180],
                    str(data.get("subject") or "").strip()[:100],
                    str(data.get("simple_explanation") or "").strip(),
                    str(data.get("gaps_text") or "").strip(),
                    str(data.get("analogy_text") or "").strip(),
                    int(data.get("flashcards_generated") or 0),
                    now_iso,
                    int(note_id),
                    profile_id,
                ),
            )
            nid = int(note_id)
        else:
            cur = conn.execute(
                """
                INSERT INTO feynman_notes (
                    profile_id, lesson_id, question_id, concept_title, subject,
                    simple_explanation, gaps_text, analogy_text, flashcards_generated,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    profile_id,
                    int(data["lesson_id"]) if data.get("lesson_id") else None,
                    int(data["question_id"]) if data.get("question_id") else None,
                    str(data.get("concept_title") or "Conceito").strip()[:180],
                    str(data.get("subject") or "").strip()[:100],
                    str(data.get("simple_explanation") or "").strip(),
                    str(data.get("gaps_text") or "").strip(),
                    str(data.get("analogy_text") or "").strip(),
                    int(data.get("flashcards_generated") or 0),
                    now_iso,
                    now_iso,
                ),
            )
            nid = int(cur.lastrowid)
        row = conn.execute("SELECT * FROM feynman_notes WHERE id = ?", (nid,)).fetchone()
    if not note_id:
        try:
            award_xp(profile_id, "feynman_note", 20, f"Técnica Feynman: {str(data.get('concept_title') or '')[:45]}")
        except Exception:
            pass
    return dict(row)


def delete_feynman_note(profile_id: int, note_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM feynman_notes WHERE id = ? AND profile_id = ?",
            (note_id, profile_id),
        )
        return cur.rowcount > 0


def record_pomodoro_session(
    profile_id: int,
    focus_minutes: int = 25,
    context_kind: str = "methods",
    context_title: str = "",
) -> dict[str, Any]:
    now_iso = utc_now()
    mins = max(1, min(180, int(focus_minutes or 25)))
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO pomodoro_sessions (profile_id, context_kind, context_title, focus_minutes, completed_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (profile_id, str(context_kind or "methods")[:40], str(context_title or "")[:160], mins, now_iso),
        )
        sid = int(cur.lastrowid)
        row = conn.execute("SELECT * FROM pomodoro_sessions WHERE id = ?", (sid,)).fetchone()
    try:
        award_xp(profile_id, "pomodoro", 15, f"Pomodoro concluído ({mins} min)")
    except Exception:
        pass
    return dict(row)


def get_pomodoro_summary(profile_id: int) -> dict[str, Any]:
    today_prefix = utc_now()[:10]
    with get_conn() as conn:
        today_rows = conn.execute(
            "SELECT focus_minutes FROM pomodoro_sessions WHERE profile_id = ? AND completed_at LIKE ?",
            (profile_id, f"{today_prefix}%"),
        ).fetchall()
        total_row = conn.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(SUM(focus_minutes), 0) AS mins FROM pomodoro_sessions WHERE profile_id = ?",
            (profile_id,),
        ).fetchone()
        recent = conn.execute(
            "SELECT * FROM pomodoro_sessions WHERE profile_id = ? ORDER BY id DESC LIMIT 12",
            (profile_id,),
        ).fetchall()
    return {
        "today_count": len(today_rows),
        "today_minutes": sum(int(r["focus_minutes"] or 0) for r in today_rows),
        "total_count": int(total_row["cnt"] or 0),
        "total_minutes": int(total_row["mins"] or 0),
        "recent": [dict(r) for r in recent],
    }


# ---------------------------------------------------------------------------
# Library Books (PDF & EPUB) with Progress & Series/Chapter Grouping
# ---------------------------------------------------------------------------


def _normalize_library_section(raw: str | None) -> str:
    val = str(raw or "").strip().lower()
    if val in ("estudos", "apostilas", "leitura"):
        return val
    return "estudos"


def create_or_update_library_book(profile_id: int, data: dict[str, Any]) -> dict[str, Any]:
    now_iso = utc_now()
    tg_chat = str(data.get("telegram_chat_id") or "").strip()
    tg_msg = int(data["telegram_message_id"]) if data.get("telegram_message_id") is not None else None
    local_path = str(data.get("local_path") or "").strip()
    catalog_id = str(data.get("catalog_id") or "").strip()[:64]
    remote_url = str(data.get("remote_url") or "").strip()[:1000]
    cover_url = str(data.get("cover_url") or "").strip()[:1000]
    release_tag = str(data.get("release_tag") or "").strip()[:80]
    is_shared = 1 if (data.get("is_shared") or remote_url) else 0
    total_pages = max(1, int(data.get("total_pages") or 1))
    current_page = max(1, min(total_pages, int(data.get("current_page") or 1)))
    progress_pct = round(float(data.get("progress_percent") or ((current_page / total_pages) * 100.0 if current_page > 1 else 0.0)), 1)
    sec_clean = _normalize_library_section(data.get("section"))

    with get_conn() as conn:
        existing = None
        if catalog_id:
            existing = conn.execute(
                "SELECT * FROM library_books WHERE profile_id = ? AND catalog_id = ?",
                (profile_id, catalog_id),
            ).fetchone()
        if not existing and tg_chat and tg_msg is not None:
            existing = conn.execute(
                "SELECT * FROM library_books WHERE profile_id = ? AND telegram_chat_id = ? AND telegram_message_id = ?",
                (profile_id, tg_chat, tg_msg),
            ).fetchone()
        if not existing and local_path:
            existing = conn.execute(
                "SELECT * FROM library_books WHERE profile_id = ? AND local_path = ?",
                (profile_id, local_path),
            ).fetchone()

        if existing:
            bid = int(existing["id"])
            eff_local = local_path or str(existing["local_path"] or "")
            eff_cat_id = catalog_id or str(existing["catalog_id"] or "")
            eff_remote = remote_url or str(existing["remote_url"] or "")
            eff_cover_url = cover_url or str(existing["cover_url"] or "")
            eff_rel_tag = release_tag or str(existing["release_tag"] or "")
            eff_shared = 1 if (is_shared or int(existing["is_shared"] or 0) or eff_remote) else 0
            eff_size = int(data.get("file_size") or 0) or int(existing["file_size"] or 0)
            eff_pages = total_pages if int(data.get("total_pages") or 0) > 0 else max(1, int(existing["total_pages"] or 1))
            conn.execute(
                """
                UPDATE library_books
                SET title = ?, author = ?, section = ?, category = ?,
                    series_name = ?, chapter_number = ?, chapter_label = ?,
                    file_format = ?, local_path = ?, file_size = ?, total_pages = ?,
                    catalog_id = ?, remote_url = ?, cover_url = ?, release_tag = ?, is_shared = ?
                WHERE id = ?
                """,
                (
                    str(data.get("title") or existing["title"] or "Livro").strip()[:220],
                    str(data.get("author") or existing["author"] or "Autor desconhecido").strip()[:160],
                    sec_clean,
                    str(data.get("category") or existing["category"] or "Geral").strip()[:80],
                    str(data.get("series_name") or "").strip()[:180],
                    float(data.get("chapter_number") or 0),
                    str(data.get("chapter_label") or "").strip()[:60],
                    "epub" if str(data.get("file_format") or existing["file_format"] or "").lower() == "epub" else "pdf",
                    eff_local,
                    eff_size,
                    eff_pages,
                    eff_cat_id,
                    eff_remote,
                    eff_cover_url,
                    eff_rel_tag,
                    eff_shared,
                    bid,
                ),
            )
        else:
            cur = conn.execute(
                """
                INSERT INTO library_books (
                    profile_id, title, author, section, category,
                    series_name, chapter_number, chapter_label,
                    file_format, source_type, local_path,
                    telegram_chat_id, telegram_message_id, telegram_topic_id,
                    file_size, total_pages, current_page, current_chapter,
                    progress_percent, last_read_at, created_at,
                    catalog_id, remote_url, cover_url, release_tag, is_shared
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    profile_id,
                    str(data.get("title") or "Livro").strip()[:220],
                    str(data.get("author") or "Autor desconhecido").strip()[:160],
                    sec_clean,
                    str(data.get("category") or "Geral").strip()[:80],
                    str(data.get("series_name") or "").strip()[:180],
                    float(data.get("chapter_number") or 0),
                    str(data.get("chapter_label") or "").strip()[:60],
                    "epub" if str(data.get("file_format") or "").lower() == "epub" else "pdf",
                    str(data.get("source_type") or ("acervo" if is_shared else "local")).strip()[:30],
                    local_path,
                    tg_chat,
                    tg_msg,
                    int(data["telegram_topic_id"]) if data.get("telegram_topic_id") is not None else None,
                    int(data.get("file_size") or 0),
                    total_pages,
                    current_page,
                    int(data.get("current_chapter") or 0),
                    progress_pct,
                    None,
                    now_iso,
                    catalog_id,
                    remote_url,
                    cover_url,
                    release_tag,
                    is_shared,
                ),
            )
            bid = int(cur.lastrowid)
        row = conn.execute("SELECT * FROM library_books WHERE id = ?", (bid,)).fetchone()
    return dict(row)


def get_library_book(profile_id: int, book_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM library_books WHERE id = ? AND profile_id = ?",
            (book_id, profile_id),
        ).fetchone()
    return dict(row) if row else None


def list_library_books(
    profile_id: int,
    section: str | None = None,
    category: str | None = None,
    author: str | None = None,
    search: str | None = None,
    file_format: str | None = None,
) -> dict[str, Any]:
    with get_conn() as conn:
        all_rows = conn.execute(
            """
            SELECT * FROM library_books
            WHERE profile_id = ?
            ORDER BY
                CASE WHEN series_name != '' THEN lower(series_name) ELSE lower(title) END ASC,
                chapter_number ASC,
                id ASC
            """,
            (profile_id,),
        ).fetchall()

    all_books = []
    for r in all_rows:
        item = dict(r)
        lp = str(item.get("local_path") or "").strip()
        item["is_cached_locally"] = bool(lp and Path(lp).exists())
        item["is_shared"] = bool(int(item.get("is_shared") or 0) or str(item.get("remote_url") or "").strip())
        all_books.append(item)
    authors_set = sorted({b["author"] for b in all_books if b.get("author") and b["author"] != "Autor desconhecido"})
    cats_estudos = sorted({b["category"] for b in all_books if b.get("section") == "estudos" and b.get("category")})
    cats_apostilas = sorted({b["category"] for b in all_books if b.get("section") == "apostilas" and b.get("category")})
    cats_leitura = sorted({b["category"] for b in all_books if b.get("section") == "leitura" and b.get("category")})

    q_norm = _normalize_text(search or "")
    author_norm = _normalize_text(author or "")
    cat_norm = _normalize_text(category or "")
    sec_norm = (section or "").strip().lower()
    fmt_norm = (file_format or "").strip().lower()

    filtered: list[dict[str, Any]] = []
    for b in all_books:
        if sec_norm in ("estudos", "apostilas", "leitura") and b.get("section") != sec_norm:
            continue
        if cat_norm and _normalize_text(b.get("category") or "") != cat_norm:
            continue
        if fmt_norm in ("pdf", "epub") and b.get("file_format") != fmt_norm:
            continue
        if author_norm and author_norm not in _normalize_text(b.get("author") or ""):
            continue
        if q_norm:
            hay = _normalize_text(
                f"{b.get('title', '')} {b.get('author', '')} {b.get('series_name', '')} {b.get('category', '')} {b.get('chapter_label', '')}"
            )
            if q_norm not in hay:
                continue
        filtered.append(b)

    return {
        "total": len(all_books),
        "filtered_count": len(filtered),
        "estudos_count": sum(1 for b in all_books if b.get("section") == "estudos"),
        "apostilas_count": sum(1 for b in all_books if b.get("section") == "apostilas"),
        "leitura_count": sum(1 for b in all_books if b.get("section") == "leitura"),
        "authors": authors_set,
        "categories_estudos": cats_estudos,
        "categories_apostilas": cats_apostilas,
        "categories_leitura": cats_leitura,
        "books": filtered,
    }


def update_library_book_progress(
    profile_id: int,
    book_id: int,
    current_page: int | None = None,
    total_pages: int | None = None,
    current_chapter: int | None = None,
    progress_percent: float | None = None,
    title: str | None = None,
    author: str | None = None,
    section: str | None = None,
    category: str | None = None,
    series_name: str | None = None,
) -> dict[str, Any] | None:
    now_iso = utc_now()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM library_books WHERE id = ? AND profile_id = ?",
            (book_id, profile_id),
        ).fetchone()
        if not row:
            return None
        cur_tot = max(1, int(total_pages if total_pages is not None else row["total_pages"] or 1))
        cur_pg = max(1, min(cur_tot, int(current_page if current_page is not None else row["current_page"] or 1)))
        cur_ch = max(0, int(current_chapter if current_chapter is not None else row["current_chapter"] or 0))
        if progress_percent is not None:
            pct = max(0.0, min(100.0, round(float(progress_percent), 1)))
        else:
            pct = round((cur_pg / cur_tot) * 100.0, 1) if cur_tot > 0 else 0.0

        conn.execute(
            """
            UPDATE library_books
            SET total_pages = ?, current_page = ?, current_chapter = ?, progress_percent = ?,
                title = COALESCE(?, title),
                author = COALESCE(?, author),
                section = COALESCE(?, section),
                category = COALESCE(?, category),
                series_name = COALESCE(?, series_name),
                last_read_at = ?
            WHERE id = ? AND profile_id = ?
            """,
            (
                cur_tot,
                cur_pg,
                cur_ch,
                pct,
                title.strip()[:220] if title is not None and title.strip() else None,
                author.strip()[:160] if author is not None and author.strip() else None,
                _normalize_library_section(section) if section else None,
                category.strip()[:80] if category is not None and category.strip() else None,
                series_name.strip()[:180] if series_name is not None else None,
                now_iso,
                book_id,
                profile_id,
            ),
        )
        updated = conn.execute("SELECT * FROM library_books WHERE id = ?", (book_id,)).fetchone()
    return dict(updated)


def get_dismissed_library_catalog_ids(profile_id: int) -> set[str]:
    raw = get_app_setting(f"dismissed_lib_catalog:{int(profile_id)}") or "[]"
    try:
        arr = json.loads(raw or "[]")
        if isinstance(arr, list):
            return {str(x).strip() for x in arr if str(x).strip()}
    except Exception:
        pass
    return set()


def add_dismissed_library_catalog_id(profile_id: int, catalog_id: str) -> None:
    cid = str(catalog_id or "").strip()
    if not cid:
        return
    cur = get_dismissed_library_catalog_ids(profile_id)
    cur.add(cid)
    set_app_setting(f"dismissed_lib_catalog:{int(profile_id)}", json.dumps(sorted(cur), ensure_ascii=False))


def clear_dismissed_library_catalog_ids(profile_id: int) -> None:
    set_app_setting(f"dismissed_lib_catalog:{int(profile_id)}", "[]")


def set_library_book_local_path(
    profile_id: int, book_id: int, local_path: str, file_size: int | None = None
) -> None:
    with get_conn() as conn:
        if file_size is not None and int(file_size) > 0:
            conn.execute(
                "UPDATE library_books SET local_path = ?, file_size = ? WHERE id = ? AND profile_id = ?",
                (str(local_path or "").strip(), int(file_size), book_id, profile_id),
            )
        else:
            conn.execute(
                "UPDATE library_books SET local_path = ? WHERE id = ? AND profile_id = ?",
                (str(local_path or "").strip(), book_id, profile_id),
            )


def set_library_book_shared_release(
    profile_id: int,
    book_id: int,
    catalog_id: str,
    remote_url: str,
    cover_url: str = "",
    release_tag: str = "",
) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE library_books
            SET catalog_id = ?, remote_url = ?, cover_url = ?, release_tag = ?, is_shared = 1
            WHERE id = ? AND profile_id = ?
            """,
            (
                str(catalog_id or "").strip()[:64],
                str(remote_url or "").strip()[:1000],
                str(cover_url or "").strip()[:1000],
                str(release_tag or "").strip()[:80],
                book_id,
                profile_id,
            ),
        )


def delete_library_book(profile_id: int, book_id: int) -> bool:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT catalog_id FROM library_books WHERE id = ? AND profile_id = ?",
            (book_id, profile_id),
        ).fetchone()
        if not row:
            return False
        cid = str(row["catalog_id"] or "").strip()
        cur = conn.execute(
            "DELETE FROM library_books WHERE id = ? AND profile_id = ?",
            (book_id, profile_id),
        )
    if cur.rowcount > 0 and cid:
        add_dismissed_library_catalog_id(profile_id, cid)
    return cur.rowcount > 0


def set_library_book_cover_path(profile_id: int, book_id: int, cover_path: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE library_books SET cover_path = ? WHERE id = ? AND profile_id = ?",
            (str(cover_path or "").strip(), book_id, profile_id),
        )


def set_lesson_thumb_path(profile_id: int, lesson_id: int, thumb_path: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE lessons SET thumb_path = ? WHERE id = ? AND profile_id = ?",
            (str(thumb_path or "").strip(), lesson_id, profile_id),
        )



def get_simulado_correction_details(
    profile_id: int, attempt_id: int
) -> dict[str, Any] | None:
    attempt = get_simulado_attempt(profile_id, attempt_id)
    if not attempt:
        return None
    sim = get_simulado(profile_id, attempt["simulado_id"], include_answer_key=True)
    if not sim:
        return None

    total_q = int(sim["total_questions"])
    user_answers = attempt.get("answers") or {}
    official_key = sim.get("answer_key") or {} if attempt.get("corrected") else {}
    existing_errors = {
        int(e["question_num"]): e
        for e in list_simulado_error_reviews(profile_id, attempt_id=attempt_id)
    }

    questions: list[dict[str, Any]] = []
    correct_count = 0
    wrong_count = 0
    blank_count = 0

    for q in range(1, total_q + 1):
        u_ans = str(user_answers.get(str(q), "")).upper()
        o_ans = str(official_key.get(str(q), "")).upper()
        if not o_ans:
            q_status = "sem_gabarito"
        elif not u_ans:
            q_status = "em_branco"
            blank_count += 1
        elif u_ans == o_ans:
            q_status = "certa"
            correct_count += 1
        else:
            q_status = "errada"
            wrong_count += 1

        questions.append(
            {
                "question_num": q,
                "user_answer": u_ans,
                "official_answer": o_ans,
                "status": q_status,
                "error_review": existing_errors.get(q),
            }
        )

    return {
        "simulado": {**sim, "answer_key": official_key},
        "attempt": attempt,
        "summary": {
            "total_questions": total_q,
            "answered": sum(1 for v in user_answers.values() if v),
            "graded": len(official_key),
            "correct": correct_count,
            "wrong": wrong_count,
            "blank": blank_count,
            "accuracy_pct": round((correct_count / len(official_key)) * 100, 1) if official_key else 0.0,
        },
        "questions": questions,
        "error_reasons": ERROR_REASON_TACTICS,
        "exam_colors": EXAM_COLORS,
    }


def _find_or_create_simulado_review_course(
    conn: sqlite3.Connection, profile_id: int, subject: str
) -> int:
    """Matches a subject to an existing course or creates/uses 'Revisão de Simulados'."""
    norm_sub = _normalize_text(subject)
    courses = conn.execute(
        "SELECT id, name FROM areas WHERE profile_id = ? ORDER BY id ASC", (profile_id,)
    ).fetchall()
    if norm_sub:
        for c in courses:
            c_norm = _normalize_text(c["name"])
            if norm_sub in c_norm or c_norm in norm_sub:
                return int(c["id"])
    for c in courses:
        if _normalize_text(c["name"]) == "revisao de simulados":
            return int(c["id"])
    cur = conn.execute(
        """
        INSERT INTO areas (profile_id, name, description, color, icon, weekly_goal_min, priority, position, source_type, created_at)
        VALUES (?, 'Revisão de Simulados', 'Blocos táticos gerados automaticamente a partir dos erros em simulados.', '#f59e0b', 'target', 120, 3, 99, 'simulado', ?)
        """,
        (profile_id, utc_now()),
    )
    return int(cur.lastrowid)


def save_simulado_error_classifications(
    profile_id: int,
    attempt_id: int,
    items: list[dict[str, Any]],
    add_to_schedule: bool = True,
) -> dict[str, Any]:
    attempt = get_simulado_attempt(profile_id, attempt_id)
    if not attempt:
        raise ValueError("Tentativa de simulado não encontrada.")
    sim = get_simulado(profile_id, attempt["simulado_id"], include_answer_key=True)
    if not sim:
        raise ValueError("Simulado não encontrado.")

    today = datetime.now().date()
    priority_deltas = {"alta": 0, "media": 1, "baixa": 7}
    priority_minutes = {"alta": 30, "media": 25, "baixa": 20}
    priority_labels = {"alta": "ALTA", "media": "MÉDIA", "baixa": "BAIXA"}
    now_iso = utc_now()

    saved_count = 0
    schedule_added = 0

    with get_conn() as conn:
        for it in items:
            q_num = int(it["question_num"])
            priority = str(it.get("priority") or "alta").strip().lower()
            if priority not in priority_deltas:
                priority = "media"
            reason = str(it.get("error_reason") or "falta_conteudo").strip().lower()
            subject = str(it.get("subject") or "").strip() or sim["exam_type"]
            tactic = str(it.get("tactic") or "").strip()
            if not tactic:
                tactic = ERROR_REASON_TACTICS.get(reason, ERROR_REASON_TACTICS["falta_conteudo"])["tactic"]
            due_date = (today + timedelta(days=priority_deltas[priority])).isoformat()
            u_ans = str(it.get("user_answer") or attempt["answers"].get(str(q_num), "")).upper()
            o_ans = str(it.get("official_answer") or sim["answer_key"].get(str(q_num), "")).upper()

            conn.execute(
                """
                INSERT INTO simulado_error_reviews (
                    profile_id, simulado_id, attempt_id, question_num,
                    user_answer, official_answer, subject, error_reason,
                    priority, tactic, due_date, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pendente', ?)
                ON CONFLICT(profile_id, attempt_id, question_num) DO UPDATE SET
                    user_answer = excluded.user_answer,
                    official_answer = excluded.official_answer,
                    subject = excluded.subject,
                    error_reason = excluded.error_reason,
                    priority = excluded.priority,
                    tactic = excluded.tactic,
                    due_date = excluded.due_date,
                    status = 'pendente'
                """,
                (
                    profile_id,
                    sim["id"],
                    attempt_id,
                    q_num,
                    u_ans,
                    o_ans,
                    subject,
                    reason,
                    priority,
                    tactic,
                    due_date,
                    now_iso,
                ),
            )
            saved_count += 1

            if add_to_schedule:
                area_id = _find_or_create_simulado_review_course(conn, profile_id, subject)
                tag = f"[SIM#{attempt_id}-Q{q_num}]"
                title = f"Revisão {priority_labels[priority]} • Q{q_num} ({subject}) — {sim['title']}"[:235]
                reason_lbl = ERROR_REASON_TACTICS.get(reason, {}).get("label", reason)
                notes = f"{tag} Erro: {reason_lbl} (marcou {u_ans or 'em branco'} / gab. {o_ans}). Tática: {tactic}"
                existing_sched = conn.execute(
                    "SELECT id FROM schedule_items WHERE profile_id = ? AND notes LIKE ? LIMIT 1",
                    (profile_id, f"%{tag}%"),
                ).fetchone()
                if existing_sched:
                    conn.execute(
                        """
                        UPDATE schedule_items
                        SET area_id = ?, title = ?, scheduled_date = ?, planned_minutes = ?, notes = ?, status = 'pendente'
                        WHERE id = ?
                        """,
                        (area_id, title, due_date, priority_minutes[priority], notes, existing_sched["id"]),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO schedule_items (
                            profile_id, area_id, lesson_id, title, scheduled_date,
                            planned_minutes, item_type, status, notes, position, created_at
                        ) VALUES (?, ?, NULL, ?, ?, ?, 'revisao', 'pendente', ?, ?, ?)
                        """,
                        (
                            profile_id,
                            area_id,
                            title,
                            due_date,
                            priority_minutes[priority],
                            notes,
                            5 if priority == "alta" else (15 if priority == "media" else 25),
                            now_iso,
                        ),
                    )
                    schedule_added += 1

    return {
        "saved": saved_count,
        "schedule_blocks_added": schedule_added,
        "errors": list_simulado_error_reviews(profile_id, attempt_id=attempt_id),
    }


def list_simulado_error_reviews(
    profile_id: int, status: str | None = None, attempt_id: int | None = None
) -> list[dict[str, Any]]:
    today_str = datetime.now().date().isoformat()
    query = """
        SELECT e.*, s.title AS simulado_title, s.exam_type, s.exam_category,
               COALESCE(s.kind, 'simulado') AS source_kind, COALESCE(s.subject, '') AS source_subject,
               a.exam_color
        FROM simulado_error_reviews e
        JOIN simulados s ON s.id = e.simulado_id
        JOIN simulado_attempts a ON a.id = e.attempt_id
        WHERE e.profile_id = ?
    """
    params: list[Any] = [profile_id]
    if status:
        query += " AND e.status = ?"
        params.append(status)
    if attempt_id is not None:
        query += " AND e.attempt_id = ?"
        params.append(attempt_id)
    query += """
        ORDER BY
            CASE WHEN e.status = 'pendente' THEN 0 ELSE 1 END,
            CASE e.priority WHEN 'alta' THEN 0 WHEN 'media' THEN 1 ELSE 2 END,
            e.due_date ASC,
            e.question_num ASC
    """
    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
    items = rows_to_dicts(rows)
    for it in items:
        reason_info = ERROR_REASON_TACTICS.get(it["error_reason"], {})
        it["error_reason_label"] = reason_info.get("label", it["error_reason"])
        it["is_overdue"] = it["status"] == "pendente" and it["due_date"] < today_str
        it["is_due_today"] = it["status"] == "pendente" and it["due_date"] == today_str
    return items


def complete_simulado_error_review(
    profile_id: int, error_id: int, rating: str = "medio"
) -> dict[str, Any] | None:
    now_iso = utc_now()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM simulado_error_reviews WHERE id = ? AND profile_id = ?",
            (error_id, profile_id),
        ).fetchone()
        if not row:
            return None
        if rating == "dificil":
            tomorrow = (datetime.now().date() + timedelta(days=1)).isoformat()
            conn.execute(
                "UPDATE simulado_error_reviews SET due_date = ?, status = 'pendente' WHERE id = ? AND profile_id = ?",
                (tomorrow, error_id, profile_id),
            )
        else:
            conn.execute(
                "UPDATE simulado_error_reviews SET status = 'concluida', completed_at = ? WHERE id = ? AND profile_id = ?",
                (now_iso, error_id, profile_id),
            )
            tag = f"[SIM#{row['attempt_id']}-Q{row['question_num']}]"
            conn.execute(
                "UPDATE schedule_items SET status = 'concluida' WHERE profile_id = ? AND notes LIKE ?",
                (profile_id, f"%{tag}%"),
            )
        updated = conn.execute(
            "SELECT * FROM simulado_error_reviews WHERE id = ?", (error_id,)
        ).fetchone()
    return row_to_dict(updated)


def list_diagnostic_simulado_results(profile_id: int) -> list[dict[str, Any]]:
    """Returns finished simulado attempts (prioritizing diagnostic simulados) for learning-level evaluation."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT a.*, s.title AS simulado_title, s.total_questions,
                   s.exam_category, s.is_diagnostic
            FROM simulado_attempts a
            JOIN simulados s ON s.id = a.simulado_id
            WHERE a.profile_id = ? AND a.status = 'finalizado'
            ORDER BY s.is_diagnostic DESC, a.finished_at DESC
            LIMIT 20
            """,
            (profile_id,),
        ).fetchall()
    return [_decode_attempt(r) for r in rows if r is not None]  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Flashcards (Active Recall + Ebbinghaus Spaced Repetition)
# ---------------------------------------------------------------------------


def list_flashcards(
    profile_id: int,
    lesson_id: int | None = None,
    course_id: int | None = None,
    due_only: bool = False,
) -> list[dict[str, Any]]:
    today_str = datetime.now().date().isoformat()
    query = """
        SELECT f.*,
               a.name AS course_name, a.color AS course_color,
               l.title AS lesson_title
        FROM flashcards f
        LEFT JOIN areas a ON a.id = f.course_id
        LEFT JOIN lessons l ON l.id = f.lesson_id
        WHERE f.profile_id = ?
    """
    params: list[Any] = [profile_id]
    if lesson_id is not None:
        query += " AND f.lesson_id = ?"
        params.append(int(lesson_id))
    if course_id is not None:
        query += " AND f.course_id = ?"
        params.append(int(course_id))
    if due_only:
        query += " AND f.due_date <= ?"
        params.append(today_str)
    query += " ORDER BY CASE WHEN f.due_date <= ? THEN 0 ELSE 1 END, f.due_date ASC, f.id DESC"
    params.append(today_str)

    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
    items = rows_to_dicts(rows)
    for it in items:
        it["is_due"] = it["due_date"] <= today_str
        it["is_overdue"] = it["due_date"] < today_str
    return items


def create_flashcard(profile_id: int, data: dict[str, Any]) -> dict[str, Any]:
    now_iso = utc_now()
    today_str = datetime.now().date().isoformat()
    course_id = data.get("course_id")
    lesson_id = data.get("lesson_id")
    if lesson_id and not course_id:
        lesson = get_lesson(profile_id, int(lesson_id))
        if lesson:
            course_id = lesson["area_id"]

    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO flashcards (
                profile_id, course_id, lesson_id, front, back, hint,
                card_type, source_type, source_label, ease_factor, interval_days,
                repetitions, due_date, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 2.5, 0, 0, ?, ?)
            """,
            (
                profile_id,
                int(course_id) if course_id else None,
                int(lesson_id) if lesson_id else None,
                str(data["front"]).strip(),
                str(data["back"]).strip(),
                str(data.get("hint") or "").strip(),
                str(data.get("card_type") or "qa").strip().lower() or "qa",
                str(data.get("source_type") or "manual").strip(),
                str(data.get("source_label") or "").strip(),
                str(data.get("due_date") or today_str),
                now_iso,
            ),
        )
        card_id = int(cur.lastrowid)
        row = conn.execute(
            """
            SELECT f.*, a.name AS course_name, a.color AS course_color, l.title AS lesson_title
            FROM flashcards f
            LEFT JOIN areas a ON a.id = f.course_id
            LEFT JOIN lessons l ON l.id = f.lesson_id
            WHERE f.id = ?
            """,
            (card_id,),
        ).fetchone()
    d = dict(row)
    d["is_due"] = d["due_date"] <= today_str
    d["is_overdue"] = d["due_date"] < today_str
    return d


def create_flashcards_bulk(profile_id: int, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Inserts generated flashcards while skipping exact duplicate fronts on the same lesson."""
    created: list[dict[str, Any]] = []
    seen_by_lesson: dict[int | None, set[str]] = {}
    with get_conn() as conn:
        existing_rows = conn.execute(
            "SELECT lesson_id, front FROM flashcards WHERE profile_id = ?", (profile_id,)
        ).fetchall()
    for r in existing_rows:
        seen_by_lesson.setdefault(r["lesson_id"], set()).add(_normalize_text(r["front"]))

    for it in items:
        front = str(it.get("front") or "").strip()
        back = str(it.get("back") or "").strip()
        if not front or not back:
            continue
        lid = int(it["lesson_id"]) if it.get("lesson_id") else None
        norm_f = _normalize_text(front)
        seen = seen_by_lesson.setdefault(lid, set())
        if norm_f in seen:
            continue
        seen.add(norm_f)
        created.append(create_flashcard(profile_id, it))
    return created


def update_flashcard(profile_id: int, card_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
    allowed = {"front", "back", "hint", "due_date", "card_type"}
    updates = {k: str(v).strip() for k, v in data.items() if k in allowed and v is not None}
    with get_conn() as conn:
        if updates:
            set_clause = ", ".join(f"{k} = ?" for k in updates)
            conn.execute(
                f"UPDATE flashcards SET {set_clause} WHERE id = ? AND profile_id = ?",
                list(updates.values()) + [card_id, profile_id],
            )
        row = conn.execute(
            """
            SELECT f.*, a.name AS course_name, a.color AS course_color, l.title AS lesson_title
            FROM flashcards f
            LEFT JOIN areas a ON a.id = f.course_id
            LEFT JOIN lessons l ON l.id = f.lesson_id
            WHERE f.id = ? AND f.profile_id = ?
            """,
            (card_id, profile_id),
        ).fetchone()
    if not row:
        return None
    d = dict(row)
    today_str = datetime.now().date().isoformat()
    d["is_due"] = d["due_date"] <= today_str
    d["is_overdue"] = d["due_date"] < today_str
    return d


def delete_flashcard(profile_id: int, card_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM flashcards WHERE id = ? AND profile_id = ?", (card_id, profile_id)
        )
        return cur.rowcount > 0


def review_flashcard(profile_id: int, card_id: int, rating: str = "medio") -> dict[str, Any] | None:
    """Applies Ebbinghaus-aligned spaced repetition intervals to a flashcard."""
    today = datetime.now().date()
    now_iso = utc_now()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM flashcards WHERE id = ? AND profile_id = ?", (card_id, profile_id)
        ).fetchone()
        if not row:
            return None
        c = dict(row)
        reps = int(c.get("repetitions") or 0)
        ef = float(c.get("ease_factor") or 2.5)
        r_low = (rating or "medio").strip().lower()

        if r_low in ("errei", "dificil"):
            reps = 0
            interval = 1
            ef = max(1.3, ef - 0.2)
        elif r_low == "facil":
            steps = [3, 14, 30, 60, 90]
            interval = steps[min(reps, len(steps) - 1)]
            reps += 1
            ef = min(3.0, ef + 0.1)
        else:
            # 'medio' / 'bom' -> classic Ebbinghaus curve (1d -> 7d -> 15d -> 30d -> 60d)
            steps = [1, 7, 15, 30, 60]
            interval = steps[min(reps, len(steps) - 1)]
            reps += 1

        next_due = (today + timedelta(days=interval)).isoformat()
        conn.execute(
            """
            UPDATE flashcards
            SET ease_factor = ?, interval_days = ?, repetitions = ?, due_date = ?, last_reviewed_at = ?
            WHERE id = ? AND profile_id = ?
            """,
            (round(ef, 2), interval, reps, next_due, now_iso, card_id, profile_id),
        )
        updated = conn.execute(
            """
            SELECT f.*, a.name AS course_name, a.color AS course_color, l.title AS lesson_title
            FROM flashcards f
            LEFT JOIN areas a ON a.id = f.course_id
            LEFT JOIN lessons l ON l.id = f.lesson_id
            WHERE f.id = ?
            """,
            (card_id,),
        ).fetchone()
    if not updated:
        return None
    d = dict(updated)
    d["is_due"] = d["due_date"] <= today.isoformat()
    d["is_overdue"] = d["due_date"] < today.isoformat()
    return d


# ---------------------------------------------------------------------------
# XP, Medals & Gamification (starting at Bronze)
# ---------------------------------------------------------------------------

MEDAL_TIERS: list[dict[str, Any]] = [
    {"key": "bronze_1", "name": "Bronze I", "tier": "bronze", "min_xp": 0, "color": "#cd7f32"},
    {"key": "bronze_2", "name": "Bronze II", "tier": "bronze", "min_xp": 150, "color": "#cd7f32"},
    {"key": "bronze_3", "name": "Bronze III", "tier": "bronze", "min_xp": 350, "color": "#cd7f32"},
    {"key": "prata_1", "name": "Prata I", "tier": "prata", "min_xp": 600, "color": "#94a3b8"},
    {"key": "prata_2", "name": "Prata II", "tier": "prata", "min_xp": 1000, "color": "#cbd5e1"},
    {"key": "prata_3", "name": "Prata III", "tier": "prata", "min_xp": 1500, "color": "#e2e8f0"},
    {"key": "ouro_1", "name": "Ouro I", "tier": "ouro", "min_xp": 2200, "color": "#eab308"},
    {"key": "ouro_2", "name": "Ouro II", "tier": "ouro", "min_xp": 3200, "color": "#f59e0b"},
    {"key": "ouro_3", "name": "Ouro III", "tier": "ouro", "min_xp": 4500, "color": "#fbbf24"},
    {"key": "platina", "name": "Platina", "tier": "platina", "min_xp": 6500, "color": "#38bdf8"},
    {"key": "diamante", "name": "Diamante", "tier": "diamante", "min_xp": 9500, "color": "#a855f7"},
    {"key": "lendario", "name": "Lendário", "tier": "lendario", "min_xp": 14000, "color": "#10b981"},
]


def _insert_xp_event(
    conn: sqlite3.Connection,
    profile_id: int,
    event_type: str,
    xp_amount: int,
    label: str = "",
    ref_key: str = "",
) -> bool:
    if xp_amount <= 0:
        return False
    today_str = datetime.now().date().isoformat()
    if ref_key:
        exists = conn.execute(
            "SELECT id FROM xp_events WHERE profile_id = ? AND ref_key = ? LIMIT 1",
            (profile_id, ref_key),
        ).fetchone()
        if exists:
            return False
    conn.execute(
        """
        INSERT INTO xp_events (profile_id, event_type, xp_amount, label, ref_key, event_date, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (profile_id, event_type, int(xp_amount), label[:180], ref_key[:120], today_str, utc_now()),
    )
    return True


def award_xp(
    profile_id: int,
    event_type: str,
    xp_amount: int,
    label: str = "",
    ref_key: str = "",
) -> dict[str, Any]:
    with get_conn() as conn:
        added = _insert_xp_event(conn, profile_id, event_type, xp_amount, label, ref_key)
    summary = get_xp_summary(profile_id)
    summary["awarded_now"] = int(xp_amount) if added else 0
    return summary


def record_daily_access_xp(profile_id: int) -> dict[str, Any]:
    today_str = datetime.now().date().isoformat()
    return award_xp(
        profile_id,
        "daily_login",
        15,
        f"Acesso diário à plataforma ({today_str})",
        ref_key=f"daily_login:{today_str}",
    )


DAILY_THINKERS: list[dict[str, str]] = [
    {
        "slug": "aristoteles",
        "name": "Aristóteles",
        "role": "Filósofo",
        "era": "384–322 a.C.",
        "photo": "/static/img/thinkers/aristoteles.jpg",
        "quote": "Nós somos aquilo que fazemos repetidamente. Excelência, portanto, não é um ato, mas um hábito.",
    },
    {
        "slug": "socrates",
        "name": "Sócrates",
        "role": "Filósofo",
        "era": "470–399 a.C.",
        "photo": "/static/img/thinkers/socrates.jpg",
        "quote": "Uma vida sem reflexão não merece ser vivida.",
    },
    {
        "slug": "platao",
        "name": "Platão",
        "role": "Filósofo",
        "era": "428–348 a.C.",
        "photo": "/static/img/thinkers/platao.jpg",
        "quote": "A primeira e a melhor vitória é conquistar a si mesmo.",
    },
    {
        "slug": "kant",
        "name": "Immanuel Kant",
        "role": "Filósofo",
        "era": "1724–1804",
        "photo": "/static/img/thinkers/kant.jpg",
        "quote": "Ousa saber! Tenha coragem de fazer uso do teu próprio entendimento.",
    },
    {
        "slug": "descartes",
        "name": "René Descartes",
        "role": "Filósofo",
        "era": "1596–1650",
        "photo": "/static/img/thinkers/descartes.jpg",
        "quote": "Não basta ter um bom espírito; o principal é aplicá-lo bem.",
    },
    {
        "slug": "nietzsche",
        "name": "Friedrich Nietzsche",
        "role": "Filósofo",
        "era": "1844–1900",
        "photo": "/static/img/thinkers/nietzsche.jpg",
        "quote": "Quem tem um porquê para viver pode suportar quase qualquer como.",
    },
    {
        "slug": "arendt",
        "name": "Hannah Arendt",
        "role": "Filósofa Política",
        "era": "1906–1975",
        "photo": "/static/img/thinkers/arendt.jpg",
        "quote": "A educação é o ponto em que decidimos se amamos o mundo o bastante para assumirmos a responsabilidade por ele.",
    },
    {
        "slug": "foucault",
        "name": "Michel Foucault",
        "role": "Filósofo",
        "era": "1926–1984",
        "photo": "/static/img/thinkers/foucault.jpg",
        "quote": "O saber é a única ferramenta capaz de nos fazer pensar de outro modo além daquilo que já sabemos.",
    },
    {
        "slug": "beauvoir",
        "name": "Simone de Beauvoir",
        "role": "Filósofa",
        "era": "1908–1986",
        "photo": "/static/img/thinkers/beauvoir.jpg",
        "quote": "Mude sua vida hoje. Não aposte no futuro, aja agora, sem demora.",
    },
    {
        "slug": "sartre",
        "name": "Jean-Paul Sartre",
        "role": "Filósofo",
        "era": "1905–1980",
        "photo": "/static/img/thinkers/sartre.jpg",
        "quote": "Não importa o que fizeram de nós; o que importa é o que fazemos com aquilo que fizeram de nós.",
    },
    {
        "slug": "durkheim",
        "name": "Émile Durkheim",
        "role": "Sociólogo",
        "era": "1858–1917",
        "photo": "/static/img/thinkers/durkheim.jpg",
        "quote": "A disciplina regulariza a vontade e é a própria condição da verdadeira liberdade.",
    },
    {
        "slug": "weber",
        "name": "Max Weber",
        "role": "Sociólogo",
        "era": "1864–1920",
        "photo": "/static/img/thinkers/weber.jpg",
        "quote": "O homem não teria alcançado o possível se, repetidas vezes, não tivesse tentado o impossível.",
    },
    {
        "slug": "marx",
        "name": "Karl Marx",
        "role": "Sociólogo e Filósofo",
        "era": "1818–1883",
        "photo": "/static/img/thinkers/marx.jpg",
        "quote": "Não há estrada real para a ciência, e só têm probabilidade de chegar aos seus cumes luminosos aqueles que não temem a fadiga de escalar suas trilhas íngremes.",
    },
    {
        "slug": "bourdieu",
        "name": "Pierre Bourdieu",
        "role": "Sociólogo",
        "era": "1930–2002",
        "photo": "/static/img/thinkers/bourdieu.jpg",
        "quote": "Compreender o mundo social é o primeiro passo para conquistar autonomia diante dele.",
    },
    {
        "slug": "bauman",
        "name": "Zygmunt Bauman",
        "role": "Sociólogo",
        "era": "1925–2017",
        "photo": "/static/img/thinkers/bauman.jpg",
        "quote": "Aprender continuamente não é um luxo; é a arte de permanecer lúcido em tempos de mudança.",
    },
    {
        "slug": "paulo_freire",
        "name": "Paulo Freire",
        "role": "Educador e Filósofo",
        "era": "1921–1997",
        "photo": "/static/img/thinkers/paulo_freire.jpg",
        "quote": "A educação não transforma o mundo. A educação muda as pessoas. Pessoas transformam o mundo.",
    },
    {
        "slug": "maquiavel",
        "name": "Nicolau Maquiavel",
        "role": "Filósofo Político",
        "era": "1469–1527",
        "photo": "/static/img/thinkers/maquiavel.jpg",
        "quote": "Onde há grande vontade, não pode haver grandes dificuldades.",
    },
    {
        "slug": "rousseau",
        "name": "Jean-Jacques Rousseau",
        "role": "Filósofo",
        "era": "1712–1778",
        "photo": "/static/img/thinkers/rousseau.jpg",
        "quote": "A paciência é amarga, mas o seu fruto é doce.",
    },
]


def get_daily_thinker(for_date: date | None = None) -> dict[str, str]:
    """Returns exactly 1 philosopher/sociologist and quote per calendar day (repeats cleanly across days)."""
    d = for_date or datetime.now().date()
    item = DAILY_THINKERS[d.toordinal() % len(DAILY_THINKERS)]
    return {**item, "date": d.isoformat()}


def get_xp_summary(profile_id: int) -> dict[str, Any]:
    today = datetime.now().date()
    today_str = today.isoformat()
    start_28 = (today - timedelta(days=27)).isoformat()
    with get_conn() as conn:
        total_xp = int(
            conn.execute(
                "SELECT COALESCE(SUM(xp_amount), 0) FROM xp_events WHERE profile_id = ? AND event_type != 'study_time'",
                (profile_id,),
            ).fetchone()[0]
        )
        today_xp = int(
            conn.execute(
                "SELECT COALESCE(SUM(xp_amount), 0) FROM xp_events WHERE profile_id = ? AND event_date = ? AND event_type != 'study_time'",
                (profile_id, today_str),
            ).fetchone()[0]
        )
        active_dates = [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT event_date FROM xp_events WHERE profile_id = ? AND event_type != 'study_time' ORDER BY event_date DESC LIMIT 365",
                (profile_id,),
            ).fetchall()
        ]
        daily_rows = conn.execute(
            """
            SELECT event_date, COALESCE(SUM(xp_amount), 0) AS xp, COUNT(*) AS actions
            FROM xp_events
            WHERE profile_id = ? AND event_date >= ? AND event_type != 'study_time'
            GROUP BY event_date
            """,
            (profile_id, start_28),
        ).fetchall()
        daily_map = {r[0]: {"xp": int(r[1]), "actions": int(r[2])} for r in daily_rows}

        q_total = int(
            conn.execute(
                "SELECT COUNT(*) FROM question_attempts WHERE profile_id = ?", (profile_id,)
            ).fetchone()[0]
        )
        q_correct = int(
            conn.execute(
                "SELECT COUNT(*) FROM question_attempts WHERE profile_id = ? AND is_correct = 1",
                (profile_id,),
            ).fetchone()[0]
        )
        sim_done = int(
            conn.execute(
                "SELECT COUNT(*) FROM simulado_attempts WHERE profile_id = ? AND status = 'finalizado'",
                (profile_id,),
            ).fetchone()[0]
        )
        goals_done = int(
            conn.execute(
                "SELECT COUNT(*) FROM goals WHERE profile_id = ? AND status = 'concluida'",
                (profile_id,),
            ).fetchone()[0]
        )
        recent = rows_to_dicts(
            conn.execute(
                "SELECT * FROM xp_events WHERE profile_id = ? AND event_type != 'study_time' ORDER BY id DESC LIMIT 12",
                (profile_id,),
            ).fetchall()
        )

    # Calculate current consecutive streak & best historical streak
    date_set = set(active_dates)
    streak = 0
    cursor = today
    while cursor.isoformat() in date_set:
        streak += 1
        cursor -= timedelta(days=1)

    best_streak = 0
    sorted_dates = sorted(date.fromisoformat(ds) for ds in date_set if ds)
    run = 0
    prev_d: date | None = None
    for d_obj in sorted_dates:
        if prev_d and (d_obj - prev_d).days == 1:
            run += 1
        else:
            run = 1
        if run > best_streak:
            best_streak = run
        prev_d = d_obj

    weekday_pt = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]
    days_28: list[dict[str, Any]] = []
    for offset_i in range(27, -1, -1):
        d_obj = today - timedelta(days=offset_i)
        d_iso = d_obj.isoformat()
        info = daily_map.get(d_iso, {"xp": 0, "actions": 0})
        studied = d_iso in date_set
        days_28.append(
            {
                "date": d_iso,
                "label": d_obj.strftime("%d/%m"),
                "weekday": weekday_pt[d_obj.weekday()],
                "xp": info["xp"],
                "actions": info["actions"],
                "studied": studied,
                "is_today": offset_i == 0,
            }
        )
    streak_chart = {
        "current_streak": streak,
        "best_streak": max(best_streak, streak),
        "active_days_28": sum(1 for x in days_28 if x["studied"]),
        "days": days_28,
    }

    current_medal = MEDAL_TIERS[0]
    next_medal = MEDAL_TIERS[1] if len(MEDAL_TIERS) > 1 else None
    for idx, tier in enumerate(MEDAL_TIERS):
        if total_xp >= tier["min_xp"]:
            current_medal = tier
            next_medal = MEDAL_TIERS[idx + 1] if idx + 1 < len(MEDAL_TIERS) else None

    if next_medal:
        span = max(1, next_medal["min_xp"] - current_medal["min_xp"])
        progress_pct = min(100, round(((total_xp - current_medal["min_xp"]) / span) * 100))
        xp_to_next = max(0, next_medal["min_xp"] - total_xp)
    else:
        progress_pct = 100
        xp_to_next = 0

    achievements = [
        {
            "key": "first_step",
            "title": "Primeiro Passo",
            "desc": "Acessou a plataforma e iniciou sua jornada",
            "tier": "bronze",
            "unlocked": total_xp >= 15,
        },
        {
            "key": "q_10",
            "title": "Aquecimento de Questões",
            "desc": "Resolveu 10+ questões no Banco de Questões",
            "tier": "bronze",
            "unlocked": q_total >= 10,
        },
        {
            "key": "q_50",
            "title": "Caçador de Questões",
            "desc": "Resolveu 50+ questões com constância",
            "tier": "prata",
            "unlocked": q_total >= 50,
        },
        {
            "key": "simulado_1",
            "title": "Fogo Real",
            "desc": "Concluiu pelo menos 1 simulado completo",
            "tier": "prata",
            "unlocked": sim_done >= 1,
        },
        {
            "key": "streak_7",
            "title": "Disciplina de Ferro",
            "desc": "Manteve 7 dias seguidos de estudo ativo",
            "tier": "ouro",
            "unlocked": streak >= 7,
        },
        {
            "key": "goals_3",
            "title": "Cumpridor de Metas",
            "desc": "Concluiu 3+ metas pessoais",
            "tier": "ouro",
            "unlocked": goals_done >= 3,
        },
    ]

    return {
        "total_xp": total_xp,
        "today_xp": today_xp,
        "streak_days": streak,
        "streak_chart": streak_chart,
        "current_medal": current_medal,
        "next_medal": next_medal,
        "progress_pct": progress_pct,
        "xp_to_next": xp_to_next,
        "medals_catalog": MEDAL_TIERS,
        "achievements": achievements,
        "stats": {
            "questions_answered": q_total,
            "questions_correct": q_correct,
            "accuracy_pct": round((q_correct / q_total) * 100, 1) if q_total else 0.0,
            "simulados_done": sim_done,
            "goals_done": goals_done,
        },
        "recent_events": recent,
    }


# ---------------------------------------------------------------------------
# Question Bank (Banco de Questões), Error Notebook & Lists
# ---------------------------------------------------------------------------

import html as _html

# Adobe Symbol / Wingdings PDF Private-Use Area (U+F000..U+F0FF & U+E000..U+E0FF) mapping
_PUA_SYMBOL_MAP: dict[str, str] = {
    "\uf020": " ",
    "\uf022": "∀",
    "\uf024": "∃",
    "\uf027": "∋",
    "\uf02a": "∗",
    "\uf02b": "+",
    "\uf02d": "−",
    "\uf03d": "=",
    "\uf040": "≅",
    "\uf041": "Α",
    "\uf042": "Β",
    "\uf043": "Χ",
    "\uf044": "Δ",
    "\uf045": "Ε",
    "\uf046": "Φ",
    "\uf047": "Γ",
    "\uf048": "Η",
    "\uf049": "Ι",
    "\uf04b": "Κ",
    "\uf04c": "Λ",
    "\uf04d": "Μ",
    "\uf04e": "Ν",
    "\uf04f": "Ο",
    "\uf050": "Π",
    "\uf051": "Θ",
    "\uf052": "Ρ",
    "\uf053": "Σ",
    "\uf054": "Τ",
    "\uf055": "Υ",
    "\uf057": "Ω",
    "\uf058": "Ξ",
    "\uf059": "Ψ",
    "\uf05a": "Ζ",
    "\uf05c": "∴",
    "\uf05e": "⊥",
    "\uf061": "α",
    "\uf062": "β",
    "\uf063": "γ",
    "\uf064": "δ",
    "\uf065": "ε",
    "\uf066": "φ",
    "\uf067": "γ",
    "\uf068": "η",
    "\uf069": "ι",
    "\uf06b": "κ",
    "\uf06c": "ℓ",
    "\uf06d": "μ",
    "\uf06e": "ν",
    "\uf06f": "ο",
    "\uf070": "π",
    "\uf071": "θ",
    "\uf072": "→",
    "\uf073": "σ",
    "\uf074": "τ",
    "\uf075": "υ",
    "\uf077": "ω",
    "\uf078": "ξ",
    "\uf079": "ψ",
    "\uf07a": "ζ",
    "\uf07e": "~",
    "\uf0a3": "≤",
    "\uf0a5": "∞",
    "\uf0a7": "•",
    "\uf0ab": "↔",
    "\uf0ac": "←",
    "\uf0ad": "↑",
    "\uf0ae": "→",
    "\uf0af": "↓",
    "\uf0b0": "°",
    "\uf0b1": "±",
    "\uf0b3": "≥",
    "\uf0b4": "×",
    "\uf0b5": "∝",
    "\uf0b6": "∂",
    "\uf0b7": "•",
    "\uf0b8": "÷",
    "\uf0b9": "≠",
    "\uf0ba": "≡",
    "\uf0bb": "≈",
    "\uf0bc": "…",
    "\uf0c5": "⊕",
    "\uf0c6": "∅",
    "\uf0c7": "∩",
    "\uf0c8": "∪",
    "\uf0c9": "⊃",
    "\uf0ca": "⊇",
    "\uf0cb": "⊄",
    "\uf0cc": "⊂",
    "\uf0cd": "⊆",
    "\uf0ce": "∈",
    "\uf0cf": "∉",
    "\uf0d0": "∠",
    "\uf0d1": "∇",
    "\uf0d6": "√",
    "\uf0d7": "·",
    "\uf0d8": "•",
    "\uf0d9": "∧",
    "\uf0da": "∨",
    "\uf0db": "⇔",
    "\uf0dc": "⇐",
    "\uf0de": "⇒",
    "\uf0e0": "◊",
    "\uf0e5": "∑",
    "\uf0e8": "→",
    "\uf0f2": "∫",
    "\ue000": " ",
    "\ue001": "−",
    "\ue002": "=",
    "\ue003": "+",
    "\ue004": "×",
    # Cambria Math shifted Greek digits (U+0372..U+037B -> 0..9) & Greek question mark
    **{chr(0x0372 + i): str(i) for i in range(10)},
    "\u037e": ";",
    # Cambria Math shifted punctuation & set symbols
    "\u01e1": ",",
    "\u01e2": ";",
    "\u01e4": "·",
    "\u0200": "/",
    "\u0522": "'",
    "\u0526": "⃗",
    "\u0539": "ℝ",
    "\u05d0": "∈",
    # Cambria Math shifted Syriac italic Latin letters (A-Z, a-z)
    **{chr(0x0723 + i): chr(ord("A") + i) for i in range(26)},
    **{chr(0x073d + i): chr(ord("a") + i) for i in range(26)},
    # Cambria Math shifted NKo Greek letters
    "\u07d9": "α", "\u07da": "β", "\u07db": "γ", "\u07dc": "δ", "\u07dd": "ε",
    "\u07de": "ζ", "\u07df": "η", "\u07e0": "θ", "\u07e1": "ι", "\u07e2": "κ",
    "\u07e3": "λ", "\u07e4": "μ", "\u07e5": "ν", "\u07e6": "ξ", "\u07e7": "ο",
    "\u07e8": "π", "\u07e9": "ρ", "\u07ea": "ς", "\u07eb": "σ", "\u07ec": "τ",
    "\u07ed": "υ", "\u07ee": "φ", "\u07ef": "χ", "\u07f0": "ψ", "\u07f1": "ω",
    # Cambria Math shifted Oriya/Tamil superscripts & subscripts
    **{chr(0x0b34 + i): ch for i, ch in enumerate("⁰¹²³⁴⁵⁶⁷⁸⁹")},
    "\u0b3e": "⁺", "\u0b3f": "⁻", "\u0b40": "=",
    **{chr(0x0b45 + i): chr(ord("A") + i) for i in range(26)},
    **{chr(0x0b5f + i): chr(ord("a") + i) for i in range(26)},
    **{chr(0x0bba + i): chr(ord("A") + i) for i in range(26)},
    "\u0b91": "α", "\u0b98": "θ", "\u0ba0": "π",
    # Cambria Math shifted Malayalam/Sinhala operators, roots & brackets
    "\u0d1e": "√", "\u0da5": "√", "\u0da7": "√", "\u0daa": "√",
    "\u0d45": "+", "\u0d46": "−", "\u0d47": "±", "\u0d48": "×",
    "\u0d4c": "=", "\u0d4d": "≠", "\u0d4e": "≈", "\u0d4f": "<",
    "\u0d50": ">", "\u0d51": "≤", "\u0d52": "≥", "\u0d57": "/",
    "\u0d5c": "{", "\u0d5d": "{", "\u0d5e": "{", "\u0d60": "}",
    "\u0d63": "[", "\u0d64": "[", "\u0d65": "[", "\u0d66": "[",
    "\u0d68": "]", "\u0d69": "]", "\u0d6a": "]",
    "\u0d6b": "(", "\u0d6c": "(", "\u0d6d": "(", "\u0d6e": "(",
    "\u0d6f": ")", "\u0d70": ")", "\u0d71": ")", "\u0d72": ")",
    # Cambria Math shifted Thai determinant/abs bars
    "\u0e2b": "|", "\u0e2c": "|", "\u0e2d": "|",
    # Cambria Math shifted Ethiopic math delimiters & accents
    "\u1218": "̂", "\u122c": "⃗", "\u122e": "→", "\u1231": "→",
    "\u123a": "(", "\u123b": ")", "\u123c": "{", "\u123d": "}",
    "\u123e": "[", "\u123f": "]", "\u1240": "(", "\u1241": ")",
    "\u1242": "[", "\u1243": "]", "\u1244": "{", "\u1245": "}",
    "\u1246": "(", "\u1247": ")", "\u1248": "[", "\u1249": "]",
    "\u124a": "{", "\u124e": "(", "\u124f": ")", "\u1250": "{",
    "\u125a": "|",
    # Supplementary PUA math glyphs (UFRJ / LaTeX PDF extraction)
    **{chr(0x10006d + i): ch for i, ch in enumerate("⁰¹²³⁴⁵⁶⁷⁸⁹")},
    "\U00100078": "²", "\U00100079": "²", "\U0010007a": "³",
    "\U001001f2": "∫", "\U001001f5": "∫", "\U001001f8": "∫", "\U00100227": "∫",
    "\U001001fc": "√", "\U0010025f": "|",
    "\U00100282": "[", "\U00100284": "[", "\U00100285": "]", "\U00100287": "]",
    "\U00100288": "{", "\U0010028b": "}",
    # Typography & box-drawing normalizations
    "\u2015": "—", "\u2500": "—", "\u2e3a": "—", "\u2550": "=", "\u2794": "→",
    "\u210e": "h", "\u22c5": "·", "\u23d0": "|", "\ua7f7": "-", "\u20dd": "",
}
_PUA_TRANS = str.maketrans(_PUA_SYMBOL_MAP)


def sanitize_question_text(text: str) -> str:
    """Clean PDF-scraped unadapted chars (Symbol PUA, Cambria Math CID, ¬, #####, U+FFFD, math italic, tall brackets) for crisp reading."""
    if not text:
        return ""
    s = _html.unescape(str(text))
    # Remove invisible control characters, soft hyphens, bidi/math invisible operators except \n and \t
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", s)
    s = re.sub(r"[\u00ad\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]", "", s)
    s = s.replace("\u00a0", " ")

    # Remove FUVEST / exam-scrape question delimiters ("#####") and soft line-break markers ("¬")
    s = re.sub(r"\s*#{3,}\s*", " ", s)
    s = re.sub(r"¬(?=\s|$)", "", s)
    s = s.replace("¬", "")

    # Strip duplicated leading question numbers/headers at start of statement ("{56}\n...", "10ª QUESTÃO\n...", "QUESTÃO 04\n...", "05\n...", "11.\n...")
    s = re.sub(r"^\s*\{\s*\d{1,3}\s*\}\s*\n+", "", s)
    s = re.sub(r"^\s*\d{1,3}\s*[ªº°a]\s*(?:QUEST[ÃA]O|Quest[ãa]o)\s*[-–.:)]?\s*\n+", "", s)
    s = re.sub(r"^\s*(?:QUEST[ÃA]O|Quest[ãa]o|Q\.)\s*\d{1,3}\s*[-–.:)]?\s*\n+", "", s)
    s = re.sub(r"^\s*\d{1,3}\.?\s*\n+(?=[A-ZÁÉÍÓÚÂÊÔÃÕÇ\"'“‘(])", "", s)

    # Vector arrow sitting on its own line above a single letter (\uf072\nF -> F⃗)
    s = re.sub(r"\uf072\s*\n\s*([A-Za-z])\b", r"\1⃗", s)
    # Collapse Cambria Math overline sequences (തതത -> ̄) before translation
    s = re.sub(r"\u0d24+", "\u0304", s)
    # Option bullet glyphs at start of line (\uf061..\uf064 followed by space/text, not Greek sequence)
    s = re.sub(r"(?m)^[\t ]*\uf061(?=\s*[A-Za-zÀ-ÿ])", "a) ", s)
    s = re.sub(r"(?m)^[\t ]*\uf062(?=\s*[A-Za-zÀ-ÿ])", "b) ", s)
    s = re.sub(r"(?m)^[\t ]*\uf063(?=\s*[A-Za-zÀ-ÿ])", "c) ", s)
    s = re.sub(r"(?m)^[\t ]*\uf064(?=\s*[A-Za-zÀ-ÿ])", "d) ", s)
    s = re.sub(r"(?m)^[\t ]*\uf065(?=\s*[A-Za-zÀ-ÿ])", "e) ", s)

    # Translate Adobe Symbol PUA & Cambria Math shifted glyphs
    s = s.translate(_PUA_TRANS)
    # Collapse duplicate combining vector arrows / overlines (E⃗⃗ -> E⃗, MN̅̅̅ -> MN̅)
    s = re.sub(r"\u20d7{2,}", "\u20d7", s)
    s = re.sub(r"\u0305{2,}", "\u0305", s)
    s = re.sub(r"\u0304{2,}", "\u0304", s)
    # Strip any remaining unknown PUA / Supplementary PUA boxes
    s = re.sub(r"[\ue000-\uf8ff\U000f0000-\U0010ffff]", "", s)

    # Recover 16-bit truncated Mathematical Alphanumeric Symbols stored in Hangul range (U+D400..U+D7FF -> U+1D400..U+1D7FF)
    s = re.sub(
        r"[\ud400-\ud7ff]",
        lambda m: unicodedata.normalize("NFKC", chr(ord(m.group(0)) + 0x10000)),
        s,
    )
    # Normalize Mathematical Alphanumeric Symbols (𝑥, 𝑎, 𝐴, 𝑓, etc.) to standard ASCII so PDFs never show tofu boxes
    s = re.sub(
        r"[\U0001d400-\U0001d7ff]",
        lambda m: unicodedata.normalize("NFKC", m.group(0)),
        s,
    )
    # Strip remaining unmapped CID scrape leaks from non-Latin scripts & ZapfDingbats noise
    s = re.sub(r"[\u06d6-\u0eff\u1200-\u137f\u260e\u2701-\u2727\u2729-\u274f\u2751-\u2757]", "", s)

    # Recover common replacement characters (U+FFFD) in Brazilian math/exam contexts
    if "\ufffd" in s:
        s = re.sub(r"(∈|∉|⊂|⊃|⊆|⊇|:|→|⇒)\s*\ufffd", r"\1 ℝ", s)
        s = re.sub(r"\ufffd(\s*(?:→|⇒|\+|\*|²|³|\^|\-))", r"ℝ\1", s)
        s = re.sub(r"\b([A-Za-z])\s*:\s*\ufffd", r"\1 : ℝ", s)
        s = s.replace("\ufffd", "")

    # Combine decomposed Portuguese diacritics (ç -> ç, ã -> ã) and fix acute-as-apostrophe (d´água -> d'água)
    s = unicodedata.normalize("NFC", s)
    s = re.sub(r"(?<=[A-Za-zÀ-ÿ])´(?=[A-Za-zÀ-ÿ])", "'", s)

    # Adapt degree circle (◦C -> °C, 30◦ -> 30°), em-dash bar (⎯ -> —), dot (∙ -> ·), [h] ellipsis
    s = re.sub(r"◦(?=[CFK\b])", "°", s)
    s = re.sub(r"(\d)\s*◦", r"\1°", s)
    s = s.replace("⎯", "—").replace("∙", "·")
    s = re.sub(r"\[h\]", "[...]", s)

    # Normalize fragmented PDF tall math parentheses/brackets/braces into clean standard delimiters
    s = re.sub(r"[⎛⎜⎝]+", "(", s)
    s = re.sub(r"[⎞⎟⎠]+", ")", s)
    s = re.sub(r"[⎡⎢⎣]+", "[", s)
    s = re.sub(r"[⎤⎥⎦]+", "]", s)
    s = re.sub(r"[⎧⎨⎩]+", "{", s)
    s = s.replace("⎪", "|")
    # Remove isolated redundant delimiter-only lines caused by tall multi-line PDF glyphs (e.g. "(", ")", "),", "].")
    s = re.sub(r"(?m)^[\t ]*[()\[\]{}|]{1,2}[\t ]*[,;:.]?[\t ]*$", "", s)

    # Clean broken whitespace & excessive blank lines
    s = re.sub(r"[ \t]+\n", "\n", s)
    s = re.sub(r"\n[ \t]+", "\n", s)
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)

    # Reflow broken mid-sentence soft PDF line wraps into clean prose while preserving lists/poems/math
    lines = s.strip().split("\n")
    if len(lines) > 1:
        merged: list[str] = [lines[0]]
        for cur in lines[1:]:
            prev = merged[-1]
            cur_s = cur.strip()
            prev_s = prev.strip()
            if (
                prev_s
                and cur_s
                and len(prev_s) >= 42
                and prev_s[-1] not in ".:?!;="
                and re.match(r"^[a-záéíóúâêôãõç,;]", cur_s)
                and not re.match(r"^[a-e]\)\s+", cur_s)
            ):
                merged[-1] = f"{prev_s} {cur_s}"
            else:
                merged.append(cur)
        s = "\n".join(merged)
    return s.strip()


_PLACEHOLDER_OPT_RE = re.compile(r"^alternativa\s+[a-e]\.?$", re.IGNORECASE)
_LINE_OPT_RE = re.compile(r"^[\t ]*(?:\(([A-Ea-e])\)|([A-Ea-e])\))[\t ]+(.+)$")
_INLINE_OPT_SPLIT_RE = re.compile(r"(?:^|\s)(?:\(([A-Ea-e])\)|([a-e])\))\s+")


def is_placeholder_options(options: dict[str, str] | None) -> bool:
    if not options or not isinstance(options, dict):
        return True
    vals = [str(v or "").strip() for v in options.values() if str(v or "").strip()]
    if not vals:
        return True
    return all(bool(_PLACEHOLDER_OPT_RE.match(v)) for v in vals)


_PHYSICS_CHEM_SYM_BEFORE_E_RE = re.compile(
    r"\b(?:carga|elementar|energia|el[ée]trica|el[ée]trico|campo|potencial|m[óo]dulo|"
    r"for[çc]a|el[ée]tron|vitamina|grupo|classe|classes|ponto|v[ée]rtice|plano|reta|"
    r"elemento|subst[âa]ncia|constante|n[úu]mero|base|logaritmo)\s*$",
    re.IGNORECASE,
)


def repair_merged_options(options: dict[str, str] | None) -> dict[str, str]:
    """
    Splits an option that was accidentally glued onto the end of the previous option
    (most commonly E glued onto D, e.g. 'I e II (E) I e III' or '5 e)7' or 'text. ( E) other')
    while preserving genuine 4-option (A-D) questions and avoiding physics/math false positives
    such as 'carga elementar (e) = ...' or 'energia elétrica (E) é ...'.
    """
    if not options or not isinstance(options, dict):
        return {}
    out: dict[str, str] = {str(k).strip().upper()[:1]: str(v or "").strip() for k, v in options.items() if str(k).strip()}

    for cur_l, nxt_l in (("A", "B"), ("B", "C"), ("C", "D"), ("D", "E")):
        cur_val = out.get(cur_l, "").strip()
        nxt_val = out.get(nxt_l, "").strip()
        nxt_missing = (not nxt_val) or bool(_PLACEHOLDER_OPT_RE.match(nxt_val))
        if not cur_val or not nxt_missing:
            continue

        # Match explicit option markers: "(E) text", "( E) text", "e) text", "E) text", or compact "5 e)7"
        # Deliberately avoid bare "E -" or "E." in prose (too many chemistry/social-class false positives).
        pat = re.compile(
            rf"(?P<sep>\s+|(?<=[.;,!?]))(?P<marker>\(\s*{nxt_l}\s*\)|{nxt_l}\)|{nxt_l.lower()}\))\s*(?P<rest>.+)$",
            re.DOTALL,
        )
        m = pat.search(cur_val)
        if not m:
            continue

        left = cur_val[: m.start()].strip(" ,;-–—\t\n")
        marker = m.group("marker").strip()
        right = m.group("rest").strip()
        if not left or not right:
            continue

        # False-positive guard for parenthesized scientific symbols like "(e) = 1,6..." or "energia elétrica (E) é..."
        if marker.startswith("("):
            if re.match(r"^[=<>≈≅±+\-×·/]", right):
                continue
            if _PHYSICS_CHEM_SYM_BEFORE_E_RE.search(left):
                continue
            if re.match(r"^(?:é|são|foi|eram|está|estão|tem|têm|pode|podem|representa|indica|corresponde|vale)\b", right, re.I):
                if len(left) < 40 and not re.search(r"[.!?]$", cur_val[: m.start()].strip()):
                    continue

        out[cur_l] = left
        out[nxt_l] = right

    return {k: out[k] for k in sorted(out.keys()) if out[k]}


def _extract_embedded_options(
    statement: str, options: dict[str, str]
) -> tuple[str, dict[str, str]]:
    """Recovers real options accidentally embedded in the tail of `statement` when `options` only has placeholders."""
    if not statement or not is_placeholder_options(options):
        return statement, repair_merged_options(options)

    lines = statement.split("\n")
    # Strategy A: Line-based option block near the end of statement (handles 1-col & 2-col scrambled order like a,c,b,d)
    first_a_idx = -1
    min_start = max(0, int(len(lines) * 0.25))
    for i in range(len(lines) - 1, min_start - 1, -1):
        m = _LINE_OPT_RE.match(lines[i].strip())
        if m and (m.group(1) or m.group(2)).upper() == "A":
            first_a_idx = i
            break

    if first_a_idx >= 0:
        extracted: dict[str, str] = {}
        cur_letter: str | None = None
        valid_block = True
        for ln in lines[first_a_idx:]:
            s_ln = ln.strip()
            if not s_ln:
                continue
            m = _LINE_OPT_RE.match(s_ln)
            if m:
                letter = (m.group(1) or m.group(2)).upper()
                val = m.group(3).strip()
                if letter in extracted:
                    valid_block = False
                    break
                extracted[letter] = val
                cur_letter = letter
            elif cur_letter:
                # Continuation line of previous option (skip garbage footer banners)
                if len(s_ln) > 12 and s_ln.isupper() and not any(ch.isdigit() for ch in s_ln):
                    continue
                extracted[cur_letter] = f"{extracted[cur_letter]} {s_ln}".strip()
            else:
                valid_block = False
                break

        if valid_block and len(extracted) >= 3 and "A" in extracted and "B" in extracted:
            ordered = repair_merged_options({k: extracted[k] for k in sorted(extracted.keys())})
            new_stmt = "\n".join(lines[:first_a_idx]).strip()
            if len(new_stmt) >= 20:
                return new_stmt, ordered

    # Strategy B: Single-line inline options on the last line (e.g. "a) -7 b) -1 c) 1 d) 2 e) 7")
    last_line = lines[-1].strip()
    matches = list(_INLINE_OPT_SPLIT_RE.finditer(last_line))
    if len(matches) >= 4:
        extracted_inline: dict[str, str] = {}
        for idx_m, m in enumerate(matches):
            letter = (m.group(1) or m.group(2)).upper()
            start_v = m.end()
            end_v = matches[idx_m + 1].start() if idx_m + 1 < len(matches) else len(last_line)
            val = last_line[start_v:end_v].strip()
            if val and letter not in extracted_inline:
                extracted_inline[letter] = val
        if len(extracted_inline) >= 4 and "A" in extracted_inline and "B" in extracted_inline:
            prefix = last_line[: matches[0].start()].strip()
            head_lines = lines[:-1]
            if prefix:
                head_lines.append(prefix)
            new_stmt = "\n".join(head_lines).strip()
            if len(new_stmt) >= 20:
                return new_stmt, repair_merged_options({k: extracted_inline[k] for k in sorted(extracted_inline.keys())})

    return statement, repair_merged_options(options)


def format_exam_edition(edition: str | None) -> str:
    """Converts raw scraped edition slugs (e.g. 'prova1fase2025objetiva', 'f1') into clean Brazilian labels."""
    raw = str(edition or "").strip()
    if not raw:
        return ""
    low = raw.lower()
    # Keep already-clean official labels
    clean_known = {
        "regular": "",
        "tradicional": "Tradicional",
        "2ª aplicação / ppl": "2ª Aplicação (PPL)",
        "ppl": "PPL",
        "digital": "Digital",
        "libras": "Libras",
        "ledor / acessível": "Acessível",
        "reaplicação": "Reaplicação",
        "primeira fase": "1ª Fase",
        "segunda fase": "2ª Fase",
        "1ª fase": "1ª Fase",
        "2ª fase": "2ª Fase",
        "f1": "1ª Fase",
        "f2": "2ª Fase",
        "dia1": "1º Dia",
        "dia2": "2º Dia",
        "1º dia": "1º Dia",
        "2º dia": "2º Dia",
    }
    if low in clean_known:
        return clean_known[low]
    if low in {"prova", "banco de questoes", "banco de questões", "questoes", "questões", "1s", "2s", "geral"}:
        return ""
    if re.search(r"(?:1\s*fase|fase\s*1|primeira\s*fase)", low):
        return "Simulado 1ª Fase" if "simulado" in low else "1ª Fase"
    if re.search(r"(?:2\s*fase|fase\s*2|segunda\s*fase)", low):
        return "Simulado 2ª Fase" if "simulado" in low else "2ª Fase"
    if re.search(r"\bdia\s*1\b", low):
        return "1º Dia"
    if re.search(r"\bdia\s*2\b", low):
        return "2º Dia"
    # Hide ugly unspaced filename slugs (e.g. "conhecimentos3", "provaobj2024v2")
    if " " not in raw and (len(raw) >= 12 or re.search(r"[a-z]\d", low)):
        return ""
    return raw


_OCR_GARBAGE_RE = re.compile(
    r"(?:"
    r"\(\s*\)\s*(?:e|ou|por|de|,|\.|é|\(\s*\))"
    r"|\b[A-E]\s*\(\s*\)\s*"
    r"|^(?:Il|IH|HI|l-|I-|\|-)\.\s*"
    r"|\b(?:çom|istó|mzn|ms<n|Ceilx|nj%|Bjtw|Ovalorde|Apenasle|mn=3'|a«)\b"
    r"|Processo\s+Seletivo\s+EFOMM|PROVA\s+DE\s+F[ÍI]SICA"
    r"|^RESPOSTA\s*\n\s*Rascunho\b"
    r"|[a-z]{22,}"
    r"|\bF\s*\(x\)\s*=\s*J\b"
    r"|f\(k\)\s*=\s*k\?"
    r")",
    re.MULTILINE,
)


def is_ocr_garbled_question(statement: str, options: dict[str, str] | None = None) -> bool:
    """Detects scanned-PDF OCR corruption or stripped math equations where the official PDF crop image is far cleaner."""
    blob = f"{statement or ''}\n" + "\n".join(str(v or "") for v in (options or {}).values())
    if _OCR_GARBAGE_RE.search(blob):
        return True
    # Multiple empty parenthesized math slots e.g. "então ( ) ." + "forma ( ) ,"
    if len(re.findall(r"\(\s*\)", statement or "")) >= 2:
        return True
    # Garbled symbol noise in options (e.g. "nj% a] |", "+ o dB] o)")
    for v in (options or {}).values():
        vs = str(v or "").strip()
        if vs and re.search(r"[\[\]|%]{2,}|\b[A-Z]{2,}\s+[A-Z]{2,}\s+[A-Z]{2,}\b", vs):
            return True
    return False


def _decode_question_row(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    d = dict(row)
    d["statement"] = sanitize_question_text(d.get("statement") or "")
    try:
        raw_opts = json.loads(d.pop("options_json", "{}"))
        if isinstance(raw_opts, dict):
            d["options"] = {k: sanitize_question_text(v) for k, v in raw_opts.items()}
        else:
            d["options"] = {}
    except json.JSONDecodeError:
        d["options"] = {}
    d["statement"], d["options"] = _extract_embedded_options(d["statement"], d["options"])
    d["options_are_placeholders"] = is_placeholder_options(d["options"])
    d["exam_edition_display"] = format_exam_edition(d.get("exam_edition"))
    img_u = str(d.get("image_url") or "").strip()
    # Every /api/question-images/bsvaz/ image is a complete official PDF crop (statement + equations + figures + options),
    # so rendering it directly avoids BOTH OCR corruption AND duplicated text+image blocks!
    d["prefer_image_render"] = bool(img_u.startswith("/api/question-images/bsvaz/"))
    if d.get("bizu_solution"):
        d["bizu_solution"] = sanitize_question_text(d["bizu_solution"])
    if d.get("detailed_solution"):
        d["detailed_solution"] = sanitize_question_text(d["detailed_solution"])
    return d


def count_questions() -> int:
    with get_conn() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0])


def insert_questions_bulk(items: list[dict[str, Any]], profile_id: int | None = None) -> int:
    """Inserts questions while skipping duplicates by code or identical statement prefix."""
    now_iso = utc_now()
    inserted = 0
    with get_conn() as conn:
        existing_codes = {
            r[0] for r in conn.execute("SELECT code FROM questions WHERE code != ''").fetchall()
        }
        existing_stmts = {
            _normalize_text(r[0])[:110] for r in conn.execute("SELECT statement FROM questions").fetchall()
        }
        for idx, q in enumerate(items):
            stmt = str(q.get("statement") or "").strip()
            if len(stmt) < 12:
                continue
            code = str(q.get("code") or "").strip()
            stmt_key = _normalize_text(stmt)[:110]
            if (code and code in existing_codes) or stmt_key in existing_stmts:
                continue
            if not code:
                prefix = {"enem": "EN", "vestibular": "VS", "militar": "ML"}.get(
                    str(q.get("exam_category") or "enem").lower(), "MI"
                )
                code = f"{prefix}{abs(hash(stmt_key)) % 9000 + 1000}"
            opts = q.get("options") or {}
            conn.execute(
                """
                INSERT INTO questions (
                    profile_id, code, exam_name, exam_year, exam_category, exam_edition, difficulty,
                    subject, topic, subtopic, statement, image_url, image_svg, options_json,
                    correct_option, bizu_solution, detailed_solution, source, lesson_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    profile_id,
                    code,
                    str(q.get("exam_name") or "ENEM").strip(),
                    int(q.get("exam_year") or 2024),
                    str(q.get("exam_category") or "enem").strip().lower(),
                    str(q.get("exam_edition") or "").strip(),
                    str(q.get("difficulty") or "facil").strip().lower(),
                    str(q.get("subject") or "Geral").strip(),
                    str(q.get("topic") or "").strip(),
                    str(q.get("subtopic") or "").strip(),
                    stmt,
                    str(q.get("image_url") or "").strip(),
                    str(q.get("image_svg") or "").strip(),
                    json.dumps(opts, ensure_ascii=False),
                    str(q.get("correct_option") or "A").strip().upper()[:1],
                    str(q.get("bizu_solution") or "").strip(),
                    str(q.get("detailed_solution") or "").strip(),
                    str(q.get("source") or "acervo").strip(),
                    int(q["lesson_id"]) if q.get("lesson_id") else None,
                    now_iso,
                ),
            )
            existing_codes.add(code)
            existing_stmts.add(stmt_key)
            inserted += 1
    return inserted


def create_question(profile_id: int | None, data: dict[str, Any]) -> dict[str, Any]:
    now_iso = utc_now()
    code = str(data.get("code") or "").strip()
    if not code:
        code = f"MI{abs(hash(data['statement'] + now_iso)) % 9000 + 1000}"
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO questions (
                profile_id, code, exam_name, exam_year, exam_category, exam_edition, difficulty,
                subject, topic, subtopic, statement, image_url, image_svg, options_json,
                correct_option, bizu_solution, detailed_solution, source, source_url, lesson_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                profile_id,
                code,
                str(data.get("exam_name") or "ENEM").strip(),
                int(data.get("exam_year") or 2024),
                str(data.get("exam_category") or "enem").strip().lower(),
                str(data.get("exam_edition") or "").strip(),
                str(data.get("difficulty") or "facil").strip().lower(),
                str(data.get("subject") or "Geral").strip(),
                str(data.get("topic") or "").strip(),
                str(data.get("subtopic") or "").strip(),
                str(data["statement"]).strip(),
                str(data.get("image_url") or "").strip(),
                str(data.get("image_svg") or "").strip(),
                json.dumps(data.get("options") or {}, ensure_ascii=False),
                str(data.get("correct_option") or "A").strip().upper()[:1],
                str(data.get("bizu_solution") or "").strip(),
                str(data.get("detailed_solution") or "").strip(),
                str(data.get("source") or "manual").strip(),
                str(data.get("source_url") or "").strip(),
                int(data["lesson_id"]) if data.get("lesson_id") else None,
                now_iso,
            ),
        )
        row = conn.execute("SELECT * FROM questions WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _decode_question_row(row)


def bulk_insert_questions(items: list[dict[str, Any]], profile_id: int | None = None) -> int:
    """Fast, low-RAM batch insertion deduplicated by question code."""
    if not items:
        return 0
    now_iso = utc_now()
    with get_conn() as conn:
        existing_codes = {
            r[0]
            for r in conn.execute("SELECT code FROM questions WHERE code != ''").fetchall()
        }
        batch: list[tuple[Any, ...]] = []
        for q in items:
            code = str(q.get("code") or "").strip()
            if code and code in existing_codes:
                continue
            if code:
                existing_codes.add(code)
            batch.append(
                (
                    profile_id,
                    code,
                    str(q.get("exam_name") or "ENEM").strip(),
                    int(q.get("exam_year") or 2024),
                    str(q.get("exam_category") or "enem").strip().lower(),
                    str(q.get("exam_edition") or "").strip(),
                    str(q.get("difficulty") or "medio").strip().lower(),
                    str(q.get("subject") or "Geral").strip(),
                    str(q.get("topic") or "").strip(),
                    str(q.get("subtopic") or "").strip(),
                    str(q["statement"]).strip(),
                    str(q.get("image_url") or "").strip(),
                    str(q.get("image_svg") or "").strip(),
                    json.dumps(q.get("options") or {}, ensure_ascii=False),
                    str(q.get("correct_option") or "").strip().upper()[:1],
                    str(q.get("bizu_solution") or "").strip(),
                    str(q.get("detailed_solution") or "").strip(),
                    str(q.get("source") or "acervo").strip(),
                    str(q.get("source_url") or "").strip(),
                    None,
                    now_iso,
                )
            )
        if batch:
            conn.executemany(
                """
                INSERT INTO questions (
                    profile_id, code, exam_name, exam_year, exam_category, exam_edition, difficulty,
                    subject, topic, subtopic, statement, image_url, image_svg, options_json,
                    correct_option, bizu_solution, detailed_solution, source, source_url, lesson_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                batch,
            )
    return len(batch)


def list_questions(
    profile_id: int,
    difficulty: str | None = None,
    exam_category: str | None = None,
    exam_name: str | None = None,
    exam_edition: str | None = None,
    exam_year: int | None = None,
    subject: str | None = None,
    topic: str | None = None,
    topics: list[str] | None = None,
    subtopics: list[str] | None = None,
    status: str | None = None,  # 'all' | 'unanswered' | 'correct' | 'wrong'
    code: str | None = None,
    search: str | None = None,
    only_errors: bool = False,
    only_unanswered: bool = False,
    list_id: int | None = None,
    lesson_id: int | None = None,
    random_order: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    where = ["(q.profile_id IS NULL OR q.profile_id = ?)", "ULOWER(q.subject) NOT IN ('redação', 'redacao')"]
    params: list[Any] = [profile_id]

    if difficulty:
        where.append("q.difficulty = ?")
        params.append(difficulty.strip().lower())
    if exam_category:
        where.append("q.exam_category = ?")
        params.append(exam_category.strip().lower())
    if exam_name:
        where.append("ULOWER(q.exam_name) = ?")
        params.append(exam_name.strip().lower())
    if exam_edition:
        where.append("ULOWER(q.exam_edition) LIKE ?")
        params.append(f"%{exam_edition.strip().lower()}%")
    if exam_year is not None:
        where.append("q.exam_year = ?")
        params.append(int(exam_year))
    if subject:
        where.append("ULOWER(q.subject) = ?")
        params.append(subject.strip().lower())
    if topic:
        where.append("ULOWER(q.topic) LIKE ?")
        params.append(f"%{topic.strip().lower()}%")

    raw_topics = [t.strip() for t in (topics or []) if t and t.strip()]
    paired_clauses: list[str] = []
    paired_params: list[Any] = []
    plain_topics: list[str] = []
    for entry in raw_topics:
        if "::" in entry:
            t_part, s_part = [p.strip().lower() for p in entry.split("::", 1)]
            if t_part and s_part:
                paired_clauses.append("(ULOWER(q.topic) = ? AND ULOWER(q.subtopic) = ?)")
                paired_params.extend([t_part, s_part])
            elif t_part:
                paired_clauses.append("(ULOWER(q.topic) = ?)")
                paired_params.append(t_part)
        else:
            plain_topics.append(entry.lower())

    clean_subtopics = [s.strip().lower() for s in (subtopics or []) if s and s.strip()]
    if paired_clauses:
        for pt in plain_topics:
            paired_clauses.append("(ULOWER(q.topic) = ?)")
            paired_params.append(pt)
        where.append("(" + " OR ".join(paired_clauses) + ")")
        params.extend(paired_params)
    elif plain_topics and clean_subtopics:
        t_conds = " OR ".join("ULOWER(q.topic) = ?" for _ in plain_topics)
        s_conds = " OR ".join("ULOWER(q.subtopic) = ?" for _ in clean_subtopics)
        where.append(f"(({t_conds}) AND ({s_conds}))")
        params.extend(plain_topics + clean_subtopics)
    elif plain_topics:
        t_conds = " OR ".join("ULOWER(q.topic) = ?" for _ in plain_topics)
        where.append(f"({t_conds})")
        params.extend(plain_topics)
    elif clean_subtopics:
        s_conds = " OR ".join("ULOWER(q.subtopic) = ?" for _ in clean_subtopics)
        where.append(f"({s_conds})")
        params.extend(clean_subtopics)

    join_extra = ""
    if list_id is not None:
        join_extra = "JOIN question_list_items qli ON qli.question_id = q.id AND qli.list_id = ?"
        params = [int(list_id)] + params

    fts_active = False
    if code:
        c_like = f"%{code.strip().lower()}%"
        where.append("ULOWER(q.code) LIKE ?")
        params.append(c_like)
    if search and search.strip():
        fts_query = _build_fts5_match_query(search)
        if fts_query:
            join_extra = f"{join_extra} JOIN questions_fts ON questions_fts.rowid = q.id".strip()
            where.append("questions_fts MATCH ?")
            params.append(fts_query)
            fts_active = True
        else:
            s_like = f"%{search.strip().lower()}%"
            where.append(
                "(ULOWER(q.statement) LIKE ? OR ULOWER(q.options_json) LIKE ? OR ULOWER(q.code) LIKE ? OR ULOWER(q.subject) LIKE ? OR ULOWER(q.topic) LIKE ? OR ULOWER(q.subtopic) LIKE ? OR ULOWER(q.exam_name) LIKE ?)"
            )
            params.extend([s_like, s_like, s_like, s_like, s_like, s_like, s_like])
    if lesson_id is not None:
        where.append("q.lesson_id = ?")
        params.append(int(lesson_id))

    eff_status = (status or "").strip().lower()
    if only_errors:
        where.append(
            """
            EXISTS (
                SELECT 1 FROM question_attempts qa
                WHERE qa.profile_id = ? AND qa.question_id = q.id AND qa.in_error_notebook = 1
                  AND qa.id = (SELECT MAX(id) FROM question_attempts qa2 WHERE qa2.profile_id = ? AND qa2.question_id = q.id)
            )
            """
        )
        params.extend([profile_id, profile_id])
    elif only_unanswered or eff_status == "unanswered":
        where.append(
            "NOT EXISTS (SELECT 1 FROM question_attempts qa WHERE qa.profile_id = ? AND qa.question_id = q.id)"
        )
        params.append(profile_id)
    elif eff_status == "correct":
        where.append(
            """
            EXISTS (
                SELECT 1 FROM question_attempts qa
                WHERE qa.profile_id = ? AND qa.question_id = q.id AND qa.is_correct = 1
                  AND qa.id = (SELECT MAX(id) FROM question_attempts qa2 WHERE qa2.profile_id = ? AND qa2.question_id = q.id)
            )
            """
        )
        params.extend([profile_id, profile_id])
    elif eff_status == "wrong":
        where.append(
            """
            EXISTS (
                SELECT 1 FROM question_attempts qa
                WHERE qa.profile_id = ? AND qa.question_id = q.id AND qa.is_correct = 0
                  AND qa.id = (SELECT MAX(id) FROM question_attempts qa2 WHERE qa2.profile_id = ? AND qa2.question_id = q.id)
            )
            """
        )
        params.extend([profile_id, profile_id])

    where_sql = " AND ".join(where)
    with get_conn() as conn:
        total = int(
            conn.execute(
                f"SELECT COUNT(*) FROM questions q {join_extra} WHERE {where_sql}",
                params,
            ).fetchone()[0]
        )
        order_sql = (
            "RANDOM()"
            if random_order
            else ("bm25(questions_fts) ASC, q.exam_year DESC, q.id ASC" if fts_active else "q.exam_year DESC, q.id ASC")
        )
        rows = conn.execute(
            f"""
            SELECT q.*
            FROM questions q
            {join_extra}
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT ? OFFSET ?
            """,
            params + [int(limit), int(offset)],
        ).fetchall()

        q_ids = [int(r["id"]) for r in rows]
        latest_attempts: dict[int, dict[str, Any]] = {}
        list_memberships: dict[int, list[int]] = {}
        if q_ids:
            ph = ",".join("?" for _ in q_ids)
            att_rows = conn.execute(
                f"""
                SELECT qa.*
                FROM question_attempts qa
                WHERE qa.profile_id = ? AND qa.question_id IN ({ph})
                  AND qa.id IN (
                      SELECT MAX(id) FROM question_attempts
                      WHERE profile_id = ? AND question_id IN ({ph})
                      GROUP BY question_id
                  )
                """,
                [profile_id] + q_ids + [profile_id] + q_ids,
            ).fetchall()
            for ar in att_rows:
                latest_attempts[int(ar["question_id"])] = dict(ar)

            mem_rows = conn.execute(
                f"""
                SELECT qli.question_id, qli.list_id
                FROM question_list_items qli
                JOIN question_lists ql ON ql.id = qli.list_id
                WHERE ql.profile_id = ? AND qli.question_id IN ({ph})
                """,
                [profile_id] + q_ids,
            ).fetchall()
            for mr in mem_rows:
                list_memberships.setdefault(int(mr["question_id"]), []).append(int(mr["list_id"]))

    items = []
    for r in rows:
        d = _decode_question_row(r)
        att = latest_attempts.get(d["id"])
        d["last_attempt"] = att
        d["in_error_notebook"] = bool(att and att.get("in_error_notebook"))
        d["list_ids"] = list_memberships.get(d["id"], [])
        items.append(d)

    return {"total": total, "items": items}


def get_question_bank_facets(profile_id: int) -> dict[str, Any]:
    with get_conn() as conn:
        subj_rows = conn.execute(
            """
            SELECT subject, COUNT(*) AS cnt
            FROM questions
            WHERE (profile_id IS NULL OR profile_id = ?)
              AND subject != ''
              AND ULOWER(subject) NOT IN ('redação', 'redacao')
            GROUP BY subject
            ORDER BY cnt DESC, subject ASC
            """,
            (profile_id,),
        ).fetchall()
        subjects = [r[0] for r in subj_rows]
        subject_counts = {r[0]: int(r[1]) for r in subj_rows}

        exam_rows = conn.execute(
            """
            SELECT exam_name, exam_category, COUNT(*) AS cnt
            FROM questions
            WHERE (profile_id IS NULL OR profile_id = ?) AND exam_name != ''
            GROUP BY exam_name, exam_category
            ORDER BY cnt DESC, exam_name ASC
            """,
            (profile_id,),
        ).fetchall()
        exams = list(dict.fromkeys(r[0] for r in exam_rows))
        exam_details = [{"name": r[0], "category": r[1], "count": int(r[2])} for r in exam_rows]

        raw_editions = [
            r[0]
            for r in conn.execute(
                """
                SELECT DISTINCT exam_edition
                FROM questions
                WHERE (profile_id IS NULL OR profile_id = ?) AND exam_category = 'enem' AND exam_edition != ''
                ORDER BY exam_edition ASC
                """,
                (profile_id,),
            ).fetchall()
        ]
        editions = list(dict.fromkeys(raw_editions))
        years = [
            int(r[0])
            for r in conn.execute(
                """
                SELECT DISTINCT exam_year
                FROM questions
                WHERE (profile_id IS NULL OR profile_id = ?) AND exam_year > 0
                ORDER BY exam_year DESC
                """,
                (profile_id,),
            ).fetchall()
        ]
        tax_rows = conn.execute(
            """
            SELECT subject, topic, subtopic, COUNT(*) AS cnt
            FROM questions
            WHERE (profile_id IS NULL OR profile_id = ?) AND subject != '' AND topic != ''
            GROUP BY subject, topic, subtopic
            ORDER BY subject ASC, cnt DESC
            """,
            (profile_id,),
        ).fetchall()
        taxonomy: dict[str, dict[str, list[str]]] = {}
        for tr in tax_rows:
            s_name, t_name, st_name = tr[0], tr[1], tr[2]
            t_map = taxonomy.setdefault(s_name, {})
            st_list = t_map.setdefault(t_name, [])
            if st_name and st_name not in st_list:
                st_list.append(st_name)

        by_diff = {
            r[0]: int(r[1])
            for r in conn.execute(
                "SELECT difficulty, COUNT(*) FROM questions WHERE (profile_id IS NULL OR profile_id = ?) GROUP BY difficulty",
                (profile_id,),
            ).fetchall()
        }
        by_cat = {
            r[0]: int(r[1])
            for r in conn.execute(
                "SELECT exam_category, COUNT(*) FROM questions WHERE (profile_id IS NULL OR profile_id = ?) GROUP BY exam_category",
                (profile_id,),
            ).fetchall()
        }
        error_count = int(
            conn.execute(
                """
                SELECT COUNT(*) FROM question_attempts qa
                WHERE qa.profile_id = ? AND qa.in_error_notebook = 1
                  AND qa.id = (SELECT MAX(id) FROM question_attempts qa2 WHERE qa2.profile_id = ? AND qa2.question_id = qa.question_id)
                """,
                (profile_id, profile_id),
            ).fetchone()[0]
        )
    return {
        "subjects": subjects,
        "subject_counts": subject_counts,
        "exams": exams,
        "exam_details": exam_details,
        "editions": editions,
        "years": years,
        "taxonomy": taxonomy,
        "by_difficulty": {
            "facil": by_diff.get("facil", 0),
            "medio": by_diff.get("medio", 0),
            "dificil": by_diff.get("dificil", 0),
        },
        "by_category": {
            "enem": by_cat.get("enem", 0),
            "vestibular": by_cat.get("vestibular", 0),
            "militar": by_cat.get("militar", 0),
        },
        "total": sum(by_diff.values()),
        "error_notebook_count": error_count,
    }


def _sync_question_error_review(
    conn: sqlite3.Connection,
    profile_id: int,
    question_id: int,
    is_correct: int,
    selected_option: str,
) -> dict[str, Any] | None:
    """
    Automatic Ebbinghaus spaced-repetition engine for every missed question:
    - Any wrong answer enters/resets at stage 0 ('horas' / today) so the student must redo it.
    - Each correct redo advances along the Ebbinghaus graph:
      horas (0d) -> 24h (+1d) -> 1_semana (+7d) -> 1_mes (+30d) -> concluida (Dominada!).
    """
    now_iso = utc_now()
    today = datetime.now().date()
    today_str = today.isoformat()
    existing = conn.execute(
        "SELECT * FROM question_error_reviews WHERE profile_id = ? AND question_id = ?",
        (profile_id, question_id),
    ).fetchone()

    if not is_correct:
        first_stage, _order, first_days, first_label = EBBINGHAUS_STAGES[0]
        due_str = (today + timedelta(days=first_days)).isoformat()
        if existing:
            conn.execute(
                """
                UPDATE question_error_reviews
                SET stage = ?, stage_index = 0, due_date = ?, status = 'pendente',
                    error_count = error_count + 1, correct_streak = 0,
                    last_selected_option = ?, last_error_at = ?, last_reviewed_at = ?
                WHERE id = ?
                """,
                (first_stage, due_str, selected_option, now_iso, now_iso, existing["id"]),
            )
            err_cnt = int(existing["error_count"]) + 1
        else:
            conn.execute(
                """
                INSERT INTO question_error_reviews (
                    profile_id, question_id, stage, stage_index, due_date, status,
                    error_count, correct_streak, last_selected_option, last_error_at, created_at
                ) VALUES (?, ?, ?, 0, ?, 'pendente', 1, 0, ?, ?, ?)
                """,
                (profile_id, question_id, first_stage, due_str, selected_option, now_iso, now_iso),
            )
            err_cnt = 1
        return {
            "action": "scheduled",
            "stage": first_stage,
            "stage_index": 0,
            "stage_label": first_label,
            "due_date": due_str,
            "status": "pendente",
            "error_count": err_cnt,
            "message": f"Erro salvo na Revisão Espaçada ({first_label}) — refaça esta questão na aba Revisão para avançar na Curva de Ebbinghaus.",
        }

    # Correct answer: advance if this question was scheduled in spaced error review!
    if existing and existing["status"] == "pendente":
        cur_idx = int(existing["stage_index"] or 0)
        next_idx = cur_idx + 1
        new_streak = int(existing["correct_streak"] or 0) + 1
        if next_idx < len(EBBINGHAUS_STAGES):
            next_stage, _order, next_days, next_label = EBBINGHAUS_STAGES[next_idx]
            next_due = (today + timedelta(days=next_days)).isoformat()
            conn.execute(
                """
                UPDATE question_error_reviews
                SET stage = ?, stage_index = ?, due_date = ?, status = 'pendente',
                    correct_streak = ?, last_selected_option = ?, last_reviewed_at = ?
                WHERE id = ?
                """,
                (next_stage, next_idx, next_due, new_streak, selected_option, now_iso, existing["id"]),
            )
            return {
                "action": "advanced",
                "stage": next_stage,
                "stage_index": next_idx,
                "stage_label": next_label,
                "due_date": next_due,
                "status": "pendente",
                "correct_streak": new_streak,
                "message": f"Acertou na revisão! Avançou na Curva de Ebbinghaus → próximo marco: {next_label} ({next_due}).",
            }
        else:
            conn.execute(
                """
                UPDATE question_error_reviews
                SET stage = '1_mes', stage_index = 4, due_date = ?, status = 'concluida',
                    correct_streak = ?, last_selected_option = ?, last_reviewed_at = ?
                WHERE id = ?
                """,
                (today_str, new_streak, selected_option, now_iso, existing["id"]),
            )
            return {
                "action": "mastered",
                "stage": "concluida",
                "stage_index": 4,
                "stage_label": "Dominada",
                "due_date": today_str,
                "status": "concluida",
                "correct_streak": new_streak,
                "message": "Questão dominada em todos os 4 marcos da Curva de Ebbinghaus (Horas → 24h → 1 Sem → 1 Mês)!",
            }
    return None


def rate_question_error_review(
    profile_id: int,
    question_id: int,
    rating: str,
) -> dict[str, Any]:
    """
    Anki-style spaced-repetition scheduling for missed questions in 'Banco de questões - erros':
    - 'errei'   -> resets to 'horas' (today, 0d)
    - 'dificil' -> schedules '24h' (+1d)
    - 'medio'   -> schedules '1_semana' (+7d)
    - 'facil'   -> schedules '1_mes' (+30d), or marks 'concluida' (Dominada) if already at '1_mes'
    """
    r = (rating or "medio").strip().lower()
    if r not in ("errei", "dificil", "medio", "facil"):
        r = "medio"

    now_iso = utc_now()
    today = datetime.now().date()
    today_str = today.isoformat()

    with get_conn() as conn:
        existing = conn.execute(
            "SELECT * FROM question_error_reviews WHERE profile_id = ? AND question_id = ?",
            (profile_id, question_id),
        ).fetchone()
        if not existing:
            conn.execute(
                """
                INSERT INTO question_error_reviews (
                    profile_id, question_id, stage, stage_index, due_date, status,
                    error_count, correct_streak, last_selected_option, last_error_at, created_at
                ) VALUES (?, ?, 'horas', 0, ?, 'pendente', 1, 0, '', ?, ?)
                """,
                (profile_id, question_id, today_str, now_iso, now_iso),
            )
            existing = conn.execute(
                "SELECT * FROM question_error_reviews WHERE profile_id = ? AND question_id = ?",
                (profile_id, question_id),
            ).fetchone()

        cur_idx = int(existing["stage_index"] or 0)
        cur_streak = int(existing["correct_streak"] or 0)

        if r == "errei":
            stage, s_idx, days, label, status = "horas", 0, 0, "Horas depois (Refazer Hoje)", "pendente"
            new_streak = 0
        elif r == "dificil":
            stage, s_idx, days, label, status = "24h", 1, 1, "24 horas", "pendente"
            new_streak = cur_streak + 1
        elif r == "medio":
            stage, s_idx, days, label, status = "1_semana", 2, 7, "1 semana", "pendente"
            new_streak = cur_streak + 1
        else:  # 'facil'
            if cur_idx >= 3:
                stage, s_idx, days, label, status = "1_mes", 4, 0, "Dominada", "concluida"
            else:
                stage, s_idx, days, label, status = "1_mes", 3, 30, "1 mês", "pendente"
            new_streak = cur_streak + 1

        due_str = (today + timedelta(days=days)).isoformat()
        conn.execute(
            """
            UPDATE question_error_reviews
            SET stage = ?, stage_index = ?, due_date = ?, status = ?,
                correct_streak = ?, last_reviewed_at = ?
            WHERE id = ?
            """,
            (stage, s_idx, due_str, status, new_streak, now_iso, existing["id"]),
        )
        updated = conn.execute("SELECT * FROM question_error_reviews WHERE id = ?", (existing["id"],)).fetchone()

    if r != "errei":
        try:
            award_xp(profile_id, "question_error_review", 12, f"Revisão de erro ({label})")
        except Exception:
            pass

    return {
        "review": dict(updated),
        "rating": r,
        "stage": stage,
        "stage_index": s_idx,
        "stage_label": label,
        "due_date": due_str,
        "status": status,
        "message": (
            "Questão dominada na revisão espaçada!"
            if status == "concluida"
            else f"Agendada para revisão: {label} ({due_str})."
        ),
    }


def list_question_error_reviews(
    profile_id: int,
    status: str | None = None,
    stage: str | None = None,
) -> list[dict[str, Any]]:
    """
    Lists all missed questions tracked in Ebbinghaus spaced repetition.
    Automatically backfills any historical missed questions from `question_attempts`
    that were recorded before this table existed.
    """
    today_str = datetime.now().date().isoformat()
    now_iso = utc_now()
    with get_conn() as conn:
        # Backfill historical unresolved wrong answers (latest attempt is_correct = 0)
        missing = conn.execute(
            """
            SELECT qa.question_id, qa.selected_option, qa.created_at
            FROM question_attempts qa
            INNER JOIN (
                SELECT question_id, MAX(id) AS max_id
                FROM question_attempts
                WHERE profile_id = ?
                GROUP BY question_id
            ) latest ON latest.max_id = qa.id
            LEFT JOIN question_error_reviews qer
                   ON qer.profile_id = qa.profile_id AND qer.question_id = qa.question_id
            WHERE qa.profile_id = ? AND qa.is_correct = 0 AND qer.id IS NULL
            """,
            (profile_id, profile_id),
        ).fetchall()
        for m in missing:
            conn.execute(
                """
                INSERT OR IGNORE INTO question_error_reviews (
                    profile_id, question_id, stage, stage_index, due_date, status,
                    error_count, correct_streak, last_selected_option, last_error_at, created_at
                ) VALUES (?, ?, 'horas', 0, ?, 'pendente', 1, 0, ?, ?, ?)
                """,
                (profile_id, m["question_id"], today_str, m["selected_option"] or "", m["created_at"] or now_iso, now_iso),
            )

        query = """
            SELECT qer.id AS review_id, qer.stage, qer.stage_index, qer.due_date, qer.status,
                   qer.error_count, qer.correct_streak, qer.last_selected_option,
                   qer.last_error_at, qer.last_reviewed_at,
                   q.*
            FROM question_error_reviews qer
            JOIN questions q ON q.id = qer.question_id
            WHERE qer.profile_id = ?
        """
        params: list[Any] = [profile_id]
        if status:
            query += " AND qer.status = ?"
            params.append(status)
        if stage:
            query += " AND qer.stage = ?"
            params.append(stage)
        query += " ORDER BY CASE WHEN qer.status = 'pendente' THEN 0 ELSE 1 END, qer.due_date ASC, qer.stage_index ASC, qer.error_count DESC"
        rows = conn.execute(query, params).fetchall()

    stage_labels = {s: lbl for s, _o, _d, lbl in EBBINGHAUS_STAGES}
    out: list[dict[str, Any]] = []
    for r in rows:
        d = _decode_question_row(r)
        d["question_id"] = int(d["id"])
        d["review_id"] = int(d["review_id"])
        d["stage_label"] = "Dominada" if d["status"] == "concluida" else stage_labels.get(d["stage"], d["stage"])
        d["is_overdue"] = d["status"] == "pendente" and d["due_date"] < today_str
        d["is_due_today"] = d["status"] == "pendente" and d["due_date"] == today_str
        d["is_due"] = d["status"] == "pendente" and d["due_date"] <= today_str
        out.append(d)
    return out


def record_question_attempt(
    profile_id: int,
    question_id: int,
    selected_option: str,
    elapsed_seconds: int = 0,
    add_to_error_notebook: bool | None = None,
) -> dict[str, Any] | None:
    sel = str(selected_option or "").strip().upper()[:1]
    with get_conn() as conn:
        q_row = conn.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone()
        if not q_row:
            return None
        q = _decode_question_row(q_row)
        is_correct = 1 if sel == str(q["correct_option"]).upper() else 0
        in_err = (1 if add_to_error_notebook else 0) if add_to_error_notebook is not None else (0 if is_correct else 1)

        cur = conn.execute(
            """
            INSERT INTO question_attempts (
                profile_id, question_id, selected_option, is_correct, elapsed_seconds, in_error_notebook, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (profile_id, question_id, sel, is_correct, max(0, int(elapsed_seconds)), in_err, utc_now()),
        )
        attempt_id = int(cur.lastrowid)

        spaced_review = _sync_question_error_review(conn, profile_id, question_id, is_correct, sel)

        # Differentiated XP: correct pays higher by difficulty, wrong still gives effort XP!
        diff = str(q.get("difficulty") or "facil").lower()
        xp_map_correct = {"facil": 20, "medio": 30, "dificil": 40}
        xp_gain = xp_map_correct.get(diff, 20) if is_correct else 5
        ev_type = "question_correct" if is_correct else "question_wrong"
        ev_label = (
            f"Acerto ({diff.capitalize()}) • {q['exam_name']} {q['exam_year']}"
            if is_correct
            else f"Treino/Erro ({diff.capitalize()}) • {q['exam_name']} {q['exam_year']}"
        )
        _insert_xp_event(conn, profile_id, ev_type, xp_gain, ev_label)
        att_row = conn.execute("SELECT * FROM question_attempts WHERE id = ?", (attempt_id,)).fetchone()

    return {
        "attempt": dict(att_row),
        "is_correct": bool(is_correct),
        "correct_option": q["correct_option"],
        "bizu_solution": q["bizu_solution"],
        "detailed_solution": q["detailed_solution"],
        "in_error_notebook": bool(in_err),
        "spaced_review": spaced_review,
        "xp_gained": xp_gain,
        "xp_summary": get_xp_summary(profile_id),
    }


def toggle_question_error_notebook(
    profile_id: int, question_id: int, in_notebook: bool
) -> dict[str, Any]:
    with get_conn() as conn:
        last = conn.execute(
            "SELECT id FROM question_attempts WHERE profile_id = ? AND question_id = ? ORDER BY id DESC LIMIT 1",
            (profile_id, question_id),
        ).fetchone()
        if last:
            conn.execute(
                "UPDATE question_attempts SET in_error_notebook = ? WHERE id = ?",
                (1 if in_notebook else 0, last["id"]),
            )
        elif in_notebook:
            conn.execute(
                """
                INSERT INTO question_attempts (profile_id, question_id, selected_option, is_correct, elapsed_seconds, in_error_notebook, created_at)
                VALUES (?, ?, '', 0, 0, 1, ?)
                """,
                (profile_id, question_id, utc_now()),
            )
    return {"question_id": question_id, "in_error_notebook": in_notebook}


def list_question_lists(profile_id: int) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT ql.*,
                   (SELECT COUNT(*) FROM question_list_items qli WHERE qli.list_id = ql.id) AS items_count
            FROM question_lists ql
            WHERE ql.profile_id = ?
            ORDER BY ql.id DESC
            """,
            (profile_id,),
        ).fetchall()
    return rows_to_dicts(rows)


def create_question_list(
    profile_id: int, name: str, description: str = "", question_ids: list[int] | None = None
) -> dict[str, Any]:
    now_iso = utc_now()
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO question_lists (profile_id, name, description, is_error_notebook, created_at) VALUES (?, ?, ?, 0, ?)",
            (profile_id, name.strip(), description.strip(), now_iso),
        )
        lid = int(cur.lastrowid)
        for pos, qid in enumerate(question_ids or []):
            conn.execute(
                "INSERT OR IGNORE INTO question_list_items (list_id, question_id, position) VALUES (?, ?, ?)",
                (lid, int(qid), pos),
            )
        row = conn.execute(
            """
            SELECT ql.*, (SELECT COUNT(*) FROM question_list_items qli WHERE qli.list_id = ql.id) AS items_count
            FROM question_lists ql WHERE ql.id = ?
            """,
            (lid,),
        ).fetchone()
    return dict(row)


def add_question_to_list(profile_id: int, list_id: int, question_id: int) -> dict[str, Any]:
    with get_conn() as conn:
        own = conn.execute(
            "SELECT id FROM question_lists WHERE id = ? AND profile_id = ?", (list_id, profile_id)
        ).fetchone()
        if not own:
            raise ValueError("Lista não encontrada.")
        max_pos = conn.execute(
            "SELECT COALESCE(MAX(position), -1) FROM question_list_items WHERE list_id = ?", (list_id,)
        ).fetchone()[0]
        conn.execute(
            "INSERT OR IGNORE INTO question_list_items (list_id, question_id, position) VALUES (?, ?, ?)",
            (list_id, int(question_id), int(max_pos) + 1),
        )
    return {"added": True, "list_id": list_id, "question_id": question_id}


def remove_question_from_list(profile_id: int, list_id: int, question_id: int) -> bool:
    with get_conn() as conn:
        own = conn.execute(
            "SELECT id FROM question_lists WHERE id = ? AND profile_id = ?", (list_id, profile_id)
        ).fetchone()
        if not own:
            return False
        cur = conn.execute(
            "DELETE FROM question_list_items WHERE list_id = ? AND question_id = ?",
            (list_id, int(question_id)),
        )
        return cur.rowcount > 0


def delete_question_list(profile_id: int, list_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM question_lists WHERE id = ? AND profile_id = ?", (list_id, profile_id)
        )
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Goals, Habits & Mood Tracker ("Metas")
# ---------------------------------------------------------------------------

DEFAULT_HABITS: list[tuple[str, str, str, int]] = [
    ("Água (8+ copos)", "bem_estar", "droplet", 7),
    ("Sono (7h+)", "bem_estar", "moon", 7),
    ("Exercício físico (30min+)", "bem_estar", "activity", 5),
    ("Mindfulness / Meditação", "bem_estar", "sun", 5),
    ("Alimentação saudável", "bem_estar", "heart", 7),
    ("Meta diária cumprida", "estudo", "target", 6),
    ("Flashcards feitos", "estudo", "layers", 6),
    ("Questões feitas", "estudo", "check_square", 6),
]


def ensure_default_habits(profile_id: int) -> None:
    with get_conn() as conn:
        count = int(
            conn.execute("SELECT COUNT(*) FROM habits WHERE profile_id = ?", (profile_id,)).fetchone()[0]
        )
        if count > 0:
            return
        now_iso = utc_now()
        for pos, (title, cat, icon, target) in enumerate(DEFAULT_HABITS):
            conn.execute(
                """
                INSERT INTO habits (profile_id, title, category, icon, weekly_target, position, active, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (profile_id, title, cat, icon, target, pos, now_iso),
            )


def get_metas_week(profile_id: int, week_start_str: str | None = None) -> dict[str, Any]:
    ensure_default_habits(profile_id)
    today = datetime.now().date()
    if week_start_str:
        try:
            ref_day = date.fromisoformat(week_start_str)
        except ValueError:
            ref_day = today
    else:
        ref_day = today
    monday = ref_day - timedelta(days=ref_day.weekday())
    days = [(monday + timedelta(days=i)) for i in range(7)]
    day_isos = [d.isoformat() for d in days]
    wd_names = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]

    with get_conn() as conn:
        habits = rows_to_dicts(
            conn.execute(
                "SELECT * FROM habits WHERE profile_id = ? AND active = 1 ORDER BY CASE category WHEN 'bem_estar' THEN 0 ELSE 1 END, position ASC, id ASC",
                (profile_id,),
            ).fetchall()
        )
        h_logs = conn.execute(
            """
            SELECT habit_id, log_date, completed FROM habit_logs
            WHERE profile_id = ? AND log_date >= ? AND log_date <= ? AND completed = 1
            """,
            (profile_id, day_isos[0], day_isos[-1]),
        ).fetchall()
        mood_rows = conn.execute(
            """
            SELECT log_date, mood_score, mood_label, notes FROM mood_logs
            WHERE profile_id = ? AND log_date >= ? AND log_date <= ?
            """,
            (profile_id, day_isos[0], day_isos[-1]),
        ).fetchall()
        goals = rows_to_dicts(
            conn.execute(
                "SELECT * FROM goals WHERE profile_id = ? ORDER BY CASE status WHEN 'ativa' THEN 0 ELSE 1 END, id DESC",
                (profile_id,),
            ).fetchall()
        )

    done_map: dict[int, set[str]] = {}
    for hl in h_logs:
        done_map.setdefault(int(hl["habit_id"]), set()).add(hl["log_date"])

    mood_map = {r["log_date"]: dict(r) for r in mood_rows}

    for h in habits:
        h_days = done_map.get(h["id"], set())
        h["days"] = {iso: (iso in h_days) for iso in day_isos}
        h["completed_count"] = len(h_days)

    total_habits = max(1, len(habits))
    chart_series = []
    for idx, d in enumerate(days):
        iso = d.isoformat()
        day_done = sum(1 for h in habits if h["days"].get(iso))
        habit_pct = round((day_done / total_habits) * 100)
        m = mood_map.get(iso)
        chart_series.append(
            {
                "date": iso,
                "label": wd_names[idx],
                "day_num": d.day,
                "is_today": iso == today.isoformat(),
                "habits_done": day_done,
                "habits_total": len(habits),
                "habit_pct": habit_pct,
                "mood_score": int(m["mood_score"]) if m else None,
                "mood_label": m["mood_label"] if m else "",
            }
        )

    return {
        "week_start": day_isos[0],
        "week_end": day_isos[-1],
        "days": [
            {"date": d.isoformat(), "weekday": wd_names[i], "day_num": d.day, "is_today": d == today}
            for i, d in enumerate(days)
        ],
        "habits": habits,
        "chart": chart_series,
        "goals": goals,
        "xp": get_xp_summary(profile_id),
    }


def toggle_habit_log(profile_id: int, habit_id: int, log_date: str, completed: bool) -> dict[str, Any]:
    with get_conn() as conn:
        h = conn.execute(
            "SELECT * FROM habits WHERE id = ? AND profile_id = ?", (habit_id, profile_id)
        ).fetchone()
        if not h:
            raise ValueError("Hábito não encontrado.")
        if completed:
            conn.execute(
                """
                INSERT INTO habit_logs (profile_id, habit_id, log_date, completed)
                VALUES (?, ?, ?, 1)
                ON CONFLICT(profile_id, habit_id, log_date) DO UPDATE SET completed = 1
                """,
                (profile_id, habit_id, log_date),
            )
            _insert_xp_event(
                conn,
                profile_id,
                "habit",
                15,
                f"Hábito cumprido: {h['title']}",
                ref_key=f"habit:{habit_id}:{log_date}",
            )
        else:
            conn.execute(
                "DELETE FROM habit_logs WHERE profile_id = ? AND habit_id = ? AND log_date = ?",
                (profile_id, habit_id, log_date),
            )
    return {"habit_id": habit_id, "log_date": log_date, "completed": completed, "xp": get_xp_summary(profile_id)}


def create_habit(profile_id: int, data: dict[str, Any]) -> dict[str, Any]:
    with get_conn() as conn:
        max_pos = conn.execute(
            "SELECT COALESCE(MAX(position), -1) FROM habits WHERE profile_id = ?", (profile_id,)
        ).fetchone()[0]
        cur = conn.execute(
            """
            INSERT INTO habits (profile_id, title, category, icon, weekly_target, position, active, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                profile_id,
                str(data["title"]).strip(),
                str(data.get("category") or "estudo").strip(),
                str(data.get("icon") or "check").strip(),
                max(1, min(7, int(data.get("weekly_target") or 7))),
                int(max_pos) + 1,
                utc_now(),
            ),
        )
        row = conn.execute("SELECT * FROM habits WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


def delete_habit(profile_id: int, habit_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM habits WHERE id = ? AND profile_id = ?", (habit_id, profile_id))
        return cur.rowcount > 0


def set_mood_log(
    profile_id: int, log_date: str, mood_score: int, mood_label: str = "", notes: str = ""
) -> dict[str, Any]:
    score = max(1, min(5, int(mood_score)))
    default_labels = {1: "Estressado", 2: "Cansado", 3: "Neutro", 4: "Bem", 5: "Ótimo"}
    lbl = mood_label.strip() or default_labels.get(score, "Neutro")
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO mood_logs (profile_id, log_date, mood_score, mood_label, notes)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(profile_id, log_date) DO UPDATE SET
                mood_score = excluded.mood_score,
                mood_label = excluded.mood_label,
                notes = excluded.notes
            """,
            (profile_id, log_date, score, lbl, notes.strip()),
        )
    return {"log_date": log_date, "mood_score": score, "mood_label": lbl, "notes": notes.strip()}


def create_goal(profile_id: int, data: dict[str, Any]) -> dict[str, Any]:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO goals (profile_id, title, category, target_value, current_value, unit, deadline, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'ativa', ?)
            """,
            (
                profile_id,
                str(data["title"]).strip(),
                str(data.get("category") or "estudo").strip(),
                max(1, int(data.get("target_value") or 100)),
                max(0, int(data.get("current_value") or 0)),
                str(data.get("unit") or "%").strip(),
                str(data.get("deadline") or "").strip(),
                utc_now(),
            ),
        )
        row = conn.execute("SELECT * FROM goals WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


def update_goal(profile_id: int, goal_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
    allowed = {"title", "category", "target_value", "current_value", "unit", "deadline", "status"}
    updates = {k: v for k, v in data.items() if k in allowed and v is not None}
    with get_conn() as conn:
        prev = conn.execute(
            "SELECT * FROM goals WHERE id = ? AND profile_id = ?", (goal_id, profile_id)
        ).fetchone()
        if not prev:
            return None
        prev_d = dict(prev)
        new_curr = int(updates.get("current_value", prev_d["current_value"]))
        new_tgt = int(updates.get("target_value", prev_d["target_value"]))
        if new_curr >= new_tgt and updates.get("status") != "ativa":
            updates["status"] = "concluida"
        if updates.get("status") == "concluida" and prev_d["status"] != "concluida":
            updates["completed_at"] = utc_now()
            _insert_xp_event(
                conn,
                profile_id,
                "goal",
                50,
                f"Meta alcançada: {updates.get('title', prev_d['title'])[:60]}",
                ref_key=f"goal_done:{goal_id}",
            )
        if updates:
            set_clause = ", ".join(f"{k} = ?" for k in updates)
            conn.execute(
                f"UPDATE goals SET {set_clause} WHERE id = ? AND profile_id = ?",
                list(updates.values()) + [goal_id, profile_id],
            )
        row = conn.execute("SELECT * FROM goals WHERE id = ?", (goal_id,)).fetchone()
    return row_to_dict(row)


def delete_goal(profile_id: int, goal_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM goals WHERE id = ? AND profile_id = ?", (goal_id, profile_id))
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# App Experience & Improvements Feedback
# ---------------------------------------------------------------------------


def _decode_feedback_row(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    d = dict(row)
    try:
        d["used_areas"] = json.loads(d.pop("used_areas_json", "[]") or "[]")
    except (json.JSONDecodeError, TypeError):
        d["used_areas"] = []
    d["forwarded_remote"] = bool(d.get("forwarded_remote"))
    return d


def get_app_setting(key: str) -> str | None:
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    return str(row["value"]) if row else None


def set_app_setting(key: str, value: str) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO app_settings (key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (key, value, utc_now()),
        )


def create_app_feedback(data: dict[str, Any]) -> dict[str, Any]:
    used_areas = [str(a).strip() for a in (data.get("used_areas") or []) if str(a).strip()][:12]
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO app_feedback (
                profile_id, profile_name, app_version, rating, nps_score,
                category, used_areas_json, what_liked, improvements, bug_notes,
                contact, forwarded_remote, jira_issue_key, jira_issue_url,
                jira_status, jira_error, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data.get("profile_id"),
                str(data.get("profile_name") or "").strip()[:100],
                str(data.get("app_version") or "").strip()[:30],
                max(1, min(5, int(data.get("rating") or 5))),
                data.get("nps_score"),
                str(data.get("category") or "melhoria").strip()[:60],
                json.dumps(used_areas, ensure_ascii=False),
                str(data.get("what_liked") or "").strip()[:2500],
                str(data.get("improvements") or "").strip()[:3000],
                str(data.get("bug_notes") or "").strip()[:2500],
                str(data.get("contact") or "").strip()[:160],
                1 if data.get("forwarded_remote") else 0,
                str(data.get("jira_issue_key") or "").strip()[:80],
                str(data.get("jira_issue_url") or "").strip()[:400],
                str(data.get("jira_status") or "").strip()[:40],
                str(data.get("jira_error") or "").strip()[:400],
                utc_now(),
            ),
        )
        row = conn.execute("SELECT * FROM app_feedback WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _decode_feedback_row(row)


def get_app_feedback(feedback_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM app_feedback WHERE id = ?", (feedback_id,)).fetchone()
    return _decode_feedback_row(row) if row else None


def update_app_feedback_jira(
    feedback_id: int,
    *,
    jira_issue_key: str = "",
    jira_issue_url: str = "",
    jira_status: str = "",
    jira_error: str = "",
) -> dict[str, Any] | None:
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE app_feedback
            SET jira_issue_key = ?, jira_issue_url = ?, jira_status = ?, jira_error = ?
            WHERE id = ?
            """,
            (
                jira_issue_key[:80],
                jira_issue_url[:400],
                jira_status[:40],
                jira_error[:400],
                feedback_id,
            ),
        )
        row = conn.execute("SELECT * FROM app_feedback WHERE id = ?", (feedback_id,)).fetchone()
    return _decode_feedback_row(row) if row else None


def list_app_feedback(limit: int = 50) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM app_feedback ORDER BY id DESC LIMIT ?",
            (max(1, min(200, int(limit))),),
        ).fetchall()
    return [_decode_feedback_row(r) for r in rows]


def delete_app_feedback(feedback_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM app_feedback WHERE id = ?", (feedback_id,))
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Concurseiros: Profile Editais & Role-Filtered Subjects
# ---------------------------------------------------------------------------


def _decode_edital_row(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    d = dict(row)
    for src, dst in (
        ("basic_subjects_json", "basic_subjects"),
        ("roles_json", "roles"),
        ("selected_subjects_json", "selected_subjects"),
    ):
        try:
            d[dst] = json.loads(d.pop(src, "[]") or "[]")
        except (json.JSONDecodeError, TypeError):
            d[dst] = []
    d["is_active"] = bool(d.get("is_active"))
    return d


def save_profile_edital(profile_id: int, data: dict[str, Any]) -> dict[str, Any]:
    roles = data.get("roles") or []
    first_role = roles[0] if roles else {}
    sel_role = str(data.get("selected_role") or first_role.get("name") or "").strip()
    sel_subjs = data.get("selected_subjects") or first_role.get("subjects") or []
    with get_conn() as conn:
        conn.execute("UPDATE profile_editais SET is_active = 0 WHERE profile_id = ?", (profile_id,))
        cur = conn.execute(
            """
            INSERT INTO profile_editais (
                profile_id, title, organ, banca, source_name,
                basic_subjects_json, roles_json, selected_role,
                selected_subjects_json, is_active, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                profile_id,
                str(data.get("title") or "Edital de Concurso").strip()[:160],
                str(data.get("organ") or "").strip()[:140],
                str(data.get("banca") or "").strip()[:80],
                str(data.get("source_name") or "").strip()[:140],
                json.dumps(data.get("basic_subjects") or [], ensure_ascii=False),
                json.dumps(roles, ensure_ascii=False),
                sel_role[:140],
                json.dumps(sel_subjs, ensure_ascii=False),
                utc_now(),
            ),
        )
        row = conn.execute("SELECT * FROM profile_editais WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _decode_edital_row(row)


def list_profile_editais(profile_id: int) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM profile_editais WHERE profile_id = ? ORDER BY is_active DESC, id DESC",
            (profile_id,),
        ).fetchall()
    return [_decode_edital_row(r) for r in rows]


def get_active_edital(profile_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM profile_editais WHERE profile_id = ? AND is_active = 1 ORDER BY id DESC LIMIT 1",
            (profile_id,),
        ).fetchone()
    return _decode_edital_row(row) if row else None


def select_edital_role(
    profile_id: int,
    edital_id: int,
    role_name: str,
    custom_subjects: list[str] | None = None,
) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM profile_editais WHERE id = ? AND profile_id = ?",
            (edital_id, profile_id),
        ).fetchone()
        if not row:
            return None
        ed = _decode_edital_row(row)
        chosen_role = role_name.strip()
        subjects: list[str] = []
        if custom_subjects is not None and len(custom_subjects) > 0:
            subjects = list(dict.fromkeys(str(s).strip() for s in custom_subjects if str(s).strip()))
        else:
            for r in ed.get("roles") or []:
                if r.get("name") == chosen_role:
                    subjects = list(r.get("subjects") or [])
                    break
            if not subjects:
                subjects = list(ed.get("selected_subjects") or [])

        conn.execute("UPDATE profile_editais SET is_active = 0 WHERE profile_id = ?", (profile_id,))
        conn.execute(
            """
            UPDATE profile_editais
            SET selected_role = ?, selected_subjects_json = ?, is_active = 1
            WHERE id = ? AND profile_id = ?
            """,
            (chosen_role[:140], json.dumps(subjects, ensure_ascii=False), edital_id, profile_id),
        )
        updated_row = conn.execute("SELECT * FROM profile_editais WHERE id = ?", (edital_id,)).fetchone()
    return _decode_edital_row(updated_row)


def delete_profile_edital(profile_id: int, edital_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM profile_editais WHERE id = ? AND profile_id = ?",
            (edital_id, profile_id),
        )
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Lesson Post-Class Gaps Comment
# ---------------------------------------------------------------------------


def save_lesson_post_gaps(profile_id: int, lesson_id: int, gaps_text: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE lessons SET post_lesson_gaps = ? WHERE id = ? AND profile_id = ?",
            (str(gaps_text or "").strip(), lesson_id, profile_id),
        )
    return get_lesson(profile_id, lesson_id)


# ---------------------------------------------------------------------------
# Study Cycles (1h Blocks) + Routine Phase Persistence
# ---------------------------------------------------------------------------


def _decode_cycle(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    try:
        d["config"] = json.loads(d.pop("config_json", "{}") or "{}")
    except json.JSONDecodeError:
        d["config"] = {}
    d["enable_post_date_review"] = bool(d.get("enable_post_date_review", 1))
    subj_rows = conn.execute(
        """
        SELECT s.*, a.name AS course_name, a.color AS course_color
        FROM study_cycle_subjects s
        LEFT JOIN areas a ON a.id = s.course_id
        WHERE s.cycle_id = ?
        ORDER BY s.is_mastered_deferred ASC, s.order_index ASC, s.id ASC
        """,
        (d["id"],),
    ).fetchall()
    subjects: list[dict[str, Any]] = []
    active_total = 0
    active_done = 0
    for sr in subj_rows:
        sd = dict(sr)
        sd["is_mastered_deferred"] = bool(sd.get("is_mastered_deferred"))
        sd["is_prioritized"] = bool(sd.get("is_prioritized"))
        st = max(0, int(sd.get("sessions_total") or 0))
        sc = max(0, min(st, int(sd.get("sessions_completed") or 0)))
        sd["sessions_total"] = st
        sd["sessions_completed"] = sc
        sd["progress_percent"] = round((sc / st) * 100) if st > 0 else 0
        if not sd["is_mastered_deferred"] or d.get("phase") == "review":
            active_total += st
            active_done += sc
        subjects.append(sd)
    d["subjects"] = subjects
    d["total_sessions"] = active_total
    d["completed_sessions"] = active_done
    d["progress_percent"] = round((active_done / active_total) * 100) if active_total > 0 else 0
    return d


def get_active_study_cycle(profile_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM study_cycles WHERE profile_id = ? ORDER BY id DESC LIMIT 1",
            (profile_id,),
        ).fetchone()
        if not row:
            return None
        return _decode_cycle(conn, row)


def save_study_cycle(
    profile_id: int,
    cycle_meta: dict[str, Any],
    subjects: list[dict[str, Any]],
) -> dict[str, Any]:
    now_iso = utc_now()
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT id, round_number FROM study_cycles WHERE profile_id = ? ORDER BY id DESC LIMIT 1",
            (profile_id,),
        ).fetchone()
        if existing:
            cycle_id = int(existing["id"])
            round_num = int(cycle_meta.get("round_number") or existing["round_number"] or 1)
            conn.execute(
                """
                UPDATE study_cycles
                SET mode = ?, phase = ?, weekly_hours = ?, block_minutes = ?,
                    content_end_date = ?, exam_date = ?, enable_post_date_review = ?,
                    review_weekly_hours = ?, round_number = ?, config_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    str(cycle_meta.get("mode") or "ciclo"),
                    str(cycle_meta.get("phase") or "annual"),
                    float(cycle_meta.get("weekly_hours") or 20.0),
                    int(cycle_meta.get("block_minutes") or 60),
                    str(cycle_meta.get("content_end_date") or ""),
                    str(cycle_meta.get("exam_date") or ""),
                    1 if cycle_meta.get("enable_post_date_review", True) else 0,
                    float(cycle_meta.get("review_weekly_hours") or 28.0),
                    round_num,
                    json.dumps(cycle_meta.get("config") or {}, ensure_ascii=False),
                    now_iso,
                    cycle_id,
                ),
            )
            conn.execute("DELETE FROM study_cycle_subjects WHERE cycle_id = ?", (cycle_id,))
        else:
            cur = conn.execute(
                """
                INSERT INTO study_cycles (
                    profile_id, mode, phase, weekly_hours, block_minutes,
                    content_end_date, exam_date, enable_post_date_review,
                    review_weekly_hours, round_number, config_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    profile_id,
                    str(cycle_meta.get("mode") or "ciclo"),
                    str(cycle_meta.get("phase") or "annual"),
                    float(cycle_meta.get("weekly_hours") or 20.0),
                    int(cycle_meta.get("block_minutes") or 60),
                    str(cycle_meta.get("content_end_date") or ""),
                    str(cycle_meta.get("exam_date") or ""),
                    1 if cycle_meta.get("enable_post_date_review", True) else 0,
                    float(cycle_meta.get("review_weekly_hours") or 28.0),
                    int(cycle_meta.get("round_number") or 1),
                    json.dumps(cycle_meta.get("config") or {}, ensure_ascii=False),
                    now_iso,
                    now_iso,
                ),
            )
            cycle_id = int(cur.lastrowid)

        for idx, s in enumerate(subjects):
            conn.execute(
                """
                INSERT INTO study_cycle_subjects (
                    cycle_id, profile_id, subject_name, course_id, weight, difficulty,
                    course_hours, sessions_total, sessions_completed,
                    is_mastered_deferred, is_prioritized, order_index
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cycle_id,
                    profile_id,
                    str(s.get("subject_name") or "Matéria").strip()[:120],
                    int(s["course_id"]) if s.get("course_id") else None,
                    max(1, min(5, int(s.get("weight") or 3))),
                    max(1, min(5, int(s.get("difficulty") or 3))),
                    round(float(s.get("course_hours") or 0.0), 1),
                    max(0, int(s.get("sessions_total") or 0)),
                    max(0, int(s.get("sessions_completed") or 0)),
                    1 if s.get("is_mastered_deferred") else 0,
                    1 if s.get("is_prioritized") else 0,
                    idx,
                ),
            )
        row = conn.execute("SELECT * FROM study_cycles WHERE id = ?", (cycle_id,)).fetchone()
        return _decode_cycle(conn, row)


def toggle_cycle_subject_session(
    profile_id: int,
    subject_id: int,
    session_index: int | None = None,
) -> dict[str, Any] | None:
    now_iso = utc_now()
    with get_conn() as conn:
        sr = conn.execute(
            "SELECT * FROM study_cycle_subjects WHERE id = ? AND profile_id = ?",
            (subject_id, profile_id),
        ).fetchone()
        if not sr:
            return None
        total = max(0, int(sr["sessions_total"] or 0))
        cur_done = max(0, int(sr["sessions_completed"] or 0))
        if session_index is None:
            new_done = min(total, cur_done + 1)
        else:
            idx1 = max(1, min(total, int(session_index) + 1))
            # Clicking the last filled block unchecks it; clicking any other sets completed count to idx1
            new_done = idx1 - 1 if idx1 == cur_done else idx1
        conn.execute(
            "UPDATE study_cycle_subjects SET sessions_completed = ? WHERE id = ?",
            (new_done, subject_id),
        )
        conn.execute(
            "UPDATE study_cycles SET updated_at = ? WHERE id = ?",
            (now_iso, sr["cycle_id"]),
        )
        row = conn.execute("SELECT * FROM study_cycles WHERE id = ?", (sr["cycle_id"],)).fetchone()
        res = _decode_cycle(conn, row)
    if new_done > cur_done:
        try:
            award_xp(profile_id, "cycle_session", 15, f"Bloco de 1h concluído ({sr['subject_name']})")
        except Exception:
            pass
    return res


def advance_study_cycle_round(profile_id: int) -> dict[str, Any] | None:
    now_iso = utc_now()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM study_cycles WHERE profile_id = ? ORDER BY id DESC LIMIT 1",
            (profile_id,),
        ).fetchone()
        if not row:
            return None
        cycle_id = int(row["id"])
        next_round = int(row["round_number"] or 1) + 1
        conn.execute(
            "UPDATE study_cycles SET round_number = ?, updated_at = ? WHERE id = ?",
            (next_round, now_iso, cycle_id),
        )
        conn.execute(
            "UPDATE study_cycle_subjects SET sessions_completed = 0 WHERE cycle_id = ?",
            (cycle_id,),
        )
        updated = conn.execute("SELECT * FROM study_cycles WHERE id = ?", (cycle_id,)).fetchone()
        res = _decode_cycle(conn, updated)
    try:
        award_xp(profile_id, "cycle_round", 60, f"Volta #{next_round - 1} do Ciclo de Estudos concluída")
    except Exception:
        pass
    return res


# ---------------------------------------------------------------------------
# Methods: Feynman Notes & Pomodoro Sessions
# ---------------------------------------------------------------------------


def list_feynman_notes(profile_id: int, lesson_id: int | None = None) -> list[dict[str, Any]]:
    with get_conn() as conn:
        if lesson_id is not None:
            rows = conn.execute(
                "SELECT * FROM feynman_notes WHERE profile_id = ? AND lesson_id = ? ORDER BY updated_at DESC, id DESC",
                (profile_id, lesson_id),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM feynman_notes WHERE profile_id = ? ORDER BY updated_at DESC, id DESC LIMIT 60",
                (profile_id,),
            ).fetchall()
    return [dict(r) for r in rows]


def save_feynman_note(profile_id: int, data: dict[str, Any]) -> dict[str, Any]:
    now_iso = utc_now()
    note_id = data.get("id")
    with get_conn() as conn:
        if note_id:
            conn.execute(
                """
                UPDATE feynman_notes
                SET concept_title = ?, subject = ?, simple_explanation = ?,
                    gaps_text = ?, analogy_text = ?, flashcards_generated = ?, updated_at = ?
                WHERE id = ? AND profile_id = ?
                """,
                (
                    str(data.get("concept_title") or "Conceito").strip()[:180],
                    str(data.get("subject") or "").strip()[:100],
                    str(data.get("simple_explanation") or "").strip(),
                    str(data.get("gaps_text") or "").strip(),
                    str(data.get("analogy_text") or "").strip(),
                    int(data.get("flashcards_generated") or 0),
                    now_iso,
                    int(note_id),
                    profile_id,
                ),
            )
            nid = int(note_id)
        else:
            cur = conn.execute(
                """
                INSERT INTO feynman_notes (
                    profile_id, lesson_id, question_id, concept_title, subject,
                    simple_explanation, gaps_text, analogy_text, flashcards_generated,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    profile_id,
                    int(data["lesson_id"]) if data.get("lesson_id") else None,
                    int(data["question_id"]) if data.get("question_id") else None,
                    str(data.get("concept_title") or "Conceito").strip()[:180],
                    str(data.get("subject") or "").strip()[:100],
                    str(data.get("simple_explanation") or "").strip(),
                    str(data.get("gaps_text") or "").strip(),
                    str(data.get("analogy_text") or "").strip(),
                    int(data.get("flashcards_generated") or 0),
                    now_iso,
                    now_iso,
                ),
            )
            nid = int(cur.lastrowid)
        row = conn.execute("SELECT * FROM feynman_notes WHERE id = ?", (nid,)).fetchone()
    if not note_id:
        try:
            award_xp(profile_id, "feynman_note", 20, f"Técnica Feynman: {str(data.get('concept_title') or '')[:45]}")
        except Exception:
            pass
    return dict(row)


def delete_feynman_note(profile_id: int, note_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM feynman_notes WHERE id = ? AND profile_id = ?",
            (note_id, profile_id),
        )
        return cur.rowcount > 0


def record_pomodoro_session(
    profile_id: int,
    focus_minutes: int = 25,
    context_kind: str = "methods",
    context_title: str = "",
) -> dict[str, Any]:
    now_iso = utc_now()
    mins = max(1, min(180, int(focus_minutes or 25)))
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO pomodoro_sessions (profile_id, context_kind, context_title, focus_minutes, completed_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (profile_id, str(context_kind or "methods")[:40], str(context_title or "")[:160], mins, now_iso),
        )
        sid = int(cur.lastrowid)
        row = conn.execute("SELECT * FROM pomodoro_sessions WHERE id = ?", (sid,)).fetchone()
    try:
        award_xp(profile_id, "pomodoro", 15, f"Pomodoro concluído ({mins} min)")
    except Exception:
        pass
    return dict(row)


def get_pomodoro_summary(profile_id: int) -> dict[str, Any]:
    today_prefix = utc_now()[:10]
    with get_conn() as conn:
        today_rows = conn.execute(
            "SELECT focus_minutes FROM pomodoro_sessions WHERE profile_id = ? AND completed_at LIKE ?",
            (profile_id, f"{today_prefix}%"),
        ).fetchall()
        total_row = conn.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(SUM(focus_minutes), 0) AS mins FROM pomodoro_sessions WHERE profile_id = ?",
            (profile_id,),
        ).fetchone()
        recent = conn.execute(
            "SELECT * FROM pomodoro_sessions WHERE profile_id = ? ORDER BY id DESC LIMIT 12",
            (profile_id,),
        ).fetchall()
    return {
        "today_count": len(today_rows),
        "today_minutes": sum(int(r["focus_minutes"] or 0) for r in today_rows),
        "total_count": int(total_row["cnt"] or 0),
        "total_minutes": int(total_row["mins"] or 0),
        "recent": [dict(r) for r in recent],
    }


# ---------------------------------------------------------------------------
# Library Books (PDF & EPUB) with Progress & Series/Chapter Grouping
# ---------------------------------------------------------------------------


def _normalize_library_section(raw: str | None) -> str:
    val = str(raw or "").strip().lower()
    if val in ("estudos", "apostilas", "leitura"):
        return val
    return "estudos"


def create_or_update_library_book(profile_id: int, data: dict[str, Any]) -> dict[str, Any]:
    now_iso = utc_now()
    tg_chat = str(data.get("telegram_chat_id") or "").strip()
    tg_msg = int(data["telegram_message_id"]) if data.get("telegram_message_id") is not None else None
    local_path = str(data.get("local_path") or "").strip()
    catalog_id = str(data.get("catalog_id") or "").strip()[:64]
    remote_url = str(data.get("remote_url") or "").strip()[:1000]
    cover_url = str(data.get("cover_url") or "").strip()[:1000]
    release_tag = str(data.get("release_tag") or "").strip()[:80]
    is_shared = 1 if (data.get("is_shared") or remote_url) else 0
    total_pages = max(1, int(data.get("total_pages") or 1))
    current_page = max(1, min(total_pages, int(data.get("current_page") or 1)))
    progress_pct = round(float(data.get("progress_percent") or ((current_page / total_pages) * 100.0 if current_page > 1 else 0.0)), 1)
    sec_clean = _normalize_library_section(data.get("section"))

    with get_conn() as conn:
        existing = None
        if catalog_id:
            existing = conn.execute(
                "SELECT * FROM library_books WHERE profile_id = ? AND catalog_id = ?",
                (profile_id, catalog_id),
            ).fetchone()
        if not existing and tg_chat and tg_msg is not None:
            existing = conn.execute(
                "SELECT * FROM library_books WHERE profile_id = ? AND telegram_chat_id = ? AND telegram_message_id = ?",
                (profile_id, tg_chat, tg_msg),
            ).fetchone()
        if not existing and local_path:
            existing = conn.execute(
                "SELECT * FROM library_books WHERE profile_id = ? AND local_path = ?",
                (profile_id, local_path),
            ).fetchone()

        if existing:
            bid = int(existing["id"])
            eff_local = local_path or str(existing["local_path"] or "")
            eff_cat_id = catalog_id or str(existing["catalog_id"] or "")
            eff_remote = remote_url or str(existing["remote_url"] or "")
            eff_cover_url = cover_url or str(existing["cover_url"] or "")
            eff_rel_tag = release_tag or str(existing["release_tag"] or "")
            eff_shared = 1 if (is_shared or int(existing["is_shared"] or 0) or eff_remote) else 0
            eff_size = int(data.get("file_size") or 0) or int(existing["file_size"] or 0)
            eff_pages = total_pages if int(data.get("total_pages") or 0) > 0 else max(1, int(existing["total_pages"] or 1))
            conn.execute(
                """
                UPDATE library_books
                SET title = ?, author = ?, section = ?, category = ?,
                    series_name = ?, chapter_number = ?, chapter_label = ?,
                    file_format = ?, local_path = ?, file_size = ?, total_pages = ?,
                    catalog_id = ?, remote_url = ?, cover_url = ?, release_tag = ?, is_shared = ?
                WHERE id = ?
                """,
                (
                    str(data.get("title") or existing["title"] or "Livro").strip()[:220],
                    str(data.get("author") or existing["author"] or "Autor desconhecido").strip()[:160],
                    sec_clean,
                    str(data.get("category") or existing["category"] or "Geral").strip()[:80],
                    str(data.get("series_name") or "").strip()[:180],
                    float(data.get("chapter_number") or 0),
                    str(data.get("chapter_label") or "").strip()[:60],
                    "epub" if str(data.get("file_format") or existing["file_format"] or "").lower() == "epub" else "pdf",
                    eff_local,
                    eff_size,
                    eff_pages,
                    eff_cat_id,
                    eff_remote,
                    eff_cover_url,
                    eff_rel_tag,
                    eff_shared,
                    bid,
                ),
            )
        else:
            cur = conn.execute(
                """
                INSERT INTO library_books (
                    profile_id, title, author, section, category,
                    series_name, chapter_number, chapter_label,
                    file_format, source_type, local_path,
                    telegram_chat_id, telegram_message_id, telegram_topic_id,
                    file_size, total_pages, current_page, current_chapter,
                    progress_percent, last_read_at, created_at,
                    catalog_id, remote_url, cover_url, release_tag, is_shared
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    profile_id,
                    str(data.get("title") or "Livro").strip()[:220],
                    str(data.get("author") or "Autor desconhecido").strip()[:160],
                    sec_clean,
                    str(data.get("category") or "Geral").strip()[:80],
                    str(data.get("series_name") or "").strip()[:180],
                    float(data.get("chapter_number") or 0),
                    str(data.get("chapter_label") or "").strip()[:60],
                    "epub" if str(data.get("file_format") or "").lower() == "epub" else "pdf",
                    str(data.get("source_type") or ("acervo" if is_shared else "local")).strip()[:30],
                    local_path,
                    tg_chat,
                    tg_msg,
                    int(data["telegram_topic_id"]) if data.get("telegram_topic_id") is not None else None,
                    int(data.get("file_size") or 0),
                    total_pages,
                    current_page,
                    int(data.get("current_chapter") or 0),
                    progress_pct,
                    None,
                    now_iso,
                    catalog_id,
                    remote_url,
                    cover_url,
                    release_tag,
                    is_shared,
                ),
            )
            bid = int(cur.lastrowid)
        row = conn.execute("SELECT * FROM library_books WHERE id = ?", (bid,)).fetchone()
    return dict(row)


def get_library_book(profile_id: int, book_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM library_books WHERE id = ? AND profile_id = ?",
            (book_id, profile_id),
        ).fetchone()
    return dict(row) if row else None


def list_library_books(
    profile_id: int,
    section: str | None = None,
    category: str | None = None,
    author: str | None = None,
    search: str | None = None,
    file_format: str | None = None,
) -> dict[str, Any]:
    with get_conn() as conn:
        all_rows = conn.execute(
            """
            SELECT * FROM library_books
            WHERE profile_id = ?
            ORDER BY
                CASE WHEN series_name != '' THEN lower(series_name) ELSE lower(title) END ASC,
                chapter_number ASC,
                id ASC
            """,
            (profile_id,),
        ).fetchall()

    all_books = []
    for r in all_rows:
        item = dict(r)
        lp = str(item.get("local_path") or "").strip()
        item["is_cached_locally"] = bool(lp and Path(lp).exists())
        item["is_shared"] = bool(int(item.get("is_shared") or 0) or str(item.get("remote_url") or "").strip())
        all_books.append(item)
    authors_set = sorted({b["author"] for b in all_books if b.get("author") and b["author"] != "Autor desconhecido"})
    cats_estudos = sorted({b["category"] for b in all_books if b.get("section") == "estudos" and b.get("category")})
    cats_apostilas = sorted({b["category"] for b in all_books if b.get("section") == "apostilas" and b.get("category")})
    cats_leitura = sorted({b["category"] for b in all_books if b.get("section") == "leitura" and b.get("category")})

    q_norm = _normalize_text(search or "")
    author_norm = _normalize_text(author or "")
    cat_norm = _normalize_text(category or "")
    sec_norm = (section or "").strip().lower()
    fmt_norm = (file_format or "").strip().lower()

    filtered: list[dict[str, Any]] = []
    for b in all_books:
        if sec_norm in ("estudos", "apostilas", "leitura") and b.get("section") != sec_norm:
            continue
        if cat_norm and _normalize_text(b.get("category") or "") != cat_norm:
            continue
        if fmt_norm in ("pdf", "epub") and b.get("file_format") != fmt_norm:
            continue
        if author_norm and author_norm not in _normalize_text(b.get("author") or ""):
            continue
        if q_norm:
            hay = _normalize_text(
                f"{b.get('title', '')} {b.get('author', '')} {b.get('series_name', '')} {b.get('category', '')} {b.get('chapter_label', '')}"
            )
            if q_norm not in hay:
                continue
        filtered.append(b)

    return {
        "total": len(all_books),
        "filtered_count": len(filtered),
        "estudos_count": sum(1 for b in all_books if b.get("section") == "estudos"),
        "apostilas_count": sum(1 for b in all_books if b.get("section") == "apostilas"),
        "leitura_count": sum(1 for b in all_books if b.get("section") == "leitura"),
        "authors": authors_set,
        "categories_estudos": cats_estudos,
        "categories_apostilas": cats_apostilas,
        "categories_leitura": cats_leitura,
        "books": filtered,
    }


def update_library_book_progress(
    profile_id: int,
    book_id: int,
    current_page: int | None = None,
    total_pages: int | None = None,
    current_chapter: int | None = None,
    progress_percent: float | None = None,
    title: str | None = None,
    author: str | None = None,
    section: str | None = None,
    category: str | None = None,
    series_name: str | None = None,
) -> dict[str, Any] | None:
    now_iso = utc_now()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM library_books WHERE id = ? AND profile_id = ?",
            (book_id, profile_id),
        ).fetchone()
        if not row:
            return None
        cur_tot = max(1, int(total_pages if total_pages is not None else row["total_pages"] or 1))
        cur_pg = max(1, min(cur_tot, int(current_page if current_page is not None else row["current_page"] or 1)))
        cur_ch = max(0, int(current_chapter if current_chapter is not None else row["current_chapter"] or 0))
        if progress_percent is not None:
            pct = max(0.0, min(100.0, round(float(progress_percent), 1)))
        else:
            pct = round((cur_pg / cur_tot) * 100.0, 1) if cur_tot > 0 else 0.0

        conn.execute(
            """
            UPDATE library_books
            SET total_pages = ?, current_page = ?, current_chapter = ?, progress_percent = ?,
                title = COALESCE(?, title),
                author = COALESCE(?, author),
                section = COALESCE(?, section),
                category = COALESCE(?, category),
                series_name = COALESCE(?, series_name),
                last_read_at = ?
            WHERE id = ? AND profile_id = ?
            """,
            (
                cur_tot,
                cur_pg,
                cur_ch,
                pct,
                title.strip()[:220] if title is not None and title.strip() else None,
                author.strip()[:160] if author is not None and author.strip() else None,
                _normalize_library_section(section) if section else None,
                category.strip()[:80] if category is not None and category.strip() else None,
                series_name.strip()[:180] if series_name is not None else None,
                now_iso,
                book_id,
                profile_id,
            ),
        )
        updated = conn.execute("SELECT * FROM library_books WHERE id = ?", (book_id,)).fetchone()
    return dict(updated)


def get_dismissed_library_catalog_ids(profile_id: int) -> set[str]:
    raw = get_app_setting(f"dismissed_lib_catalog:{int(profile_id)}") or "[]"
    try:
        arr = json.loads(raw or "[]")
        if isinstance(arr, list):
            return {str(x).strip() for x in arr if str(x).strip()}
    except Exception:
        pass
    return set()


def add_dismissed_library_catalog_id(profile_id: int, catalog_id: str) -> None:
    cid = str(catalog_id or "").strip()
    if not cid:
        return
    cur = get_dismissed_library_catalog_ids(profile_id)
    cur.add(cid)
    set_app_setting(f"dismissed_lib_catalog:{int(profile_id)}", json.dumps(sorted(cur), ensure_ascii=False))


def clear_dismissed_library_catalog_ids(profile_id: int) -> None:
    set_app_setting(f"dismissed_lib_catalog:{int(profile_id)}", "[]")


def set_library_book_local_path(
    profile_id: int, book_id: int, local_path: str, file_size: int | None = None
) -> None:
    with get_conn() as conn:
        if file_size is not None and int(file_size) > 0:
            conn.execute(
                "UPDATE library_books SET local_path = ?, file_size = ? WHERE id = ? AND profile_id = ?",
                (str(local_path or "").strip(), int(file_size), book_id, profile_id),
            )
        else:
            conn.execute(
                "UPDATE library_books SET local_path = ? WHERE id = ? AND profile_id = ?",
                (str(local_path or "").strip(), book_id, profile_id),
            )


def set_library_book_shared_release(
    profile_id: int,
    book_id: int,
    catalog_id: str,
    remote_url: str,
    cover_url: str = "",
    release_tag: str = "",
) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE library_books
            SET catalog_id = ?, remote_url = ?, cover_url = ?, release_tag = ?, is_shared = 1
            WHERE id = ? AND profile_id = ?
            """,
            (
                str(catalog_id or "").strip()[:64],
                str(remote_url or "").strip()[:1000],
                str(cover_url or "").strip()[:1000],
                str(release_tag or "").strip()[:80],
                book_id,
                profile_id,
            ),
        )


def delete_library_book(profile_id: int, book_id: int) -> bool:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT catalog_id FROM library_books WHERE id = ? AND profile_id = ?",
            (book_id, profile_id),
        ).fetchone()
        if not row:
            return False
        cid = str(row["catalog_id"] or "").strip()
        cur = conn.execute(
            "DELETE FROM library_books WHERE id = ? AND profile_id = ?",
            (book_id, profile_id),
        )
    if cur.rowcount > 0 and cid:
        add_dismissed_library_catalog_id(profile_id, cid)
    return cur.rowcount > 0


def set_library_book_cover_path(profile_id: int, book_id: int, cover_path: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE library_books SET cover_path = ? WHERE id = ? AND profile_id = ?",
            (str(cover_path or "").strip(), book_id, profile_id),
        )


def set_lesson_thumb_path(profile_id: int, lesson_id: int, thumb_path: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE lessons SET thumb_path = ? WHERE id = ? AND profile_id = ?",
            (str(thumb_path or "").strip(), lesson_id, profile_id),
        )


