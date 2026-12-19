"""SQLite database layer with strict per-profile isolation and persistent Telegram progress memory."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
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
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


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
            """
        )
        _ensure_column(conn, "simulados", "is_diagnostic", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "simulados", "exam_color", "TEXT NOT NULL DEFAULT 'Única'")
        _ensure_column(conn, "simulado_attempts", "exam_color", "TEXT NOT NULL DEFAULT 'Única'")
        _ensure_column(conn, "simulado_attempts", "corrected", "INTEGER NOT NULL DEFAULT 0")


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
    valid = {"enem", "vestibular", "militar"}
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


def _extract_lesson_number(text: str) -> int | None:
    norm = _normalize_text(text)
    m = re.search(r"\b(?:aula|episodio|ep|licao|cap|capitulo)\s*0*(\d+)\b", norm)
    if m:
        return int(m.group(1))
    m2 = re.match(r"^0*(\d+)\b", norm)
    if m2:
        return int(m2.group(1))
    return None


def _meaningful_tokens(text: str) -> set[str]:
    norm = _normalize_text(text)
    return {t for t in norm.split() if len(t) > 1 and t not in _STOP_WORDS and not t.isdigit()}


def compute_media_match_score(title_a: str, title_b: str) -> float:
    """Returns similarity score in [0.0, 1.0] for pairing a video lesson with its companion PDF."""
    norm_a = _normalize_text(title_a)
    norm_b = _normalize_text(title_b)
    if not norm_a or not norm_b:
        return 0.0
    if norm_a == norm_b:
        return 1.0

    num_a = _extract_lesson_number(title_a)
    num_b = _extract_lesson_number(title_b)
    tokens_a = _meaningful_tokens(title_a)
    tokens_b = _meaningful_tokens(title_b)
    overlap = 0.0
    if tokens_a and tokens_b:
        overlap = len(tokens_a & tokens_b) / min(len(tokens_a), len(tokens_b))

    if num_a is not None and num_b is not None:
        if num_a != num_b:
            return 0.0
        # Same explicit lesson number (e.g. "AULA 2 - COMO LER..." vs "AULA 2_ COMO LER...pdf")
        return 0.85 + (0.15 * overlap)

    ratio = SequenceMatcher(None, norm_a, norm_b).ratio()
    if overlap >= 0.65 and len(tokens_a & tokens_b) >= 2:
        return max(0.80, 0.70 + 0.30 * overlap)
    if ratio >= 0.78:
        return ratio
    return 0.0


def _natural_lesson_sort_key(lesson: dict[str, Any]) -> tuple[int, int, int]:
    norm = _normalize_text(lesson.get("title", ""))
    num = _extract_lesson_number(lesson.get("title", ""))
    if num is not None:
        return (1, num, int(lesson.get("id", 0)))
    if any(k in norm for k in ("inaugural", "apresentacao", "boas vindas", "introducao geral")):
        return (0, 0, int(lesson.get("id", 0)))
    return (2, int(lesson.get("position", 0)), int(lesson.get("id", 0)))


