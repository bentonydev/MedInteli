"""Study Cycle (1h blocks) & Routine Schedule Engine with target content date and post-date review phase."""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import Any

from app import database as db
from app import scheduler

# Default strategic exam weights (1-5) by exam profile/track
_TRACK_SUBJECT_WEIGHTS: dict[str, dict[str, int]] = {
    "enem": {
        "matemática": 5, "natureza": 5, "física": 4, "química": 4, "biologia": 4,
        "linguagens": 4, "português": 4, "interpretação": 4, "redação": 5,
        "história": 3, "geografia": 3, "filosofia": 2, "sociologia": 2,
        "inglês": 2, "espanhol": 2, "literatura": 3, "arte": 2,
    },
    "vestibular": {
        "matemática": 5, "física": 4, "química": 4, "biologia": 4,
        "português": 4, "literatura": 4, "redação": 4, "história": 3,
        "geografia": 3, "inglês": 3, "filosofia": 2, "sociologia": 2,
    },
    "militar": {
        "matemática": 5, "física": 5, "química": 5, "português": 4,
        "inglês": 4, "redação": 3, "história": 3, "geografia": 3,
    },
    "concurso": {
        "português": 5, "direito constitucional": 5, "direito administrativo": 5,
        "raciocínio lógico": 4, "matemática": 4, "informática": 4,
        "direito penal": 4, "contabilidade": 4, "administração": 4,
        "atualidades": 2, "legislação": 4,
    },
}


def _guess_weight_for_subject(subject_name: str, exam_type: str, active_edital: dict[str, Any] | None) -> int:
    norm = db._normalize_text(subject_name)
    # If the user has an active edital and this subject is explicitly in their chosen role, bump weight
    if active_edital:
        sel = [db._normalize_text(s) for s in (active_edital.get("selected_subjects") or [])]
        if any(norm in s or s in norm for s in sel if s):
            if any(k in norm for k in ("direito", "portugues", "matematica", "raciocinio", "especific")):
                return 5
            return 4
    et = (exam_type or "enem").lower()
    table = _TRACK_SUBJECT_WEIGHTS.get(et, _TRACK_SUBJECT_WEIGHTS["enem"])
    for k, w in table.items():
        if db._normalize_text(k) in norm or norm in db._normalize_text(k):
            return w
    return 3


