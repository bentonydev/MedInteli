"""FastAPI local server for Legacy."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app import agent_service
from app import course_organizer
from app import database as db
from app import cycle_engine
from app import edital_service
from app import flashcards_service
from app import jira_service
from app import library_service
from app import material_renderer
from app import questions_bank
from app import scheduler
from app import schemas
try:
    from app import telegram_questions_importer  # type: ignore
except ImportError:
    telegram_questions_importer = None  # type: ignore
try:
    from app import telegram_library_importer  # type: ignore
except ImportError:
    telegram_library_importer = None  # type: ignore
try:
    from app import library_release_publisher  # type: ignore
except ImportError:
    library_release_publisher = None  # type: ignore
from app.telegram_service import (
    guess_mime,
    parse_range_header,
    stream_local_file_range,
    telegram_manager,
)

BASE_DIR = Path(__file__).resolve().parent.parent
OWNER_QUESTION_ADMIN_FILE = BASE_DIR / "owner_question_admin.local.json"
load_dotenv(BASE_DIR / ".env")


def _is_owner_question_admin() -> bool:
    """True only on the creator's PC (gitignored local owner config)."""
    return OWNER_QUESTION_ADMIN_FILE.exists() or jira_service.is_owner_admin_enabled()


def _require_owner_question_admin() -> None:
    if not _is_owner_question_admin():
        raise HTTPException(
            status_code=403,
            detail="Apenas o administrador local pode adicionar ou importar questões no Banco.",
        )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    questions_bank.ensure_seed_questions()
    # Pre-classified Parquet loads ALL 50,000+ bundled questions in ~2 seconds right on boot!
    await questions_bank.maybe_autoload_bundled_archive()
    yield
    await telegram_manager.shutdown()


app = FastAPI(title="Legacy", version="2.0.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


def _require_profile(profile_id: int) -> dict[str, Any]:
    profile = db.get_profile(profile_id)
    if not profile:
        raise HTTPException(status_code=404, detail="Perfil não encontrado.")
    return profile


# ---------------------------------------------------------------------------
# SPA Entry
# ---------------------------------------------------------------------------


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(BASE_DIR / "templates" / "index.html")


@app.get("/api/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", "time": datetime.now().isoformat()}


@app.get("/api/system/memory")
async def api_system_memory() -> dict[str, Any]:
    return material_renderer.get_process_memory_stats()


@app.post("/api/system/cleanup-ram")
async def api_cleanup_ram() -> dict[str, Any]:
    cleared = material_renderer.clear_memory_cache()
    stats = material_renderer.get_process_memory_stats()
    return {**cleared, **stats}


_UPDATE_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}
_UPDATE_CACHE_TTL_SEC = 1800.0


def _parse_semver(ver: str) -> tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", str(ver or "0"))]
    return tuple(nums) if nums else (0,)


def _read_local_version() -> dict[str, Any]:
    vf = BASE_DIR / "version.json"
    default = {
        "version": "1.5.0",
        "released_at": "2026-12-21",
        "repo": "bentonydev/MedInteli",
        "branch": "main",
        "highlights": [],
    }
    if not vf.is_file():
        return default
    try:
        parsed = json.loads(vf.read_text(encoding="utf-8"))
        if isinstance(parsed, dict):
            return {**default, **parsed}
    except Exception:
        pass
    return default


@app.get("/api/system/updates")
async def api_check_updates(force: bool = Query(default=False)) -> dict[str, Any]:
    local = _read_local_version()
    now = time.monotonic()
    if (
        not force
        and _UPDATE_CACHE["data"] is not None
        and (now - float(_UPDATE_CACHE["ts"])) < _UPDATE_CACHE_TTL_SEC
    ):
        cached = dict(_UPDATE_CACHE["data"])
        cached["current_version"] = local["version"]
        cached["local_highlights"] = local.get("highlights") or []
        return cached

    repo = str(local.get("repo") or "bentonydev/MedInteli").strip()
    branch = str(local.get("branch") or "main").strip()
    raw_url = f"https://raw.githubusercontent.com/{repo}/{branch}/version.json"

    remote: dict[str, Any] | None = None
    checked_online = False
    check_error = ""

    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=6.0) as client:
            resp = await client.get(raw_url, headers={"User-Agent": "Legacy-Updater/2.0"})
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, dict) and data.get("version"):
                    remote = data
                    checked_online = True
            else:
                # Fallback to GitHub Releases API if version.json isn't pushed yet
                rel_resp = await client.get(
                    f"https://api.github.com/repos/{repo}/releases/latest",
                    headers={"User-Agent": "Legacy-Updater/2.0"},
                )
                if rel_resp.status_code == 200:
                    rel = rel_resp.json()
                    tag = str(rel.get("tag_name") or "").lstrip("vV")
                    if tag:
                        body_lines = [
                            ln.lstrip("-*• ").strip()
                            for ln in str(rel.get("body") or "").splitlines()
                            if ln.strip()
                        ]
                        remote = {
                            "version": tag,
                            "released_at": str(rel.get("published_at") or "")[:10],
                            "highlights": body_lines[:8],
                        }
                        checked_online = True
    except Exception as exc:
        check_error = type(exc).__name__

    current_ver = str(local.get("version") or "1.5.0")
    latest_ver = str((remote or {}).get("version") or current_ver)
    update_available = _parse_semver(latest_ver) > _parse_semver(current_ver)
    min_req_ver = str((remote or {}).get("min_required_version") or "").strip()
    below_min = bool(min_req_ver and _parse_semver(current_ver) < _parse_semver(min_req_ver))
    mandatory_flag = bool((remote or {}).get("mandatory", False))
    mandatory_update = bool(update_available and (mandatory_flag or below_min))

    result = {
        "current_version": current_ver,
        "latest_version": latest_ver,
        "update_available": update_available,
        "mandatory_update": mandatory_update,
        "min_required_version": min_req_ver,
        "released_at": (remote or local).get("released_at", ""),
        "local_highlights": local.get("highlights") or [],
        "remote_highlights": (remote or {}).get("highlights") or local.get("highlights") or [],
        "question_bank_total": int(local.get("question_bank_total") or db.count_questions()),
        "remote_question_bank_total": int((remote or {}).get("question_bank_total") or local.get("question_bank_total") or 0),
        "repo": repo,
        "branch": branch,
        "repo_url": f"https://github.com/{repo}",
        "is_git_repo": (BASE_DIR / ".git").exists(),
        "checked_online": checked_online,
        "check_error": check_error,
    }
    _UPDATE_CACHE["ts"] = now
    _UPDATE_CACHE["data"] = result
    return result


_FEEDBACK_CATEGORY_LABELS: dict[str, str] = {
    "melhoria": "Sugestão de Melhoria",
    "experiencia": "Experiência Geral",
    "funcionalidade": "Nova Funcionalidade",
    "bug": "Problema / Bug",
    "design": "Design & Usabilidade",
}


def _build_feedback_report(item: dict[str, Any], repo: str) -> tuple[str, str]:
    cat_key = str(item.get("category") or "melhoria")
    cat_label = _FEEDBACK_CATEGORY_LABELS.get(cat_key, cat_key)
    rating = int(item.get("rating") or 5)
    nps = item.get("nps_score")
    ver = item.get("app_version") or "2.0.0"
    areas = item.get("used_areas") or []

    lines = [
        f"## Feedback Legacy v{ver} — {cat_label}",
        "",
        f"- **Avaliação Geral:** {rating}/5",
    ]
    if nps is not None:
        lines.append(f"- **Recomendação (0–10):** {nps}/10")
    if areas:
        lines.append(f"- **Áreas mais usadas:** {', '.join(areas)}")
    if item.get("profile_name"):
        lines.append(f"- **Estudante:** {item['profile_name']}")
    if item.get("contact"):
        lines.append(f"- **Contato (opcional):** {item['contact']}")
    lines.append("")
    if item.get("what_liked"):
        lines.extend(["### O que está funcionando bem", item["what_liked"], ""])
    if item.get("improvements"):
        lines.extend(["### Sugestões de melhoria", item["improvements"], ""])
    if item.get("bug_notes"):
        lines.extend(["### Problemas ou bugs encontrados", item["bug_notes"], ""])

    markdown_report = "\n".join(lines).strip()
    issue_title = f"[Feedback v{ver}] {cat_label} ({rating}/5)"
    q_title = quote(issue_title, safe="")
    q_body = quote(markdown_report, safe="")
    gh_url = f"https://github.com/{repo}/issues/new?title={q_title}&body={q_body}"
    return markdown_report, gh_url


def _require_owner_admin() -> None:
    if not jira_service.is_owner_admin_enabled():
        raise HTTPException(
            status_code=403,
            detail="Integrações Jira e exportação de respostas são restritas ao ambiente local do administrador.",
        )


@app.get("/api/system/feedback")
async def api_list_feedback(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
    local = _read_local_version()
    repo = str(local.get("repo") or "bentonydev/MedInteli").strip()
    is_owner = jira_service.is_owner_admin_enabled()
    integ = jira_service.get_public_config() if is_owner else None
    items = db.list_app_feedback(limit=limit)
    for it in items:
        md, gh_url = _build_feedback_report(it, repo)
        it["markdown_report"] = md
        it["github_issue_url"] = gh_url
        if not is_owner:
            # Do not expose private Jira project URLs/errors to regular users
            it["jira_issue_key"] = ""
            it["jira_issue_url"] = ""
            it["jira_status"] = ""
            it["jira_error"] = ""
    return {
        "items": items,
        "count": len(items),
        "current_version": str(local.get("version") or "2.0.0"),
        "repo_url": f"https://github.com/{repo}",
        "has_webhook": bool(jira_service.get_raw_config().get("feedback_webhook_url")),
        "is_owner": is_owner,
        "integrations": integ,
    }


@app.get("/api/system/feedback/integrations")
async def api_get_feedback_integrations() -> dict[str, Any]:
    _require_owner_admin()
    return jira_service.get_public_config()


@app.put("/api/system/feedback/integrations")
async def api_save_feedback_integrations(payload: schemas.FeedbackIntegrationsUpdate) -> dict[str, Any]:
    _require_owner_admin()
    return jira_service.save_config(payload.model_dump(exclude_unset=True))


@app.post("/api/system/feedback/integrations/test-jira")
async def api_test_jira_integration() -> dict[str, Any]:
    _require_owner_admin()
    return await jira_service.test_jira_connection()


@app.get("/api/system/feedback/export")
async def api_export_feedback(format: str = Query(default="csv")) -> Response:
    _require_owner_admin()
    items = db.list_app_feedback(limit=200)
    fmt = format.strip().lower()
    if fmt == "json":
        content = json.dumps(items, ensure_ascii=False, indent=2)
        return Response(
            content=content.encode("utf-8"),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="legacy_feedback_respostas.json"'},
        )
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(
        [
            "ID",
            "Data",
            "Versão",
            "Estudante",
            "Nota (1-5)",
            "NPS (0-10)",
            "Categoria",
            "Áreas Usadas",
            "Pontos Positivos",
            "Melhorias Sugeridas",
            "Bugs",
            "Contato",
            "Jira Issue",
            "Jira Status",
            "Enviado Destino",
        ]
    )
    for it in items:
        cat_lbl = _FEEDBACK_CATEGORY_LABELS.get(it.get("category", ""), it.get("category", ""))
        writer.writerow(
            [
                it.get("id", ""),
                it.get("created_at", ""),
                it.get("app_version", ""),
                it.get("profile_name", ""),
                it.get("rating", ""),
                "" if it.get("nps_score") is None else it.get("nps_score"),
                cat_lbl,
                ", ".join(it.get("used_areas") or []),
                it.get("what_liked", ""),
                it.get("improvements", ""),
                it.get("bug_notes", ""),
                it.get("contact", ""),
                it.get("jira_issue_key", ""),
                it.get("jira_status", ""),
                "Sim" if it.get("forwarded_remote") else "Não",
            ]
        )
    csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="legacy_feedback_respostas.csv"'},
    )


@app.post("/api/system/feedback", status_code=201)
async def api_submit_feedback(payload: schemas.AppFeedbackCreate) -> dict[str, Any]:
    local = _read_local_version()
    repo = str(local.get("repo") or "bentonydev/MedInteli").strip()
    app_ver = str(local.get("version") or "2.0.0")
    data = payload.model_dump()
    data["app_version"] = app_ver

    if data.get("profile_id") and not data.get("profile_name"):
        prof = db.get_profile(int(data["profile_id"]))
        if prof:
            data["profile_name"] = prof["name"]

    forwarded_remote = await jira_service.forward_to_response_destination(data)

    data["forwarded_remote"] = forwarded_remote
    data["jira_issue_key"] = ""
    data["jira_issue_url"] = ""
    data["jira_status"] = ""
    data["jira_error"] = ""

    saved = db.create_app_feedback(data)
    md, gh_url = _build_feedback_report(saved, repo)
    saved["markdown_report"] = md
    saved["github_issue_url"] = gh_url
    is_owner = jira_service.is_owner_admin_enabled()
    return {
        "item": saved,
        "markdown_report": md,
        "github_issue_url": gh_url,
        "forwarded_remote": forwarded_remote,
        "is_owner": is_owner,
    }


@app.post("/api/system/feedback/{feedback_id}/send-jira")
async def api_send_feedback_to_jira(feedback_id: int) -> dict[str, Any]:
    _require_owner_admin()
    item = db.get_app_feedback(feedback_id)
    if not item:
        raise HTTPException(status_code=404, detail="Feedback não encontrado.")
    jira_res = await jira_service.send_feedback_to_jira(item, force=True)
    updated = db.update_app_feedback_jira(
        feedback_id,
        jira_issue_key=jira_res.get("issue_key", ""),
        jira_issue_url=jira_res.get("issue_url", ""),
        jira_status=jira_res.get("status", ""),
        jira_error=jira_res.get("error", ""),
    )
    local = _read_local_version()
    repo = str(local.get("repo") or "bentonydev/MedInteli").strip()
    if updated:
        md, gh_url = _build_feedback_report(updated, repo)
        updated["markdown_report"] = md
        updated["github_issue_url"] = gh_url
    return {"item": updated, "jira": jira_res}


@app.delete("/api/system/feedback/{feedback_id}")
async def api_delete_feedback(feedback_id: int) -> dict[str, Any]:
    if not db.delete_app_feedback(feedback_id):
        raise HTTPException(status_code=404, detail="Feedback não encontrado.")
    return {"deleted": True}


@app.get("/api/tracks")
async def api_tracks() -> dict[str, Any]:
    return {
        "tracks": scheduler.TRACK_CATALOG,
        "exam_subjects": scheduler.EXAM_SPECIFIC_SUBJECTS,
        "realities": scheduler.STUDY_REALITY_LABELS,
        "blockers": scheduler.BLOCKER_STRATEGIES,
    }


# ---------------------------------------------------------------------------
# Profiles & Dashboard
# ---------------------------------------------------------------------------


@app.get("/api/profiles")
async def api_list_profiles() -> list[dict[str, Any]]:
    return db.list_profiles()