def auto_pair_course_pdfs(profile_id: int, course_id: int, reorder_naturally: bool = True) -> dict[str, Any]:
    """
    Finds standalone PDF lessons in a course and pairs them into their matching video lessons,
    preserving PDF title & progress, and optionally sorts lessons in natural Aula 1..N order.
    """
    lessons = list_lessons(profile_id, area_id=course_id)
    video_only = [l for l in lessons if l.get("video_source") and not l.get("pdf_source")]
    pdf_only = [l for l in lessons if l.get("pdf_source") and not l.get("video_source")]

    paired_pairs: list[dict[str, Any]] = []
    used_videos: set[int] = set()

    for pdf_l in pdf_only:
        best_vid = None
        best_score = 0.0
        for vid_l in video_only:
            if vid_l["id"] in used_videos:
                continue
            # Prefer matching inside the same module when modules are used
            if pdf_l.get("module_id") and vid_l.get("module_id") and pdf_l["module_id"] != vid_l["module_id"]:
                continue
            score = compute_media_match_score(vid_l["title"], pdf_l["title"])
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
        remaining.sort(key=_natural_lesson_sort_key)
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
            for cand in candidate_lessons:
                if cand.get("module_id") != module_id:
                    continue
                if media_kind == "pdf" and cand.get("pdf_source"):
                    continue
                if media_kind == "video" and cand.get("video_source"):
                    continue
                score = max(
                    compute_media_match_score(cand.get("title", ""), title),
                    compute_media_match_score(cand.get("title", ""), raw_filename),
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
    lesson_due_now = sum(1 for i in pending if i["due_date"] <= today_str)
    flashcards = list_flashcards(profile_id)
    flashcards_due = sum(1 for f in flashcards if f["due_date"] <= today_str)

    summary = {
        "today": today_str,
        "due_now": lesson_due_now + sim_errors_due + flashcards_due,
        "lesson_due_now": lesson_due_now,
        "overdue": sum(1 for i in pending if i["due_date"] < today_str),
        "due_today": sum(1 for i in pending if i["due_date"] == today_str),
        "upcoming": sum(1 for i in pending if i["due_date"] > today_str),
        "completed": sum(1 for i in items if i["status"] == "concluida"),
        "by_stage": {
            s: sum(1 for i in pending if i["stage"] == s) for s, _o, _d, _l in EBBINGHAUS_STAGES
        },
        "simulado_errors_total": len(sim_errors_pending),
        "simulado_errors_due": sim_errors_due,
        "simulado_errors_completed": sum(1 for e in sim_errors if e["status"] == "concluida"),
        "flashcards_total": len(flashcards),
        "flashcards_due": flashcards_due,
    }
    return {"summary": summary, "items": items, "simulado_errors": sim_errors, "flashcards": flashcards}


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
    profile_id: int, categories: list[str] | None = None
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
            WHERE s.profile_id = ?
    """
    params: list[Any] = [profile_id]
    if categories:
        placeholders = ",".join("?" for _ in categories)
        query += f" AND s.exam_category IN ({placeholders})"
        params.extend(categories)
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
    exam_type = data.get("exam_type", "ENEM — Dia 1 (Ling. + Hum. + Redação)").strip()
    exam_category = data.get("exam_category", "enem").strip().lower()
    duration_min = max(10, int(data.get("duration_minutes", 300)))
    total_q = max(1, int(data.get("total_questions", 90)))
    exam_color = (data.get("exam_color") or "Única").strip() or "Única"
    answer_key = data.get("answer_key") or {}

    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO simulados (
                profile_id, title, exam_type, exam_category, total_questions, duration_minutes,
                pdf_source, pdf_chat_id, pdf_message_id, pdf_path, pdf_size, answer_key_json,
                is_diagnostic, exam_color, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                utc_now(),
            ),
        )
        sim_id = int(cur.lastrowid)

    # Remember preferred exam time for this exam type
    upsert_exam_time_memory(
        profile_id=profile_id,
        exam_type=exam_type,
        exam_category=exam_category,
        preferred_minutes=duration_min,
        default_questions=total_q,
    )
    return get_simulado(profile_id, sim_id, include_answer_key=False)  # type: ignore[return-value]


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
    profile_id: int, simulado_id: int, force_new: bool = False
) -> dict[str, Any]:
    sim = get_simulado(profile_id, simulado_id)
    if not sim:
        raise ValueError("Simulado não encontrado.")
    with get_conn() as conn:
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
        # Only increment elapsed average once when transitioning to finalizado or updating accuracy
        was_finished = current["status"] == "finalizado"
        upsert_exam_time_memory(
            profile_id=profile_id,
            exam_type=sim["exam_type"],
            exam_category=sim["exam_category"],
            preferred_minutes=sim["duration_minutes"],
            default_questions=sim["total_questions"],
            elapsed_seconds=None if was_finished else elapsed,
            accuracy_pct=acc,
        )
    return result


def list_simulado_attempts(
    profile_id: int, simulado_id: int | None = None, categories: list[str] | None = None
) -> list[dict[str, Any]]:
    query = """
        SELECT a.*, s.title AS simulado_title, s.total_questions, s.exam_category
        FROM simulado_attempts a
        JOIN simulados s ON s.id = a.simulado_id
        WHERE a.profile_id = ?
    """
    params: list[Any] = [profile_id]
    if simulado_id is not None:
        query += " AND a.simulado_id = ?"
        params.append(simulado_id)
    if categories:
        placeholders = ",".join("?" for _ in categories)
        query += f" AND s.exam_category IN ({placeholders})"
        params.extend(categories)
    query += " ORDER BY a.id DESC LIMIT 30"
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
                source_type, source_label, ease_factor, interval_days,
                repetitions, due_date, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 2.5, 0, 0, ?, ?)
            """,
            (
                profile_id,
                int(course_id) if course_id else None,
                int(lesson_id) if lesson_id else None,
                str(data["front"]).strip(),
                str(data["back"]).strip(),
                str(data.get("hint") or "").strip(),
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
    allowed = {"front", "back", "hint", "due_date"}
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
        SELECT e.*, s.title AS simulado_title, s.exam_type, s.exam_category, a.exam_color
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
                source_type, source_label, ease_factor, interval_days,
                repetitions, due_date, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 2.5, 0, 0, ?, ?)
            """,
            (
                profile_id,
                int(course_id) if course_id else None,
                int(lesson_id) if lesson_id else None,
                str(data["front"]).strip(),
                str(data["back"]).strip(),
                str(data.get("hint") or "").strip(),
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
    allowed = {"front", "back", "hint", "due_date"}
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