def suggest_cycle_subjects(profile_id: int) -> dict[str, Any]:
    """Builds smart default subject rows from the user's imported courses + edital/exam track."""
    profile = db.get_profile(profile_id) or {}
    courses = db.list_areas(profile_id)
    active_edital = db.get_active_edital(profile_id)
    exam_type = str(profile.get("exam_type") or "enem")
    diff_map = profile.get("subject_difficulties") or {}
    diff_norm = {db._normalize_text(k): int(v) for k, v in diff_map.items() if str(v).isdigit()}

    suggestions: list[dict[str, Any]] = []
    seen_names: set[str] = set()

    for c in courses:
        lessons = db.list_lessons(profile_id, area_id=c["id"])
        rem_sec = 0
        for ls in lessons:
            if not ls.get("completed"):
                dur = int(ls.get("duration_sec") or 0)
                rem_sec += dur if dur > 0 else 45 * 60
        rem_hours = round(max(1.0, rem_sec / 3600.0), 1) if lessons else 10.0
        cname = str(c.get("name") or "Curso").strip()
        norm_c = db._normalize_text(cname)
        seen_names.add(norm_c)
        user_diff = 3
        for dk, dv in diff_norm.items():
            if dk and (dk in norm_c or norm_c in dk):
                user_diff = max(1, min(5, dv))
                break
        suggestions.append(
            {
                "subject_name": cname,
                "course_id": c["id"],
                "course_name": cname,
                "course_hours": rem_hours,
                "remaining_lessons": sum(1 for ls in lessons if not ls.get("completed")),
                "total_lessons": len(lessons),
                "weight": _guess_weight_for_subject(cname, exam_type, active_edital),
                "difficulty": user_diff,
                "is_mastered_deferred": False,
                "is_prioritized": False,
            }
        )

    # Also suggest missing subjects from active edital or exam profile if user has few/no courses yet
    if active_edital and active_edital.get("selected_subjects"):
        extra_subjects = active_edital["selected_subjects"]
    elif not suggestions:
        extra_subjects = scheduler.resolve_exam_subjects(
            exam_type=exam_type,
            exam_tracks=profile.get("exam_tracks") or [exam_type],
            target_exam=profile.get("target_exam") or "",
            goal=profile.get("goal") or "",
        )
    else:
        extra_subjects = []

    for sub in extra_subjects:
        norm_s = db._normalize_text(sub)
        if any(norm_s in sn or sn in norm_s for sn in seen_names if sn):
            continue
        seen_names.add(norm_s)
        suggestions.append(
            {
                "subject_name": sub,
                "course_id": None,
                "course_name": "",
                "course_hours": 15.0,
                "remaining_lessons": 0,
                "total_lessons": 0,
                "weight": _guess_weight_for_subject(sub, exam_type, active_edital),
                "difficulty": diff_norm.get(norm_s, 3),
                "is_mastered_deferred": False,
                "is_prioritized": False,
            }
        )

    return {
        "profile_goal": profile.get("goal") or "",
        "exam_type": exam_type,
        "daily_hours": float(profile.get("daily_hours") or 3.0),
        "weekly_hours": round(float(profile.get("daily_hours") or 3.0) * len(scheduler.parse_study_days(profile.get("study_days"))), 1),
        "exam_date": profile.get("exam_date") or "",
        "active_cycle": db.get_active_study_cycle(profile_id),
        "suggested_subjects": suggestions,
    }


def _allocate_1h_blocks(
    subjects: list[dict[str, Any]],
    total_blocks: int,
    phase: str = "annual",
) -> list[dict[str, Any]]:
    """
    Distributes integer 1h study blocks across subjects using:
    - Exam weight for the target career/role (weight: 1..5)
    - Difficulty / mastery gap (difficulty: 1..5)
    - Course size in remaining hours (course_hours)
    - User prioritization flag (+30% boost)
    In phase='annual', subjects marked `is_mastered_deferred=True` get 0 blocks (saved for year-end review).
    In phase='review', deferred mastered subjects are re-included with balanced/boosted review weight!
    """
    total_blocks = max(1, int(total_blocks))
    active_indices: list[int] = []
    scores: list[float] = []

    max_hours = max([float(s.get("course_hours") or 0.0) for s in subjects] + [1.0])

    for i, s in enumerate(subjects):
        deferred = bool(s.get("is_mastered_deferred"))
        if phase == "annual" and deferred:
            scores.append(0.0)
            continue
        active_indices.append(i)
        w = max(1, min(5, int(s.get("weight") or 3)))
        d = max(1, min(5, int(s.get("difficulty") or 3)))
        hrs = max(0.0, float(s.get("course_hours") or 0.0))
        size_factor = 0.8 + 0.7 * (hrs / max_hours)  # 0.8 .. 1.5
        prio_boost = 1.30 if s.get("is_prioritized") else 1.0

        if phase == "review":
            # Year-end review phase: give strong weight to exam incidence + re-entry boost for deferred subjects
            reentry_boost = 1.15 if deferred else 1.0
            score = (w * 1.45 + d * 0.75) * reentry_boost * prio_boost
        else:
            # Annual study cycle: combines weight (45%), difficulty (30%), course size (25%)
            score = (w * 1.35 + d * 0.95) * size_factor * prio_boost
        scores.append(score)

    if not active_indices:
        # Fallback if user deferred everything: activate all
        active_indices = list(range(len(subjects)))
        scores = [float(max(1, int(s.get("weight") or 3))) for s in subjects]

    sum_scores = sum(scores[i] for i in active_indices) or 1.0
    # Ensure each active subject gets at least 1 block if total_blocks >= len(active_indices)
    allocations = [0] * len(subjects)
    if total_blocks >= len(active_indices):
        for i in active_indices:
            allocations[i] = 1
        remaining = total_blocks - len(active_indices)
    else:
        remaining = total_blocks

    # Proportional allocation via largest-remainder method
    exact_extras = [(i, (scores[i] / sum_scores) * remaining) for i in active_indices]
    for i, val in exact_extras:
        allocations[i] += int(math.floor(val))
    leftover = total_blocks - sum(allocations)
    if leftover > 0:
        ranked = sorted(exact_extras, key=lambda x: (x[1] - math.floor(x[1]), scores[x[0]]), reverse=True)
        for i, _ in ranked[:leftover]:
            allocations[i] += 1

    out: list[dict[str, Any]] = []
    for i, s in enumerate(subjects):
        item = dict(s)
        item["sessions_total"] = allocations[i]
        item["sessions_completed"] = 0
        out.append(item)
    # Sort active subjects by highest sessions_total first (like Studyn cycle cards), deferred at end
    out.sort(key=lambda x: (1 if (phase == "annual" and x.get("is_mastered_deferred")) else 0, -int(x["sessions_total"]), x.get("subject_name", "")))
    return out