@app.post("/api/profiles", status_code=201)
async def api_create_profile(payload: schemas.ProfileCreate) -> dict[str, Any]:
    return db.create_profile(payload.model_dump())


@app.get("/api/profiles/{profile_id}")
async def api_get_profile(profile_id: int) -> dict[str, Any]:
    return _require_profile(profile_id)


@app.patch("/api/profiles/{profile_id}")
async def api_update_profile(profile_id: int, payload: schemas.ProfileUpdate) -> dict[str, Any]:
    _require_profile(profile_id)
    updated = db.update_profile(profile_id, payload.model_dump(exclude_unset=True))
    if not updated:
        raise HTTPException(status_code=404, detail="Perfil não encontrado.")
    return updated


@app.delete("/api/profiles/{profile_id}")
async def api_delete_profile(profile_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    await telegram_manager.disconnect_profile(profile_id, logout=True)
    db.delete_profile(profile_id)
    return {"deleted": True}


@app.post("/api/profiles/{profile_id}/seed-demo")
async def api_seed_demo(profile_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    return db.seed_demo_data(profile_id)


@app.get("/api/profiles/{profile_id}/editais")
async def api_list_editais(profile_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    items = db.list_profile_editais(profile_id)
    active = next((e for e in items if e.get("is_active")), None)
    return {"items": items, "active": active}


@app.post("/api/profiles/{profile_id}/editais/analyze", status_code=201)
async def api_analyze_edital(profile_id: int, payload: schemas.EditalAnalyzeRequest) -> dict[str, Any]:
    _require_profile(profile_id)
    text = (payload.raw_text or "").strip()
    source_name = payload.file_name.strip() or "Texto colado"

    if not text and payload.file_base64:
        try:
            raw_bytes = edital_service.decode_base64_file(payload.file_base64)
            text = edital_service.extract_text_from_file_bytes(raw_bytes, payload.file_name or "edital.txt")
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    elif not text and payload.url:
        try:
            text, source_name = await edital_service.extract_text_from_url(payload.url)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    if len(text.strip()) < 20:
        raise HTTPException(
            status_code=400,
            detail="Envie um arquivo (PDF, DOCX ou TXT), informe a URL ou cole o texto do edital com as vagas e matérias.",
        )

    parsed = edital_service.parse_edital_text(text, explicit_title=payload.title)
    parsed["source_name"] = source_name
    saved = db.save_profile_edital(profile_id, parsed)
    return {"edital": saved}


@app.patch("/api/profiles/{profile_id}/editais/{edital_id}/select-role")
async def api_select_edital_role(
    profile_id: int, edital_id: int, payload: schemas.EditalSelectRoleRequest
) -> dict[str, Any]:
    profile = _require_profile(profile_id)
    updated = db.select_edital_role(
        profile_id,
        edital_id,
        payload.role_name,
        custom_subjects=payload.custom_subjects,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Edital não encontrado.")

    # Align profile tracks, target_exam & target_segment to the chosen concurso role
    cats = list(profile.get("exam_categories") or [])
    if "concurso" not in cats:
        cats.append("concurso")
    db.update_profile(
        profile_id,
        {
            "exam_categories": cats,
            "exam_category": "concurso",
            "target_exam": updated["title"][:100],
            "target_segment": updated["selected_role"][:100],
        },
    )

    created_courses: list[dict[str, Any]] = []
    if payload.create_courses and updated.get("selected_subjects"):
        existing = {db._normalize_text(c["name"]) for c in db.list_areas(profile_id)}
        palette = ["#10b981", "#3b82f6", "#8b5cf6", "#f59e0b", "#ec4899", "#06b6d4", "#84cc16", "#f97316"]
        for idx, subj in enumerate(updated["selected_subjects"]):
            if db._normalize_text(subj) not in existing:
                c = db.create_area(
                    profile_id,
                    {
                        "name": subj,
                        "description": f"{updated['title']} • Vaga: {updated['selected_role']}",
                        "color": palette[idx % len(palette)],
                        "priority": 3 if subj in (updated.get("selected_subjects") or [])[:4] else 2,
                        "weekly_goal_min": 180,
                    },
                )
                created_courses.append(c)
                existing.add(db._normalize_text(subj))

    return {
        "edital": updated,
        "profile": db.get_profile(profile_id),
        "created_courses": created_courses,
    }


@app.delete("/api/profiles/{profile_id}/editais/{edital_id}")
async def api_delete_edital(profile_id: int, edital_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    if not db.delete_profile_edital(profile_id, edital_id):
        raise HTTPException(status_code=404, detail="Edital não encontrado.")
    return {"deleted": True}


@app.get("/api/profiles/{profile_id}/dashboard")
async def api_dashboard(profile_id: int) -> dict[str, Any]:
    profile = _require_profile(profile_id)
    today = datetime.now().date().isoformat()
    courses = db.list_areas(profile_id)
    all_schedule = db.list_schedule(profile_id)
    today_items = [i for i in all_schedule if i["scheduled_date"] == today]
    overdue_items = [
        i
        for i in all_schedule
        if i["scheduled_date"] < today and i["status"] in ("pendente", "em_andamento")
    ]
    upcoming_items = [
        i
        for i in all_schedule
        if i["scheduled_date"] > today and i["status"] in ("pendente", "em_andamento")
    ][:8]

    lessons = db.list_lessons(profile_id)
    recent_lessons = sorted(
        [l for l in lessons if l.get("last_studied_at")],
        key=lambda l: l["last_studied_at"],
        reverse=True,
    )[:4]

    total_lessons = len(lessons)
    completed_lessons = sum(1 for l in lessons if l["completed"])
    tg_refs = db.list_imported_telegram_refs(profile_id)
    reviews_data = db.list_spaced_reviews(profile_id)
    viability = scheduler.analyze_schedule_viability(profile_id)
    xp_summary = db.record_daily_access_xp(profile_id)

    return {
        "profile": profile,
        "today": today,
        "stats": {
            "courses_count": len(courses),
            "areas_count": len(courses),
            "telegram_courses_count": sum(1 for c in courses if c.get("telegram_chat_id")),
            "saved_progress_count": len(tg_refs["progress_memory"]),
            "total_lessons": total_lessons,
            "completed_lessons": completed_lessons,
            "today_total": len(today_items),
            "today_completed": sum(1 for i in today_items if i["status"] == "concluida"),
            "today_minutes": sum(int(i["planned_minutes"]) for i in today_items),
            "overdue_count": len(overdue_items),
            "reviews_due_count": reviews_data["summary"]["due_now"],
        },
        "courses": courses,
        "areas": courses,
        "today_items": today_items,
        "overdue_items": overdue_items,
        "upcoming_items": upcoming_items,
        "recent_lessons": recent_lessons,
        "reviews_summary": reviews_data["summary"],
        "viability": viability,
        "xp": xp_summary,
        "streak": xp_summary["streak_chart"],
        "daily_thinker": db.get_daily_thinker(),
    }


# ---------------------------------------------------------------------------
# Courses (Meus Cursos — also exposed at /areas for backwards compatibility)
# ---------------------------------------------------------------------------


@app.get("/api/profiles/{profile_id}/courses")
@app.get("/api/profiles/{profile_id}/areas")
async def api_list_areas(profile_id: int) -> list[dict[str, Any]]:
    _require_profile(profile_id)
    return db.list_areas(profile_id)


@app.post("/api/profiles/{profile_id}/courses", status_code=201)
@app.post("/api/profiles/{profile_id}/areas", status_code=201)
async def api_create_area(profile_id: int, payload: schemas.AreaCreate) -> dict[str, Any]:
    _require_profile(profile_id)
    return db.create_area(profile_id, payload.model_dump())


@app.patch("/api/profiles/{profile_id}/courses/{area_id}")
@app.patch("/api/profiles/{profile_id}/areas/{area_id}")
async def api_update_area(
    profile_id: int, area_id: int, payload: schemas.AreaUpdate
) -> dict[str, Any]:
    _require_profile(profile_id)
    updated = db.update_area(profile_id, area_id, payload.model_dump(exclude_unset=True))
    if not updated:
        raise HTTPException(status_code=404, detail="Curso não encontrado.")
    return updated


@app.delete("/api/profiles/{profile_id}/courses/{area_id}")
@app.delete("/api/profiles/{profile_id}/areas/{area_id}")
async def api_delete_area(
    profile_id: int,
    area_id: int,
    keep_progress: bool = Query(default=True),
) -> dict[str, Any]:
    _require_profile(profile_id)
    if not db.delete_area(profile_id, area_id, keep_progress_memory=keep_progress):
        raise HTTPException(status_code=404, detail="Curso não encontrado.")
    return {"deleted": True, "progress_preserved": keep_progress}


@app.post("/api/profiles/{profile_id}/courses/sync-all-telegram")
async def api_sync_all_telegram_courses(profile_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    courses = [c for c in db.list_areas(profile_id) if c.get("telegram_chat_id")]
    if not courses:
        return {"connected": False, "courses_checked": 0, "total_added": 0, "total_paired": 0, "details": []}

    tg_status = await telegram_manager.status(profile_id)
    connected = bool(tg_status.get("connected"))
    total_added = 0
    total_paired = 0
    details: list[dict[str, Any]] = []

    for c in courses:
        cid = int(c["id"])
        before = int(c.get("lessons_count") or 0)
        if connected:
            try:
                res = await telegram_manager.sync_course(profile_id, cid)
                created = int(res.get("created_count") or 0)
                paired = int(res.get("paired_count") or 0)
                total_added += created
                total_paired += paired
                details.append(
                    {
                        "course_id": cid,
                        "name": c["name"],
                        "before": before,
                        "after": int((res.get("course") or {}).get("lessons_count") or before),
                        "added": created,
                        "paired": paired,
                        "mode": "synced",
                    }
                )
            except Exception as exc:
                db.repair_course_telegram_order(profile_id, cid)
                details.append(
                    {
                        "course_id": cid,
                        "name": c["name"],
                        "before": before,
                        "after": before,
                        "added": 0,
                        "paired": 0,
                        "mode": "repaired_offline",
                        "error": str(exc)[:180],
                    }
                )
        else:
            db.repair_course_telegram_order(profile_id, cid)
            details.append(
                {
                    "course_id": cid,
                    "name": c["name"],
                    "before": before,
                    "after": before,
                    "added": 0,
                    "paired": 0,
                    "mode": "repaired_offline",
                }
            )

    return {
        "connected": connected,
        "courses_checked": len(courses),
        "total_added": total_added,
        "total_paired": total_paired,
        "details": details,
    }


@app.post("/api/profiles/{profile_id}/courses/{course_id}/sync")
async def api_sync_course(profile_id: int, course_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    try:
        return await telegram_manager.sync_course(profile_id, course_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/profiles/{profile_id}/courses/{course_id}/pair-pdfs")
async def api_pair_course_pdfs(profile_id: int, course_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    course = db.get_course(profile_id, course_id)
    if not course:
        raise HTTPException(status_code=404, detail="Curso não encontrado.")
    return db.repair_course_telegram_order(profile_id, course_id)


@app.get("/api/profiles/{profile_id}/courses/{course_id}/schedule-info")
async def api_course_schedule_info(profile_id: int, course_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    info = db.detect_course_schedule_info(profile_id, course_id)
    if not info.get("found"):
        raise HTTPException(status_code=404, detail="Curso não encontrado.")
    info["viability_with_course"] = scheduler.analyze_schedule_viability(profile_id)
    return info


# ---------------------------------------------------------------------------
# Modules
# ---------------------------------------------------------------------------


@app.get("/api/profiles/{profile_id}/modules")
async def api_list_modules(
    profile_id: int, area_id: int | None = Query(default=None)
) -> list[dict[str, Any]]:
    _require_profile(profile_id)
    return db.list_modules(profile_id, area_id=area_id)


@app.post("/api/profiles/{profile_id}/modules", status_code=201)
async def api_create_module(profile_id: int, payload: schemas.ModuleCreate) -> dict[str, Any]:
    _require_profile(profile_id)
    try:
        return db.create_module(profile_id, payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.patch("/api/profiles/{profile_id}/modules/{module_id}")
async def api_update_module(
    profile_id: int, module_id: int, payload: schemas.ModuleUpdate
) -> dict[str, Any]:
    _require_profile(profile_id)
    updated = db.update_module(profile_id, module_id, payload.model_dump(exclude_unset=True))
    if not updated:
        raise HTTPException(status_code=404, detail="Módulo não encontrado.")
    return updated


@app.delete("/api/profiles/{profile_id}/modules/{module_id}")
async def api_delete_module(profile_id: int, module_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    if not db.delete_module(profile_id, module_id):
        raise HTTPException(status_code=404, detail="Módulo não encontrado.")
    return {"deleted": True}


# ---------------------------------------------------------------------------
# Lessons & Streaming
# ---------------------------------------------------------------------------


@app.get("/api/profiles/{profile_id}/lessons")
async def api_list_lessons(
    profile_id: int,
    area_id: int | None = Query(default=None),
    module_id: int | None = Query(default=None),
    only_pending: bool = Query(default=False),
) -> list[dict[str, Any]]:
    _require_profile(profile_id)
    return db.list_lessons(
        profile_id, area_id=area_id, module_id=module_id, only_pending=only_pending
    )


@app.post("/api/profiles/{profile_id}/lessons", status_code=201)
async def api_create_lesson(profile_id: int, payload: schemas.LessonCreate) -> dict[str, Any]:
    _require_profile(profile_id)
    try:
        return db.create_lesson(profile_id, payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/profiles/{profile_id}/lessons/{lesson_id}")
async def api_get_lesson(profile_id: int, lesson_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    lesson = db.get_lesson(profile_id, lesson_id)
    if not lesson:
        raise HTTPException(status_code=404, detail="Aula não encontrada.")
    return lesson


@app.patch("/api/profiles/{profile_id}/lessons/{lesson_id}")
async def api_update_lesson(
    profile_id: int, lesson_id: int, payload: schemas.LessonUpdate
) -> dict[str, Any]:
    _require_profile(profile_id)
    updated = db.update_lesson(profile_id, lesson_id, payload.model_dump(exclude_unset=True))
    if not updated:
        raise HTTPException(status_code=404, detail="Aula não encontrada.")
    return updated


@app.delete("/api/profiles/{profile_id}/lessons/{lesson_id}")
async def api_delete_lesson(profile_id: int, lesson_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    if not db.delete_lesson(profile_id, lesson_id):
        raise HTTPException(status_code=404, detail="Aula não encontrada.")
    return {"deleted": True}


async def _load_lesson_material_bytes(profile_id: int, lesson: dict[str, Any]) -> tuple[bytes, str, str]:
    """Loads lesson material bytes (DOCX/PPTX/TXT/etc.) from local disk or Telegram into memory."""
    source = lesson.get("pdf_source", "")
    filename = lesson.get("pdf_title") or lesson.get("pdf_path") or lesson.get("title") or "material"
    mime = lesson.get("pdf_mime") or guess_mime(filename, "application/octet-stream")

    if source == "local":
        p = Path(lesson.get("pdf_path", "").strip()).expanduser()
        if not p.is_file():
            raise HTTPException(status_code=404, detail=f"Arquivo local não encontrado: {p}")
        return p.read_bytes(), p.name, guess_mime(str(p), mime)

    if source == "telegram":
        chat_id = lesson.get("pdf_chat_id", "")
        msg_id = lesson.get("pdf_message_id")
        if not chat_id or not msg_id:
            raise HTTPException(status_code=400, detail="Ponteiro do Telegram incompleto.")
        try:
            raw, detected_mime = await telegram_manager.download_message_bytes(
                profile_id, chat_id, int(msg_id)
            )
            return raw, filename, detected_mime or mime
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Erro ao ler arquivo do Telegram: {exc}")

    raise HTTPException(status_code=400, detail="Pré-visualização disponível para arquivos do Telegram ou locais.")


@app.get("/api/profiles/{profile_id}/lessons/{lesson_id}/material/info")
async def api_lesson_material_info(profile_id: int, lesson_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    lesson = db.get_lesson(profile_id, lesson_id)
    if not lesson or not lesson.get("pdf_source"):
        raise HTTPException(status_code=404, detail="Nenhum material anexado a esta aula.")
    filename = lesson.get("pdf_title") or lesson.get("pdf_path") or lesson.get("title") or ""
    info = material_renderer.detect_material_kind(filename, lesson.get("pdf_mime", ""))
    can_render_as_pdf = info["kind"] == "pdf" or (
        info["kind"] == "office" and material_renderer.libreoffice_available()
    )
    return {
        "lesson_id": lesson_id,
        "filename": filename,
        "source": lesson.get("pdf_source"),
        "kind": info["kind"],
        "ext": info["ext"],
        "label": info["label"],
        "can_render_as_pdf": can_render_as_pdf,
    }


@app.get("/api/profiles/{profile_id}/lessons/{lesson_id}/material/preview")
async def api_lesson_material_preview(profile_id: int, lesson_id: int) -> dict[str, Any]:
    """Returns rendered HTML + plain text for DOCX, PPTX slides, TXT/MD/CSV materials."""
    _require_profile(profile_id)
    lesson = db.get_lesson(profile_id, lesson_id)
    if not lesson or not lesson.get("pdf_source"):
        raise HTTPException(status_code=404, detail="Nenhum material anexado a esta aula.")
    raw, filename, mime = await _load_lesson_material_bytes(profile_id, lesson)
    info = material_renderer.detect_material_kind(filename, mime)

    if info["ext"] == ".docx":
        html_out, text_excerpt = material_renderer.render_docx_html(raw)
        return {"mode": "html", "label": info["label"], "html": html_out, "text_excerpt": text_excerpt}
    if info["ext"] == ".pptx":
        html_out, text_excerpt = material_renderer.render_pptx_html(raw)
        return {"mode": "html", "label": info["label"], "html": html_out, "text_excerpt": text_excerpt}
    if info["kind"] == "text":
        html_out, text_excerpt = material_renderer.render_text_html(raw)
        return {"mode": "html", "label": info["label"], "html": html_out, "text_excerpt": text_excerpt}
    return {"mode": "download", "label": info["label"], "html": "", "text_excerpt": ""}


@app.api_route(
    "/api/profiles/{profile_id}/lessons/{lesson_id}/stream/{media_kind}",
    methods=["GET", "HEAD"],
)
async def api_stream_media(
    profile_id: int,
    lesson_id: int,
    media_kind: str,
    request: Request,
    as_pdf: bool = Query(default=False),
) -> Response:
    if media_kind == "material":
        media_kind = "pdf"
    if media_kind not in ("video", "pdf"):
        raise HTTPException(status_code=400, detail="media_kind deve ser 'video', 'pdf' ou 'material'.")
    _require_profile(profile_id)
    lesson = db.get_lesson(profile_id, lesson_id)
    if not lesson:
        raise HTTPException(status_code=404, detail="Aula não encontrada.")

    source = lesson.get(f"{media_kind}_source", "")
    if not source:
        raise HTTPException(status_code=404, detail=f"Esta aula não possui {media_kind} vinculado.")

    range_header = request.headers.get("range")
    is_head = request.method == "HEAD"

    # On-the-fly Office (DOCX/PPTX/DOC/PPT/ODP/ODT/XLSX) -> PDF conversion for PDF.js + annotations!
    if media_kind == "pdf" and as_pdf and source in ("local", "telegram"):
        filename = lesson.get("pdf_title") or lesson.get("pdf_path") or lesson.get("title") or ""
        mat_info = material_renderer.detect_material_kind(filename, lesson.get("pdf_mime", ""))
        if mat_info["kind"] == "office":
            raw, real_name, _mime = await _load_lesson_material_bytes(profile_id, lesson)
            cache_key = f"{profile_id}:{lesson_id}:{lesson.get('pdf_message_id') or lesson.get('pdf_path')}"
            pdf_bytes = await material_renderer.convert_office_to_pdf(
                cache_key, raw, material_renderer.detect_material_kind(real_name, _mime)["ext"]
            )
            if not pdf_bytes:
                raise HTTPException(status_code=422, detail="Não foi possível converter este arquivo para PDF.")
            file_size = len(pdf_bytes)
            start, end, is_partial = parse_range_header(range_header, file_size)
            chunk = pdf_bytes[start : end + 1]
            headers = {
                "Accept-Ranges": "bytes",
                "Content-Length": str(len(chunk)),
                "Content-Type": "application/pdf",
            }
            status_code = 206 if is_partial else 200
            if is_partial:
                headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"
            return Response(content=b"" if is_head else chunk, status_code=status_code, headers=headers)

    if source == "url":
        target_url = lesson.get(f"{media_kind}_path", "").strip()
        if not target_url:
            raise HTTPException(status_code=404, detail="URL de mídia não informada.")
        return RedirectResponse(url=target_url)

    if source == "local":
        raw_path = lesson.get(f"{media_kind}_path", "").strip()
        file_path = Path(raw_path).expanduser()
        if not file_path.is_file():
            raise HTTPException(status_code=404, detail=f"Arquivo local não encontrado: {raw_path}")
        file_size = file_path.stat().st_size
        default_mime = "application/pdf" if media_kind == "pdf" else "video/mp4"
        mime_type = (
            lesson.get("video_mime")
            if media_kind == "video" and lesson.get("video_mime")
            else (lesson.get("pdf_mime") or guess_mime(str(file_path), default_mime))
        )
        start, end, is_partial = parse_range_header(range_header, file_size)
        content_length = (end - start) + 1 if file_size > 0 else 0
        headers = {
            "Accept-Ranges": "bytes",
            "Content-Length": str(content_length),
            "Content-Type": mime_type,
        }
        status_code = 206 if is_partial else 200
        if is_partial:
            headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"
        if is_head:
            return Response(status_code=status_code, headers=headers)
        return StreamingResponse(
            stream_local_file_range(file_path, start, end),
            status_code=status_code,
            media_type=mime_type,
            headers=headers,
        )

    if source == "telegram":
        chat_id = lesson.get(f"{media_kind}_chat_id", "")
        message_id = lesson.get(f"{media_kind}_message_id")
        if not chat_id or not message_id:
            raise HTTPException(status_code=400, detail="Ponteiro do Telegram incompleto.")
        try:
            _, _, file_size, detected_mime = await telegram_manager.get_message_media_meta(
                profile_id, chat_id, int(message_id)
            )
        except PermissionError as exc:
            raise HTTPException(status_code=401, detail=str(exc))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Erro ao consultar Telegram: {exc}")

        filename_hint = lesson.get("pdf_title") or lesson.get("title") or ""
        mime_type = (
            (detected_mime or lesson.get("pdf_mime") or guess_mime(filename_hint, "application/pdf"))
            if media_kind == "pdf"
            else (detected_mime or "video/mp4")
        )
        start, end, is_partial = parse_range_header(range_header, file_size)
        content_length = (end - start) + 1 if file_size > 0 else 0
        headers = {
            "Accept-Ranges": "bytes",
            "Content-Length": str(content_length),
            "Content-Type": mime_type,
            "Content-Disposition": "inline",
        }
        status_code = 206 if is_partial else 200
        if is_partial:
            headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"
        if is_head:
            return Response(status_code=status_code, headers=headers)

        # Low-RAM budget: only cache small/medium PDFs (<= 12 MB) in the 20 MB LRU RAM pool.
        # Larger files stream directly in 256 KB chunks without accumulating in RAM!
        if media_kind == "pdf" and file_size <= material_renderer.MAX_SINGLE_CACHE_ITEM_BYTES:
            cache_key = f"rawpdf:{profile_id}:{chat_id}:{message_id}"
            cached_bytes = material_renderer.get_cached_bytes(cache_key)
            if cached_bytes is None:
                cached_bytes, _ = await telegram_manager.download_message_bytes(
                    profile_id,
                    chat_id,
                    int(message_id),
                    max_bytes=material_renderer.MAX_SINGLE_CACHE_ITEM_BYTES,
                )
                material_renderer.put_cached_bytes(cache_key, cached_bytes)
            chunk = cached_bytes[start : end + 1]
            headers["Content-Length"] = str(len(chunk))
            return Response(content=chunk, status_code=status_code, headers=headers)

        return StreamingResponse(
            telegram_manager.stream_range(profile_id, chat_id, int(message_id), start, end),
            status_code=status_code,
            media_type=mime_type,
            headers=headers,
        )

    raise HTTPException(status_code=400, detail=f"Fonte de mídia desconhecida: {source}")


# ---------------------------------------------------------------------------
# Schedule (Cronograma sob demanda)
# ---------------------------------------------------------------------------


@app.get("/api/profiles/{profile_id}/schedule")
async def api_list_schedule(
    profile_id: int,
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    area_id: int | None = Query(default=None),
    status: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    _require_profile(profile_id)
    return db.list_schedule(
        profile_id, start_date=start_date, end_date=end_date, area_id=area_id, status=status
    )


@app.post("/api/profiles/{profile_id}/schedule", status_code=201)
async def api_create_schedule_item(
    profile_id: int, payload: schemas.ScheduleItemCreate
) -> dict[str, Any]:
    _require_profile(profile_id)
    return db.create_schedule_item(profile_id, payload.model_dump())


@app.patch("/api/profiles/{profile_id}/schedule/{item_id}")
async def api_update_schedule_item(
    profile_id: int, item_id: int, payload: schemas.ScheduleItemUpdate
) -> dict[str, Any]:
    _require_profile(profile_id)
    updated = db.update_schedule_item(profile_id, item_id, payload.model_dump(exclude_unset=True))
    if not updated:
        raise HTTPException(status_code=404, detail="Item de cronograma não encontrado.")
    return updated


@app.delete("/api/profiles/{profile_id}/schedule/{item_id}")
async def api_delete_schedule_item(profile_id: int, item_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    if not db.delete_schedule_item(profile_id, item_id):
        raise HTTPException(status_code=404, detail="Item de cronograma não encontrado.")
    return {"deleted": True}


@app.post("/api/profiles/{profile_id}/schedule/survey")
async def api_save_study_survey(
    profile_id: int, payload: schemas.StudySurveyRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    days_csv = ",".join(str(d) for d in sorted({int(x) for x in payload.study_days if 0 <= int(x) <= 6})) or "0,1,2,3,4"
    active_cats = payload.exam_categories or [payload.exam_category]
    active_edital = db.get_active_edital(profile_id)
    if active_edital and "concurso" in active_cats and active_edital.get("selected_subjects"):
        resolved_spec = {
            "exam_label": f"{active_edital['title']} — {active_edital.get('selected_role') or 'Vaga'}",
            "matched_exams": ["edital"],
            "subjects": list(active_edital["selected_subjects"]),
        }
    else:
        resolved_spec = scheduler.resolve_exam_subjects(
            active_cats,
            exam_name=payload.exam_name,
            target_segment=payload.target_segment,
        )
    allowed_subjects = set(resolved_spec["subjects"])
    filtered_difficulties = (
        {k: v for k, v in payload.subject_difficulties.items() if k in allowed_subjects}
        if allowed_subjects and payload.subject_difficulties
        else payload.subject_difficulties
    )
    diagnostic_data = {
        "preferred_shift": payload.preferred_shift,
        "self_level": payload.self_level,
        "diagnostic_done": payload.diagnostic_done,
        "diagnostic_score_correct": payload.diagnostic_score_correct,
        "diagnostic_score_total": payload.diagnostic_score_total,
        "diagnostic_notes": payload.diagnostic_notes.strip(),
        "subject_difficulties": filtered_difficulties,
        "blockers": payload.blockers,
        "blockers_feeling": payload.blockers_feeling.strip(),
    }
    profile_payload: dict[str, Any] = {
        "exam_category": payload.exam_category,
        "exam_name": payload.exam_name.strip() or "ENEM",
        "target_segment": payload.target_segment.strip(),
        "cutoff_level": payload.cutoff_level,
        "exam_date": payload.exam_date.strip(),
        "daily_minutes": payload.daily_minutes,
        "study_days": days_csv,
        "study_only": payload.study_only,
        "diagnostic": diagnostic_data,
        "diagnostic_completed": 1,
        "survey_completed": 1,
    }
    if payload.exam_categories:
        profile_payload["exam_categories"] = payload.exam_categories
    profile = db.update_profile(profile_id, profile_payload)
    viability = scheduler.analyze_schedule_viability(profile_id)
    return {"profile": profile, "viability": viability}


@app.post("/api/profiles/{profile_id}/schedule/analyze")
async def api_analyze_schedule(
    profile_id: int, payload: schemas.ScheduleGenerateRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    return scheduler.analyze_schedule_viability(
        profile_id=profile_id,
        area_ids=payload.area_ids or None,
        start_date_str=payload.start_date,
        study_days=payload.study_days,
        daily_minutes=payload.daily_minutes,
        exam_category=payload.exam_category,
        exam_name=payload.exam_name,
        cutoff_level=payload.cutoff_level,
        exam_date_str=payload.exam_date,
    )


@app.post("/api/profiles/{profile_id}/schedule/generate")
async def api_generate_schedule(
    profile_id: int, payload: schemas.ScheduleGenerateRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    return scheduler.generate_on_demand_schedule(
        profile_id=profile_id,
        area_ids=payload.area_ids or None,
        start_date_str=payload.start_date,
        study_days=payload.study_days,
        daily_minutes=payload.daily_minutes,
        replace_pending=payload.replace_pending,
        include_reviews=payload.include_reviews,
        interleave_areas=payload.interleave_areas,
        exam_category=payload.exam_category,
        exam_name=payload.exam_name,
        cutoff_level=payload.cutoff_level,
        exam_date_str=payload.exam_date,
    )


@app.post("/api/profiles/{profile_id}/schedule/reschedule-overdue")
async def api_reschedule_overdue(
    profile_id: int, payload: schemas.RescheduleOverdueRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    return scheduler.reschedule_overdue_items(
        profile_id=profile_id,
        start_date_str=payload.start_date,
        study_days=payload.study_days,
        daily_minutes=payload.daily_minutes,
    )


# ---------------------------------------------------------------------------
# Telegram Curation (per profile)
# ---------------------------------------------------------------------------


@app.get("/api/profiles/{profile_id}/telegram/status")
async def api_telegram_status(profile_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    return await telegram_manager.status(profile_id)


@app.post("/api/profiles/{profile_id}/telegram/auth/start")
async def api_telegram_auth_start(
    profile_id: int, payload: schemas.TelegramAuthStartRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    try:
        return await telegram_manager.start_auth(
            profile_id, phone=payload.phone, api_id=payload.api_id, api_hash=payload.api_hash
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/profiles/{profile_id}/telegram/auth/verify")
async def api_telegram_auth_verify(
    profile_id: int, payload: schemas.TelegramAuthVerifyRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    try:
        return await telegram_manager.verify_auth(
            profile_id, code=payload.code, password=payload.password
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/profiles/{profile_id}/telegram/logout")
async def api_telegram_logout(profile_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    return await telegram_manager.disconnect_profile(profile_id, logout=True)


@app.get("/api/profiles/{profile_id}/telegram/dialogs")
async def api_telegram_dialogs(profile_id: int) -> list[dict[str, Any]]:
    _require_profile(profile_id)
    try:
        return await telegram_manager.list_dialogs(profile_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/profiles/{profile_id}/telegram/dialogs/{chat_id}/topics")
async def api_telegram_topics(profile_id: int, chat_id: str) -> list[dict[str, Any]]:
    _require_profile(profile_id)
    try:
        return await telegram_manager.list_topics(profile_id, chat_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/profiles/{profile_id}/telegram/imported")
async def api_telegram_imported(profile_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    return db.list_imported_telegram_refs(profile_id)


@app.get("/api/profiles/{profile_id}/telegram/dialogs/{chat_id}/media")
async def api_telegram_media(
    profile_id: int,
    chat_id: str,
    topic_id: int | None = Query(default=None),
    limit: int = Query(default=300, ge=1, le=500),
) -> list[dict[str, Any]]:
    _require_profile(profile_id)
    try:
        return await telegram_manager.list_media(
            profile_id, chat_id, topic_id=topic_id, limit=limit
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/profiles/{profile_id}/telegram/import-source")
async def api_telegram_import_source(
    profile_id: int, payload: schemas.TelegramImportSourceRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    try:
        res = await telegram_manager.import_source_as_course(
            profile_id=profile_id,
            chat_id=payload.chat_id,
            chat_name=payload.chat_name,
            topic_id=payload.topic_id,
            topic_name=payload.topic_name,
            course_name=payload.course_name,
            color=payload.color,
            topics_as_modules=payload.topics_as_modules,
            pair_video_pdf=payload.pair_video_pdf,
            max_items=payload.max_items,
        )
        if res.get("course"):
            res["schedule_info"] = db.detect_course_schedule_info(profile_id, res["course"]["id"])
            res["viability"] = scheduler.analyze_schedule_viability(profile_id)
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/profiles/{profile_id}/telegram/import")
async def api_telegram_import(
    profile_id: int, payload: schemas.TelegramImportRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    course_id = payload.area_id
    created_course = False

    if not course_id:
        chat_id = payload.chat_id or (payload.items[0].chat_id if payload.items else "")
        existing = db.find_course_by_telegram(profile_id, chat_id, topic_id=payload.topic_id) if chat_id else None
        if existing:
            course_id = existing["id"]
        else:
            default_name = (
                (payload.course_name or "").strip()
                or (f"{payload.topic_name} ({payload.chat_name})" if payload.topic_id and payload.topic_name else payload.chat_name)
                or "Curso do Telegram"
            )
            created = db.create_area(
                profile_id,
                {
                    "name": default_name,
                    "description": (
                        f'Importado do tópico "{payload.topic_name}" em {payload.chat_name}'
                        if payload.topic_id and payload.topic_name
                        else f"Importado do Telegram: {payload.chat_name or chat_id}"
                    ),
                    "color": payload.color,
                    "icon": "telegram",
                    "source_type": "telegram",
                    "telegram_chat_id": chat_id,
                    "telegram_topic_id": payload.topic_id,
                    "telegram_chat_name": payload.chat_name,
                    "telegram_topic_name": payload.topic_name,
                },
            )
            course_id = created["id"]
            created_course = True

    res = db.import_telegram_items_into_course(
        profile_id=profile_id,
        course_id=course_id,
        items=[it.model_dump() for it in payload.items],
        module_id=payload.module_id,
        pair_video_pdf=payload.pair_video_pdf,
    )
    res["created_course"] = created_course
    res["course"] = db.get_course(profile_id, course_id)
    res["schedule_info"] = db.detect_course_schedule_info(profile_id, course_id)
    res["viability"] = scheduler.analyze_schedule_viability(profile_id)
    return res


# ---------------------------------------------------------------------------
# Spaced Repetition Reviews (Curva de Ebbinghaus)
# ---------------------------------------------------------------------------


@app.get("/api/profiles/{profile_id}/reviews")
async def api_list_reviews(
    profile_id: int,
    status: str | None = Query(default=None),
    stage: str | None = Query(default=None),
) -> dict[str, Any]:
    _require_profile(profile_id)
    return db.list_spaced_reviews(profile_id, status=status, stage=stage)


@app.post("/api/profiles/{profile_id}/reviews/{review_id}/complete")
async def api_complete_review(
    profile_id: int, review_id: int, payload: schemas.ReviewCompleteRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    updated = db.complete_spaced_review(profile_id, review_id, rating=payload.rating)
    if not updated:
        raise HTTPException(status_code=404, detail="Revisão não encontrada.")
    return updated


@app.post("/api/profiles/{profile_id}/reviews/simulado-errors/{error_id}/complete")
async def api_complete_simulado_error_review(
    profile_id: int, error_id: int, payload: schemas.ReviewCompleteRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    updated = db.complete_simulado_error_review(profile_id, error_id, rating=payload.rating)
    if not updated:
        raise HTTPException(status_code=404, detail="Erro de simulado não encontrado na revisão.")
    return updated


# ---------------------------------------------------------------------------
# Flashcards (Active Recall from Lesson PDF/Material or Lesson Notes)
# ---------------------------------------------------------------------------


@app.get("/api/profiles/{profile_id}/flashcards")
async def api_list_flashcards(
    profile_id: int,
    lesson_id: int | None = Query(default=None),
    course_id: int | None = Query(default=None),
    due_only: bool = Query(default=False),
) -> list[dict[str, Any]]:
    _require_profile(profile_id)
    return db.list_flashcards(
        profile_id, lesson_id=lesson_id, course_id=course_id, due_only=due_only
    )


@app.post("/api/profiles/{profile_id}/flashcards", status_code=201)
async def api_create_flashcard(
    profile_id: int, payload: schemas.FlashcardCreateRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    return db.create_flashcard(profile_id, payload.model_dump())


@app.post("/api/profiles/{profile_id}/flashcards/from-gaps")
async def api_flashcards_from_gaps(
    profile_id: int, payload: schemas.FlashcardFromGapsRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    try:
        return await flashcards_service.generate_flashcards_from_gaps(
            profile_id=profile_id,
            gaps_comment=payload.gaps_comment,
            lesson_id=payload.lesson_id,
            topic_title=payload.topic_title,
            use_ai=payload.use_ai,
            count=payload.count,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/profiles/{profile_id}/flashcards/generate")
async def api_generate_flashcards(
    profile_id: int, payload: schemas.FlashcardGenerateRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    try:
        return await flashcards_service.generate_flashcards_for_lesson(
            profile_id=profile_id,
            lesson_id=payload.lesson_id,
            count=payload.count,
            focus_notes=payload.focus_notes,
            prefer_source=payload.prefer_source,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.patch("/api/profiles/{profile_id}/flashcards/{card_id}")
async def api_update_flashcard(
    profile_id: int, card_id: int, payload: schemas.FlashcardUpdateRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    updated = db.update_flashcard(profile_id, card_id, payload.model_dump(exclude_unset=True))
    if not updated:
        raise HTTPException(status_code=404, detail="Flashcard não encontrado.")
    return updated


@app.delete("/api/profiles/{profile_id}/flashcards/{card_id}")
async def api_delete_flashcard(profile_id: int, card_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    if not db.delete_flashcard(profile_id, card_id):
        raise HTTPException(status_code=404, detail="Flashcard não encontrado.")
    return {"deleted": True}


@app.post("/api/profiles/{profile_id}/reviews/question-errors/{question_id}/rate")
async def api_rate_question_error_review(
    profile_id: int, question_id: int, payload: schemas.QuestionErrorRateRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    return db.rate_question_error_review(profile_id, question_id, payload.rating)


@app.post("/api/profiles/{profile_id}/flashcards/{card_id}/review")
async def api_review_flashcard(
    profile_id: int, card_id: int, payload: schemas.FlashcardReviewRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    updated = db.review_flashcard(profile_id, card_id, rating=payload.rating)
    if not updated:
        raise HTTPException(status_code=404, detail="Flashcard não encontrado.")
    return updated


# ---------------------------------------------------------------------------
# PDF Annotations (Lessons & Simulados)
# ---------------------------------------------------------------------------


@app.get("/api/profiles/{profile_id}/annotations/{source_kind}/{source_id}")
async def api_get_pdf_annotations(
    profile_id: int,
    source_kind: str,
    source_id: int,
    page_num: int | None = Query(default=None),
) -> dict[str, Any]:
    if source_kind not in ("lesson", "simulado", "library"):
        raise HTTPException(status_code=400, detail="source_kind deve ser 'lesson', 'simulado' ou 'library'.")
    _require_profile(profile_id)
    return db.get_pdf_annotations(profile_id, source_kind, source_id, page_num=page_num)


@app.put("/api/profiles/{profile_id}/annotations/{source_kind}/{source_id}/{page_num}")
async def api_save_pdf_annotations(
    profile_id: int,
    source_kind: str,
    source_id: int,
    page_num: int,
    payload: schemas.PdfAnnotationSaveRequest,
) -> dict[str, Any]:
    if source_kind not in ("lesson", "simulado", "library"):
        raise HTTPException(status_code=400, detail="source_kind deve ser 'lesson', 'simulado' ou 'library'.")
    _require_profile(profile_id)
    return db.save_pdf_page_annotation(profile_id, source_kind, source_id, page_num, payload.strokes)


# ---------------------------------------------------------------------------
# Simulados, Exam Time Memory & Correção de Simulado
# ---------------------------------------------------------------------------


SIMULADO_CACHE_DIR = BASE_DIR / "data" / "simulado_cache"


def _simulado_cache_path(simulado_id: int) -> Path:
    return SIMULADO_CACHE_DIR / f"sim_{int(simulado_id)}.pdf"


def _normalize_remote_pdf_url(url: str) -> str:
    """Converts common sharing links (e.g. Google Drive view links) to direct download URLs."""
    u = (url or "").strip()
    m = re.search(r"drive\.google\.com/file/d/([a-zA-Z0-9_-]+)", u)
    if m:
        return f"https://drive.google.com/uc?export=download&id={m.group(1)}"
    return u


async def _fetch_remote_url(url: str, timeout: float = 90.0, retries: int = 3) -> tuple[bytes, str]:
    """
    Fetches a remote PDF/answer-key URL with automatic retries for flaky exam portals
    (e.g. download.inep.gov.br) and relaxed TLS fallback ONLY on CERTIFICATE_VERIFY_FAILED.
    """
    target = _normalize_remote_pdf_url(url)
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        ),
        "Accept": "application/pdf,text/html,application/xhtml+xml,*/*;q=0.8",
        "Connection": "close",
    }
    http_timeout = httpx.Timeout(connect=20.0, read=timeout, write=20.0, pool=20.0)
    verify_ssl = True
    last_exc: Exception | None = None

    for attempt in range(1, max(1, retries) + 1):
        try:
            async with httpx.AsyncClient(
                follow_redirects=True,
                timeout=http_timeout,
                verify=verify_ssl,
                http2=False,
            ) as client:
                resp = await client.get(target, headers=headers)
                resp.raise_for_status()
                return resp.content, (resp.headers.get("content-type") or "")
        except httpx.HTTPStatusError:
            raise
        except (httpx.ConnectError, httpx.TimeoutException, httpx.RemoteProtocolError) as exc:
            last_exc = exc
            err_text = f"{exc} {repr(getattr(exc, '__cause__', ''))}".upper()
            if verify_ssl and ("CERTIFICATE_VERIFY_FAILED" in err_text or "UNABLE TO GET LOCAL ISSUER" in err_text):
                verify_ssl = False
                # Retry immediately with relaxed TLS (ICP-Brasil / incomplete intermediate chain)
                try:
                    async with httpx.AsyncClient(
                        follow_redirects=True,
                        timeout=http_timeout,
                        verify=False,
                        http2=False,
                    ) as client:
                        resp = await client.get(target, headers=headers)
                        resp.raise_for_status()
                        return resp.content, (resp.headers.get("content-type") or "")
                except (httpx.ConnectError, httpx.TimeoutException, httpx.RemoteProtocolError) as exc2:
                    last_exc = exc2
            if attempt < retries:
                await asyncio.sleep(0.6 * attempt)

    assert last_exc is not None
    raise last_exc


def _extract_text_from_pdf_bytes(raw: bytes) -> str:
    """Extracts readable text from a PDF using pdftotext (poppler) when installed."""
    pdftotext_bin = shutil.which("pdftotext")
    if not pdftotext_bin:
        return raw.decode("latin-1", errors="ignore")
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=True) as tmp:
        tmp.write(raw)
        tmp.flush()
        proc = subprocess.run(
            [pdftotext_bin, "-layout", tmp.name, "-"],
            capture_output=True,
            timeout=20,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout:
            return proc.stdout.decode("utf-8", errors="ignore")
    return raw.decode("latin-1", errors="ignore")


def _parse_answer_key_text(text: str, total_questions: int = 200) -> dict[str, str]:
    """Parses official answer keys from text, HTML, CSV, or PDF extracted text."""
    if not text:
        return {}
    cleaned = text
    if "<html" in cleaned.lower() or "<table" in cleaned.lower() or "<td" in cleaned.lower():
        cleaned = re.sub(r"<script[^>]*>.*?</script>", " ", cleaned, flags=re.I | re.S)
        cleaned = re.sub(r"<style[^>]*>.*?</style>", " ", cleaned, flags=re.I | re.S)
        cleaned = re.sub(r"<[^>]+>", " ", cleaned)

    max_q = max(int(total_questions or 90), 200)
    parsed: dict[str, str] = {}

    # Pattern 1: numbered pairs like "1:A", "01 - B", "1) C", "Q12 D", "12  E"
    for m in re.finditer(
        r"(?:^|[\s,;|\(\[])(?:Q(?:uest[aã]o)?\s*)?0*(\d{1,3})\s*(?:[:\-.)\t/]+|\s+)\s*([A-Ea-e])(?=$|[\s,;|\)\].])",
        cleaned,
        flags=re.MULTILINE,
    ):
        q_num = int(m.group(1))
        letter = m.group(2).upper()
        if 1 <= q_num <= max_q:
            parsed[str(q_num)] = letter

    if len(parsed) >= 2:
        return dict(sorted(parsed.items(), key=lambda kv: int(kv[0])))

    # Pattern 2: compact sequence of letters (e.g., "ABCDEABCDE" or "A B C D E")
    tokens = re.findall(r"[A-Ea-e]", cleaned)
    letters_only_ratio = len(tokens) / max(len(re.findall(r"[A-Za-z0-9]", cleaned)), 1)
    if tokens and letters_only_ratio >= 0.85:
        for idx, ch in enumerate(tokens[:max_q], start=1):
            parsed[str(idx)] = ch.upper()
    return parsed


def _profile_exam_categories(profile: dict[str, Any]) -> list[str]:
    cats = profile.get("exam_categories")
    if isinstance(cats, list) and cats:
        return [str(c).lower() for c in cats]
    return [str(profile.get("exam_category") or "enem").lower()]


@app.get("/api/profiles/{profile_id}/simulados/presets")
async def api_simulado_presets(profile_id: int) -> dict[str, Any]:
    profile = _require_profile(profile_id)
    cats = _profile_exam_categories(profile)
    filtered_presets = [p for p in db.EXAM_PRESETS if p["exam_category"] in cats]
    return {
        "profile_categories": cats,
        "presets": filtered_presets,
        "memory": db.list_exam_time_memory(profile_id, categories=cats),
        "exam_colors": db.EXAM_COLORS,
        "error_reasons": db.ERROR_REASON_TACTICS,
    }


@app.get("/api/profiles/{profile_id}/simulados")
async def api_list_simulados(
    profile_id: int,
    category: str | None = Query(default=None),
) -> dict[str, Any]:
    profile = _require_profile(profile_id)
    profile_cats = _profile_exam_categories(profile)
    active_cats = profile_cats
    if category and category.lower() in profile_cats:
        active_cats = [category.lower()]
    all_profile_sims = db.list_simulados(profile_id, categories=profile_cats)
    counts_by_cat = {c: 0 for c in ("enem", "concurso", "vestibular", "militar")}
    for s in all_profile_sims:
        ec = str(s.get("exam_category") or "enem").lower()
        if ec in counts_by_cat:
            counts_by_cat[ec] += 1
    return {
        "profile_categories": profile_cats,
        "all_niches": ["enem", "concurso", "vestibular", "militar"],
        "counts_by_category": counts_by_cat,
        "active_category": category.lower() if (category and category.lower() in profile_cats) else "all",
        "presets": [p for p in db.EXAM_PRESETS if p["exam_category"] in active_cats],
        "simulados": db.list_simulados(profile_id, categories=active_cats),
        "memory": db.list_exam_time_memory(profile_id, categories=active_cats),
        "attempts": db.list_simulado_attempts(profile_id, categories=active_cats),
        "exam_colors": db.EXAM_COLORS,
        "error_reasons": db.ERROR_REASON_TACTICS,
    }


@app.post("/api/profiles/{profile_id}/simulados", status_code=201)
async def api_create_simulado(
    profile_id: int, payload: schemas.SimuladoCreateRequest
) -> dict[str, Any]:
    profile = _require_profile(profile_id)
    profile_cats = _profile_exam_categories(profile)
    req_cat = (payload.exam_category or profile_cats[0]).strip().lower()
    if req_cat not in profile_cats:
        labels = {"enem": "ENEM", "concurso": "Concurso", "vestibular": "Vestibular", "militar": "Militar"}
        active_lbl = ", ".join(labels.get(c, c) for c in profile_cats)
        raise HTTPException(
            status_code=400,
            detail=f"Este perfil está configurado apenas para: {active_lbl}. Ative a classificação '{labels.get(req_cat, req_cat)}' nas configurações do perfil para adicionar simulados deste nicho.",
        )
    data = payload.model_dump()
    data["exam_category"] = req_cat
    return db.create_simulado(profile_id, data)


@app.patch("/api/profiles/{profile_id}/simulados/{simulado_id}")
async def api_update_simulado(
    profile_id: int, simulado_id: int, payload: schemas.SimuladoUpdateRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    updated = db.update_simulado(profile_id, simulado_id, payload.model_dump(exclude_unset=True))
    if not updated:
        raise HTTPException(status_code=404, detail="Simulado não encontrado.")
    return updated


@app.delete("/api/profiles/{profile_id}/simulados/{simulado_id}")
async def api_delete_simulado(profile_id: int, simulado_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    if not db.delete_simulado(profile_id, simulado_id):
        raise HTTPException(status_code=404, detail="Simulado não encontrado.")
    cached = _simulado_cache_path(simulado_id)
    if cached.is_file():
        try:
            cached.unlink()
        except OSError:
            pass
    return {"deleted": True}


@app.post("/api/profiles/{profile_id}/simulados/{simulado_id}/start")
async def api_start_simulado(
    profile_id: int, simulado_id: int, payload: schemas.SimuladoStartRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    # Never expose official answer key while taking the exam
    sim = db.get_simulado(profile_id, simulado_id, include_answer_key=False)
    if not sim:
        raise HTTPException(status_code=404, detail="Simulado não encontrado.")
    attempt = db.get_or_start_simulado_attempt(
        profile_id,
        simulado_id,
        force_new=payload.force_new,
        clear_annotations=payload.clear_annotations,
    )
    return {"simulado": sim, "attempt": attempt}


@app.delete("/api/profiles/{profile_id}/simulados/attempts/{attempt_id}")
async def api_delete_simulado_attempt(profile_id: int, attempt_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    if not db.delete_simulado_attempt(profile_id, attempt_id):
        raise HTTPException(status_code=404, detail="Tentativa de simulado não encontrada.")
    return {"deleted": True}


@app.patch("/api/profiles/{profile_id}/simulados/attempts/{attempt_id}")
async def api_update_simulado_attempt(
    profile_id: int, attempt_id: int, payload: schemas.SimuladoAttemptUpdateRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    updated = db.update_simulado_attempt(profile_id, attempt_id, payload.model_dump(exclude_unset=True))
    if not updated:
        raise HTTPException(status_code=404, detail="Tentativa de simulado não encontrada.")
    return updated


@app.get("/api/profiles/{profile_id}/simulados/attempts/{attempt_id}/correction")
async def api_get_simulado_correction(profile_id: int, attempt_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    details = db.get_simulado_correction_details(profile_id, attempt_id)
    if not details:
        raise HTTPException(status_code=404, detail="Tentativa de simulado não encontrada.")
    return details


async def _load_simulado_pdf_bytes(profile_id: int, sim: dict[str, Any]) -> bytes:
    """Loads raw PDF bytes of a simulado or exercise list from local file, cached/remote URL, or Telegram."""
    src = (sim.get("pdf_source") or "").strip().lower()
    if src == "local":
        p = Path((sim.get("pdf_path") or "").strip()).expanduser()
        if not p.is_file():
            raise HTTPException(status_code=404, detail=f"Arquivo PDF local não encontrado: {p}")
        return p.read_bytes()
    if src == "url":
        cached = _simulado_cache_path(int(sim["id"]))
        if cached.is_file() and cached.stat().st_size > 100:
            return cached.read_bytes()
        url = (sim.get("pdf_path") or "").strip()
        if not url.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail="URL do PDF inválida.")
        content, _ctype = await _fetch_remote_url(url, timeout=45.0)
        try:
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_bytes(content)
        except OSError:
            pass
        return content
    if src == "telegram":
        if not sim.get("pdf_chat_id") or not sim.get("pdf_message_id"):
            raise HTTPException(status_code=400, detail="PDF do Telegram sem chat_id ou message_id.")
        content, _mime = await telegram_manager.download_message_bytes(
            profile_id, str(sim["pdf_chat_id"]), int(sim["pdf_message_id"]), max_bytes=35 * 1024 * 1024
        )
        return content
    raise HTTPException(status_code=400, detail="Esta lista/simulado não possui um PDF vinculado.")


def _analyze_exercise_list_pdf_text(text: str, title: str = "") -> dict[str, Any]:
    """
    Recognizes question count, probable subject, and embedded trailing answer key
    from an exercise list PDF (supports ENEM, Estratégia, FUVEST, local lists, etc.).
    """
    detected_questions = 0
    detected_key: dict[str, str] = {}
    detected_subject = ""

    # 1) Detect embedded answer key at the end of the PDF (named GABARITO section or dense tabular key)
    gab_matches = list(
        re.finditer(
            r"(?im)^\s*(?:gabarito(?:\s+oficial|\s+comentado|\s+preliminar)?|respostas\s+das\s+quest[oõ]es)\b.*$",
            text,
        )
    )
    body = text
    if gab_matches and gab_matches[-1].start() > len(text) * 0.4:
        body = text[: gab_matches[-1].start()]
        tail = text[gab_matches[-1].start() :]
        detected_key = _parse_answer_key_text(tail, total_questions=500)

    if not detected_key:
        lines = text.splitlines()
        gab_start = len(lines)
        pair_lines = 0
        for i in range(len(lines) - 1, max(0, int(len(lines) * 0.65)) - 1, -1):
            ln = lines[i].strip()
            if not ln:
                continue
            pairs = re.findall(r"\b(\d{1,3})\s+([A-E])\b", ln)
            if len(pairs) >= 2 and len(re.sub(r"\b\d{1,3}\s+[A-E]\b", "", ln).strip()) <= 6:
                gab_start = i
                pair_lines += 1
            elif pair_lines >= 2:
                break
        if pair_lines >= 2 and gab_start < len(lines):
            body = "\n".join(lines[:gab_start])
            tail = "\n".join(lines[gab_start:])
            detected_key = _parse_answer_key_text(tail, total_questions=500)

    # 2) Detect total question count from explicit question headers or answer key max number
    q_nums: list[int] = []
    for m in re.finditer(r"(?im)^\s*quest[aã]o\s*0*(\d{1,3})\b", body):
        val = int(m.group(1))
        if 1 <= val <= 400:
            q_nums.append(val)
    if not q_nums:
        for m in re.finditer(r"(?m)^\s*0*(\d{1,3})\s*[.)\-–—]\s+[A-ZÁÉÍÓÚÂÊÔÃÕÇ(\"']", body):
            val = int(m.group(1))
            if 1 <= val <= 300:
                q_nums.append(val)
    if q_nums:
        detected_questions = max(q_nums)
    if detected_key:
        max_k = max((int(k) for k in detected_key.keys() if str(k).isdigit()), default=0)
        if max_k > detected_questions:
            detected_questions = max_k

    # 3) Detect probable subject from title + text sample
    subject_hints = [
        ("Matemática", ("matematica", "conjuntos", "algebra", "geometria", "trigonometria", "funcao", "calculo", "probabilidade")),
        ("Física", ("fisica", "cinematica", "dinamica", "mecanica", "eletromagnetismo", "ondulatoria", "termologia", "optica")),
        ("Química", ("quimica", "estequiometria", "organica", "solucoes", "termoquimica", "eletroquimica", "atomistica")),
        ("Biologia", ("biologia", "citologia", "genetica", "ecologia", "fisiologia", "botanica", "evolucao")),
        ("História", ("historia", "brasil colonia", "imperio", "republica", "idade media", "revolucao")),
        ("Geografia", ("geografia", "geopolitica", "climatologia", "relevo", "urbanizacao", "hidrografia")),
        ("Filosofia", ("filosofia", "etica", "kant", "aristoteles", "platao", "epistemologia")),
        ("Sociologia", ("sociologia", "durkheim", "weber", "marx", "cidadania", "estratificacao")),
        ("Literatura", ("literatura", "modernismo", "romantismo", "realismo", "barroco")),
        ("Linguagens e Interpretação", ("linguagens", "portugues", "gramatica", "interpretacao", "sintaxe", "semantica")),
        ("Inglês", ("ingles", "english")),
        ("Espanhol", ("espanhol", "espanol")),
        ("Artes", ("artes", "vanguardas", "historia da arte")),
    ]
    sample_norm = db._normalize_text(f"{title} {title} {body[:1600]}")
    best_subj = ""
    best_hits = 0
    for subj_name, kws in subject_hints:
        hits = sum(1 for kw in kws if kw in sample_norm)
        if hits > best_hits:
            best_hits = hits
            best_subj = subj_name
    detected_subject = best_subj

    return {
        "detected_questions": detected_questions,
        "detected_subject": detected_subject,
        "detected_answer_key": detected_key,
        "has_embedded_answer_key": bool(detected_key),
    }


@app.get("/api/profiles/{profile_id}/exercise-lists")
async def api_list_exercise_lists(
    profile_id: int,
    subject: str | None = Query(default=None),
) -> dict[str, Any]:
    _require_profile(profile_id)
    all_lists = db.list_simulados(profile_id, kind="lista_exercicios")
    subjects = sorted({str(x.get("subject") or "").strip() for x in all_lists if str(x.get("subject") or "").strip()})
    filtered = (
        db.list_simulados(profile_id, kind="lista_exercicios", subject=subject)
        if subject
        else all_lists
    )
    return {
        "lists": filtered,
        "all_count": len(all_lists),
        "subjects": subjects,
        "attempts": db.list_simulado_attempts(profile_id, kind="lista_exercicios"),
        "error_reasons": db.ERROR_REASON_TACTICS,
    }


@app.post("/api/profiles/{profile_id}/exercise-lists", status_code=201)
async def api_create_exercise_list(
    profile_id: int,
    payload: schemas.ExerciseListCreateRequest,
) -> dict[str, Any]:
    _require_profile(profile_id)
    data = payload.model_dump()
    data["kind"] = "lista_exercicios"
    data["exam_category"] = "lista"
    data["exam_color"] = "Única"
    data["exam_type"] = f"Lista — {payload.subject.strip()}" if payload.subject.strip() else "Lista de Exercícios"
    created = db.create_simulado(profile_id, data)

    detection: dict[str, Any] = {"detected_questions": 0, "detected_subject": "", "has_embedded_answer_key": False}
    if payload.auto_detect_pdf and created.get("pdf_source"):
        try:
            pdf_bytes = await _load_simulado_pdf_bytes(profile_id, created)
            pdf_text = await asyncio.to_thread(_extract_text_from_pdf_bytes, pdf_bytes)
            del pdf_bytes
            if pdf_text:
                info = _analyze_exercise_list_pdf_text(pdf_text, created.get("title", ""))
                detection = {
                    "detected_questions": info["detected_questions"],
                    "detected_subject": info["detected_subject"],
                    "has_embedded_answer_key": info["has_embedded_answer_key"],
                    "answer_key_count": len(info["detected_answer_key"]),
                }
                new_q = info["detected_questions"] if info["detected_questions"] >= 2 else None
                new_subj = (info["detected_subject"] or None) if not payload.subject.strip() else None
                new_key = info["detected_answer_key"] if (info["detected_answer_key"] and not payload.answer_key) else None
                if new_q or new_subj or new_key:
                    refreshed = db.update_simulado_metadata(
                        profile_id,
                        int(created["id"]),
                        total_questions=new_q,
                        subject=new_subj,
                        answer_key=new_key,
                    )
                    if refreshed:
                        created = refreshed
        except Exception:
            pass

    created["detection"] = detection
    return created


@app.post("/api/profiles/{profile_id}/exercise-lists/{list_id}/detect-pdf")
async def api_detect_exercise_list_pdf(profile_id: int, list_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    sim = db.get_simulado(profile_id, list_id, include_answer_key=True)
    if not sim:
        raise HTTPException(status_code=404, detail="Lista de exercícios não encontrada.")
    pdf_bytes = await _load_simulado_pdf_bytes(profile_id, sim)
    pdf_text = await asyncio.to_thread(_extract_text_from_pdf_bytes, pdf_bytes)
    del pdf_bytes
    if not pdf_text.strip():
        raise HTTPException(status_code=400, detail="PDF escaneado ou sem texto selecionável para detecção automática.")
    info = _analyze_exercise_list_pdf_text(pdf_text, sim.get("title", ""))
    updated = db.update_simulado_metadata(
        profile_id,
        list_id,
        total_questions=info["detected_questions"] if info["detected_questions"] >= 1 else None,
        subject=info["detected_subject"] if (info["detected_subject"] and not sim.get("subject")) else None,
        answer_key=info["detected_answer_key"] or None,
    )
    return {
        "list": updated or sim,
        "detected_questions": info["detected_questions"],
        "detected_subject": info["detected_subject"],
        "has_embedded_answer_key": info["has_embedded_answer_key"],
        "answer_key_count": len(info["detected_answer_key"]),
    }


@app.post("/api/profiles/{profile_id}/simulados/attempts/{attempt_id}/import-answer-key")
async def api_import_simulado_answer_key(
    profile_id: int, attempt_id: int, payload: schemas.AnswerKeyImportRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    attempt = db.get_simulado_attempt(profile_id, attempt_id)
    if not attempt:
        raise HTTPException(status_code=404, detail="Tentativa de simulado não encontrada.")
    sim = db.get_simulado(profile_id, attempt["simulado_id"], include_answer_key=True)
    if not sim:
        raise HTTPException(status_code=404, detail="Simulado não encontrado.")

    source = (payload.source or "text").strip().lower()
    raw_text = ""

    if source == "text":
        raw_text = payload.text or ""
    elif source == "self_pdf":
        # Reuse pre-detected answer key OR extract directly from the list/simulado's own PDF!
        pre_key = sim.get("answer_key") or {}
        if pre_key:
            extracted_direct = {str(k): str(v).upper() for k, v in pre_key.items() if str(v).strip()}
        else:
            pdf_bytes = await _load_simulado_pdf_bytes(profile_id, sim)
            pdf_text = await asyncio.to_thread(_extract_text_from_pdf_bytes, pdf_bytes)
            del pdf_bytes
            info = _analyze_exercise_list_pdf_text(pdf_text, sim.get("title", ""))
            extracted_direct = info["detected_answer_key"]
        if not extracted_direct:
            raise HTTPException(
                status_code=400,
                detail="Não foi encontrado gabarito na última página deste PDF. Use as abas Colar, URL, Arquivo Local ou Telegram.",
            )
        if payload.apply:
            update_data: dict[str, Any] = {
                "answer_key": extracted_direct,
                "corrected": True,
                "status": "finalizado",
            }
            if payload.exam_color:
                update_data["exam_color"] = payload.exam_color
            db.update_simulado_attempt(profile_id, attempt_id, update_data)
        details = db.get_simulado_correction_details(profile_id, attempt_id)
        return {
            "extracted_key": extracted_direct,
            "extracted_count": len(extracted_direct),
            "count": len(extracted_direct),
            "correction": details,
        }
    elif source == "url":
        url = (payload.url or "").strip()
        if not url.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail="Informe uma URL válida iniciando com http:// ou https://.")
        try:
            content, ctype_raw = await _fetch_remote_url(url, timeout=30.0)
            ctype = ctype_raw.lower()
            if content[:4] == b"%PDF" or "application/pdf" in ctype or url.lower().endswith(".pdf"):
                raw_text = _extract_text_from_pdf_bytes(content)
            else:
                raw_text = content.decode("utf-8", errors="ignore")
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Não foi possível baixar o gabarito da URL: {exc}")
    elif source == "local":
        file_path = Path((payload.local_path or "").strip()).expanduser()
        if not file_path.is_file():
            raise HTTPException(status_code=404, detail=f"Arquivo local não encontrado: {file_path}")
        content = file_path.read_bytes()
        if content[:4] == b"%PDF" or file_path.suffix.lower() == ".pdf":
            raw_text = _extract_text_from_pdf_bytes(content)
        else:
            raw_text = content.decode("utf-8", errors="ignore")
    elif source == "telegram":
        if not payload.chat_id or not payload.message_id:
            raise HTTPException(status_code=400, detail="Informe o canal (chat_id) e a mensagem (message_id) do gabarito no Telegram.")
        try:
            content, mime = await telegram_manager.download_message_bytes(
                profile_id, str(payload.chat_id), int(payload.message_id), max_bytes=20 * 1024 * 1024
            )
            if content[:4] == b"%PDF" or "pdf" in (mime or "").lower():
                raw_text = _extract_text_from_pdf_bytes(content)
            else:
                raw_text = content.decode("utf-8", errors="ignore")
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Erro ao obter gabarito do Telegram: {exc}")
    else:
        raise HTTPException(status_code=400, detail=f"Fonte de gabarito inválida: {source}")

    extracted = _parse_answer_key_text(raw_text, total_questions=int(sim["total_questions"]))
    if not extracted:
        raise HTTPException(
            status_code=400,
            detail="Não consegui reconhecer letras de gabarito (A-E) nesta fonte. Tente colar no formato '1:A 2:B 3:C' ou 'ABCDE...'.",
        )

    if payload.apply:
        update_data: dict[str, Any] = {
            "answer_key": extracted,
            "corrected": True,
            "status": "finalizado",
        }
        if payload.exam_color:
            update_data["exam_color"] = payload.exam_color
        db.update_simulado_attempt(profile_id, attempt_id, update_data)

    details = db.get_simulado_correction_details(profile_id, attempt_id)
    return {
        "extracted_key": extracted,
        "extracted_count": len(extracted),
        "correction": details,
    }


@app.post("/api/profiles/{profile_id}/simulados/attempts/{attempt_id}/errors")
async def api_save_simulado_errors(
    profile_id: int,
    attempt_id: int,
    payload: schemas.SimuladoErrorClassificationRequest,
) -> dict[str, Any]:
    _require_profile(profile_id)
    try:
        return db.save_simulado_error_classifications(
            profile_id=profile_id,
            attempt_id=attempt_id,
            items=[it.model_dump() for it in payload.items],
            add_to_schedule=payload.add_to_schedule,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.api_route(
    "/api/profiles/{profile_id}/simulados/{simulado_id}/stream/pdf",
    methods=["GET", "HEAD"],
)
async def api_stream_simulado_pdf(
    profile_id: int, simulado_id: int, request: Request
) -> Response:
    _require_profile(profile_id)
    sim = db.get_simulado(profile_id, simulado_id, include_answer_key=False)
    if not sim:
        raise HTTPException(status_code=404, detail="Simulado não encontrado.")

    source = sim.get("pdf_source", "")
    if not source:
        raise HTTPException(status_code=404, detail="Este simulado não possui PDF vinculado.")

    range_header = request.headers.get("range")
    is_head = request.method == "HEAD"

    if source == "url":
        target_url = sim.get("pdf_path", "").strip()
        if not target_url.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail="URL de PDF inválida (use http:// ou https://).")
        disk_cache = _simulado_cache_path(simulado_id)
        if not disk_cache.is_file() or disk_cache.stat().st_size < 100:
            try:
                pdf_bytes, ctype_raw = await _fetch_remote_url(target_url, timeout=90.0, retries=3)
            except httpx.HTTPStatusError as exc:
                raise HTTPException(
                    status_code=502,
                    detail=f"O servidor da prova retornou erro HTTP {exc.response.status_code} para essa URL.",
                )
            except Exception as exc:
                err_msg = str(exc).strip() or type(exc).__name__
                raise HTTPException(
                    status_code=502,
                    detail=f"Servidor da prova instável ou sem resposta ({err_msg}). Clique em 'Tentar novamente'.",
                )
            if pdf_bytes[:4] != b"%PDF" and "application/pdf" not in ctype_raw.lower():
                raise HTTPException(
                    status_code=400,
                    detail="O link informado não retornou um arquivo PDF direto (retornou página HTML ou bloqueio). Use o link direto .pdf.",
                )
            SIMULADO_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            disk_cache.write_bytes(pdf_bytes)

        file_size = disk_cache.stat().st_size
        start, end, is_partial = parse_range_header(range_header, file_size)
        content_length = (end - start) + 1 if file_size > 0 else 0
        headers = {
            "Accept-Ranges": "bytes",
            "Content-Length": str(content_length),
            "Content-Type": "application/pdf",
            "Content-Disposition": 'inline; filename="simulado.pdf"',
        }
        status_code = 206 if is_partial else 200
        if is_partial:
            headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"
        if is_head:
            return Response(status_code=status_code, headers=headers)
        return StreamingResponse(
            stream_local_file_range(disk_cache, start, end),
            status_code=status_code,
            media_type="application/pdf",
            headers=headers,
        )

    if source == "local":
        file_path = Path(sim.get("pdf_path", "").strip()).expanduser()
        if not file_path.is_file():
            raise HTTPException(status_code=404, detail=f"Arquivo local não encontrado: {file_path}")
        file_size = file_path.stat().st_size
        start, end, is_partial = parse_range_header(range_header, file_size)
        content_length = (end - start) + 1 if file_size > 0 else 0
        headers = {
            "Accept-Ranges": "bytes",
            "Content-Length": str(content_length),
            "Content-Type": "application/pdf",
        }
        status_code = 206 if is_partial else 200
        if is_partial:
            headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"
        if is_head:
            return Response(status_code=status_code, headers=headers)
        return StreamingResponse(
            stream_local_file_range(file_path, start, end),
            status_code=status_code,
            media_type="application/pdf",
            headers=headers,
        )

    if source == "telegram":
        chat_id = sim.get("pdf_chat_id", "")
        message_id = sim.get("pdf_message_id")
        if not chat_id or not message_id:
            raise HTTPException(status_code=400, detail="Ponteiro do Telegram incompleto.")
        try:
            _, _, file_size, _ = await telegram_manager.get_message_media_meta(
                profile_id, chat_id, int(message_id)
            )
        except PermissionError as exc:
            raise HTTPException(status_code=401, detail=str(exc))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Erro ao consultar Telegram: {exc}")

        start, end, is_partial = parse_range_header(range_header, file_size)
        content_length = (end - start) + 1 if file_size > 0 else 0
        headers = {
            "Accept-Ranges": "bytes",
            "Content-Length": str(content_length),
            "Content-Type": "application/pdf",
        }
        status_code = 206 if is_partial else 200
        if is_partial:
            headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"
        if is_head:
            return Response(status_code=status_code, headers=headers)
        return StreamingResponse(
            telegram_manager.stream_range(profile_id, chat_id, int(message_id), start, end),
            status_code=status_code,
            media_type="application/pdf",
            headers=headers,
        )

    raise HTTPException(status_code=400, detail=f"Fonte de PDF desconhecida: {source}")


# ---------------------------------------------------------------------------
# Study Agent (Agente de Estudos)
# ---------------------------------------------------------------------------


@app.get("/api/profiles/{profile_id}/agent/messages")
async def api_agent_messages(
    profile_id: int, lesson_id: int | None = Query(default=None)
) -> list[dict[str, Any]]:
    _require_profile(profile_id)
    return db.list_chat_messages(profile_id, lesson_id=lesson_id)


@app.post("/api/profiles/{profile_id}/agent/chat", response_model=schemas.AgentChatResponse)
async def api_agent_chat(profile_id: int, payload: schemas.AgentChatRequest) -> dict[str, Any]:
    _require_profile(profile_id)
    return await agent_service.chat_with_agent(
        profile_id=profile_id,
        message=payload.message,
        lesson_id=payload.lesson_id,
        pdf_excerpt=payload.pdf_excerpt,
        reset_conversation=payload.reset_conversation,
    )


@app.delete("/api/profiles/{profile_id}/agent/messages")
async def api_agent_clear(profile_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    deleted = db.clear_chat_messages(profile_id)
    return {"cleared": deleted}


# ---------------------------------------------------------------------------
# Smart Course Summary & Sub-topic Organizer
# ---------------------------------------------------------------------------


@app.post("/api/profiles/{profile_id}/courses/{course_id}/organize")
async def api_organize_course(
    profile_id: int, course_id: int, payload: schemas.CourseOrganizeRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    try:
        return course_organizer.organize_course_into_divisions(
            profile_id=profile_id, course_id=course_id, apply=payload.apply
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/profiles/{profile_id}/courses/{course_id}/hierarchy")
async def api_course_hierarchy(profile_id: int, course_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    try:
        return course_organizer.build_course_hierarchy(profile_id=profile_id, course_id=course_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


# ---------------------------------------------------------------------------
# Question Bank (Banco de Questões), Error Notebook, Lists & 5-Pack Lesson Practice
# ---------------------------------------------------------------------------


@app.get("/api/profiles/{profile_id}/questions/facets")
async def api_question_facets(profile_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    questions_bank.ensure_seed_questions()
    is_owner = _is_owner_question_admin()
    return {
        "facets": db.get_question_bank_facets(profile_id),
        "lists": db.list_question_lists(profile_id),
        "xp": db.get_xp_summary(profile_id),
        "is_owner": is_owner,
        "can_import_telegram_questions": bool(is_owner and telegram_questions_importer is not None),
    }


@app.get("/api/profiles/{profile_id}/questions")
async def api_list_questions(
    profile_id: int,
    difficulty: str | None = Query(default=None),
    exam_category: str | None = Query(default=None),
    exam_name: str | None = Query(default=None),
    exam_edition: str | None = Query(default=None),
    exam_year: int | None = Query(default=None),
    subject: str | None = Query(default=None),
    topic: str | None = Query(default=None),
    topics: str | None = Query(default=None),
    subtopics: str | None = Query(default=None),
    status: str | None = Query(default=None),
    code: str | None = Query(default=None),
    search: str | None = Query(default=None),
    only_errors: bool = Query(default=False),
    only_unanswered: bool = Query(default=False),
    list_id: int | None = Query(default=None),
    random_order: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    _require_profile(profile_id)
    questions_bank.ensure_seed_questions()
    topic_list = [t.strip() for t in (topics or "").split("||") if t.strip()]
    subtopic_list = [s.strip() for s in (subtopics or "").split("||") if s.strip()]
    res = db.list_questions(
        profile_id=profile_id,
        difficulty=difficulty,
        exam_category=exam_category,
        exam_name=exam_name,
        exam_edition=exam_edition,
        exam_year=exam_year,
        subject=subject,
        topic=topic,
        topics=topic_list or None,
        subtopics=subtopic_list or None,
        status=status,
        code=code,
        search=search,
        only_errors=only_errors,
        only_unanswered=only_unanswered,
        list_id=list_id,
        random_order=random_order,
        limit=limit,
        offset=offset,
    )
    res["facets"] = db.get_question_bank_facets(profile_id)
    res["lists"] = db.list_question_lists(profile_id)
    res["xp"] = db.get_xp_summary(profile_id)
    is_owner = _is_owner_question_admin()
    res["is_owner"] = is_owner
    res["can_import_telegram_questions"] = bool(is_owner and telegram_questions_importer is not None)
    return res


@app.post("/api/profiles/{profile_id}/questions/import-official-archive")
async def api_import_official_archive(
    profile_id: int,
    target_count: int = Query(default=38000, ge=1000, le=55000),
) -> dict[str, Any]:
    _require_profile(profile_id)
    _require_owner_question_admin()
    try:
        res = await questions_bank.import_official_brazilian_archive(target_count=target_count)
        res["reclassified"] = questions_bank.reclassify_and_enrich_existing_bank()
        res["facets"] = db.get_question_bank_facets(profile_id)
        return res
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@app.post("/api/profiles/{profile_id}/questions/{question_id}/explain")
async def api_explain_question(profile_id: int, question_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    try:
        return await questions_bank.explain_question_with_ai(profile_id, question_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/profiles/{profile_id}/questions/export-pdf")
async def api_export_questions_pdf(
    profile_id: int,
    payload: dict[str, Any],
) -> Response:
    _require_profile(profile_id)
    questions_bank.ensure_seed_questions()

    quantity = max(1, min(200, int(payload.get("quantity") or 20)))
    random_order = bool(payload.get("random_order", False))
    include_answers = bool(payload.get("include_answers", True))
    title = str(payload.get("title") or "Lista do Banco de Questões").strip() or "Lista do Banco de Questões"

    topics_raw = payload.get("topics") or []
    subtopics_raw = payload.get("subtopics") or []
    if isinstance(topics_raw, str):
        topics_raw = [t.strip() for t in topics_raw.split("||") if t.strip()]
    if isinstance(subtopics_raw, str):
        subtopics_raw = [s.strip() for s in subtopics_raw.split("||") if s.strip()]

    exam_year = payload.get("exam_year")
    exam_year_int = int(exam_year) if str(exam_year or "").strip().isdigit() else None
    list_id = payload.get("list_id")
    list_id_int = int(list_id) if str(list_id or "").strip().isdigit() else None

    res = db.list_questions(
        profile_id=profile_id,
        difficulty=payload.get("difficulty") or None,
        exam_category=payload.get("exam_category") or None,
        exam_name=payload.get("exam_name") or None,
        exam_edition=payload.get("exam_edition") or None,
        exam_year=exam_year_int,
        subject=payload.get("subject") or None,
        topics=topics_raw or None,
        subtopics=subtopics_raw or None,
        status=payload.get("status") or None,
        code=payload.get("code") or None,
        search=payload.get("search") or None,
        only_errors=bool(payload.get("only_errors", False)),
        list_id=list_id_int,
        random_order=random_order,
        limit=quantity,
        offset=0,
    )
    items = res.get("items") or []
    if not items:
        raise HTTPException(status_code=400, detail="Nenhuma questão encontrada para gerar o PDF com esses filtros.")

    pdf_bytes = await asyncio.to_thread(
        questions_bank.generate_questions_pdf_bytes,
        title,
        items,
        include_answers,
    )
    safe_slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", title).strip("_")[:48] or "lista_questoes"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="Legacy_{safe_slug}.pdf"'},
    )


@app.get("/api/question-images/{source_type}/{item_key:path}")
async def api_serve_question_image(source_type: str, item_key: str) -> Response:
    if source_type not in ("local", "bsvaz", "unesp"):
        raise HTTPException(status_code=404, detail="Fonte de imagem inválida.")
    img_url = f"/api/question-images/{source_type}/{item_key}"
    resolved = await asyncio.to_thread(questions_bank.resolve_question_image_bytes, img_url)
    if not resolved:
        raise HTTPException(status_code=404, detail="Imagem da questão não disponível.")
    raw_bytes, mime = resolved
    return Response(
        content=raw_bytes,
        media_type=mime,
        headers={"Cache-Control": "public, max-age=31536000"},
    )


@app.post("/api/profiles/{profile_id}/questions", status_code=201)
async def api_create_question(
    profile_id: int, payload: schemas.QuestionCreateRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    _require_owner_question_admin()
    return db.create_question(profile_id, payload.model_dump())


@app.post("/api/profiles/{profile_id}/questions/{question_id}/attempt")
async def api_answer_question(
    profile_id: int, question_id: int, payload: schemas.QuestionAttemptRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    res = db.record_question_attempt(
        profile_id=profile_id,
        question_id=question_id,
        selected_option=payload.selected_option,
        elapsed_seconds=payload.elapsed_seconds,
        add_to_error_notebook=payload.add_to_error_notebook,
    )
    if not res:
        raise HTTPException(status_code=404, detail="Questão não encontrada.")
    return res


@app.post("/api/profiles/{profile_id}/questions/{question_id}/error-notebook")
async def api_toggle_error_notebook(
    profile_id: int, question_id: int, payload: schemas.QuestionErrorToggleRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    return db.toggle_question_error_notebook(profile_id, question_id, payload.in_notebook)


@app.post("/api/profiles/{profile_id}/questions/import-enem")
async def api_import_enem_questions(
    profile_id: int, payload: schemas.QuestionImportEnemRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    _require_owner_question_admin()
    try:
        return await questions_bank.import_enem_archive_year(year=payload.year, limit=payload.limit)
    except ValueError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@app.post("/api/profiles/{profile_id}/questions/import-pdf")
async def api_import_pdf_questions(
    profile_id: int, payload: schemas.QuestionImportPdfRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    _require_owner_question_admin()
    try:
        return questions_bank.import_questions_from_local_pdf(
            pdf_path=payload.pdf_path,
            exam_name=payload.exam_name,
            exam_year=payload.exam_year,
            exam_category=payload.exam_category,
            difficulty=payload.difficulty,
            subject=payload.subject,
            profile_id=profile_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/profiles/{profile_id}/questions/telegram-sources")
async def api_questions_telegram_sources(profile_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    _require_owner_question_admin()
    if telegram_questions_importer is None:
        raise HTTPException(status_code=404, detail="Módulo privado de importação indisponível.")
    try:
        return await telegram_questions_importer.list_telegram_question_sources(profile_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/profiles/{profile_id}/questions/telegram-sources/{chat_id}/preview")
async def api_questions_telegram_preview(
    profile_id: int,
    chat_id: str,
    topic_id: int | None = Query(default=None),
) -> dict[str, Any]:
    _require_profile(profile_id)
    _require_owner_question_admin()
    if telegram_questions_importer is None:
        raise HTTPException(status_code=404, detail="Módulo privado de importação indisponível.")
    try:
        return await telegram_questions_importer.preview_telegram_question_source(
            profile_id=profile_id,
            chat_id=chat_id,
            topic_id=topic_id,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/profiles/{profile_id}/questions/telegram-import", status_code=202)
async def api_questions_telegram_import_start(
    profile_id: int,
    payload: schemas.TelegramQuestionsImportRequest,
) -> dict[str, Any]:
    _require_profile(profile_id)
    _require_owner_question_admin()
    if telegram_questions_importer is None:
        raise HTTPException(status_code=404, detail="Módulo privado de importação indisponível.")
    return telegram_questions_importer.start_import_job(
        profile_id=profile_id,
        chat_id=payload.chat_id,
        chat_name=payload.chat_name,
        topic_ids=payload.topic_ids,
        use_ai=payload.use_ai,
        fast_mode=payload.fast_mode,
        ai_model=payload.ai_model,
        concurrency=payload.concurrency,
        max_pdfs=payload.max_pdfs,
        skip_processed=payload.skip_processed,
        sync_internal_archive=payload.sync_internal_archive,
        keep_awake=payload.keep_awake,
        default_exam_category=payload.default_exam_category,
    )


@app.get("/api/profiles/{profile_id}/questions/telegram-import-active")
async def api_questions_telegram_import_active(profile_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    _require_owner_question_admin()
    if telegram_questions_importer is None:
        return {"job": None}
    return {"job": telegram_questions_importer.get_active_or_latest_job(profile_id)}


@app.get("/api/profiles/{profile_id}/questions/telegram-import/{job_id}")
async def api_questions_telegram_import_status(profile_id: int, job_id: str) -> dict[str, Any]:
    _require_profile(profile_id)
    _require_owner_question_admin()
    if telegram_questions_importer is None:
        raise HTTPException(status_code=404, detail="Módulo privado de importação indisponível.")
    job = telegram_questions_importer.get_job_status(job_id)
    if not job or int(job.get("profile_id") or 0) != profile_id:
        raise HTTPException(status_code=404, detail="Tarefa de importação não encontrada.")
    return job


@app.post("/api/profiles/{profile_id}/questions/telegram-import/{job_id}/cancel")
async def api_questions_telegram_import_cancel(profile_id: int, job_id: str) -> dict[str, Any]:
    _require_profile(profile_id)
    _require_owner_question_admin()
    if telegram_questions_importer is None:
        raise HTTPException(status_code=404, detail="Módulo privado de importação indisponível.")
    job = telegram_questions_importer.cancel_job(job_id)
    if not job or int(job.get("profile_id") or 0) != profile_id:
        raise HTTPException(status_code=404, detail="Tarefa de importação não encontrada.")
    return job


@app.get("/api/profiles/{profile_id}/lessons/{lesson_id}/practice-questions")
async def api_lesson_practice_questions(profile_id: int, lesson_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    try:
        return await questions_bank.get_lesson_practice_5pack(profile_id, lesson_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/profiles/{profile_id}/question-lists")
async def api_list_question_lists(profile_id: int) -> list[dict[str, Any]]:
    _require_profile(profile_id)
    return db.list_question_lists(profile_id)


@app.post("/api/profiles/{profile_id}/question-lists", status_code=201)
async def api_create_question_list(
    profile_id: int, payload: schemas.QuestionListCreateRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    return db.create_question_list(
        profile_id=profile_id,
        name=payload.name,
        description=payload.description,
        question_ids=payload.question_ids,
    )


@app.post("/api/profiles/{profile_id}/question-lists/{list_id}/items")
async def api_add_question_to_list(
    profile_id: int, list_id: int, payload: schemas.QuestionListItemAddRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    try:
        return db.add_question_to_list(profile_id, list_id, payload.question_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.delete("/api/profiles/{profile_id}/question-lists/{list_id}/items/{question_id}")
async def api_remove_question_from_list(
    profile_id: int, list_id: int, question_id: int
) -> dict[str, Any]:
    _require_profile(profile_id)
    if not db.remove_question_from_list(profile_id, list_id, question_id):
        raise HTTPException(status_code=404, detail="Item não encontrado na lista.")
    return {"deleted": True}


@app.delete("/api/profiles/{profile_id}/question-lists/{list_id}")
async def api_delete_question_list(profile_id: int, list_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    if not db.delete_question_list(profile_id, list_id):
        raise HTTPException(status_code=404, detail="Lista não encontrada.")
    return {"deleted": True}


# ---------------------------------------------------------------------------
# XP & Medals (100% automático)
# ---------------------------------------------------------------------------


@app.get("/api/profiles/{profile_id}/xp")
async def api_get_xp(profile_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    return db.record_daily_access_xp(profile_id)


# ---------------------------------------------------------------------------
# Metas, Hábitos & Humor Semanal
# ---------------------------------------------------------------------------


@app.get("/api/profiles/{profile_id}/metas")
async def api_get_metas(
    profile_id: int, week_start: str | None = Query(default=None)
) -> dict[str, Any]:
    _require_profile(profile_id)
    return db.get_metas_week(profile_id, week_start_str=week_start)


@app.post("/api/profiles/{profile_id}/habits", status_code=201)
async def api_create_habit(
    profile_id: int, payload: schemas.HabitCreateRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    return db.create_habit(profile_id, payload.model_dump())


@app.delete("/api/profiles/{profile_id}/habits/{habit_id}")
async def api_delete_habit(profile_id: int, habit_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    if not db.delete_habit(profile_id, habit_id):
        raise HTTPException(status_code=404, detail="Hábito não encontrado.")
    return {"deleted": True}


@app.post("/api/profiles/{profile_id}/habits/{habit_id}/toggle")
async def api_toggle_habit(
    profile_id: int, habit_id: int, payload: schemas.HabitToggleRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    try:
        return db.toggle_habit_log(profile_id, habit_id, payload.log_date, payload.completed)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/profiles/{profile_id}/mood")
async def api_set_mood(profile_id: int, payload: schemas.MoodLogRequest) -> dict[str, Any]:
    _require_profile(profile_id)
    return db.set_mood_log(
        profile_id, payload.log_date, payload.mood_score, payload.mood_label, payload.notes
    )


@app.post("/api/profiles/{profile_id}/goals", status_code=201)
async def api_create_goal(profile_id: int, payload: schemas.GoalCreateRequest) -> dict[str, Any]:
    _require_profile(profile_id)
    return db.create_goal(profile_id, payload.model_dump())


@app.patch("/api/profiles/{profile_id}/goals/{goal_id}")
async def api_update_goal(
    profile_id: int, goal_id: int, payload: schemas.GoalUpdateRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    updated = db.update_goal(profile_id, goal_id, payload.model_dump(exclude_unset=True))
    if not updated:
        raise HTTPException(status_code=404, detail="Meta não encontrada.")
    return updated


@app.delete("/api/profiles/{profile_id}/goals/{goal_id}")
async def api_delete_goal(profile_id: int, goal_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    if not db.delete_goal(profile_id, goal_id):
        raise HTTPException(status_code=404, detail="Meta não encontrada.")
    return {"deleted": True}


# ---------------------------------------------------------------------------
# Study Cycles (1h Blocks) & Routine Schedule with Post-Date Review Phase
# ---------------------------------------------------------------------------


@app.get("/api/profiles/{profile_id}/study-cycle")
async def api_get_study_cycle(profile_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    return cycle_engine.suggest_cycle_subjects(profile_id)


@app.post("/api/profiles/{profile_id}/study-cycle/build")
async def api_build_study_cycle(
    profile_id: int, payload: schemas.StudyCycleBuildRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    return cycle_engine.build_study_cycle(profile_id, payload.model_dump())


@app.post("/api/profiles/{profile_id}/study-cycle/subjects/{subject_id}/toggle")
async def api_toggle_cycle_session(
    profile_id: int, subject_id: int, payload: schemas.StudyCycleToggleSessionRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    res = db.toggle_cycle_subject_session(profile_id, subject_id, payload.session_index)
    if not res:
        raise HTTPException(status_code=404, detail="Matéria do ciclo não encontrada.")
    return {"cycle": res}


@app.post("/api/profiles/{profile_id}/study-cycle/advance-round")
async def api_advance_cycle_round(profile_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    res = db.advance_study_cycle_round(profile_id)
    if not res:
        raise HTTPException(status_code=404, detail="Nenhum ciclo de estudos ativo.")
    return {"cycle": res}


# ---------------------------------------------------------------------------
# Study Methods (Pomodoro & Feynman)
# ---------------------------------------------------------------------------


@app.get("/api/profiles/{profile_id}/methods/summary")
async def api_methods_summary(profile_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    return {
        "pomodoro": db.get_pomodoro_summary(profile_id),
        "feynman_notes": db.list_feynman_notes(profile_id),
    }


@app.post("/api/profiles/{profile_id}/methods/pomodoro/complete", status_code=201)
async def api_pomodoro_complete(
    profile_id: int, payload: schemas.PomodoroCompleteRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    sess = db.record_pomodoro_session(
        profile_id=profile_id,
        focus_minutes=payload.focus_minutes,
        context_kind=payload.context_kind,
        context_title=payload.context_title,
    )
    return {"session": sess, "summary": db.get_pomodoro_summary(profile_id)}


@app.get("/api/profiles/{profile_id}/methods/feynman")
async def api_list_feynman(
    profile_id: int, lesson_id: int | None = Query(default=None)
) -> list[dict[str, Any]]:
    _require_profile(profile_id)
    return db.list_feynman_notes(profile_id, lesson_id=lesson_id)


@app.post("/api/profiles/{profile_id}/methods/feynman", status_code=201)
async def api_save_feynman(
    profile_id: int, payload: schemas.FeynmanNoteSaveRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    return db.save_feynman_note(profile_id, payload.model_dump())


@app.delete("/api/profiles/{profile_id}/methods/feynman/{note_id}")
async def api_delete_feynman(profile_id: int, note_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    if not db.delete_feynman_note(profile_id, note_id):
        raise HTTPException(status_code=404, detail="Ficha Feynman não encontrada.")
    return {"deleted": True}


# ---------------------------------------------------------------------------
# Library (PDF & EPUB Books) + Owner-Only Telegram Importer
# ---------------------------------------------------------------------------


@app.get("/api/profiles/{profile_id}/library/books")
async def api_list_library_books(
    profile_id: int,
    section: str | None = Query(default=None),
    category: str | None = Query(default=None),
    author: str | None = Query(default=None),
    search: str | None = Query(default=None),
    file_format: str | None = Query(default=None),
) -> dict[str, Any]:
    _require_profile(profile_id)
    sync_info = await asyncio.to_thread(
        library_service.sync_shared_library_catalog_for_profile, profile_id, False
    )
    res = db.list_library_books(
        profile_id,
        section=section,
        category=category,
        author=author,
        search=search,
        file_format=file_format,
    )
    res["study_categories"] = library_service.STUDY_CATEGORIES
    res["leisure_categories"] = library_service.LEISURE_CATEGORIES
    res["shared_catalog_count"] = int(sync_info.get("catalog_total") or 0)
    can_tg_lib = bool(_is_owner_question_admin() and telegram_library_importer is not None)
    res["can_import_telegram_library"] = can_tg_lib
    res["can_publish_library_releases"] = bool(
        _is_owner_question_admin() and library_release_publisher is not None
    )
    if can_tg_lib:
        active_lib_job = telegram_library_importer.get_active_or_latest_library_job(profile_id)
        res["active_library_import_job"] = (
            active_lib_job if (active_lib_job and active_lib_job.get("status") == "running") else None
        )
    else:
        res["active_library_import_job"] = None
    return res


@app.post("/api/profiles/{profile_id}/library/sync-catalog")
async def api_sync_shared_library_catalog(
    profile_id: int, payload: schemas.LibraryCatalogSyncRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    return await asyncio.to_thread(
        library_service.sync_shared_library_catalog_for_profile,
        profile_id,
        bool(payload.restore_dismissed),
    )


@app.post("/api/profiles/{profile_id}/library/reanalyze")
async def api_reanalyze_library_books(profile_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    return await asyncio.to_thread(library_service.reanalyze_profile_library_books, profile_id)


@app.post("/api/profiles/{profile_id}/library/books/upload", status_code=201)
async def api_upload_library_book(
    profile_id: int,
    request: Request,
    filename: str = Query(default="livro.pdf", max_length=260),
    title: str = Query(default="", max_length=220),
    author: str = Query(default="", max_length=160),
    section: str = Query(default="", max_length=20),
    category: str = Query(default="", max_length=80),
    series_name: str = Query(default="", max_length=180),
) -> dict[str, Any]:
    """Low-RAM streaming upload of .pdf or .epub (no python-multipart needed)."""
    _require_profile(profile_id)
    orig_name = filename or "livro.pdf"
    ext = Path(orig_name).suffix.lower()
    if ext not in (".pdf", ".epub"):
        raise HTTPException(status_code=400, detail="Envie somente arquivos .pdf ou .epub.")

    dest_dir = library_service.LIBRARY_STORAGE_DIR / f"profile_{profile_id}"
    dest_dir.mkdir(parents=True, exist_ok=True)
    safe_stem = re.sub(r"[^\w.\-\s()À-ÿ]+", "_", Path(orig_name).stem).strip(" .")[:110] or "livro"
    dest_path = dest_dir / f"{safe_stem}_{int(datetime.now().timestamp())}{ext}"
    written = 0
    with open(dest_path, "wb") as fout:
        async for chunk in request.stream():
            if chunk:
                fout.write(chunk)
                written += len(chunk)
    if written == 0:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Arquivo vazio.")

    try:
        return await asyncio.to_thread(
            library_service.register_local_book,
            profile_id=profile_id,
            file_path=dest_path,
            original_name=orig_name,
            title_override=title,
            author_override=author,
            section_override=section,
            category_override=category,
            series_override=series_name,
            source_type="upload",
        )
    except ValueError as exc:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/profiles/{profile_id}/library/books/local", status_code=201)
async def api_add_local_library_book(
    profile_id: int, payload: schemas.LibraryBookLocalAddRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    fp = Path(payload.local_path).expanduser()
    if not fp.exists() or not fp.is_file():
        raise HTTPException(status_code=404, detail="Arquivo não encontrado no caminho informado.")
    try:
        return await asyncio.to_thread(
            library_service.register_local_book,
            profile_id=profile_id,
            file_path=fp,
            original_name=fp.name,
            title_override=payload.title,
            author_override=payload.author,
            section_override=payload.section,
            category_override=payload.category,
            series_override=payload.series_name,
            source_type="local",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.patch("/api/profiles/{profile_id}/library/books/{book_id}")
async def api_update_library_book(
    profile_id: int, book_id: int, payload: schemas.LibraryBookProgressUpdateRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    updated = db.update_library_book_progress(
        profile_id=profile_id,
        book_id=book_id,
        current_page=payload.current_page,
        total_pages=payload.total_pages,
        current_chapter=payload.current_chapter,
        progress_percent=payload.progress_percent,
        title=payload.title,
        author=payload.author,
        section=payload.section,
        category=payload.category,
        series_name=payload.series_name,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Livro não encontrado.")
    return updated


@app.delete("/api/profiles/{profile_id}/library/books/{book_id}")
async def api_delete_library_book(profile_id: int, book_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    if not db.delete_library_book(profile_id, book_id):
        raise HTTPException(status_code=404, detail="Livro não encontrado.")
    return {"deleted": True}


@app.get("/api/profiles/{profile_id}/library/books/{book_id}/cover")
async def api_library_book_cover(profile_id: int, book_id: int) -> Response:
    _require_profile(profile_id)
    book = db.get_library_book(profile_id, book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Livro não encontrado.")
    cover_path = await library_service.ensure_book_cover(profile_id, book)
    if not cover_path or not cover_path.exists():
        raise HTTPException(status_code=404, detail="Capa indisponível.")
    return FileResponse(
        path=str(cover_path),
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/api/profiles/{profile_id}/lessons/{lesson_id}/thumb")
async def api_lesson_thumbnail(profile_id: int, lesson_id: int) -> Response:
    _require_profile(profile_id)
    lesson = db.get_lesson(profile_id, lesson_id)
    if not lesson:
        raise HTTPException(status_code=404, detail="Aula não encontrada.")
    thumb_path = await library_service.ensure_lesson_thumb(profile_id, lesson)
    if not thumb_path or not thumb_path.exists():
        raise HTTPException(status_code=404, detail="Thumbnail indisponível.")
    return FileResponse(
        path=str(thumb_path),
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.api_route("/api/profiles/{profile_id}/library/books/{book_id}/file", methods=["GET", "HEAD"])
async def api_serve_library_book_file(profile_id: int, book_id: int, request: Request) -> Response:
    _require_profile(profile_id)
    book = db.get_library_book(profile_id, book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Livro não encontrado.")
    try:
        fp = await library_service.ensure_book_local_file(profile_id, book)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    mime = "application/epub+zip" if book.get("file_format") == "epub" else "application/pdf"
    file_size = fp.stat().st_size
    try:
        start, end, is_partial = parse_range_header(request.headers.get("range"), file_size)
    except ValueError:
        raise HTTPException(status_code=416, detail="Range inválido.")
    headers = {
        "Accept-Ranges": "bytes",
        "Content-Length": str(end - start + 1),
        "Content-Type": mime,
        "Content-Disposition": f'inline; filename="livro.{book.get("file_format") or "pdf"}"',
    }
    status_code = 206 if is_partial else 200
    if is_partial:
        headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"
    if request.method == "HEAD":
        return Response(status_code=status_code, headers=headers)
    return StreamingResponse(
        stream_local_file_range(fp, start, end),
        status_code=status_code,
        media_type=mime,
        headers=headers,
    )


@app.get("/api/profiles/{profile_id}/library/books/{book_id}/epub")
async def api_read_library_epub_chapter(
    profile_id: int, book_id: int, chapter: int = Query(default=0, ge=0)
) -> dict[str, Any]:
    _require_profile(profile_id)
    book = db.get_library_book(profile_id, book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Livro não encontrado.")
    if book.get("file_format") != "epub":
        raise HTTPException(status_code=400, detail="Este livro não é EPUB.")
    try:
        fp = await library_service.ensure_book_local_file(profile_id, book)
        data = await asyncio.to_thread(library_service.read_epub_content, fp, chapter)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"book": book, **data}


# Owner-only Telegram Library Importer endpoints (protected by _require_owner_question_admin)
@app.get("/api/profiles/{profile_id}/library/telegram-sources")
async def api_library_telegram_sources(profile_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    _require_owner_question_admin()
    if telegram_library_importer is None:
        raise HTTPException(status_code=403, detail="Módulo privado de importação de biblioteca indisponível.")
    return await telegram_library_importer.list_telegram_library_sources(profile_id)


@app.get("/api/profiles/{profile_id}/library/telegram-preview")
async def api_library_telegram_preview(
    profile_id: int, chat_id: str = Query(..., min_length=1)
) -> dict[str, Any]:
    _require_profile(profile_id)
    _require_owner_question_admin()
    if telegram_library_importer is None:
        raise HTTPException(status_code=403, detail="Módulo privado de importação de biblioteca indisponível.")
    try:
        return await telegram_library_importer.preview_telegram_library_source(profile_id, chat_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/profiles/{profile_id}/library/telegram-import")
async def api_library_telegram_import(
    profile_id: int, payload: schemas.TelegramLibraryImportRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    _require_owner_question_admin()
    if telegram_library_importer is None:
        raise HTTPException(status_code=403, detail="Módulo privado de importação de biblioteca indisponível.")
    return telegram_library_importer.start_library_import_job(
        profile_id=profile_id,
        chat_id=payload.chat_id,
        topic_ids=payload.topic_ids or None,
        section_override=payload.section_override,
        category_override=payload.category_override,
        limit_books=payload.limit_books,
        keep_awake=bool(payload.keep_awake),
    )


@app.get("/api/profiles/{profile_id}/library/telegram-import/active")
async def api_library_telegram_import_active(profile_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    _require_owner_question_admin()
    if telegram_library_importer is None:
        raise HTTPException(status_code=403, detail="Módulo privado indisponível.")
    return {"job": telegram_library_importer.get_active_or_latest_library_job(profile_id)}


@app.get("/api/profiles/{profile_id}/library/telegram-import/{job_id}")
async def api_library_telegram_import_status(profile_id: int, job_id: str) -> dict[str, Any]:
    _require_profile(profile_id)
    _require_owner_question_admin()
    if telegram_library_importer is None:
        raise HTTPException(status_code=403, detail="Módulo privado indisponível.")
    job = telegram_library_importer.get_library_job_status(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Tarefa de importação não encontrada.")
    return job


@app.post("/api/profiles/{profile_id}/library/telegram-import/{job_id}/cancel")
async def api_library_telegram_import_cancel(profile_id: int, job_id: str) -> dict[str, Any]:
    _require_profile(profile_id)
    _require_owner_question_admin()
    if telegram_library_importer is None:
        raise HTTPException(status_code=403, detail="Módulo privado indisponível.")
    job = telegram_library_importer.cancel_library_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Tarefa de importação não encontrada.")
    return job


# Owner-only GitHub Releases Library Publisher endpoints (protected by _require_owner_question_admin)
@app.get("/api/profiles/{profile_id}/library/releases/status")
async def api_library_releases_status(profile_id: int) -> dict[str, Any]:
    _require_profile(profile_id)
    _require_owner_question_admin()
    if library_release_publisher is None:
        raise HTTPException(status_code=403, detail="Módulo privado de publicação em Releases indisponível.")
    return await asyncio.to_thread(library_release_publisher.get_publisher_status, profile_id)


@app.post("/api/profiles/{profile_id}/library/releases/publish")
async def api_library_releases_publish(
    profile_id: int, payload: schemas.LibraryReleasePublishRequest
) -> dict[str, Any]:
    _require_profile(profile_id)
    _require_owner_question_admin()
    if library_release_publisher is None:
        raise HTTPException(status_code=403, detail="Módulo privado de publicação em Releases indisponível.")
    return library_release_publisher.start_publish_job(
        profile_id=profile_id,
        repo=payload.repo,
        republish_existing=bool(payload.republish_existing),
        book_ids=payload.book_ids or None,
    )


@app.get("/api/profiles/{profile_id}/library/releases/publish/{job_id}")
async def api_library_releases_publish_status(profile_id: int, job_id: str) -> dict[str, Any]:
    _require_profile(profile_id)
    _require_owner_question_admin()
    if library_release_publisher is None:
        raise HTTPException(status_code=403, detail="Módulo privado indisponível.")
    job = library_release_publisher.get_publish_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Tarefa de publicação não encontrada.")
    return job


@app.post("/api/profiles/{profile_id}/library/releases/publish/{job_id}/cancel")
async def api_library_releases_publish_cancel(profile_id: int, job_id: str) -> dict[str, Any]:
    _require_profile(profile_id)
    _require_owner_question_admin()
    if library_release_publisher is None:
        raise HTTPException(status_code=403, detail="Módulo privado indisponível.")
    job = library_release_publisher.cancel_publish_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Tarefa de publicação não encontrada.")
    return job


@app.delete("/api/profiles/{profile_id}/library/releases/catalog/{catalog_id}")
async def api_library_releases_remove_from_catalog(profile_id: int, catalog_id: str) -> dict[str, Any]:
    _require_profile(profile_id)
    _require_owner_question_admin()
    if library_release_publisher is None:
        raise HTTPException(status_code=403, detail="Módulo privado indisponível.")
    return await asyncio.to_thread(library_release_publisher.remove_book_from_shared_catalog, catalog_id)