def build_study_cycle(profile_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    """Creates or rebuilds the user's 1h-block Study Cycle and optionally generates routine schedule."""
    phase = "review" if str(payload.get("phase") or "annual").lower() == "review" else "annual"
    mode = "rotina" if str(payload.get("mode") or "ciclo").lower() == "rotina" else "ciclo"
    weekly_hours = max(2.0, min(112.0, float(payload.get("weekly_hours") or 20.0)))
    review_weekly_hours = max(2.0, min(112.0, float(payload.get("review_weekly_hours") or max(weekly_hours, 28.0))))
    block_minutes = 60  # Fixed 1h blocks as requested
    effective_hours = review_weekly_hours if phase == "review" else weekly_hours
    total_blocks = max(1, int(round(effective_hours * 60 / block_minutes)))

    raw_subjects = payload.get("subjects") or []
    if not raw_subjects:
        raw_subjects = suggest_cycle_subjects(profile_id)["suggested_subjects"]

    # Enrich course_hours from real imported courses when course_id is provided
    for s in raw_subjects:
        cid = s.get("course_id")
        if cid and not s.get("course_hours"):
            lessons = db.list_lessons(profile_id, area_id=int(cid))
            rem_sec = sum((int(ls.get("duration_sec") or 0) or 45 * 60) for ls in lessons if not ls.get("completed"))
            s["course_hours"] = round(max(1.0, rem_sec / 3600.0), 1) if lessons else 10.0

    allocated = _allocate_1h_blocks(raw_subjects, total_blocks=total_blocks, phase=phase)

    content_end_date = str(payload.get("content_end_date") or "").strip()
    exam_date = str(payload.get("exam_date") or "").strip()
    enable_post_date_review = bool(payload.get("enable_post_date_review", True))
    weekday_hours = payload.get("weekday_hours") or {}

    cycle_meta = {
        "mode": mode,
        "phase": phase,
        "weekly_hours": weekly_hours,
        "block_minutes": block_minutes,
        "content_end_date": content_end_date,
        "exam_date": exam_date,
        "enable_post_date_review": enable_post_date_review,
        "review_weekly_hours": review_weekly_hours,
        "round_number": int(payload.get("round_number") or 1),
        "config": {
            "weekday_hours": weekday_hours,
            "prioritized_course_ids": [int(s["course_id"]) for s in allocated if s.get("course_id") and s.get("is_prioritized")],
            "deferred_subjects": [s["subject_name"] for s in allocated if s.get("is_mastered_deferred")],
        },
    }
    saved_cycle = db.save_study_cycle(profile_id, cycle_meta, allocated)

    # Compute course completion feasibility if content_end_date or weekday_hours were provided
    feasibility = evaluate_routine_feasibility(
        profile_id=profile_id,
        subjects=allocated,
        weekly_hours=weekly_hours,
        weekday_hours=weekday_hours,
        content_end_date=content_end_date,
        exam_date=exam_date,
        review_weekly_hours=review_weekly_hours,
    )

    routine_result = None
    if mode == "rotina" or payload.get("also_generate_routine"):
        routine_result = generate_routine_with_review_phase(
            profile_id=profile_id,
            cycle=saved_cycle,
            weekday_hours=weekday_hours,
            content_end_date=content_end_date,
            exam_date=exam_date,
            enable_post_date_review=enable_post_date_review,
            review_weekly_hours=review_weekly_hours,
            clear_existing=bool(payload.get("clear_existing", True)),
        )

    return {
        "cycle": saved_cycle,
        "feasibility": feasibility,
        "routine": routine_result,
    }


def evaluate_routine_feasibility(
    profile_id: int,
    subjects: list[dict[str, Any]],
    weekly_hours: float,
    weekday_hours: dict[str, Any] | None = None,
    content_end_date: str = "",
    exam_date: str = "",
    review_weekly_hours: float = 28.0,
) -> dict[str, Any]:
    """Checks whether the chosen study days/hours and target date suffice to complete all selected courses."""
    today = datetime.now().date()
    active_course_hours = sum(
        float(s.get("course_hours") or 0.0)
        for s in subjects
        if not s.get("is_mastered_deferred")
    )
    wh_clean: dict[int, float] = {}
    if isinstance(weekday_hours, dict):
        for k, v in weekday_hours.items():
            try:
                day_i = int(k)
                hrs = max(0.0, float(v))
                if 0 <= day_i <= 6 and hrs > 0:
                    wh_clean[day_i] = hrs
            except (TypeError, ValueError):
                continue

    effective_weekly = sum(wh_clean.values()) if wh_clean else float(weekly_hours or 20.0)
    end_dt = None
    if content_end_date:
        try:
            end_dt = date.fromisoformat(content_end_date)
        except ValueError:
            end_dt = None
    exam_dt = None
    if exam_date:
        try:
            exam_dt = date.fromisoformat(exam_date)
        except ValueError:
            exam_dt = None

    if end_dt is None and exam_dt is not None:
        end_dt = exam_dt - timedelta(days=30) if (exam_dt - today).days > 45 else exam_dt

    available_hours = 0.0
    study_days_count = 0
    if end_dt and end_dt >= today:
        cur = today
        while cur <= end_dt:
            wd = cur.weekday()
            if wh_clean:
                if wd in wh_clean:
                    available_hours += wh_clean[wd]
                    study_days_count += 1
            else:
                if wd < 6:
                    available_hours += effective_weekly / 6.0
                    study_days_count += 1
            cur += timedelta(days=1)
    else:
        # Estimate weeks needed at current pace
        weeks_needed = active_course_hours / max(1.0, effective_weekly)
        available_hours = effective_weekly * max(1.0, weeks_needed)
        study_days_count = int(math.ceil(weeks_needed * (len(wh_clean) or 6)))

    sufficient = available_hours >= active_course_hours * 0.98
    deficit_hours = round(max(0.0, active_course_hours - available_hours), 1)
    surplus_hours = round(max(0.0, available_hours - active_course_hours), 1)

    review_days = 0
    if end_dt and exam_dt and exam_dt > end_dt:
        review_days = (exam_dt - end_dt).days

    return {
        "required_course_hours": round(active_course_hours, 1),
        "available_hours_until_target": round(available_hours, 1),
        "effective_weekly_hours": round(effective_weekly, 1),
        "study_days_until_target": study_days_count,
        "sufficient": sufficient,
        "deficit_hours": deficit_hours,
        "surplus_hours": surplus_hours,
        "review_phase_days": review_days,
        "review_weekly_hours": round(review_weekly_hours, 1),
        "message": (
            f"Suficiente! Você tem {round(available_hours, 1)}h disponíveis até a data-alvo para {round(active_course_hours, 1)}h de conteúdo (folga de {surplus_hours}h)."
            if sufficient
            else f"Atenção: faltam cerca de {deficit_hours}h até a data-alvo ({round(available_hours, 1)}h disponíveis para {round(active_course_hours, 1)}h de curso). Aumente a carga semanal, priorize menos cursos ou adie a data-alvo."
        ),
    }


def generate_routine_with_review_phase(
    profile_id: int,
    cycle: dict[str, Any],
    weekday_hours: dict[str, Any] | None = None,
    content_end_date: str = "",
    exam_date: str = "",
    enable_post_date_review: bool = True,
    review_weekly_hours: float = 28.0,
    clear_existing: bool = True,
) -> dict[str, Any]:
    """
    Distributes real pending lessons from selected/prioritized courses across predetermined weekdays
    until `content_end_date`, and after `content_end_date` switches to a pure Review Phase
    (including deferred mastered subjects with higher review hours!).
    """
    today = datetime.now().date()
    wh_clean: dict[int, float] = {}
    if isinstance(weekday_hours, dict):
        for k, v in weekday_hours.items():
            try:
                d_i = int(k)
                hrs = max(0.0, float(v))
                if 0 <= d_i <= 6 and hrs > 0:
                    wh_clean[d_i] = hrs
            except (TypeError, ValueError):
                continue
    if not wh_clean:
        per_day = round(float(cycle.get("weekly_hours") or 20.0) / 6.0, 2)
        wh_clean = {d: per_day for d in range(6)}

    end_dt = today + timedelta(days=90)
    if content_end_date:
        try:
            parsed = date.fromisoformat(content_end_date)
            if parsed >= today:
                end_dt = parsed
        except ValueError:
            pass
    exam_dt = None
    if exam_date:
        try:
            parsed_ex = date.fromisoformat(exam_date)
            if parsed_ex > end_dt:
                exam_dt = parsed_ex
        except ValueError:
            pass

    if clear_existing:
        db.clear_pending_schedule(profile_id)

    subjects = cycle.get("subjects") or []
    active_subjects = [s for s in subjects if not s.get("is_mastered_deferred")]
    deferred_subjects = [s for s in subjects if s.get("is_mastered_deferred")]

    # Build round-robin lesson queues per active course (prioritized courses first)
    ordered_active = sorted(
        active_subjects,
        key=lambda s: (0 if s.get("is_prioritized") else 1, -int(s.get("sessions_total") or 1)),
    )
    lesson_queues: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    for sub in ordered_active:
        cid = sub.get("course_id")
        if cid:
            pending = [ls for ls in db.list_lessons(profile_id, area_id=int(cid)) if not ls.get("completed")]
            if pending:
                lesson_queues.append((sub, pending))

    created_content = 0
    created_review = 0

    existing_areas = db.list_areas(profile_id)
    area_by_norm = {db._normalize_text(a["name"]): int(a["id"]) for a in existing_areas}
    fallback_area_id = int(existing_areas[0]["id"]) if existing_areas else None

    def _resolve_area_id(sub: dict[str, Any]) -> int:
        nonlocal fallback_area_id
        if sub.get("course_id"):
            return int(sub["course_id"])
        norm = db._normalize_text(sub.get("subject_name") or "")
        if norm in area_by_norm:
            return area_by_norm[norm]
        if fallback_area_id is not None:
            return fallback_area_id
        created = db.create_area(profile_id, {"name": sub.get("subject_name") or "Estudo Geral"})
        aid = int(created["id"])
        area_by_norm[norm] = aid
        fallback_area_id = aid
        return aid

    # Phase 1: Distribute course lessons (or subject study blocks) until content_end_date (cap at 180 days for speed)
    cur = today
    max_content_dt = min(end_dt, today + timedelta(days=180))
    q_idx = 0
    subj_cycle_idx = 0

    while cur <= max_content_dt:
        wd = cur.weekday()
        day_hrs = wh_clean.get(wd, 0.0)
        if day_hrs > 0:
            day_mins_left = int(round(day_hrs * 60))
            while day_mins_left >= 30:
                scheduled_one = False
                if lesson_queues:
                    # Pick next available course lesson in round-robin order
                    for _ in range(len(lesson_queues)):
                        sub, q_list = lesson_queues[q_idx % len(lesson_queues)]
                        q_idx += 1
                        if q_list:
                            ls = q_list.pop(0)
                            dur_min = max(30, min(120, int((ls.get("duration_sec") or 2700) / 60)))
                            db.create_schedule_item(
                                profile_id,
                                {
                                    "area_id": int(ls["area_id"]),
                                    "lesson_id": ls["id"],
                                    "title": f"{sub['subject_name']} — {ls['title']}",
                                    "scheduled_date": cur.isoformat(),
                                    "planned_minutes": dur_min,
                                    "item_type": "aula",
                                    "status": "pendente",
                                    "notes": "Rotina Geral • Aula do curso prioritário" if sub.get("is_prioritized") else "Rotina Geral • Conteúdo até data-alvo",
                                },
                            )
                            created_content += 1
                            day_mins_left -= dur_min
                            scheduled_one = True
                            break
                    # Remove exhausted queues
                    lesson_queues = [(s, ql) for s, ql in lesson_queues if ql]
                elif ordered_active:
                    # No pending lessons left -> schedule 60-min practice/consolidation blocks up to 30 days
                    if (cur - today).days <= 30:
                        sub = ordered_active[subj_cycle_idx % len(ordered_active)]
                        subj_cycle_idx += 1
                        db.create_schedule_item(
                            profile_id,
                            {
                                "area_id": _resolve_area_id(sub),
                                "lesson_id": None,
                                "title": f"Estudo & Questões — {sub['subject_name']}",
                                "scheduled_date": cur.isoformat(),
                                "planned_minutes": 60,
                                "item_type": "questoes",
                                "status": "pendente",
                                "notes": "Rotina Geral • Bloco de 1h",
                            },
                        )
                        created_content += 1
                        day_mins_left -= 60
                        scheduled_one = True
                if not scheduled_one:
                    break
        cur += timedelta(days=1)

    # Phase 2: Post-target-date PURE REVIEW PHASE (includes deferred mastered subjects + boosted weekly hours!)
    if enable_post_date_review:
        rev_start = end_dt + timedelta(days=1)
        rev_end = min(exam_dt, rev_start + timedelta(days=60)) if exam_dt else (rev_start + timedelta(days=30))
        all_review_subjects = ordered_active + deferred_subjects
        if all_review_subjects:
            rev_days_per_week = max(1, len(wh_clean))
            rev_day_mins = int(round((float(review_weekly_hours or 28.0) / rev_days_per_week) * 60))
            rev_cur = rev_start
            r_idx = 0
            while rev_cur <= rev_end:
                if rev_cur.weekday() in wh_clean:
                    mins_left = max(60, rev_day_mins)
                    while mins_left >= 60:
                        sub = all_review_subjects[r_idx % len(all_review_subjects)]
                        r_idx += 1
                        tag = "Revisão Final (Matéria Dominada Reativada)" if sub.get("is_mastered_deferred") else "Revisão Final & Questões"
                        db.create_schedule_item(
                            profile_id,
                            {
                                "area_id": _resolve_area_id(sub),
                                "lesson_id": None,
                                "title": f"Revisão — {sub['subject_name']}",
                                "scheduled_date": rev_cur.isoformat(),
                                "planned_minutes": 60,
                                "item_type": "revisao",
                                "status": "pendente",
                                "notes": f"Fase Pós-Data • {tag}",
                            },
                        )
                        created_review += 1
                        mins_left -= 60
                rev_cur += timedelta(days=1)

    return {
        "created_content_items": created_content,
        "created_review_items": created_review,
        "content_end_date": end_dt.isoformat(),
        "review_phase_enabled": enable_post_date_review,
        "deferred_rejoined_count": len(deferred_subjects),
    }
