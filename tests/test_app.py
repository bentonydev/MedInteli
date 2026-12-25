"""End-to-end verification tests for Estudo Local."""

from __future__ import annotations

import os
import socket
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import agent_service, database as db, questions_bank
from app.main import app
from app.telegram_service import parse_range_header
from run import find_available_port


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from app import jira_service, library_service

    db_file = tmp_path / "test_estudos.db"
    monkeypatch.setenv("DB_PATH", str(db_file))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    # Isolate private owner Jira/Sheets config & live shared library catalog during unit tests
    monkeypatch.setattr(jira_service, "LOCAL_CONFIG_FILE", tmp_path / "jira_config.local.json")
    monkeypatch.setattr(jira_service, "VERSION_FILE", tmp_path / "version.json")
    monkeypatch.setattr(library_service, "SHARED_LIBRARY_CATALOG_PATH", tmp_path / "empty_acervo_biblioteca.json")
    db.init_db()
    with TestClient(app) as c:
        yield c


def test_health_and_spa(client: TestClient):
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"

    html = client.get("/")
    assert html.status_code == 200
    assert "Legacy" in html.text
    assert Path(questions_bank.BUNDLED_ARCHIVE_PATH).exists()
    assert "Meus Cursos" in html.text
    assert "Áreas &amp; Cursos" not in html.text


def test_telegram_import_pairing_remove_and_restore_progress(client: TestClient):
    p = client.post("/api/profiles", json={"name": "Thorzinho", "avatar": "stethoscope"}).json()
    pid = p["id"]

    # Confirm Telethon is detected as available in this venv
    tg_status = client.get(f"/api/profiles/{pid}/telegram/status").json()
    assert tg_status["available"] is True

    # Import a channel/topic with matching Video + PDF filenames (auto-creates course in Meus Cursos)
    imp = client.post(
        f"/api/profiles/{pid}/telegram/import",
        json={
            "chat_id": "-1001234567890",
            "chat_name": "MedCurso Cardiologia",
            "topic_id": 42,
            "topic_name": "Arritmias",
            "pair_video_pdf": True,
            "items": [
                {
                    "chat_id": "-1001234567890",
                    "message_id": 102,
                    "title": "Aula 01 - ECG",
                    "filename": "Aula 01 - ECG.pdf",
                    "media_kind": "pdf",
                    "file_size": 500000,
                },
                {
                    "chat_id": "-1001234567890",
                    "message_id": 101,
                    "title": "Aula 01 - ECG",
                    "filename": "Aula 01 - ECG.mp4",
                    "media_kind": "video",
                    "file_size": 50000000,
                    "estimated_minutes": 45,
                },
                {
                    "chat_id": "-1001234567890",
                    "message_id": 105,
                    "title": "Aula 02 - Fibrilacao Atrial",
                    "filename": "Aula 02 - Fibrilacao Atrial.mp4",
                    "media_kind": "video",
                    "file_size": 40000000,
                    "estimated_minutes": 35,
                },
            ],
        },
    )
    assert imp.status_code == 200
    body = imp.json()
    assert body["created_course"] is True
    assert body["course"]["name"] == "Arritmias (MedCurso Cardiologia)"
    # Aula 01 video + PDF got paired into 1 split-screen lesson, plus Aula 02 = 2 lessons total
    assert body["created_count"] == 2
    assert body["paired_count"] == 1
    course_id = body["course"]["id"]

    lessons = client.get(f"/api/profiles/{pid}/lessons?area_id={course_id}").json()
    assert len(lessons) == 2
    aula1 = lessons[0]
    assert aula1["video_source"] == "telegram"
    assert aula1["pdf_source"] == "telegram"

    # Simulate studying Aula 01 (progress + PDF page + notes + completed)
    upd = client.patch(
        f"/api/profiles/{pid}/lessons/{aula1['id']}",
        json={
            "video_position_sec": 745,
            "pdf_page": 9,
            "notes": "Lembrar criterios de QRS estreito",
            "completed": 1,
        },
    )
    assert upd.status_code == 200

    # Remove the course from Meus Cursos preserving progress memory
    rem = client.delete(f"/api/profiles/{pid}/courses/{course_id}?keep_progress=true")
    assert rem.status_code == 200
    assert rem.json()["progress_preserved"] is True
    assert len(client.get(f"/api/profiles/{pid}/courses").json()) == 0

    # Re-import the same topic later -> progress MUST be restored automatically!
    reimp = client.post(
        f"/api/profiles/{pid}/telegram/import",
        json={
            "chat_id": "-1001234567890",
            "chat_name": "MedCurso Cardiologia",
            "topic_id": 42,
            "topic_name": "Arritmias",
            "pair_video_pdf": True,
            "items": [
                {
                    "chat_id": "-1001234567890",
                    "message_id": 101,
                    "title": "Aula 01 - ECG",
                    "filename": "Aula 01 - ECG.mp4",
                    "media_kind": "video",
                },
                {
                    "chat_id": "-1001234567890",
                    "message_id": 102,
                    "title": "Aula 01 - ECG",
                    "filename": "Aula 01 - ECG.pdf",
                    "media_kind": "pdf",
                },
            ],
        },
    )
    assert reimp.status_code == 200
    assert reimp.json()["restored_progress_count"] == 1
    new_course_id = reimp.json()["course"]["id"]
    restored = client.get(f"/api/profiles/{pid}/lessons?area_id={new_course_id}").json()[0]
    assert restored["completed"] == 1
    assert restored["video_position_sec"] == 745
    assert restored["pdf_page"] == 9
    assert "QRS estreito" in restored["notes"]


def test_smart_nfd_pdf_pairing_and_course_endpoint(client: TestClient):
    p = client.post("/api/profiles", json={"name": "Estudante"}).json()
    pid = p["id"]
    c = client.post(f"/api/profiles/{pid}/courses", json={"name": "Redação"}).json()
    cid = c["id"]

    # Create standalone video (NFD accents, hyphen) and standalone PDF (NFC accents, underscore)
    v = client.post(
        f"/api/profiles/{pid}/lessons",
        json={
            "area_id": cid,
            "title": "AULA 2 - COMO LER UMA PROPOSTA DE REDAC\u0327A\u0303O",
            "estimated_minutes": 92,
            "video_source": "telegram",
            "video_chat_id": "-100999",
            "video_message_id": 201,
        },
    ).json()
    client.post(
        f"/api/profiles/{pid}/lessons",
        json={
            "area_id": cid,
            "title": "AULA 2_ COMO LER UMA PROPOSTA DE REDA\u00c7\u00c3O.pdf",
            "estimated_minutes": 25,
            "pdf_source": "telegram",
            "pdf_chat_id": "-100999",
            "pdf_message_id": 202,
        },
    )

    pair_res = client.post(f"/api/profiles/{pid}/courses/{cid}/pair-pdfs")
    assert pair_res.status_code == 200
    assert pair_res.json()["paired_count"] == 1

    lessons = client.get(f"/api/profiles/{pid}/lessons?area_id={cid}").json()
    assert len(lessons) == 1
    assert lessons[0]["id"] == v["id"]
    assert lessons[0]["video_source"] == "telegram"
    assert lessons[0]["pdf_source"] == "telegram"
    assert "COMO LER UMA PROPOSTA" in lessons[0]["pdf_title"]


def test_ebbinghaus_reviews_and_daily_pdf_task_on_completion(client: TestClient):
    p = client.post("/api/profiles", json={"name": "Marina"}).json()
    pid = p["id"]
    c = client.post(f"/api/profiles/{pid}/courses", json={"name": "Redação"}).json()
    l = client.post(
        f"/api/profiles/{pid}/lessons",
        json={
            "area_id": c["id"],
            "title": "AULA 2 - COMO LER UMA PROPOSTA",
            "video_source": "telegram",
            "pdf_source": "telegram",
            "pdf_title": "AULA 2_ COMO LER.pdf",
        },
    ).json()

    # Mark lesson completed
    done = client.patch(f"/api/profiles/{pid}/lessons/{l['id']}", json={"completed": 1})
    assert done.status_code == 200

    # Verify 4 Ebbinghaus spaced reviews created
    revs = client.get(f"/api/profiles/{pid}/reviews").json()
    assert len(revs["items"]) == 4
    assert {r["stage"] for r in revs["items"]} == {"horas", "24h", "1_semana", "1_mes"}
    assert revs["summary"]["due_today"] == 1

    # Verify daily PDF + questions task added automatically for today
    today_sched = client.get(f"/api/profiles/{pid}/schedule").json()
    assert any("Estudar PDF e fazer questões" in i["title"] for i in today_sched)

    # Mark first review as 'dificil' -> rescheduled to tomorrow, 'facil' -> completed
    first_id = revs["items"][0]["id"]
    hard = client.post(f"/api/profiles/{pid}/reviews/{first_id}/complete", json={"rating": "dificil"}).json()
    assert hard["status"] == "pendente"
    easy = client.post(f"/api/profiles/{pid}/reviews/{first_id}/complete", json={"rating": "facil"}).json()
    assert easy["status"] == "concluida"


def test_study_survey_viability_insufficient_time_alert(client: TestClient):
    p = client.post("/api/profiles", json={"name": "Rafael"}).json()
    pid = p["id"]
    c = client.post(f"/api/profiles/{pid}/courses", json={"name": "Matemática ITA"}).json()
    for i in range(1, 16):
        client.post(
            f"/api/profiles/{pid}/lessons",
            json={"area_id": c["id"], "title": f"Aula {i}", "estimated_minutes": 90},
        )

    soon_date = (datetime.now().date() + timedelta(days=5)).isoformat()
    res = client.post(
        f"/api/profiles/{pid}/schedule/survey",
        json={
            "exam_category": "militar",
            "exam_name": "ITA",
            "cutoff_level": "alto",
            "exam_date": soon_date,
            "daily_minutes": 60,
            "study_days": [0, 1, 2, 3, 4],
        },
    )
    assert res.status_code == 200
    viab = res.json()["viability"]
    assert viab["status"] == "insuficiente"
    assert viab["deficit_hours"] > 0
    assert len(viab["alerts"]) >= 1


def test_pdf_annotations_and_simulados_time_memory(client: TestClient, tmp_path: Path):
    p = client.post("/api/profiles", json={"name": "Lucas", "exam_categories": ["vestibular"]}).json()
    pid = p["id"]

    # Create simulado with local PDF
    sim_pdf = tmp_path / "uece_2026.pdf"
    sim_pdf.write_bytes(b"%PDF-1.4\n" + b"X" * 2048)

    sim = client.post(
        f"/api/profiles/{pid}/simulados",
        json={
            "title": "Simulado UECE 01",
            "exam_type": "UECE — 1ª Fase",
            "exam_category": "vestibular",
            "total_questions": 10,
            "duration_minutes": 240,
            "pdf_source": "local",
            "pdf_path": str(sim_pdf),
        },
    ).json()
    assert sim["id"] > 0

    # Test PDF streaming & annotations persistence for simulado
    stream_r = client.get(
        f"/api/profiles/{pid}/simulados/{sim['id']}/stream/pdf",
        headers={"Range": "bytes=0-127"},
    )
    assert stream_r.status_code == 206
    assert len(stream_r.content) == 128

    save_annot = client.put(
        f"/api/profiles/{pid}/annotations/simulado/{sim['id']}/1",
        json={
            "strokes": [
                {"type": "highlighter", "color": "#facc15", "points": [{"x": 0.1, "y": 0.2}, {"x": 0.5, "y": 0.2}]},
                {"type": "text", "color": "#10b981", "x": 0.3, "y": 0.4, "text": "Revisar fórmula"},
            ]
        },
    )
    assert save_annot.status_code == 200
    loaded_annot = client.get(f"/api/profiles/{pid}/annotations/simulado/{sim['id']}?page_num=1").json()
    assert len(loaded_annot["strokes"]) == 2

    # Start, answer, finish & grade simulado -> verify exam_time_memory updated
    started = client.post(f"/api/profiles/{pid}/simulados/{sim['id']}/start", json={}).json()
    att_id = started["attempt"]["id"]
    finished = client.patch(
        f"/api/profiles/{pid}/simulados/attempts/{att_id}",
        json={
            "elapsed_seconds": 7200,
            "answers": {"1": "A", "2": "B", "3": "C"},
            "answer_key": {"1": "A", "2": "B", "3": "D"},
            "status": "finalizado",
        },
    ).json()
    assert finished["status"] == "finalizado"
    assert finished["correct_count"] == 2
    assert finished["graded_count"] == 3

    presets = client.get(f"/api/profiles/{pid}/simulados/presets").json()
    uece_mem = [m for m in presets["memory"] if m["exam_type"] == "UECE — 1ª Fase"][0]
    assert uece_mem["preferred_minutes"] == 240
    assert uece_mem["attempts_count"] == 1
    assert uece_mem["avg_elapsed_seconds"] == 7200.0
    assert round(uece_mem["best_accuracy_pct"]) == 67


def test_multi_track_profiles_diagnostic_calos_and_diagnostic_simulado(client: TestClient):
    # Verify tracks catalog endpoint
    tracks = client.get("/api/tracks").json()
    assert set(tracks["tracks"].keys()) == {"enem", "vestibular", "militar", "concurso"}

    # Create 2 profiles with distinct tracks & segments
    p_med = client.post(
        "/api/profiles",
        json={"name": "Ana", "exam_category": "enem", "target_segment": "Medicina"},
    ).json()
    p_mil = client.post(
        "/api/profiles",
        json={"name": "Pedro", "exam_category": "militar", "target_segment": "EsPCEx"},
    ).json()
    assert p_med["cutoff_level"] == "alto"
    assert p_med["target_segment"] == "Medicina"
    assert p_mil["exam_category"] == "militar"

    pid = p_med["id"]
    # Add two courses: História (strong) and Física (critical calo)
    c_hist = client.post(f"/api/profiles/{pid}/courses", json={"name": "História Geral"}).json()
    c_fis = client.post(f"/api/profiles/{pid}/courses", json={"name": "Física Mecânica"}).json()
    client.post(f"/api/profiles/{pid}/lessons", json={"area_id": c_hist["id"], "title": "História 01", "estimated_minutes": 40})
    client.post(f"/api/profiles/{pid}/lessons", json={"area_id": c_fis["id"], "title": "Física 01", "estimated_minutes": 40})

    # Submit complete 4-step strategic diagnostic
    surv = client.post(
        f"/api/profiles/{pid}/schedule/survey",
        json={
            "exam_category": "enem",
            "exam_name": "ENEM",
            "target_segment": "Medicina",
            "cutoff_level": "alto",
            "study_only": "trabalho_parcial",
            "preferred_shift": "noite",
            "daily_minutes": 120,
            "study_days": [0, 1, 2, 3, 4],
            "self_level": "intermediario",
            "diagnostic_done": False,
            "subject_difficulties": {"Física": "critico", "História": "forte"},
            "blockers": ["retencao", "tempo_prova"],
            "blockers_feeling": "Sinto dificuldade em manter o ritmo depois do trabalho.",
        },
    )
    assert surv.status_code == 200
    viab = surv.json()["viability"]
    assert viab["diagnostic_completed"] is True
    assert "Física" in viab["critical_subjects"]
    assert viab["learning_level"]["needs_diagnostic_simulado"] is True
    assert len(viab["blocker_strategies"]) == 2

    # Generate strategic schedule -> Física (critical calo) must come FIRST with FOCO CRÍTICO note
    gen = client.post(f"/api/profiles/{pid}/schedule/generate", json={"replace_pending": True}).json()
    assert gen["items"][0]["area_id"] == c_fis["id"]
    assert "FOCO CRÍTICO" in gen["items"][0]["notes"]

    # Complete a Diagnostic Simulado -> Learning Level in Cronograma updates automatically!
    sim = client.post(
        f"/api/profiles/{pid}/simulados",
        json={
            "title": "Simulado Diagnóstico ENEM 01",
            "exam_type": "ENEM — Dia 2 (Natureza + Matemática)",
            "exam_category": "enem",
            "total_questions": 10,
            "duration_minutes": 300,
            "is_diagnostic": True,
        },
    ).json()
    att = client.post(f"/api/profiles/{pid}/simulados/{sim['id']}/start", json={}).json()["attempt"]
    client.patch(
        f"/api/profiles/{pid}/simulados/attempts/{att['id']}",
        json={
            "elapsed_seconds": 3600,
            "answers": {"1": "A", "2": "B", "3": "C", "4": "D"},
            "answer_key": {"1": "A", "2": "B", "3": "C", "4": "A"},
            "status": "finalizado",
        },
    )

    viab_after = client.post(f"/api/profiles/{pid}/schedule/analyze", json={}).json()
    assert viab_after["learning_level"]["needs_diagnostic_simulado"] is False
    assert viab_after["learning_level"]["accuracy_pct"] == 75.0
    assert viab_after["learning_level"]["tier_code"] == "competitivo"


def test_universal_materials_docx_pptx_txt_preview_and_pdf_conversion(
    client: TestClient, tmp_path: Path
):
    import docx
    from pptx import Presentation

    # Build real DOCX, PPTX, and TXT files
    docx_file = tmp_path / "AULA 3 - Resumo.docx"
    d = docx.Document()
    d.add_heading("Aula 3 - Resumo de Redação", level=1)
    d.add_paragraph("Estrutura do parágrafo argumentativo.")
    d.save(str(docx_file))

    pptx_file = tmp_path / "AULA 4 - Slides.pptx"
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Slide 1: Proposta de Intervenção"
    slide.placeholders[1].text = "Agente, ação, meio, detalhamento e finalidade."
    prs.save(str(pptx_file))

    txt_file = tmp_path / "AULA 5 - Notas.txt"
    txt_file.write_text("Checklist rápido da aula 5.", encoding="utf-8")

    p = client.post("/api/profiles", json={"name": "Bianca"}).json()
    pid = p["id"]
    c = client.post(f"/api/profiles/{pid}/courses", json={"name": "Redação"}).json()

    l_docx = client.post(
        f"/api/profiles/{pid}/lessons",
        json={
            "area_id": c["id"],
            "title": "Aula 3",
            "pdf_source": "local",
            "pdf_path": str(docx_file),
            "pdf_title": docx_file.name,
        },
    ).json()
    l_pptx = client.post(
        f"/api/profiles/{pid}/lessons",
        json={
            "area_id": c["id"],
            "title": "Aula 4",
            "pdf_source": "local",
            "pdf_path": str(pptx_file),
            "pdf_title": pptx_file.name,
        },
    ).json()
    l_txt = client.post(
        f"/api/profiles/{pid}/lessons",
        json={
            "area_id": c["id"],
            "title": "Aula 5",
            "pdf_source": "local",
            "pdf_path": str(txt_file),
            "pdf_title": txt_file.name,
        },
    ).json()

    # Check material/info
    info_docx = client.get(f"/api/profiles/{pid}/lessons/{l_docx['id']}/material/info").json()
    assert info_docx["kind"] == "office"
    assert info_docx["label"] == "DOCX"

    info_pptx = client.get(f"/api/profiles/{pid}/lessons/{l_pptx['id']}/material/info").json()
    assert info_pptx["kind"] == "office"
    assert info_pptx["label"] == "PPTX"

    # Check HTML previews
    prev_docx = client.get(f"/api/profiles/{pid}/lessons/{l_docx['id']}/material/preview").json()
    assert prev_docx["mode"] == "html"
    assert "argumentativo" in prev_docx["html"]

    prev_pptx = client.get(f"/api/profiles/{pid}/lessons/{l_pptx['id']}/material/preview").json()
    assert prev_pptx["mode"] == "html"
    assert "Proposta de Intervenção" in prev_pptx["html"]

    prev_txt = client.get(f"/api/profiles/{pid}/lessons/{l_txt['id']}/material/preview").json()
    assert prev_txt["mode"] == "html"
    assert "Checklist" in prev_txt["html"]

    # Check on-the-fly LibreOffice PDF conversion for DOCX & PPTX
    if info_docx["can_render_as_pdf"]:
        pdf_r = client.get(f"/api/profiles/{pid}/lessons/{l_docx['id']}/stream/pdf?as_pdf=1")
        assert pdf_r.status_code == 200
        assert pdf_r.content.startswith(b"%PDF-")

    if info_pptx["can_render_as_pdf"]:
        pdf_p = client.get(f"/api/profiles/{pid}/lessons/{l_pptx['id']}/stream/pdf?as_pdf=1")
        assert pdf_p.status_code == 200
        assert pdf_p.content.startswith(b"%PDF-")


def test_low_ram_cache_budget_and_cleanup_endpoints(client: TestClient):
    from app import material_renderer as mr

    mr.clear_memory_cache()
    # Oversized single item (> 12 MB) must NOT be cached in RAM
    assert mr.put_cached_bytes("huge", b"x" * (mr.MAX_SINGLE_CACHE_ITEM_BYTES + 1)) is False

    # Adding 3 items of 8 MB each must respect the 20 MB / 2-item cap via LRU eviction
    assert mr.put_cached_bytes("k1", b"a" * (8 * 1024 * 1024)) is True
    assert mr.put_cached_bytes("k2", b"b" * (8 * 1024 * 1024)) is True
    assert mr.put_cached_bytes("k3", b"c" * (8 * 1024 * 1024)) is True
    assert mr.get_cached_bytes("k1") is None
    assert mr.get_cached_bytes("k2") is not None
    assert mr.get_cached_bytes("k3") is not None

    mem = client.get("/api/system/memory").json()
    assert mem["rss_mb"] > 0
    assert mem["cache_mb"] <= mem["cache_limit_mb"]

    cleaned = client.post("/api/system/cleanup-ram").json()
    assert cleaned["cleared_items"] == 2
    assert cleaned["cache_mb"] == 0.0


def test_find_available_port_coexists_with_another_local_server():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as blocker:
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        busy_port = blocker.getsockname()[1]

        chosen = find_available_port("127.0.0.1", busy_port)
        assert chosen != busy_port
        assert chosen > 0


def test_multi_profile_isolation_and_demo_seed(client: TestClient):
    p1 = client.post("/api/profiles", json={"name": "Ana", "goal": "Concurso", "daily_minutes": 120}).json()
    p2 = client.post("/api/profiles", json={"name": "Bruno", "goal": "Faculdade", "daily_minutes": 60}).json()

    assert p1["id"] != p2["id"]
    assert len(client.get("/api/profiles").json()) == 2

    # Seed demo data ONLY in p1
    seed = client.post(f"/api/profiles/{p1['id']}/seed-demo")
    assert seed.status_code == 200
    assert seed.json()["lessons_created"] == 5

    # Verify strict isolation
    assert len(client.get(f"/api/profiles/{p1['id']}/areas").json()) == 2
    assert len(client.get(f"/api/profiles/{p2['id']}/areas").json()) == 0
    assert len(client.get(f"/api/profiles/{p1['id']}/schedule").json()) == 5
    assert len(client.get(f"/api/profiles/{p2['id']}/schedule").json()) == 0


def test_on_demand_schedule_and_overdue_reschedule(client: TestClient):
    p = client.post("/api/profiles", json={"name": "Clara", "daily_minutes": 60, "study_days": "0,2,4"}).json()
    pid = p["id"]

    a1 = client.post(f"/api/profiles/{pid}/areas", json={"name": "Direito", "priority": 3}).json()
    a2 = client.post(f"/api/profiles/{pid}/areas", json={"name": "Português", "priority": 1}).json()

    for i in range(1, 5):
        client.post(
            f"/api/profiles/{pid}/lessons",
            json={"area_id": a1["id"], "title": f"Direito Aula {i}", "estimated_minutes": 30},
        )
    for i in range(1, 3):
        client.post(
            f"/api/profiles/{pid}/lessons",
            json={"area_id": a2["id"], "title": f"Português Aula {i}", "estimated_minutes": 30},
        )

    gen = client.post(
        f"/api/profiles/{pid}/schedule/generate",
        json={
            "area_ids": [a1["id"], a2["id"]],
            "start_date": "2026-12-21",  # Monday
            "study_days": [0, 2, 4],     # Mon, Wed, Fri
            "daily_minutes": 60,
            "include_reviews": True,
            "interleave_areas": True,
            "replace_pending": True,
        },
    )
    assert gen.status_code == 200
    data = gen.json()
    assert data["created"] == 7  # 6 lessons + 1 review block after 4th Direito lesson
    # Ensure every scheduled date falls on Mon (0), Wed (2) or Fri (4)
    for item in data["items"]:
        dt = datetime.fromisoformat(item["scheduled_date"]).date()
        assert dt.weekday() in (0, 2, 4)

    # Add an overdue item in the past and test rescheduling
    past_date = (datetime.now().date() - timedelta(days=5)).isoformat()
    overdue_item = client.post(
        f"/api/profiles/{pid}/schedule",
        json={
            "area_id": a1["id"],
            "title": "Revisão atrasada",
            "scheduled_date": past_date,
            "planned_minutes": 30,
        },
    ).json()

    resched = client.post(f"/api/profiles/{pid}/schedule/reschedule-overdue", json={})
    assert resched.status_code == 200
    assert resched.json()["rescheduled"] >= 1

    all_sched = client.get(f"/api/profiles/{pid}/schedule").json()
    moved = [i for i in all_sched if i["id"] == overdue_item["id"]][0]
    assert moved["scheduled_date"] >= datetime.now().date().isoformat()


def test_local_media_http_206_range_streaming(client: TestClient, tmp_path: Path):
    sample_pdf = tmp_path / "apostila.pdf"
    sample_bytes = b"%PDF-1.4\n" + (b"0123456789ABCDEF" * 1024)
    sample_pdf.write_bytes(sample_bytes)

    p = client.post("/api/profiles", json={"name": "Diego"}).json()
    a = client.post(f"/api/profiles/{p['id']}/areas", json={"name": "Exatas"}).json()
    lesson = client.post(
        f"/api/profiles/{p['id']}/lessons",
        json={
            "area_id": a["id"],
            "title": "Cálculo I",
            "pdf_source": "local",
            "pdf_path": str(sample_pdf),
        },
    ).json()

    # Partial range request (like PDF.js range loading)
    r = client.get(
        f"/api/profiles/{p['id']}/lessons/{lesson['id']}/stream/pdf",
        headers={"Range": "bytes=0-1023"},
    )
    assert r.status_code == 206
    assert r.headers["accept-ranges"] == "bytes"
    assert r.headers["content-range"] == f"bytes 0-1023/{len(sample_bytes)}"
    assert len(r.content) == 1024
    assert r.content == sample_bytes[:1024]

    # HEAD probe
    h = client.head(f"/api/profiles/{p['id']}/lessons/{lesson['id']}/stream/pdf")
    assert h.status_code == 200
    assert h.headers["content-length"] == str(len(sample_bytes))

    # Range parser edge cases
    assert parse_range_header("bytes=100-199", 500) == (100, 199, True)
    assert parse_range_header("bytes=400-", 500) == (400, 499, True)
    assert parse_range_header(None, 500) == (0, 499, False)


def test_agent_tools_and_local_fallback(client: TestClient):
    p = client.post("/api/profiles", json={"name": "Eva"}).json()
    pid = p["id"]
    client.post(f"/api/profiles/{pid}/seed-demo")

    # Test tool execution directly (same tools used by Gemini Function Calling)
    actions: list[dict] = []
    struct = agent_service._execute_tool(pid, "listar_estrutura_estudos", {}, actions)
    assert len(struct["areas"]) == 2
    assert len(struct["aulas"]) == 5

    created_area = agent_service._execute_tool(
        pid, "criar_area", {"nome": "Estatística", "prioridade": 3}, actions
    )
    assert created_area["ok"] is True

    created_mod = agent_service._execute_tool(
        pid, "criar_modulo", {"area_id": created_area["area"]["id"], "titulo": "Probabilidade"}, actions
    )
    assert created_mod["ok"] is True

    # Test chat endpoint offline fallback (without GEMINI_API_KEY)
    chat = client.post(
        f"/api/profiles/{pid}/agent/chat",
        json={"message": "Monte meu cronograma por favor"},
    )
    assert chat.status_code == 200
    body = chat.json()
    assert body["used_ai"] is False
    assert len(body["actions"]) == 1
    assert "Cronograma gerado" in body["actions"][0]["label"]

    # Chat history persisted per profile
    history = client.get(f"/api/profiles/{pid}/agent/messages").json()
    assert len(history) == 2


def test_multi_niche_simulados_correction_and_error_review_blocks(client: TestClient, tmp_path: Path):
    # Profile with 2 niches: ENEM + Vestibular (NOT Militar)
    p = client.post(
        "/api/profiles",
        json={"name": "Bianca", "exam_categories": ["enem", "vestibular"], "target_segment": "Medicina"},
    ).json()
    pid = p["id"]
    assert p["exam_categories"] == ["enem", "vestibular"]

    # Presets must strictly exclude 'militar' and include ENEM + major Brazilian traditional vestibulares
    presets_resp = client.get(f"/api/profiles/{pid}/simulados/presets").json()
    preset_cats = {pr["exam_category"] for pr in presets_resp["presets"]}
    assert preset_cats == {"enem", "vestibular"}
    assert "militar" not in preset_cats
    preset_names = " | ".join(pr["exam_type"] for pr in presets_resp["presets"])
    for expected_vest in ("FUVEST", "UNICAMP", "UNESP", "UERJ", "UECE", "UFRGS", "UFPR", "UFSC", "UnB", "FAMERP"):
        assert expected_vest in preset_names

    # Creating a 'militar' simulado must be rejected (400)
    bad_sim = client.post(
        f"/api/profiles/{pid}/simulados",
        json={
            "title": "Simulado ITA",
            "exam_type": "Militar — ITA / IME (1ª Fase)",
            "exam_category": "militar",
            "total_questions": 48,
            "duration_minutes": 300,
        },
    )
    assert bad_sim.status_code == 400

    # Create ENEM + Vestibular simulados with exam_color
    sim_enem = client.post(
        f"/api/profiles/{pid}/simulados",
        json={
            "title": "ENEM 2025 Dia 1",
            "exam_type": "ENEM — Dia 1 (Ling. + Hum. + Redação)",
            "exam_category": "enem",
            "exam_color": "Azul",
            "total_questions": 5,
            "duration_minutes": 330,
        },
    ).json()
    sim_vest = client.post(
        f"/api/profiles/{pid}/simulados",
        json={
            "title": "FUVEST 2025",
            "exam_type": "FUVEST — 1ª Fase",
            "exam_category": "vestibular",
            "exam_color": "Branca",
            "total_questions": 5,
            "duration_minutes": 300,
        },
    ).json()
    assert sim_enem["exam_color"] == "Azul"

    # Sub-tab filter returns only matching niche
    only_enem = client.get(f"/api/profiles/{pid}/simulados?category=enem").json()
    assert len(only_enem["simulados"]) == 1
    assert only_enem["simulados"][0]["id"] == sim_enem["id"]
    all_profile_sims = client.get(f"/api/profiles/{pid}/simulados").json()
    assert len(all_profile_sims["simulados"]) == 2
    assert {s["id"] for s in all_profile_sims["simulados"]} == {sim_enem["id"], sim_vest["id"]}

    # Start & finish exam WITHOUT official answer key -> saves answers + exam_color, corrected == 0
    started = client.post(f"/api/profiles/{pid}/simulados/{sim_enem['id']}/start", json={}).json()
    assert started["simulado"]["answer_key"] == {}
    att_id = started["attempt"]["id"]

    finished = client.patch(
        f"/api/profiles/{pid}/simulados/attempts/{att_id}",
        json={
            "elapsed_seconds": 3600,
            "answers": {"1": "A", "2": "C", "3": "B", "4": "E"},
            "exam_color": "Amarela",
            "status": "finalizado",
        },
    ).json()
    assert finished["status"] == "finalizado"
    assert finished["exam_color"] == "Amarela"
    assert finished["corrected"] == 0
    assert finished["graded_count"] == 0

    # Import official answer key from a local file -> grades automatically (1=A right, 2=B wrong, 3=B right, 4=D wrong, 5=E blank)
    key_file = tmp_path / "gabarito_amarelo.txt"
    key_file.write_text("01 - A\n02 - B\n03 - B\n04 - D\n05 - E\n", encoding="utf-8")

    imp = client.post(
        f"/api/profiles/{pid}/simulados/attempts/{att_id}/import-answer-key",
        json={"source": "local", "local_path": str(key_file), "exam_color": "Amarela", "apply": True},
    )
    assert imp.status_code == 200
    imp_data = imp.json()
    assert imp_data["extracted_count"] == 5
    corr = imp_data["correction"]
    assert corr["attempt"]["corrected"] == 1
    assert corr["summary"]["correct"] == 2
    assert corr["summary"]["wrong"] == 2
    assert corr["summary"]["blank"] == 1
    statuses = {q["question_num"]: q["status"] for q in corr["questions"]}
    assert statuses == {1: "certa", 2: "errada", 3: "certa", 4: "errada", 5: "em_branco"}

    # Classify wrong questions with priority & anti-error tactics -> inserts into Reviews & Cronograma
    err_save = client.post(
        f"/api/profiles/{pid}/simulados/attempts/{att_id}/errors",
        json={
            "add_to_schedule": True,
            "items": [
                {
                    "question_num": 2,
                    "user_answer": "C",
                    "official_answer": "B",
                    "subject": "Matemática",
                    "error_reason": "erro_calculo",
                    "priority": "alta",
                    "tactic": "Conferir sinal e unidade antes de passar para o cartão-resposta.",
                },
                {
                    "question_num": 4,
                    "user_answer": "E",
                    "official_answer": "D",
                    "subject": "História",
                    "error_reason": "atencao_leitura",
                    "priority": "baixa",
                    "tactic": "Grifar EXCETO no comando antes de ler as alternativas.",
                },
            ],
        },
    )
    assert err_save.status_code == 200
    assert err_save.json()["saved"] == 2
    assert err_save.json()["schedule_blocks_added"] == 2

    # Reviews endpoint surfaces classified errors ordered by priority (alta first) & updates due_now
    revs = client.get(f"/api/profiles/{pid}/reviews").json()
    assert len(revs["simulado_errors"]) == 2
    assert revs["simulado_errors"][0]["priority"] == "alta"
    assert revs["simulado_errors"][0]["question_num"] == 2
    assert "Conferir sinal" in revs["simulado_errors"][0]["tactic"]
    assert revs["summary"]["simulado_errors_due"] == 1
    assert revs["summary"]["due_now"] >= 1

    # Schedule contains the tactical review blocks
    sched = client.get(f"/api/profiles/{pid}/schedule").json()
    assert any("Revisão ALTA • Q2" in s["title"] for s in sched)

    # Complete high-priority error review -> marks done and syncs schedule item
    err_id = revs["simulado_errors"][0]["id"]
    done_err = client.post(
        f"/api/profiles/{pid}/reviews/simulado-errors/{err_id}/complete",
        json={"rating": "facil"},
    ).json()
    assert done_err["status"] == "concluida"
    sched_after = client.get(f"/api/profiles/{pid}/schedule").json()
    q2_sched = [s for s in sched_after if "Revisão ALTA • Q2" in s["title"]][0]
    assert q2_sched["status"] == "concluida"


def test_flashcards_generation_from_material_and_spaced_review(client: TestClient, tmp_path: Path):
    p = client.post("/api/profiles", json={"name": "Camila", "exam_categories": ["enem"]}).json()
    pid = p["id"]
    c = client.post(f"/api/profiles/{pid}/courses", json={"name": "Redação ENEM"}).json()

    # Create a real DOCX study material with clear concepts
    from docx import Document

    mat_path = tmp_path / "aula_redacao_competencias.docx"
    doc = Document()
    doc.add_paragraph("Competência 1: Domínio da modalidade escrita formal da língua portuguesa.")
    doc.add_paragraph("Competência 2: Compreender a proposta de redação e aplicar repertório sociocultural produtivo.")
    doc.add_paragraph("Competência 3: Selecionar, relacionar, organizar e interpretar informações em defesa de um ponto de vista.")
    doc.add_paragraph("Proposta de Intervenção: Deve conter 5 elementos obrigatórios — agente, ação, meio/modo, efeito e detalhamento.")
    doc.save(str(mat_path))

    lesson = client.post(
        f"/api/profiles/{pid}/lessons",
        json={
            "area_id": c["id"],
            "title": "AULA 2 - COMO LER UMA PROPOSTA DE REDAÇÃO",
            "pdf_source": "local",
            "pdf_path": str(mat_path),
            "pdf_title": mat_path.name,
        },
    ).json()
    # Mark lesson completed so Ebbinghaus reviews exist too
    client.patch(f"/api/profiles/{pid}/lessons/{lesson['id']}", json={"completed": 1})

    # Generate flashcards automatically from the attached lesson material (offline fallback without API key)
    gen = client.post(
        f"/api/profiles/{pid}/flashcards/generate",
        json={"lesson_id": lesson["id"], "count": 6, "prefer_source": "auto"},
    )
    assert gen.status_code == 200
    gdata = gen.json()
    assert gdata["created_count"] >= 4
    assert gdata["source_type"] == "pdf"
    assert gdata["extracted_chars"] > 100
    assert any("Competência 1" in fc["front"] or "Proposta de Intervenção" in fc["front"] for fc in gdata["flashcards"])

    # Verify Reviews endpoint surfaces flashcards & per-lesson flashcards_count
    revs = client.get(f"/api/profiles/{pid}/reviews").json()
    assert revs["summary"]["flashcards_total"] == gdata["created_count"]
    assert revs["summary"]["flashcards_due"] == gdata["created_count"]
    assert revs["items"][0]["flashcards_count"] == gdata["created_count"]

    # Review a flashcard -> 'medio' moves due_date to +1d, then +7d on second 'medio'
    fc_id = gdata["flashcards"][0]["id"]
    r1 = client.post(f"/api/profiles/{pid}/flashcards/{fc_id}/review", json={"rating": "medio"}).json()
    assert r1["interval_days"] == 1
    assert r1["repetitions"] == 1
    r2 = client.post(f"/api/profiles/{pid}/flashcards/{fc_id}/review", json={"rating": "medio"}).json()
    assert r2["interval_days"] == 7
    assert r2["repetitions"] == 2

    # Hard/missed resets to 1 day
    r3 = client.post(f"/api/profiles/{pid}/flashcards/{fc_id}/review", json={"rating": "errei"}).json()
    assert r3["interval_days"] == 1
    assert r3["repetitions"] == 0

    # Manual create, update, delete
    manual = client.post(
        f"/api/profiles/{pid}/flashcards",
        json={"lesson_id": lesson["id"], "front": "Qual o tamanho ideal da introdução?", "back": "Entre 6 e 7 linhas com repertório e tese."},
    ).json()
    upd = client.patch(f"/api/profiles/{pid}/flashcards/{manual['id']}", json={"hint": "Estrutura ENEM"}).json()
    assert upd["hint"] == "Estrutura ENEM"
    deleted = client.delete(f"/api/profiles/{pid}/flashcards/{manual['id']}").json()
    assert deleted["deleted"] is True


def test_telegram_order_preserved_and_exact_exam_subjects_filtered(client: TestClient):
    # 1) Verify Telegram chronological order is preserved even when multiple modules start with "1."
    p = client.post("/api/profiles", json={"name": "Guilherme", "exam_categories": ["militar"], "target_segment": "AFA"}).json()
    pid = p["id"]
    imp = client.post(
        f"/api/profiles/{pid}/telegram/import",
        json={
            "course_name": "Linguagens Completo",
            "chat_id": "-100777",
            "pair_video_pdf": True,
            "items": [
                {"chat_id": "-100777", "message_id": 1001, "title": "1. Elementos da Comunicação", "media_kind": "video"},
                {"chat_id": "-100777", "message_id": 1002, "title": "2. Funções da Linguagem", "media_kind": "video"},
                {"chat_id": "-100777", "message_id": 1003, "title": "1. Questão 1 (Módulo 2)", "media_kind": "video"},
                {"chat_id": "-100777", "message_id": 1004, "title": "2. Questão 2 (Módulo 2)", "media_kind": "video"},
            ],
        },
    )
    assert imp.status_code == 200
    cid = imp.json()["course"]["id"]
    lessons = client.get(f"/api/profiles/{pid}/lessons?area_id={cid}").json()
    assert [l["video_message_id"] for l in lessons] == [1001, 1002, 1003, 1004]
    assert lessons[0]["title"] == "1. Elementos da Comunicação"
    assert lessons[1]["title"] == "2. Funções da Linguagem"

    # 2) Verify exact syllabus resolution per specific concurso (no irrelevant subjects!)
    from app.scheduler import resolve_exam_subjects

    afa = resolve_exam_subjects(["militar"], exam_name="AFA", target_segment="AFA")
    assert set(afa["subjects"]) == {"Matemática", "Física", "Língua Portuguesa", "Inglês", "Redação"}
    assert "Química" not in afa["subjects"]
    assert "Biologia" not in afa["subjects"]
    assert "História" not in afa["subjects"]

    eear = resolve_exam_subjects(["militar"], exam_name="EEAR", target_segment="EEAR")
    assert set(eear["subjects"]) == {"Língua Portuguesa", "Inglês", "Matemática", "Física"}
    assert "Redação" not in eear["subjects"]
    assert "Química" not in eear["subjects"]

    esa = resolve_exam_subjects(["militar"], exam_name="ESA", target_segment="ESA")
    assert "História do Brasil" in esa["subjects"]
    assert "Física" not in esa["subjects"]
    assert "Química" not in esa["subjects"]

    # 3) Submitting survey for ITA must prune irrelevant subjects like Biologia and História
    surv = client.post(
        f"/api/profiles/{pid}/schedule/survey",
        json={
            "exam_category": "militar",
            "exam_categories": ["militar"],
            "exam_name": "ITA",
            "target_segment": "ITA",
            "cutoff_level": "alto",
            "daily_minutes": 180,
            "study_days": [0, 1, 2, 3, 4],
            "subject_difficulties": {
                "Matemática": "critico",
                "Física": "dificuldade",
                "Química": "medio",
                "Biologia": "critico",   # does NOT fall on ITA -> must be pruned!
                "História": "dificuldade",  # does NOT fall on ITA -> must be pruned!
            },
        },
    )
    assert surv.status_code == 200
    saved_diffs = surv.json()["profile"]["diagnostic"]["subject_difficulties"]
    assert "Matemática" in saved_diffs
    assert "Física" in saved_diffs
    assert "Biologia" not in saved_diffs
    assert "História" not in saved_diffs


def test_question_bank_lesson_5pack_xp_medals_metas_and_course_organizer(client: TestClient):
    p = client.post("/api/profiles", json={"name": "Marina", "exam_categories": ["enem", "vestibular", "militar"]}).json()
    pid = p["id"]

    # 1) Question bank seeded with all 3 levels (facil ENEM, medio Vestibular, dificil Militar)
    qb = client.get(f"/api/profiles/{pid}/questions").json()
    assert qb["facets"]["by_difficulty"]["facil"] >= 5
    assert qb["facets"]["by_difficulty"]["medio"] >= 5
    assert qb["facets"]["by_difficulty"]["dificil"] >= 5
    first_easy = [q for q in qb["items"] if q["difficulty"] == "facil"][0]
    first_hard = [q for q in qb["items"] if q["difficulty"] == "dificil"][0]

    # Answer right on hard (+40 XP) and wrong on easy (+5 XP + auto Error Notebook)
    ans_right = client.post(
        f"/api/profiles/{pid}/questions/{first_hard['id']}/attempt",
        json={"selected_option": first_hard["correct_option"], "elapsed_seconds": 45},
    ).json()
    assert ans_right["is_correct"] is True
    assert ans_right["xp_gained"] == 40
    assert ans_right["bizu_solution"]
    assert ans_right["detailed_solution"]

    wrong_letter = "E" if first_easy["correct_option"] != "E" else "A"
    ans_wrong = client.post(
        f"/api/profiles/{pid}/questions/{first_easy['id']}/attempt",
        json={"selected_option": wrong_letter, "elapsed_seconds": 25},
    ).json()
    assert ans_wrong["is_correct"] is False
    assert ans_wrong["xp_gained"] == 5
    assert ans_wrong["in_error_notebook"] is True

    # Error notebook filter returns the missed question
    err_book = client.get(f"/api/profiles/{pid}/questions?only_errors=true").json()
    assert any(q["id"] == first_easy["id"] for q in err_book["items"])

    # Create custom list with both questions
    qlist = client.post(
        f"/api/profiles/{pid}/question-lists",
        json={"name": "Lista Revisão", "question_ids": [first_easy["id"], first_hard["id"]]},
    ).json()
    assert qlist["items_count"] == 2
    by_list = client.get(f"/api/profiles/{pid}/questions?list_id={qlist['id']}").json()
    assert len(by_list["items"]) == 2

    # 2) Course Organizer divides Physics lessons into Cinemática, Dinâmica, Ondulatória, Eletrodinâmica
    c_fis = client.post(f"/api/profiles/{pid}/courses", json={"name": "Física Completa"}).json()
    for title in [
        "Aula 01 - Velocidade Média e MRU (Cinemática)",
        "Aula 02 - Leis de Newton e Plano Inclinado",
        "Aula 03 - Ondas, Frequência e Período (Ondulatória)",
        "Aula 04 - Associação de Resistores e Lei de Ohm",
    ]:
        client.post(f"/api/profiles/{pid}/lessons", json={"area_id": c_fis["id"], "title": title})

    org = client.post(f"/api/profiles/{pid}/courses/{c_fis['id']}/organize", json={"apply": True}).json()
    assert org["applied"] is True
    assert org["divisions_count"] >= 4
    div_titles = " | ".join(d["title"] for d in org["divisions"])
    assert "Cinemática" in div_titles
    assert "Dinâmica" in div_titles
    assert "Ondulatória" in div_titles
    assert "Eletrodinâmica" in div_titles

    # 3) Lesson End 5-Pack returns exact 2 Fácil + 2 Média + 1 Difícil for the lesson theme
    fis_lessons = client.get(f"/api/profiles/{pid}/lessons?area_id={c_fis['id']}").json()
    pack = client.get(f"/api/profiles/{pid}/lessons/{fis_lessons[0]['id']}/practice-questions").json()
    assert pack["detected_subject"] == "Física"
    assert len(pack["questions"]) == 5
    assert pack["distribution"] == {"facil": 2, "medio": 2, "dificil": 1}

    # 4) Metas, Habits, Mood & XP Medals (starts at Bronze)
    metas = client.get(f"/api/profiles/{pid}/metas").json()
    assert len(metas["habits"]) == 8
    first_habit = metas["habits"][0]
    today_str = datetime.now().date().isoformat()
    tog = client.post(
        f"/api/profiles/{pid}/habits/{first_habit['id']}/toggle",
        json={"log_date": today_str, "completed": True},
    ).json()
    assert tog["completed"] is True

    mood = client.post(
        f"/api/profiles/{pid}/mood",
        json={"log_date": today_str, "mood_score": 5, "mood_label": "Ótimo"},
    ).json()
    assert mood["mood_score"] == 5

    goal = client.post(
        f"/api/profiles/{pid}/goals",
        json={"title": "Fazer 100 questões de Física", "target_value": 100, "unit": "questões"},
    ).json()
    done_goal = client.patch(
        f"/api/profiles/{pid}/goals/{goal['id']}",
        json={"current_value": 100, "status": "concluida"},
    ).json()
    assert done_goal["status"] == "concluida"

    # Manual study-time XP endpoint was removed (XP is 100% automatic)
    st_resp = client.post(f"/api/profiles/{pid}/xp/study-time", json={"minutes": 60, "label": "Sessão focada"})
    assert st_resp.status_code == 404

    # Completing a lesson automatically grants +25 XP (fixed, not minute-based)
    client.patch(f"/api/profiles/{pid}/lessons/{fis_lessons[0]['id']}", json={"completed": True})

    # Daily login (15) + hard question (40) + wrong question (5) + habit (15) + goal (50) + lesson (25) = 150 XP
    xp = client.get(f"/api/profiles/{pid}/xp").json()
    assert xp["total_xp"] >= 150
    assert xp["current_medal"]["tier"] == "bronze"
    assert xp["current_medal"]["name"] == "Bronze II"
    assert xp["streak_chart"]["current_streak"] >= 1
    assert len(xp["streak_chart"]["days"]) == 28

    # Dashboard delivers clean streak chart + daily philosopher/sociologist (1 per day with local portrait)
    dash = client.get(f"/api/profiles/{pid}/dashboard").json()
    thinker = dash["daily_thinker"]
    assert thinker["name"] and thinker["quote"] and thinker["photo"].startswith("/static/img/thinkers/")
    portrait_file = Path(__file__).resolve().parent.parent / thinker["photo"].lstrip("/")
    assert portrait_file.exists() and portrait_file.stat().st_size > 1000
    assert dash["streak"]["current_streak"] >= 1
    assert dash["streak"]["days"][-1]["is_today"] is True
    assert dash["streak"]["days"][-1]["studied"] is True


def test_update_checker_semver_and_endpoint(client: TestClient, monkeypatch):
    from app import main as app_main

    assert app_main._parse_semver("1.6.0") > app_main._parse_semver("1.5.0")
    assert app_main._parse_semver("1.10.0") > app_main._parse_semver("1.9.0")
    assert app_main._parse_semver("2.0.0") > app_main._parse_semver("1.99.99")

    class _FakeResponse:
        status_code = 200

        def json(self):
            return {
                "version": "9.9.0",
                "mandatory": True,
                "min_required_version": "9.9.0",
                "released_at": "2026-12-30",
                "highlights": [
                    "Novo modo de revisão rápida",
                    "Mais questões militares no acervo",
                ],
            }

    async def _fake_get(self, url, **kwargs):
        return _FakeResponse()

    monkeypatch.setattr(app_main.httpx.AsyncClient, "get", _fake_get)
    app_main._UPDATE_CACHE["ts"] = 0.0
    app_main._UPDATE_CACHE["data"] = None

    resp = client.get("/api/system/updates?force=true")
    assert resp.status_code == 200
    data = resp.json()
    assert data["checked_online"] is True
    assert data["update_available"] is True
    assert data["mandatory_update"] is True
    assert data["latest_version"] == "9.9.0"
    assert data["released_at"] == "2026-12-30"
    assert "Novo modo de revisão rápida" in data["remote_highlights"]
    assert data["repo_url"] == "https://github.com/bentonydev/MedInteli"


def test_telegram_pairing_prevents_cross_module_hijack_and_repairs_order(client: TestClient):
    from app import database as db_mod

    # Bare sub-lesson number must NOT hijack an unrelated module PDF
    assert db_mod.compute_media_match_score(
        "3) Período",
        "[ENEM] Guia - Aula 3 (Ondulatória).pdf",
        msg_id_a=222853,
        msg_id_b=222875,
    ) == 0.0
    # True same-lesson video + PDF still pairs cleanly
    assert db_mod.compute_media_match_score(
        "AULA 2 - COMO LER UMA PROPOSTA DE REDAÇÃO",
        "AULA 2_ COMO LER UMA PROPOSTA DE REDAÇÃO.pdf",
        msg_id_a=132628,
        msg_id_b=132647,
    ) >= 0.95

    p = client.post("/api/profiles", json={"name": "OrderCheck"}).json()
    pid = p["id"]
    c = client.post(f"/api/profiles/{pid}/courses", json={"name": "Física"}).json()
    cid = c["id"]

    # Simulate a wrongly-paired lesson (video 200 paired with unrelated PDF 150) + lesson 100
    l_wrong = client.post(
        f"/api/profiles/{pid}/lessons",
        json={
            "area_id": cid,
            "title": "3) Período",
            "video_source": "telegram",
            "video_chat_id": "-1001",
            "video_message_id": 200,
            "pdf_source": "telegram",
            "pdf_chat_id": "-1001",
            "pdf_message_id": 150,
            "pdf_title": "[ENEM] Guia - Aula 3 (Ondulatória).pdf",
        },
    ).json()
    client.post(
        f"/api/profiles/{pid}/lessons",
        json={
            "area_id": cid,
            "title": "Introdução",
            "video_source": "telegram",
            "video_chat_id": "-1001",
            "video_message_id": 100,
        },
    )

    rep = db_mod.repair_course_telegram_order(pid, cid)
    assert rep["unpaired_count"] == 1
    lessons = client.get(f"/api/profiles/{pid}/lessons?area_id={cid}").json()
    msg_ids = [l["video_message_id"] or l["pdf_message_id"] for l in lessons]
    assert msg_ids == [100, 150, 200]
    assert lessons[0]["title"] == "Introdução"
    assert lessons[2]["id"] == l_wrong["id"]
    assert not lessons[2]["pdf_source"]


def test_question_bank_taxonomy_multi_filter_and_banca_independent_difficulty(client: TestClient):
    p = client.post("/api/profiles", json={"name": "FilterTester"}).json()
    pid = p["id"]

    # Create ENEM questions across ALL 3 difficulties (Fácil, Médio, Difícil) with primary & secondary topics
    for code, diff, ed, topic, sub in [
        ("EN-T1", "facil", "Tradicional", "Mecânica", "Cinemática"),
        ("EN-T2", "medio", "PPL / 2ª Aplicação", "Mecânica", "Dinâmica e Leis de Newton"),
        ("EN-T3", "dificil", "Libras", "Eletromagnetismo", "Eletrodinâmica e Circuitos"),
    ]:
        client.post(
            f"/api/profiles/{pid}/questions",
            json={
                "code": code,
                "exam_name": "ENEM",
                "exam_year": 2024,
                "exam_category": "enem",
                "difficulty": diff,
                "subject": "Física",
                "topic": topic,
                "statement": f"Enunciado oficial ENEM ({ed}) sobre {sub}.",
                "options": {"A": "Op A", "B": "Op B", "C": "Op C", "D": "Op D", "E": "Op E"},
                "correct_option": "B",
                "detailed_solution": f"Resolução detalhada de {sub}.",
            },
        )
    # Set subtopic/edition via direct DB helper check
    from app import database as db_mod
    with db_mod.get_conn() as conn:
        conn.execute("UPDATE questions SET subtopic='Cinemática', exam_edition='Tradicional' WHERE code='EN-T1'")
        conn.execute("UPDATE questions SET subtopic='Dinâmica e Leis de Newton', exam_edition='PPL / 2ª Aplicação' WHERE code='EN-T2'")
        conn.execute("UPDATE questions SET subtopic='Eletrodinâmica e Circuitos', exam_edition='Libras' WHERE code='EN-T3'")

    facets = client.get(f"/api/profiles/{pid}/questions/facets").json()["facets"]
    assert "Física" in facets["taxonomy"]
    assert "Mecânica" in facets["taxonomy"]["Física"]
    assert "Cinemática" in facets["taxonomy"]["Física"]["Mecânica"]
    assert "Libras" in facets["editions"]

    # ENEM Difícil filter works independently of banca
    hard_enem = client.get(f"/api/profiles/{pid}/questions?exam_category=enem&difficulty=dificil&subject=Física").json()
    assert any(q["code"] == "EN-T3" for q in hard_enem["items"])

    # Multi-topic filter (Mecânica || Eletromagnetismo)
    multi = client.get(f"/api/profiles/{pid}/questions?subject=Física&topics=Mecânica||Eletromagnetismo").json()
    codes = {q["code"] for q in multi["items"]}
    assert {"EN-T1", "EN-T2", "EN-T3"}.issubset(codes)

    # Exact code filter
    by_code = client.get(f"/api/profiles/{pid}/questions?code=EN-T2").json()
    assert len(by_code["items"]) == 1
    assert by_code["items"][0]["code"] == "EN-T2"


def test_pdf_export_quantity_pedagogical_resolution_and_subject_cleanup(client: TestClient):
    # 1) Whole-word classifier accurately classifies figuras de linguagem (never Física!)
    stmt = '“soberbo terno...” Na expressão destacada, identifica-se uma figura de linguagem conhecida como:'
    opts = {"A": "litotes.", "B": "hipérbato.", "C": "anacoluto.", "D": "anástrofe.", "E": "hipálage."}
    subj, topic, subtopic = questions_bank._classify_subject_topic_subtopic(None, None, stmt, "efomm", options=opts)
    assert subj == "Linguagens e Interpretação"
    assert topic == "Estilística e Semântica"
    assert subtopic == "Figuras de Linguagem"

    bizu, det = questions_bank.build_pedagogical_resolution(subj, topic, subtopic, stmt, opts, "E", "EFOMM", 2027)
    assert "Hipálage" in det
    assert "Lítotes" in det and "Hipérbato" in det

    # 2) Seed questions contain no Redação or Língua Portuguesa and include Artes/Literatura/Filosofia/Sociologia
    p = client.post("/api/profiles", json={"name": "PdfTester"}).json()
    pid = p["id"]
    facets = client.get(f"/api/profiles/{pid}/questions/facets").json()["facets"]
    assert "Redação" not in facets["subjects"]
    assert "Língua Portuguesa" not in facets["subjects"]
    assert "Português" not in facets["subjects"]
    for required_subj in ("Artes", "Literatura", "Filosofia", "Sociologia", "Linguagens e Interpretação"):
        assert required_subj in facets["subjects"]

    # 3) Real downloadable PDF export respects chosen quantity and returns valid PDF bytes
    pdf_resp = client.post(
        f"/api/profiles/{pid}/questions/export-pdf",
        json={"quantity": 5, "title": "Lista Teste Legacy", "include_answers": True, "random_order": True},
    )
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"].startswith("application/pdf")
    assert pdf_resp.content.startswith(b"%PDF-")
    assert len(pdf_resp.content) > 1500

    # 4) On-demand explain endpoint returns rich content explanation
    q_first = client.get(f"/api/profiles/{pid}/questions?limit=1").json()["items"][0]
    exp = client.post(f"/api/profiles/{pid}/questions/{q_first['id']}/explain")
    assert exp.status_code == 200
    assert len(exp.json()["detailed_solution"]) > 40


def test_experience_feedback_form_submission_history_and_delete(client: TestClient):
    p = client.post("/api/profiles", json={"name": "Avaliador"}).json()
    pid = p["id"]

    # Initially empty
    res0 = client.get("/api/system/feedback")
    assert res0.status_code == 200
    assert res0.json()["count"] == 0

    # Submit feedback
    sub = client.post(
        "/api/system/feedback",
        json={
            "profile_id": pid,
            "rating": 5,
            "nps_score": 10,
            "category": "melhoria",
            "used_areas": ["Banco de Questões", "Meus Cursos (Telegram)"],
            "what_liked": "Visual escuro muito agradável e rápido.",
            "improvements": "Adicionar atalhos de teclado no player de vídeo.",
            "contact": "@avaliador",
        },
    )
    assert sub.status_code == 201
    body = sub.json()
    assert body["item"]["profile_name"] == "Avaliador"
    assert body["item"]["rating"] == 5
    assert body["item"]["nps_score"] == 10
    assert "Banco de Questões" in body["item"]["used_areas"]
    assert "Adicionar atalhos de teclado" in body["markdown_report"]
    assert body["github_issue_url"].startswith("https://github.com/bentonydev/MedInteli/issues/new?")

    # Listed in history
    lst = client.get("/api/system/feedback").json()
    assert lst["count"] == 1
    assert lst["items"][0]["id"] == body["item"]["id"]

    # Delete works
    del_r = client.delete(f"/api/system/feedback/{body['item']['id']}")
    assert del_r.status_code == 200
    assert client.get("/api/system/feedback").json()["count"] == 0


def test_jira_melhorias_routing_destination_webhook_and_csv_export(client: TestClient, tmp_path: Path, monkeypatch):
    from app import jira_service

    # Isolate local config path to tmp_path so tests never touch the owner's real jira_config.local.json
    isolated_cfg = tmp_path / "jira_config.local.json"
    monkeypatch.setattr(jira_service, "LOCAL_CONFIG_FILE", isolated_cfg)
    for k in ("LEGACY_OWNER_MODE", "JIRA_API_TOKEN", "JIRA_WEBHOOK_URL", "JIRA_BASE_URL"):
        monkeypatch.delenv(k, raising=False)

    # 0) Regular users (cloning GitHub without gitignored jira_config.local.json) do NOT have access to Jira/export
    pub = client.get("/api/system/feedback").json()
    assert pub["is_owner"] is False
    assert pub["integrations"] is None
    assert client.get("/api/system/feedback/integrations").status_code == 403
    assert client.put("/api/system/feedback/integrations", json={"jira_mode": "api"}).status_code == 403
    assert client.post("/api/system/feedback/integrations/test-jira").status_code == 403
    assert client.get("/api/system/feedback/export?format=csv").status_code == 403

    # Enable owner mode via local gitignored file (as on the creator's PC)
    isolated_cfg.write_text("{}", encoding="utf-8")
    assert client.get("/api/system/feedback").json()["is_owner"] is True

    calls: list[dict] = []

    class _FakeResp:
        def __init__(self, status_code: int, body: dict):
            self.status_code = status_code
            self._body = body
            self.text = str(body)

        def json(self):
            return self._body

    async def _fake_post(self, url, **kwargs):
        calls.append({"method": "POST", "url": url, "json": kwargs.get("json"), "headers": kwargs.get("headers")})
        if "/rest/api/3/issue" in url:
            return _FakeResp(201, {"id": "10042", "key": "LEG-42"})
        return _FakeResp(200, {"ok": True})

    async def _fake_get(self, url, **kwargs):
        calls.append({"method": "GET", "url": url})
        return _FakeResp(200, {"key": "LEG", "name": "Legacy Roadmap"})

    monkeypatch.setattr(jira_service.httpx.AsyncClient, "post", _fake_post)
    monkeypatch.setattr(jira_service.httpx.AsyncClient, "get", _fake_get)

    # 1) Save integrations (Jira Cloud API + Google Sheets destination webhook, routing only "melhoria" to Jira)
    save_r = client.put(
        "/api/system/feedback/integrations",
        json={
            "feedback_webhook_url": "https://script.google.com/macros/s/fake-id/exec",
            "jira_mode": "api",
            "jira_base_url": "https://legacy-team.atlassian.net",
            "jira_email": "owner@legacy.app",
            "jira_api_token": "super-secret-token-9876",
            "jira_project_key": "leg",
            "jira_issue_type": "Task",
            "jira_categories": ["melhoria"],
        },
    )
    assert save_r.status_code == 200
    cfg = save_r.json()
    assert cfg["jira_configured"] is True
    assert cfg["jira_active_mode"] == "api"
    assert cfg["jira_project_key"] == "LEG"
    assert cfg["has_jira_api_token"] is True
    assert "super-secret-token-9876" not in str(cfg)
    assert cfg["jira_api_token_masked"].endswith("9876")

    # 2) Test Jira connection endpoint
    tst = client.post("/api/system/feedback/integrations/test-jira")
    assert tst.status_code == 200
    assert tst.json()["ok"] is True
    assert "Legacy Roadmap" in tst.json()["message"]

    # 3) Submit "melhoria" -> forwards cleanly to Google Sheets / destination webhook (which handles Jira centrally)
    sub_melhoria = client.post(
        "/api/system/feedback",
        json={
            "profile_name": "Thor",
            "rating": 5,
            "nps_score": 10,
            "category": "melhoria",
            "used_areas": ["Banco de Questões"],
            "improvements": "Permitir exportar caderno de erros em PDF com resolução comentada.",
        },
    )
    assert sub_melhoria.status_code == 201
    b1 = sub_melhoria.json()
    assert b1["forwarded_remote"] is True
    assert "jira" not in b1

    # 4) Submit "experiencia" -> also forwards to central destination webhook
    sub_exp = client.post(
        "/api/system/feedback",
        json={
            "profile_name": "Ana",
            "rating": 5,
            "category": "experiencia",
            "what_liked": "App muito rápido e limpo!",
        },
    )
    assert sub_exp.status_code == 201
    b2 = sub_exp.json()
    assert b2["forwarded_remote"] is True

    # 5) Manual send-jira endpoint still works when explicitly called by owner
    manual = client.post(f"/api/system/feedback/{b1['item']['id']}/send-jira")
    assert manual.status_code == 200
    assert manual.json()["jira"]["ok"] is True
    assert manual.json()["item"]["jira_issue_key"] == "LEG-42"

    # 6) CSV & JSON export include all responses and Jira keys
    csv_r = client.get("/api/system/feedback/export?format=csv")
    assert csv_r.status_code == 200
    assert "text/csv" in csv_r.headers["content-type"]
    csv_text = csv_r.content.decode("utf-8-sig")
    assert "LEG-42" in csv_text
    assert "Permitir exportar caderno de erros" in csv_text

    json_r = client.get("/api/system/feedback/export?format=json")
    assert json_r.status_code == 200
    assert len(json_r.json()) == 2

    # 7) Jira Automation Webhook mode sends X-Automation-Webhook-Token header
    wh_save = client.put(
        "/api/system/feedback/integrations",
        json={
            "jira_mode": "webhook",
            "jira_webhook_url": "https://api-private.atlassian.com/automation/webhooks/jira/a/test",
            "jira_webhook_secret": "secret-hook-480ff",
        },
    )
    assert wh_save.status_code == 200
    assert wh_save.json()["has_jira_webhook_secret"] is True
    assert "secret-hook-480ff" not in str(wh_save.json())
    wh_test = client.post("/api/system/feedback/integrations/test-jira")
    assert wh_test.status_code == 200
    assert wh_test.json()["ok"] is True
    last_post = [c for c in calls if c["method"] == "POST"][-1]
    assert last_post["headers"]["X-Automation-Webhook-Token"] == "secret-hook-480ff"


def test_question_sanitizer_paired_topic_filter_edital_roles_and_course_hierarchy(client: TestClient):
    from app import database as db_mod

    # 1) Question text sanitizer fixes U+FFFD, Adobe Symbol PUA, ◦C, [h], tall brackets
    raw = "Se f : \ufffd → \ufffd, p ∈ \ufffd, (\uf06c. 24-26), c em cal/g.◦C, “[h] texto”, A \ue002 B ⎯ ok\n\uf072\nF"
    cleaned = db_mod.sanitize_question_text(raw)
    assert "\ufffd" not in cleaned
    assert "\uf06c" not in cleaned and "ℓ. 24-26" in cleaned
    assert "p ∈ ℝ" in cleaned and "f : ℝ → ℝ" in cleaned
    assert "°C" in cleaned and "[...]" in cleaned and "A = B — ok" in cleaned
    assert "F⃗" in cleaned

    p = client.post("/api/profiles", json={"name": "Concurseiro", "exam_categories": ["concurso"]}).json()
    pid = p["id"]

    # 2) Multi-column paired topic::subtopic OR filter does NOT drop second column
    for code, topic, sub in [
        ("PAIR-1", "Mecânica", "Cinemática"),
        ("PAIR-2", "Mecânica", "Dinâmica"),
        ("PAIR-3", "Eletromagnetismo", "Eletrodinâmica e Circuitos"),
    ]:
        client.post(
            f"/api/profiles/{pid}/questions",
            json={
                "code": code,
                "exam_name": "ENEM",
                "exam_year": 2024,
                "exam_category": "enem",
                "difficulty": "medio",
                "subject": "Física",
                "topic": topic,
                "statement": f"Questão de teste sobre {topic} e {sub} com símbolo p ∈ \ufffd.",
                "options": {"A": "10 °C", "B": "20 ◦C", "C": "30 °C", "D": "40 °C", "E": "50 °C"},
                "correct_option": "A",
            },
        )
    with db_mod.get_conn() as conn:
        conn.execute("UPDATE questions SET subtopic='Cinemática' WHERE code='PAIR-1'")
        conn.execute("UPDATE questions SET subtopic='Dinâmica' WHERE code='PAIR-2'")
        conn.execute("UPDATE questions SET subtopic='Eletrodinâmica e Circuitos' WHERE code='PAIR-3'")

    paired_res = client.get(
        f"/api/profiles/{pid}/questions?subject=Física&topics=Mecânica::Cinemática||Eletromagnetismo"
    ).json()
    codes = {q["code"] for q in paired_res["items"]}
    assert "PAIR-1" in codes
    assert "PAIR-3" in codes
    assert "PAIR-2" not in codes
    # Sanitized on API response too
    q1 = [q for q in paired_res["items"] if q["code"] == "PAIR-1"][0]
    assert "p ∈ ℝ" in q1["statement"]
    assert q1["options"]["B"] == "20 °C"

    # 3) Concurseiros: Edital analyzer detects multiple vagas and filters subjects per chosen vaga
    edital_text = """
    EDITAL Nº 01/2026 — TRIBUNAL REGIONAL FEDERAL — BANCA FGV
    CONHECIMENTOS BÁSICOS
    Língua Portuguesa, Raciocínio Lógico-Matemático e Informática.

    CARGO 1: ANALISTA JUDICIÁRIO — ÁREA JURÍDICA
    Direito Constitucional, Direito Administrativo, Direito Civil e Direito Processual Civil.

    CARGO 2: TÉCNICO DE TECNOLOGIA DA INFORMAÇÃO
    Engenharia de Software, Banco de Dados, Redes de Computadores e Segurança da Informação.
    """
    ed_resp = client.post(
        f"/api/profiles/{pid}/editais/analyze",
        json={"title": "TRF 2026", "raw_text": edital_text},
    )
    assert ed_resp.status_code == 201
    ed = ed_resp.json()["edital"]
    assert ed["banca"] == "FGV"
    assert len(ed["roles"]) == 2
    jur_role = [r for r in ed["roles"] if "ANALISTA" in r["name"].upper()][0]
    ti_role = [r for r in ed["roles"] if "TECNOLOGIA" in r["name"].upper()][0]
    assert "Direito Constitucional" in jur_role["subjects"]
    assert "Banco de Dados e Redes" not in jur_role["subjects"]
    assert "Banco de Dados e Redes" in ti_role["subjects"]
    assert "Língua Portuguesa" in ti_role["subjects"]  # basic subject merged!

    # Selecting TI role aligns profile & optionally creates courses
    sel = client.patch(
        f"/api/profiles/{pid}/editais/{ed['id']}/select-role",
        json={"role_name": ti_role["name"], "create_courses": True},
    )
    assert sel.status_code == 200
    assert sel.json()["edital"]["selected_role"] == ti_role["name"]
    assert len(sel.json()["created_courses"]) >= 3

    # 4) Hierarchical course navigation (Frente -> Subtópico -> Módulo -> Aulas)
    c_fis = client.post(f"/api/profiles/{pid}/courses", json={"name": "Física Extensivo"}).json()
    for title in [
        "Guia - Aula 1 (Cinemática).pdf",
        "1. Velocidade Média e MRU",
        "2. MRUV e Queda Livre",
        "Guia - Aula 2 (Dinâmica).pdf",
        "1. Leis de Newton",
        "2. Plano Inclinado e Atrito",
        "Guia - Aula 3 (Ondulatória).pdf",
        "1. Onda, Período e Frequência",
    ]:
        client.post(f"/api/profiles/{pid}/lessons", json={"area_id": c_fis["id"], "title": title})

    hier = client.get(f"/api/profiles/{pid}/courses/{c_fis['id']}/hierarchy")
    assert hier.status_code == 200
    hdata = hier.json()
    frente_names = [f["name"] for f in hdata["frentes"]]
    assert frente_names == ["Cinemática", "Dinâmica", "Ondulatória"]
    cin = hdata["frentes"][0]
    assert cin["subtopics_count"] == 1  # No redundant mini-subtopic layer
    assert cin["subtopics"][0]["modules"][0]["name"] == "Aula 01 — Cinemática"
    assert cin["lessons_count"] == 3


def test_telegram_resilient_pagination_floodwait_and_audio(client: TestClient, monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from app import telegram_service as tg_mod

    mgr = tg_mod.TelegramManager()

    # Simulate 650 messages in descending order (650..1), raising FloodWaitError once mid-fetch
    all_msgs = [
        SimpleNamespace(
            id=i,
            message=f"Aula {i}",
            date=None,
            sticker=None,
            gif=None,
            reply_to=None,
            document=SimpleNamespace(
                mime_type="audio/mpeg" if i % 10 == 0 else "video/mp4",
                size=1024 * 1024,
                attributes=[
                    SimpleNamespace(file_name=f"aula_{i}.mp3" if i % 10 == 0 else f"aula_{i}.mp4"),
                ],
            ),
        )
        for i in range(650, 0, -1)
    ]
    flood_raised = {"done": False}

    class _FakeClient:
        async def get_entity(self, chat_id):
            return SimpleNamespace(id=chat_id, title="Curso Grande")

        async def iter_messages(self, entity, limit=500, offset_id=0, reply_to=None):
            if reply_to == 1:
                return
            filtered = [m for m in all_msgs if (offset_id == 0 or m.id < offset_id)]
            sent = 0
            for m in filtered[: (limit or len(filtered))]:
                if not flood_raised["done"] and sent == 120:
                    flood_raised["done"] = True
                    err = tg_mod.FloodWaitError("Flood wait")
                    err.seconds = 0
                    raise err
                sent += 1
                yield m

    async def _fake_sleep(_sec):
        return None

    async def _fake_get_client(profile_id, require_authorized=True):
        return _FakeClient()

    monkeypatch.setattr(tg_mod.asyncio, "sleep", _fake_sleep)
    monkeypatch.setattr(mgr, "get_client", _fake_get_client)

    p = client.post("/api/profiles", json={"name": "TgResilient"}).json()
    items = asyncio.run(mgr.list_media(p["id"], "-100999", topic_id=None, fetch_all=True))
    assert len(items) == 650
    assert items[0]["message_id"] == 1
    assert items[-1]["message_id"] == 650
    # Audio lessons are included cleanly
    audio_items = [x for x in items if x["file_ext"] == "MP3"]
    assert len(audio_items) == 65

    # Forum General topic (topic_id=1) fallback recovers messages when reply_to=1 returns empty
    gen_items = asyncio.run(mgr.list_media(p["id"], "-100999", topic_id=1, fetch_all=True))
    assert len(gen_items) == 650

    # Bulk sync-all-telegram endpoint repairs existing courses safely even when offline
    c_tg = client.post(
        f"/api/profiles/{p['id']}/courses",
        json={"name": "Curso TG", "source_type": "telegram", "telegram_chat_id": "-100999"},
    ).json()
    client.post(
        f"/api/profiles/{p['id']}/lessons",
        json={"area_id": c_tg["id"], "title": "Aula 2", "video_source": "telegram", "video_chat_id": "-100999", "video_message_id": 20},
    )
    client.post(
        f"/api/profiles/{p['id']}/lessons",
        json={"area_id": c_tg["id"], "title": "Aula 1", "video_source": "telegram", "video_chat_id": "-100999", "video_message_id": 10},
    )
    sync_all = client.post(f"/api/profiles/{p['id']}/courses/sync-all-telegram")
    assert sync_all.status_code == 200
    assert sync_all.json()["courses_checked"] == 1
    ordered = client.get(f"/api/profiles/{p['id']}/lessons?area_id={c_tg['id']}").json()
    assert [l["title"] for l in ordered] == ["Aula 1", "Aula 2"]


def test_telegram_pdf_questions_importer_ai_calc_and_dedup(client: TestClient, monkeypatch):
    import json
    import time
    from types import SimpleNamespace
    from app import main as app_main
    from app import questions_bank as qb_mod

    tqi = app_main.telegram_questions_importer
    if tqi is None:
        pytest.skip("Módulo privado telegram_questions_importer não presente nesta cópia.")
    monkeypatch.setattr(app_main, "_is_owner_question_admin", lambda: True)

    # 1) Offline calculation resolution includes organized data + steps for Physics
    bizu, det = qb_mod.build_pedagogical_resolution(
        subject="Física",
        topic="Mecânica",
        subtopic="Dinâmica",
        statement="Um bloco de massa 4 kg sofre aceleração de 3 m/s² sobre uma superfície sem atrito. Calcule a força resultante.",
        options={"A": "6 N", "B": "12 N", "C": "16 N", "D": "24 N"},
        correct_option="B",
        exam_name="ENEM",
        exam_year=2025,
    )
    assert "Roteiro organizado do cálculo:" in det
    assert "4 kg" in det and "3 m/s²" in det

    # 2) Offline PDF parser + paired gabarito + canonical subject enforcement
    sample_pdf_text = (
        "QUESTÃO 01 (FUVEST 2025)\n"
        "Um automóvel parte do repouso com aceleração constante de 2 m/s² durante 10 s. "
        "Qual é a velocidade final atingida pelo automóvel?\n"
        "A) 10 m/s\n"
        "B) 15 m/s\n"
        "C) 20 m/s\n"
        "D) 25 m/s\n"
        "E) 30 m/s\n\n"
        "QUESTÃO 02 (ENEM 2024)\n"
        "Em uma solução aquosa foram dissolvidos 40 g de NaOH (massa molar 40 g/mol) em 2 L de solução. "
        "A concentração molar resultante é:\n"
        "A) 0,25 mol/L\n"
        "B) 0,5 mol/L\n"
        "C) 1,0 mol/L\n"
        "D) 2,0 mol/L\n"
        "E) 4,0 mol/L\n"
    )
    gab_map = tqi.parse_answer_key_map("GABARITO OFICIAL\n01 - C\n02 - B\n")
    assert gab_map == {1: "C", 2: "B"}

    offline_qs = tqi.parse_questions_offline(
        sample_pdf_text,
        pdf_name="Lista_Dinamica_e_Solucoes.pdf",
        topic_name="Física e Química",
        gabarito_map=gab_map,
    )
    assert len(offline_qs) == 2
    assert offline_qs[0]["correct_option"] == "C"
    assert offline_qs[1]["correct_option"] == "B"

    # 3) Full API flow with mocked Telegram Supergroup (forum topics) + mocked Gemini AI
    p = client.post(
        "/api/profiles",
        json={"name": "TgBancoIA", "gemini_api_key": "fake-key-123", "gemini_model": "gemini-helium"},
    ).json()
    pid = p["id"]

    async def _fake_status(_pid):
        return {
            "available": True,
            "connected": True,
            "has_creds": True,
            "user": {"id": 123, "first_name": "Estudante", "username": "estudante", "phone": ""},
        }

    async def _fake_dialogs(_pid):
        return [
            {"chat_id": "-100555", "name": "Banco de Questões Supergrupo", "kind": "grupo", "is_forum": True},
            {"chat_id": "-100111", "name": "Canal Geral", "kind": "canal", "is_forum": False},
        ]

    async def _fake_topics(_pid, _cid):
        return [
            {"topic_id": 10, "title": "Física — Mecânica"},
            {"topic_id": 20, "title": "Química — Físico-Química"},
        ]

    async def _fake_list_media(_pid, _cid, topic_id=None, fetch_all=False):
        return [
            {"message_id": 101, "filename": "Lista_01_Cinematica_ENEM.pdf", "mime_type": "application/pdf", "file_size": 12000},
            {"message_id": 102, "filename": "Gabarito_Lista_01.pdf", "mime_type": "application/pdf", "file_size": 2000},
        ]

    async def _fake_download(_pid, _cid, msg_id, max_bytes=35 * 1024 * 1024):
        if msg_id == 102:
            return b"GABARITO\n01 - C\n02 - B\n", "application/pdf"
        return sample_pdf_text.encode("utf-8"), "application/pdf"

    monkeypatch.setattr(tqi.telegram_manager, "status", _fake_status)
    monkeypatch.setattr(tqi.telegram_manager, "list_dialogs", _fake_dialogs)
    monkeypatch.setattr(tqi.telegram_manager, "list_topics", _fake_topics)
    monkeypatch.setattr(tqi.telegram_manager, "list_media", _fake_list_media)
    monkeypatch.setattr(tqi.telegram_manager, "download_message_bytes", _fake_download)
    monkeypatch.setattr(tqi, "extract_pdf_text", lambda b, _fn="": b.decode("utf-8", errors="ignore"))

    ai_payload = {
        "questions": [
            {
                "exam_name": "FUVEST",
                "exam_year": 2025,
                "exam_category": "vestibular",
                "difficulty": "medio",
                "subject": "Física",
                "topic": "Mecânica",
                "subtopic": "Cinemática",
                "statement": "Um automóvel parte do repouso com aceleração constante de 2 m/s² durante 10 s. Qual é a velocidade final atingida pelo automóvel?",
                "options": {"A": "10 m/s", "B": "15 m/s", "C": "20 m/s", "D": "25 m/s", "E": "30 m/s"},
                "correct_option": "C",
                "bizu_solution": "No MUV partindo do repouso, use v = v₀ + a·t = 0 + 2·10 = 20 m/s.",
                "detailed_solution": (
                    "Conteúdo cobrado: Física — Mecânica (Cinemática).\n\n"
                    "1. Dados fornecidos:\n- v₀ = 0 m/s\n- a = 2 m/s²\n- t = 10 s\n\n"
                    "2. Fórmula / Princípio aplicado:\n- v = v₀ + a · t\n\n"
                    "3. Cálculos passo a passo:\n- v = 0 + 2 · 10\n- v = 20 m/s\n\n"
                    "4. Análise da alternativa correta (C): corresponde exatamente a 20 m/s."
                ),
            },
            {
                "exam_name": "ENEM",
                "exam_year": 2024,
                "exam_category": "enem",
                "difficulty": "facil",
                "subject": "Língua Portuguesa",  # Must be normalized to Linguagens e Interpretação
                "topic": "Interpretação e Gêneros Textuais",
                "subtopic": "Coesão",
                "statement": "No fragmento analisado sobre leitura crítica contemporânea, o conectivo 'contudo' estabelece relação semântica de:",
                "options": {"A": "Adição", "B": "Oposição", "C": "Conclusão", "D": "Causa"},
                "correct_option": "B",
                "bizu_solution": "'Contudo' é conjunção coordenativa adversativa (oposição).",
                "detailed_solution": "Conteúdo cobrado: Linguagens e Interpretação — Sintaxe e Coesão.",
            },
            {
                "exam_name": "ENEM",
                "exam_year": 2024,
                "exam_category": "enem",
                "difficulty": "medio",
                "subject": "Redação",  # Must be ignored/excluded from Question Bank!
                "topic": "Dissertação",
                "statement": "A partir da leitura dos textos motivadores, redija um texto dissertativo-argumentativo sobre educação.",
                "options": {"A": "A", "B": "B", "C": "C", "D": "D"},
                "correct_option": "A",
            },
        ]
    }

    class _FakeInteractions:
        def create(self, model, input, generation_config=None):
            return SimpleNamespace(output_text=json.dumps(ai_payload, ensure_ascii=False), outputs=[])

    class _FakeGenAIClient:
        def __init__(self, api_key):
            self.interactions = _FakeInteractions()

    monkeypatch.setattr(tqi, "GENAI_AVAILABLE", True)
    monkeypatch.setattr(tqi, "genai", SimpleNamespace(Client=_FakeGenAIClient))

    # Sources & Preview endpoints
    src_resp = client.get(f"/api/profiles/{pid}/questions/telegram-sources")
    assert src_resp.status_code == 200
    src_data = src_resp.json()
    assert src_data["telegram_authorized"] is True
    assert src_data["ai_configured"] is True
    assert src_data["dialogs"][0]["is_forum"] is True

    pv_resp = client.get(f"/api/profiles/{pid}/questions/telegram-sources/-100555/preview?topic_id=10")
    assert pv_resp.status_code == 200
    pv_data = pv_resp.json()
    assert pv_data["is_forum"] is True
    assert len(pv_data["question_pdfs"]) == 1
    assert len(pv_data["gabarito_pdfs"]) == 1

    # Start import job #1 (full_ai parallel path)
    start1 = client.post(
        f"/api/profiles/{pid}/questions/telegram-import",
        json={
            "chat_id": "-100555",
            "chat_name": "Banco de Questões Supergrupo",
            "topic_ids": [10],
            "use_ai": True,
            "fast_mode": "full_ai",
            "concurrency": 4,
            "max_pdfs": 5,
        },
    )
    assert start1.status_code == 202
    job_id_1 = start1.json()["job_id"]

    st1 = None
    for _ in range(40):
        st1 = client.get(f"/api/profiles/{pid}/questions/telegram-import/{job_id_1}").json()
        if st1["status"] != "running":
            break
        time.sleep(0.05)
    assert st1 and st1["status"] == "completed"
    assert st1["questions_added"] == 2
    assert st1["duplicates_skipped"] == 0

    # Verify DB stored step-by-step calculations + canonical subject (no Redação, no Língua Portuguesa)
    fis_qs = [
        q
        for q in client.get(f"/api/profiles/{pid}/questions?subject=Física&search=automóvel").json()["items"]
        if q.get("source") == "telegram_pdf"
    ]
    assert len(fis_qs) == 1
    assert "3. Cálculos passo a passo:" in fis_qs[0]["detailed_solution"]
    assert fis_qs[0]["source"] == "telegram_pdf"

    ling_qs = [
        q
        for q in client.get(f"/api/profiles/{pid}/questions?subject=Linguagens e Interpretação&search=contudo").json()["items"]
        if q.get("source") == "telegram_pdf"
    ]
    assert len(ling_qs) == 1

    # Start import job #2 on the exact same PDF -> 0 new, 0 enriched, 2 already complete (nothing removed!)
    total_before = client.get(f"/api/profiles/{pid}/questions?limit=1").json()["total"]
    start2 = client.post(
        f"/api/profiles/{pid}/questions/telegram-import",
        json={"chat_id": "-100555", "topic_ids": [10], "use_ai": True, "fast_mode": "full_ai", "max_pdfs": 5},
    )
    job_id_2 = start2.json()["job_id"]
    st2 = None
    for _ in range(40):
        st2 = client.get(f"/api/profiles/{pid}/questions/telegram-import/{job_id_2}").json()
        if st2["status"] != "running":
            break
        time.sleep(0.05)
    assert st2 and st2["status"] == "completed"
    assert st2["questions_added"] == 0
    assert st2["questions_enriched"] == 0
    assert st2["duplicates_skipped"] == 2
    assert client.get(f"/api/profiles/{pid}/questions?limit=1").json()["total"] == total_before

    # Enrich/increment an existing question that only had a short resolution (never removes or duplicates!)
    from app import database as db_mod
    with db_mod.get_conn() as conn:
        conn.execute(
            "UPDATE questions SET detailed_solution = 'Gabarito oficial: C.', subtopic = '' WHERE id = ?",
            (fis_qs[0]["id"],),
        )
    ins_enr = tqi.insert_unique_telegram_questions([ai_payload["questions"][0]], profile_id=None)
    assert ins_enr["added"] == 0
    assert ins_enr["enriched"] == 1
    assert client.get(f"/api/profiles/{pid}/questions?limit=1").json()["total"] == total_before
    refreshed_q = [
        q
        for q in client.get(f"/api/profiles/{pid}/questions?subject=Física&search=automóvel").json()["items"]
        if q["id"] == fis_qs[0]["id"]
    ][0]
    assert "3. Cálculos passo a passo:" in refreshed_q["detailed_solution"]
    assert refreshed_q["subtopic"] == "Cinemática"

    # 4) Estrategia / pill-header PDF format reformulation (strips verbose origin pills & duplicate '(A)')
    estrategia_pdf_text = (
        "Questão 1\n"
        "2013   Universidade do Estado do Amazonas - UEA   Conhecimentos Gerais   Fase Única   Anual   Seriado 3º ano\n"
        "Fundação para o Vestibular da Universidade Estadual Paulista (VUNESP)   Público-Estadual\n"
        "Forma trigonométrica ou polar do número complexo   Matemática\n\n"
        "A forma trigonométrica do número complexo z = -2 é dada por\n\n"
        "A   (A) z = 2 (cos 2π + i · sen 2π)\n"
        "B   z = 1/2(cos π + i · sen π)\n"
        "C   z = 1/2(cos 2π + i · sen 2π)\n"
        "D   z = 2 (cos π + i · sen π)\n"
        "E   z = - 2 (cos π + i · sen π)\n"
    )
    parsed_est = tqi.parse_questions_offline(
        estrategia_pdf_text,
        pdf_name="Numeros_Complexos.pdf",
        topic_name="Matemática",
        gabarito_map={1: "D"},
    )
    assert len(parsed_est) == 1
    q_est = parsed_est[0]
    assert q_est["exam_name"] == "UEA"
    assert q_est["exam_year"] == 2013
    assert q_est["subject"] == "Matemática"
    assert q_est["correct_option"] == "D"
    assert q_est["statement"].startswith("A forma trigonométrica do número complexo")
    assert "Público-Estadual" not in q_est["statement"]
    assert "Seriado 3º ano" not in q_est["statement"]
    assert q_est["options"]["A"] == "z = 2 (cos 2π + i · sen 2π)"
    assert q_est["options"]["D"] == "z = 2 (cos π + i · sen π)"

    # 5) Internal archive & version.json sync test (using temp files so repo assets stay untouched in tests)
    tmp_parquet = Path(os.environ["DB_PATH"]).parent / "test_acervo.parquet"
    tmp_ver = Path(os.environ["DB_PATH"]).parent / "test_version.json"
    tmp_ver.write_text(
        json.dumps({"version": "2.1.0", "highlights": ["Banco de Questões com 49.800+ questões oficiais"]}),
        encoding="utf-8",
    )
    sync_res = qb_mod.sync_internal_archive_and_version_config(
        dest_path=str(tmp_parquet),
        version_file=str(tmp_ver),
    )
    assert tmp_parquet.exists()
    assert sync_res["version_updated"] is True
    assert sync_res["rows"] >= 2
    ver_after = json.loads(tmp_ver.read_text(encoding="utf-8"))
    assert ver_after["question_bank_total"] == sync_res["rows"]

    # 6) Turbo Hybrid mode: pre-dedups already-complete questions BEFORE calling Gemini + parallel batch enrichment!
    ai_calls = {"count": 0}

    class _FakeTurboInteractions:
        def create(self, model, input, generation_config=None):
            ai_calls["count"] += 1
            return SimpleNamespace(
                output_text=json.dumps(
                    {
                        "items": [
                            {
                                "i": 0,
                                "skip": False,
                                "exam_name": "ENEM",
                                "exam_year": 2024,
                                "exam_category": "enem",
                                "difficulty": "medio",
                                "subject": "Química",
                                "topic": "Físico-Química",
                                "subtopic": "Soluções",
                                "correct_option": "B",
                                "bizu_solution": "M = m / (MM · V) = 40 / (40 · 2) = 0,5 mol/L.",
                                "detailed_solution": (
                                    "Conteúdo cobrado: Química — Físico-Química (Soluções).\n\n"
                                    "1. Dados fornecidos:\n- m = 40 g\n- MM = 40 g/mol\n- V = 2 L\n\n"
                                    "2. Fórmula / Princípio aplicado:\n- M = m / (MM · V)\n\n"
                                    "3. Cálculos passo a passo:\n- n = 40 / 40 = 1 mol\n- M = 1 / 2 = 0,5 mol/L\n\n"
                                    "4. Análise da alternativa correta (B): 0,5 mol/L."
                                ),
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                outputs=[],
            )

    class _FakeTurboClient:
        def __init__(self, api_key):
            self.interactions = _FakeTurboInteractions()

    monkeypatch.setattr(tqi, "genai", SimpleNamespace(Client=_FakeTurboClient))

    # sample_pdf_text has Q1 (already complete in DB!) + Q2 (brand new Chemistry question).
    # Turbo Hybrid MUST pre-skip Q1 BEFORE calling Gemini and send ONLY Q2 to Gemini!
    start_turbo = client.post(
        f"/api/profiles/{pid}/questions/telegram-import",
        json={
            "chat_id": "-100555",
            "topic_ids": [10],
            "use_ai": True,
            "fast_mode": "turbo",
            "ai_model": "gemini-helium",
            "concurrency": 4,
            "max_pdfs": 0,
        },
    )
    assert start_turbo.status_code == 202
    jid_t = start_turbo.json()["job_id"]
    st_t = None
    for _ in range(40):
        st_t = client.get(f"/api/profiles/{pid}/questions/telegram-import/{jid_t}").json()
        if st_t["status"] != "running":
            break
        time.sleep(0.05)
    assert st_t and st_t["status"] == "completed"
    assert st_t["pre_skipped_before_ai"] == 1
    assert st_t["questions_added"] == 1
    assert ai_calls["count"] == 1  # Only 1 fast batch call for Q2!
    chem_qs = [
        q
        for q in client.get(f"/api/profiles/{pid}/questions?subject=Química&search=NaOH").json()["items"]
        if q.get("source") == "telegram_pdf"
    ]
    assert len(chem_qs) == 1
    assert "3. Cálculos passo a passo:" in chem_qs[0]["detailed_solution"]
    assert st_t["keep_awake"] is True
    assert st_t["keep_awake_active"] is False  # Released cleanly once finished

    # Active/latest job endpoint returns the job for seamless background reconnect
    act_resp = client.get(f"/api/profiles/{pid}/questions/telegram-import-active")
    assert act_resp.status_code == 200
    assert act_resp.json()["job"]["job_id"] == jid_t


def test_owner_only_question_creation_and_delete_question_list(client: TestClient, monkeypatch):
    from app import main as app_main

    p = client.post("/api/profiles", json={"name": "EstudanteComum"}).json()
    pid = p["id"]

    # Simulate a non-owner machine (no gitignored owner_question_admin.local.json / jira_config.local.json)
    monkeypatch.setattr(app_main, "_is_owner_question_admin", lambda: False)

    facets = client.get(f"/api/profiles/{pid}/questions/facets").json()
    assert facets["is_owner"] is False
    assert facets["can_import_telegram_questions"] is False

    # Adding or importing questions is blocked (403) for non-owners
    r_create = client.post(
        f"/api/profiles/{pid}/questions",
        json={
            "exam_name": "ENEM",
            "exam_year": 2025,
            "exam_category": "enem",
            "difficulty": "medio",
            "subject": "Física",
            "topic": "Mecânica",
            "statement": "Tentativa de criação por usuário não administrador.",
            "options": {"A": "1", "B": "2", "C": "3", "D": "4"},
            "correct_option": "A",
        },
    )
    assert r_create.status_code == 403

    r_tg_src = client.get(f"/api/profiles/{pid}/questions/telegram-sources")
    assert r_tg_src.status_code == 403

    r_tg_imp = client.post(
        f"/api/profiles/{pid}/questions/telegram-import",
        json={"chat_id": "-1001", "topic_ids": [1]},
    )
    assert r_tg_imp.status_code == 403

    # Personal lists in "Minhas Listas" can be created and removed by any user without deleting bank questions
    qs = client.get(f"/api/profiles/{pid}/questions?limit=3").json()["items"]
    assert len(qs) >= 2
    q_ids = [qs[0]["id"], qs[1]["id"]]
    created_list = client.post(
        f"/api/profiles/{pid}/question-lists",
        json={"name": "Física Revisão", "description": "revisão", "question_ids": q_ids},
    )
    assert created_list.status_code == 201
    list_id = created_list.json()["id"]
    assert created_list.json()["items_count"] == 2

    del_resp = client.delete(f"/api/profiles/{pid}/question-lists/{list_id}")
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True

    remaining_lists = client.get(f"/api/profiles/{pid}/question-lists").json()
    assert all(l["id"] != list_id for l in remaining_lists)
    # Bank questions remain untouched
    assert client.get(f"/api/profiles/{pid}/questions?limit=3").json()["total"] >= 2


def test_question_error_spaced_repetition_and_simulado_attempt_management(client: TestClient):
    p = client.post("/api/profiles", json={"name": "RevisaoSimulado", "exam_category": "enem"}).json()
    pid = p["id"]

    # 1) Pick a question and answer it WRONGLY -> automatically enters Ebbinghaus spaced repetition (stage 'horas')
    qs = client.get(f"/api/profiles/{pid}/questions?limit=5").json()["items"]
    q = qs[0]
    corr = q["correct_option"]
    wrong = next(opt for opt in q["options"].keys() if opt != corr)

    att_wrong = client.post(
        f"/api/profiles/{pid}/questions/{q['id']}/attempt",
        json={"selected_option": wrong, "elapsed_seconds": 30},
    )
    assert att_wrong.status_code == 200
    w_data = att_wrong.json()
    assert w_data["is_correct"] is False
    assert w_data["spaced_review"]["action"] == "scheduled"
    assert w_data["spaced_review"]["stage"] == "horas"

    revs1 = client.get(f"/api/profiles/{pid}/reviews").json()
    assert revs1["summary"]["question_errors_due"] >= 1
    assert any(qe["question_id"] == q["id"] and qe["stage"] == "horas" for qe in revs1["question_errors"])

    # Redo correctly -> advances horas -> 24h -> 1_semana
    r1 = client.post(f"/api/profiles/{pid}/questions/{q['id']}/attempt", json={"selected_option": corr}).json()
    assert r1["spaced_review"]["action"] == "advanced"
    assert r1["spaced_review"]["stage"] == "24h"

    r2 = client.post(f"/api/profiles/{pid}/questions/{q['id']}/attempt", json={"selected_option": corr}).json()
    assert r2["spaced_review"]["stage"] == "1_semana"

    # Miss again -> resets back to 'horas' for reinforcement
    r_miss = client.post(f"/api/profiles/{pid}/questions/{q['id']}/attempt", json={"selected_option": wrong}).json()
    assert r_miss["spaced_review"]["stage"] == "horas"
    assert r_miss["spaced_review"]["error_count"] == 2

    # Four consecutive correct redos complete all 4 Ebbinghaus stages (horas -> 24h -> 1_semana -> 1_mes -> mastered)
    expected = ["24h", "1_semana", "1_mes", "concluida"]
    for exp_stage in expected:
        res_step = client.post(f"/api/profiles/{pid}/questions/{q['id']}/attempt", json={"selected_option": corr}).json()
        assert res_step["spaced_review"]["stage"] == exp_stage
    assert res_step["spaced_review"]["action"] == "mastered"

    revs_done = client.get(f"/api/profiles/{pid}/reviews").json()
    assert revs_done["summary"]["question_errors_mastered"] >= 1

    # 2) Simulado management: finish attempt #1, redo without reimporting (clearing PDF annotations), remove attempt #1
    sim = client.post(
        f"/api/profiles/{pid}/simulados",
        json={
            "title": "ENEM Dia 1 Completo",
            "exam_type": "ENEM Dia 1",
            "exam_category": "enem",
            "duration_minutes": 330,
            "total_questions": 90,
            "pdf_source": "url",
            "pdf_url": "https://example.com/enem.pdf",
        },
    ).json()
    sid = sim["id"]

    # Save a PDF annotation stroke on page 1
    client.put(
        f"/api/profiles/{pid}/annotations/simulado/{sid}/1",
        json={"strokes": [{"tool": "pen", "points": [[10, 10], [20, 20]]}]},
    )
    assert "1" in client.get(f"/api/profiles/{pid}/annotations/simulado/{sid}").json()["pages"]

    s1 = client.post(f"/api/profiles/{pid}/simulados/{sid}/start", json={"force_new": False}).json()
    att1_id = s1["attempt"]["id"]
    client.patch(
        f"/api/profiles/{pid}/simulados/attempts/{att1_id}",
        json={"status": "finalizado", "elapsed_seconds": 3600, "answers": {"1": "A"}},
    )

    # Redo with clear_annotations=True (same simulado, no re-import!)
    s2 = client.post(
        f"/api/profiles/{pid}/simulados/{sid}/start",
        json={"force_new": True, "clear_annotations": True},
    ).json()
    att2_id = s2["attempt"]["id"]
    assert att2_id != att1_id
    assert s2["attempt"]["answers"] == {}

    # Annotations were cleared for a fresh redo
    ann_after = client.get(f"/api/profiles/{pid}/annotations/simulado/{sid}").json()
    assert ann_after["pages"] == {}

    # Delete attempt #1 only -> simulado and attempt #2 remain intact!
    del_att = client.delete(f"/api/profiles/{pid}/simulados/attempts/{att1_id}")
    assert del_att.status_code == 200
    assert del_att.json()["deleted"] is True

    sim_list = client.get(f"/api/profiles/{pid}/simulados").json()
    assert any(s["id"] == sid for s in sim_list["simulados"])
    att_ids = [a["id"] for a in sim_list["attempts"]]
    assert att1_id not in att_ids
    assert att2_id in att_ids


def test_exercise_lists_pdf_detect_draw_correct_and_error_review(client: TestClient, tmp_path: Path):
    from fpdf import FPDF

    p = client.post("/api/profiles", json={"name": "ListasEx", "exam_category": "enem"}).json()
    pid = p["id"]

    # Build a real PDF list with 5 Physics questions + trailing GABARITO
    pdf_file = tmp_path / "lista_dinamica.pdf"
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=11)
    lines = [
        "Lista de Fisica - Dinamica e Leis de Newton",
        "Questao 1: Um bloco de 2 kg acelera a 3 m/s2. Forca resultante?",
        "Questao 2: Calcule o peso de uma massa de 5 kg.",
        "Questao 3: Forca de atrito estatico maximo.",
        "Questao 4: Plano inclinado sem atrito.",
        "Questao 5: Trabalho de uma forca constante.",
        "",
        "GABARITO",
        "1 - A   2 - C   3 - B   4 - D   5 - E",
    ]
    for ln in lines:
        pdf.cell(0, 8, ln, new_x="LMARGIN", new_y="NEXT")
    pdf.output(str(pdf_file))

    # 1) Create Exercise List with auto_detect_pdf=True
    created = client.post(
        f"/api/profiles/{pid}/exercise-lists",
        json={
            "title": "Lista 01 — Dinâmica",
            "pdf_source": "local",
            "pdf_path": str(pdf_file),
            "total_questions": 20,
            "auto_detect_pdf": True,
        },
    )
    assert created.status_code == 201
    lst = created.json()
    lid = lst["id"]
    assert lst["kind"] == "lista_exercicios"
    assert lst["total_questions"] == 5
    assert lst["subject"] == "Física"
    assert lst["has_answer_key"] is True
    assert lst["answer_key"] == {}  # Never leaked before correction!

    # Isolated from Simulados tab!
    assert all(s["id"] != lid for s in client.get(f"/api/profiles/{pid}/simulados").json()["simulados"])
    ex_lists = client.get(f"/api/profiles/{pid}/exercise-lists").json()
    assert any(x["id"] == lid for x in ex_lists["lists"])
    assert "Física" in ex_lists["subjects"]

    # 2) Draw on the PDF, mark answers (2 wrong, 1 correct), finish
    client.put(
        f"/api/profiles/{pid}/annotations/simulado/{lid}/1",
        json={"strokes": [{"tool": "pen", "points": [[5, 5], [15, 25]]}]},
    )
    st = client.post(f"/api/profiles/{pid}/simulados/{lid}/start", json={"force_new": False}).json()
    att_id = st["attempt"]["id"]
    client.patch(
        f"/api/profiles/{pid}/simulados/attempts/{att_id}",
        json={"status": "finalizado", "elapsed_seconds": 600, "answers": {"1": "A", "2": "B", "3": "D"}},
    )

    # 3) Correct with 1-click self_pdf extraction!
    corr = client.post(
        f"/api/profiles/{pid}/simulados/attempts/{att_id}/import-answer-key",
        json={"source": "self_pdf", "apply": True},
    )
    assert corr.status_code == 200
    corr_data = corr.json()
    assert corr_data["extracted_count"] == 5
    assert corr_data["correction"]["summary"]["correct"] == 1
    assert corr_data["correction"]["summary"]["wrong"] == 2

    # 4) Send wrong questions to Error Review blocks (Revisão Espaçada)
    err_save = client.post(
        f"/api/profiles/{pid}/simulados/attempts/{att_id}/errors",
        json={
            "add_to_schedule": False,
            "items": [
                {"question_num": 2, "user_answer": "B", "official_answer": "C", "subject": "Física", "error_reason": "conteudo", "priority": "alta"},
                {"question_num": 3, "user_answer": "D", "official_answer": "B", "subject": "Física", "error_reason": "calculo", "priority": "media"},
            ],
        },
    )
    assert err_save.status_code == 200
    revs = client.get(f"/api/profiles/{pid}/reviews").json()
    list_errs = [e for e in revs["simulado_errors"] if e.get("source_kind") == "lista_exercicios"]
    assert len(list_errs) == 2

    # 5) Redo list with clean PDF (no re-import!)
    redo = client.post(
        f"/api/profiles/{pid}/simulados/{lid}/start",
        json={"force_new": True, "clear_annotations": True},
    ).json()
    assert redo["attempt"]["id"] != att_id
    assert client.get(f"/api/profiles/{pid}/annotations/simulado/{lid}").json()["pages"] == {}


def test_sanitize_fuvest_symbols_and_minimal_logo_pdf_export(client: TestClient):
    """Sanitizes ¬, #####, {56}, soft-hyphens & math italics and embeds minimalist Legacy logo in exported PDF."""
    from app import database as db

    raw_stmt = (
        "{56}\n"
        "Aristóteles produziu aquela que é considerada a primeira¬ classificação dos organismos vivos. "
        "Considere 𝑥 = 2 e \xadsoluções com CO2\u200b.\n"
        "Tal escola¬\n¬"
    )
    raw_opt_e = (
        "considera que características compartilhadas surgem¬ apenas por convergência adaptativa, "
        "desenvolver características comuns.¬ ##### ¬"
    )
    raw_stmt_2 = (
        "05\n"
        "Pois cumpre notar que o principal efeito de todas as paixões¬ nos homens é incitar a alma.¬"
    )

    clean_stmt = db.sanitize_question_text(raw_stmt)
    clean_opt_e = db.sanitize_question_text(raw_opt_e)
    clean_stmt_2 = db.sanitize_question_text(raw_stmt_2)

    assert "¬" not in clean_stmt
    assert "{56}" not in clean_stmt
    assert "\xad" not in clean_stmt
    assert "\u200b" not in clean_stmt
    assert "x = 2" in clean_stmt
    assert clean_stmt.startswith("Aristóteles produziu")
    assert "¬" not in clean_opt_e
    assert "#####" not in clean_opt_e
    assert clean_opt_e.endswith("características comuns.")
    assert clean_stmt_2.startswith("Pois cumpre notar")
    assert "¬" not in clean_stmt_2

    # Cambria Math shifted CID recovery across ENEM, FUVEST, AFA, UFRJ, ETEC
    assert db.sanitize_question_text("݌ሺݔሻൌݔଷ൅ܽݔଶ൅ܾݔ൅ܿ") == "p(x)=x³+ax²+bx+c"
    assert db.sanitize_question_text("ͳͲͲ ݇݉ଶ") == "100 km²"
    assert db.sanitize_question_text("ሼݔא Թ Ǣ Ͳ ൏ݔ൏ͳሽ") == "{x∈ ℝ ; 0 <x<1}"
    assert db.sanitize_question_text("QUESTÃO 04\nSeja 푓(푥) = 2푥 em d´água e doenc\u0327as") == "Seja f(x) = 2x em d'água e doenças"
    assert db.sanitize_question_text("Use √3 ൌ1,7 e ඥ1,7 ൌ1,3 com ߙൌͶͷ°") == "Use √3 =1,7 e √1,7 =1,3 com α=45°"

    pid = client.post("/api/profiles", json={"name": "PDF Logo Test", "goal": "FUVEST"}).json()["id"]
    db.insert_questions_bulk(
        [
            {
                "code": "FUVEST-2026-CLEAN-TEST-Q56",
                "exam_name": "FUVEST",
                "exam_category": "vestibular",
                "exam_edition": "fase1 v1",
                "exam_year": 2026,
                "subject": "Filosofia",
                "topic": "Filosofia Antiga",
                "subtopic": "Aristóteles",
                "difficulty": "facil",
                "statement": raw_stmt,
                "options": {
                    "A": "também realiza a análise de características compartilhadas.¬",
                    "B": "busca apenas diferenças.¬",
                    "C": "abandona os princípios.¬",
                    "D": "determina adaptação linear.¬",
                    "E": raw_opt_e,
                },
                "correct_option": "A",
                "detailed_solution": "Aristóteles classificou os seres vivos por características compartilhadas.¬ #####",
            }
        ],
        profile_id=pid,
    )

    # API list must return sanitized text
    listed = client.get(f"/api/profiles/{pid}/questions?code=FUVEST-2026-CLEAN-TEST-Q56").json()
    assert listed["total"] == 1
    q = listed["items"][0]
    assert "¬" not in q["statement"] and "{56}" not in q["statement"]
    assert "¬" not in q["options"]["E"] and "#####" not in q["options"]["E"]

    # Export PDF must succeed, embed the minimalist logo image, and contain clean text
    resp = client.post(
        f"/api/profiles/{pid}/questions/export-pdf",
        json={"code": "FUVEST-2026-CLEAN-TEST-Q56", "title": "Lista Filosofia FUVEST", "quantity": 5, "include_answers": True},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/pdf"
    pdf_bytes = resp.content
    assert pdf_bytes.startswith(b"%PDF")
    # Logo image embedded as PDF XObject
    assert b"/Subtype /Image" in pdf_bytes
    assert len(pdf_bytes) > 8000


def test_study_cycles_routine_review_gaps_flashcards_methods_and_library(
    client: TestClient, tmp_path: Path, monkeypatch
):
    """End-to-end test for Study Cycles (1h blocks) + Routine Post-Date Review, Post-Lesson Gaps Flashcards, Pomodoro & Feynman Methods, and PDF/EPUB Library (including owner-only Telegram guard)."""
    import zipfile
    from datetime import date, timedelta
    from fpdf import FPDF
    from app import main as app_main

    pid = client.post("/api/profiles", json={"name": "Centro Estudos", "goal": "ITA / Medicina"}).json()["id"]

    # Create 2 courses with pending lessons
    c_mat = client.post(f"/api/profiles/{pid}/areas", json={"name": "Matemática"}).json()
    c_fis = client.post(f"/api/profiles/{pid}/areas", json={"name": "Física"}).json()
    l1 = client.post(f"/api/profiles/{pid}/lessons", json={"area_id": c_mat["id"], "title": "Funções Quadráticas", "duration_sec": 3600}).json()
    client.post(f"/api/profiles/{pid}/lessons", json={"area_id": c_fis["id"], "title": "Dinâmica de Newton", "duration_sec": 3600})

    # 1) Study Cycle (1h blocks) with prioritized course + deferred mastered subject + post-date review routine
    target_end = (date.today() + timedelta(days=5)).isoformat()
    exam_dt = (date.today() + timedelta(days=15)).isoformat()
    built = client.post(
        f"/api/profiles/{pid}/study-cycle/build",
        json={
            "mode": "rotina",
            "phase": "annual",
            "weekly_hours": 20,
            "review_weekly_hours": 30,
            "content_end_date": target_end,
            "exam_date": exam_dt,
            "enable_post_date_review": True,
            "weekday_hours": {"0": 4, "1": 4, "2": 4, "3": 4, "4": 4, "5": 0, "6": 0},
            "also_generate_routine": True,
            "subjects": [
                {"subject_name": "Matemática", "course_id": c_mat["id"], "weight": 5, "difficulty": 5, "course_hours": 40, "is_prioritized": True, "is_mastered_deferred": False},
                {"subject_name": "Física", "course_id": c_fis["id"], "weight": 4, "difficulty": 3, "course_hours": 20, "is_prioritized": False, "is_mastered_deferred": False},
                {"subject_name": "Biologia", "course_id": None, "weight": 3, "difficulty": 1, "course_hours": 10, "is_prioritized": False, "is_mastered_deferred": True},
            ],
        },
    )
    assert built.status_code == 200
    bdata = built.json()
    cycle = bdata["cycle"]
    assert cycle["total_sessions"] == 20
    by_name = {s["subject_name"]: s for s in cycle["subjects"]}
    assert by_name["Biologia"]["sessions_total"] == 0  # Deferred out of annual study
    assert by_name["Matemática"]["sessions_total"] > by_name["Física"]["sessions_total"]
    assert bdata["routine"]["created_content_items"] >= 2
    assert bdata["routine"]["created_review_items"] >= 1
    assert bdata["routine"]["deferred_rejoined_count"] == 1

    # Toggle a 1h block and advance round
    mat_id = by_name["Matemática"]["id"]
    t1 = client.post(f"/api/profiles/{pid}/study-cycle/subjects/{mat_id}/toggle", json={"session_index": 2}).json()
    assert next(s for s in t1["cycle"]["subjects"] if s["id"] == mat_id)["sessions_completed"] == 3
    adv = client.post(f"/api/profiles/{pid}/study-cycle/advance-round").json()
    assert adv["cycle"]["round_number"] == 2
    assert adv["cycle"]["completed_sessions"] == 0

    # Switch to Year-End Review phase -> deferred Biologia re-enters with higher total blocks (30h)
    rev_built = client.post(
        f"/api/profiles/{pid}/study-cycle/build",
        json={
            "mode": "ciclo",
            "phase": "review",
            "weekly_hours": 20,
            "review_weekly_hours": 30,
            "subjects": [
                {"subject_name": "Matemática", "course_id": c_mat["id"], "weight": 5, "difficulty": 4, "course_hours": 40, "is_mastered_deferred": False},
                {"subject_name": "Física", "course_id": c_fis["id"], "weight": 4, "difficulty": 3, "course_hours": 20, "is_mastered_deferred": False},
                {"subject_name": "Biologia", "course_id": None, "weight": 3, "difficulty": 1, "course_hours": 10, "is_mastered_deferred": True},
            ],
        },
    ).json()
    assert rev_built["cycle"]["total_sessions"] == 30
    rev_bio = next(s for s in rev_built["cycle"]["subjects"] if s["subject_name"] == "Biologia")
    assert rev_bio["sessions_total"] >= 4

    # 2) Post-Lesson Gaps Comment -> Offline High-Retention Flashcards (Cloze, Error, QA)
    gaps_res = client.post(
        f"/api/profiles/{pid}/flashcards/from-gaps",
        json={
            "lesson_id": l1["id"],
            "topic_title": "Funções Quadráticas",
            "gaps_comment": (
                "O vértice da parábola tem abscissa {{Xv = -b / 2a}}\n"
                "Confundo concavidade para cima com discriminante positivo\n"
                "Discriminante: define quantas raízes reais a função possui"
            ),
            "use_ai": False,
            "count": 8,
        },
    )
    assert gaps_res.status_code == 200
    gdata = gaps_res.json()
    assert gdata["used_ai"] is False
    assert gdata["created_count"] == 3
    card_types = {c["card_type"] for c in gdata["flashcards"]}
    assert {"cloze", "error", "qa"}.issubset(card_types)
    assert any("[...]" in c["front"] for c in gdata["flashcards"])

    # 3) Methods: Pomodoro + Feynman
    pomo_r = client.post(
        f"/api/profiles/{pid}/methods/pomodoro/complete",
        json={"focus_minutes": 25, "context_kind": "lesson", "context_title": "Funções Quadráticas"},
    )
    assert pomo_r.status_code == 201
    assert pomo_r.json()["summary"]["today_count"] == 1
    assert pomo_r.json()["summary"]["today_minutes"] == 25

    feyn_r = client.post(
        f"/api/profiles/{pid}/methods/feynman",
        json={
            "lesson_id": l1["id"],
            "concept_title": "Vértice da Parábola",
            "subject": "Matemática",
            "simple_explanation": "É o ponto mais alto ou mais baixo da curva em U.",
            "gaps_text": "Esqueci a fórmula do Yv",
            "analogy_text": "Como o topo de uma bola jogada para cima.",
        },
    )
    assert feyn_r.status_code == 201
    fid = feyn_r.json()["id"]
    msum = client.get(f"/api/profiles/{pid}/methods/summary").json()
    assert len(msum["feynman_notes"]) == 1
    assert client.delete(f"/api/profiles/{pid}/methods/feynman/{fid}").status_code == 200

    # 4) Library: PDF upload (chapters side-by-side) + EPUB native reader + Study vs Leisure + Owner-only Telegram guard
    from app import library_service
    monkeypatch.setattr(library_service, "LIBRARY_STORAGE_DIR", tmp_path / "library")
    monkeypatch.setattr(app_main, "OWNER_QUESTION_ADMIN_FILE", tmp_path / "no_owner.json")

    # Build two chapter PDFs (Study -> Física, same series)
    def _make_pdf(path: Path, pages: int) -> bytes:
        pdf = FPDF()
        for p in range(pages):
            pdf.add_page()
            pdf.set_font("Helvetica", size=12)
            pdf.cell(0, 10, f"Pagina {p + 1}")
        data = bytes(pdf.output())
        path.write_bytes(data)
        return data

    pdf1_bytes = _make_pdf(tmp_path / "Topicos_de_Fisica_Cap_1.pdf", 3)
    pdf2_path = tmp_path / "Topicos_de_Fisica_Cap_2.pdf"
    _make_pdf(pdf2_path, 4)

    up1 = client.post(
        f"/api/profiles/{pid}/library/books/upload?filename=Topicos+de+Fisica+-+Cap+1.pdf&author=Helou+Gualter",
        content=pdf1_bytes,
        headers={"Content-Type": "application/octet-stream"},
    )
    assert up1.status_code == 201
    b1 = up1.json()
    assert b1["section"] == "estudos"
    assert b1["category"] == "Física"
    assert b1["series_name"] == "Tópicos de Física"
    assert b1["chapter_number"] == 1.0
    assert b1["total_pages"] == 3

    loc2 = client.post(
        f"/api/profiles/{pid}/library/books/local",
        json={"local_path": str(pdf2_path), "author": "Helou Gualter"},
    )
    assert loc2.status_code == 201
    assert loc2.json()["series_name"] == "Tópicos de Física"
    assert loc2.json()["chapter_number"] == 2.0

    # Build a valid EPUB book (Leisure -> Clássicos / Machado de Assis)
    epub_path = tmp_path / "Dom_Casmurro.epub"
    with zipfile.ZipFile(epub_path, "w") as zf:
        zf.writestr("META-INF/container.xml", '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        zf.writestr("OEBPS/content.opf", '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Dom Casmurro</dc:title><dc:creator>Machado de Assis</dc:creator></metadata><manifest><item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/><item id="c2" href="c2.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="c1"/><itemref idref="c2"/></spine></package>')
        zf.writestr("OEBPS/c1.xhtml", "<html><body><h1>Capítulo I — Do Título</h1><p>Uma noite destas, vindo da cidade para o Engenho Novo...</p></body></html>")
        zf.writestr("OEBPS/c2.xhtml", "<html><body><h1>Capítulo II — Do Livro</h1><p>Agora que expliquei o título, passo a escrever o livro.</p></body></html>")

    ep_add = client.post(
        f"/api/profiles/{pid}/library/books/local",
        json={"local_path": str(epub_path)},
    )
    assert ep_add.status_code == 201
    b_epub = ep_add.json()
    assert b_epub["file_format"] == "epub"
    assert b_epub["title"] == "Dom Casmurro"
    assert b_epub["author"] == "Machado de Assis"
    assert b_epub["section"] == "leitura"

    # Search by author & section separation
    lib_est = client.get(f"/api/profiles/{pid}/library/books?section=estudos").json()
    assert lib_est["filtered_count"] == 2
    assert lib_est["leitura_count"] == 1
    assert lib_est["can_import_telegram_library"] is False

    lib_machado = client.get(f"/api/profiles/{pid}/library/books?search=Machado").json()
    assert lib_machado["filtered_count"] == 1
    assert lib_machado["books"][0]["title"] == "Dom Casmurro"

    # Native EPUB reader + progress persistence
    ep_ch = client.get(f"/api/profiles/{pid}/library/books/{b_epub['id']}/epub?chapter=1").json()
    assert ep_ch["total_chapters"] == 2
    assert "Capítulo II" in ep_ch["chapter_title"]
    assert "passo a escrever o livro" in ep_ch["html"]

    prog = client.patch(
        f"/api/profiles/{pid}/library/books/{b1['id']}",
        json={"current_page": 2, "total_pages": 3},
    ).json()
    assert prog["current_page"] == 2
    assert prog["progress_percent"] > 60.0

    # Owner-only Telegram Library endpoint must reject non-owners with 403
    assert client.get(f"/api/profiles/{pid}/library/telegram-sources").status_code == 403


def test_owner_only_telegram_library_importer_channel_supergroup_and_topics(
    client: TestClient, tmp_path: Path, monkeypatch
):
    """Verifies owner-only Telegram Library import for Channels, Full Supergroups, and Specific Topics (PDF & EPUB only)."""
    import time
    import zipfile
    from types import SimpleNamespace
    from fpdf import FPDF
    from app import library_service, main as app_main, telegram_library_importer as tg_lib

    pid = client.post("/api/profiles", json={"name": "Owner Library", "goal": "ITA"}).json()["id"]
    monkeypatch.setattr(library_service, "LIBRARY_STORAGE_DIR", tmp_path / "tg_library")

    # 1) Non-owner gets 403 on all Telegram library endpoints
    monkeypatch.setattr(app_main, "OWNER_QUESTION_ADMIN_FILE", tmp_path / "missing_owner.json")
    assert client.get(f"/api/profiles/{pid}/library/telegram-sources").status_code == 403
    assert client.get(f"/api/profiles/{pid}/library/telegram-preview?chat_id=-100999").status_code == 403
    assert client.post(f"/api/profiles/{pid}/library/telegram-import", json={"chat_id": "-100999"}).status_code == 403
    assert client.get(f"/api/profiles/{pid}/library/books").json()["can_import_telegram_library"] is False

    # 2) Enable owner mode on local machine
    owner_file = tmp_path / "owner_question_admin.local.json"
    owner_file.write_text('{"enabled": true}', encoding="utf-8")
    monkeypatch.setattr(app_main, "OWNER_QUESTION_ADMIN_FILE", owner_file)
    assert client.get(f"/api/profiles/{pid}/library/books").json()["can_import_telegram_library"] is True

    # Prepare sample PDF and EPUB bytes to be "downloaded" by fake Telethon client
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.cell(0, 10, "Calculo I")
    pdf_bytes = bytes(pdf.output())

    epub_buf_path = tmp_path / "sample.epub"
    with zipfile.ZipFile(epub_buf_path, "w") as zf:
        zf.writestr("META-INF/container.xml", '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        zf.writestr("content.opf", '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>One Piece Vol 1</dc:title><dc:creator>Eiichiro Oda</dc:creator></metadata><manifest><item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="c1"/></spine></package>')
        zf.writestr("c1.xhtml", "<html><body><h1>Cap 1</h1><p>Romance Dawn</p></body></html>")
    epub_bytes = epub_buf_path.read_bytes()

    def _fake_msg(mid: int, fname: str, mime: str, topic_id: int | None = None, payload: bytes = b""):
        rep = SimpleNamespace(reply_to_top_id=topic_id, forum_topic=bool(topic_id), reply_to_msg_id=topic_id) if topic_id else None
        doc = SimpleNamespace(mime_type=mime, size=len(payload), attributes=[SimpleNamespace(file_name=fname)])
        return SimpleNamespace(id=mid, document=doc, message="", reply_to=rep, _payload=payload)

    forum_msgs = [
        _fake_msg(101, "video_ignorado.mp4", "video/mp4", topic_id=10, payload=b"000"),
        _fake_msg(102, "Guidorizzi_Calculo_Vol_1.pdf", "application/pdf", topic_id=10, payload=pdf_bytes),
        _fake_msg(103, "One_Piece_Vol_1.epub", "application/epub+zip", topic_id=20, payload=epub_bytes),
        _fake_msg(104, "pacote.zip", "application/zip", topic_id=20, payload=b"zip"),
        _fake_msg(105, "Simulado_ENEM_2026_Dia1.pdf", "application/pdf", topic_id=10, payload=pdf_bytes),
        _fake_msg(106, "instalador_malicioso.exe", "application/x-msdownload", topic_id=10, payload=b"MZ"),
        _fake_msg(107, "resumo_velho.doc", "application/msword", topic_id=10, payload=b"DOC"),
        _fake_msg(108, "Apostila_Poliedro_Fisica_Frente_A.pdf", "application/pdf", topic_id=10, payload=pdf_bytes),
    ]
    channel_msgs = [
        _fake_msg(201, "Direito_Constitucional_Resumo.pdf", "application/pdf", topic_id=None, payload=pdf_bytes),
    ]

    class _FakeClient:
        async def get_entity(self, cid):
            if int(cid) == -100111:
                return SimpleNamespace(id=-100111, title="Acervo Supergrupo", forum=True, broadcast=False)
            return SimpleNamespace(id=-100222, title="Canal Concursos", forum=False, broadcast=True)

        async def iter_messages(self, entity, reply_to=None, limit=None):
            src = forum_msgs if entity.id == -100111 else channel_msgs
            for m in src:
                if reply_to is not None and (not m.reply_to or m.reply_to.reply_to_top_id != reply_to):
                    continue
                yield m

        async def download_media(self, msg, file=None):
            Path(file).write_bytes(msg._payload)
            return file

    async def _fake_status(p):
        return {"connected": True, "user": {"name": "Owner"}}

    async def _fake_list_dialogs(p, limit=200):
        return [
            {"chat_id": "-100111", "name": "Acervo Supergrupo", "kind": "grupo", "is_forum": True},
            {"chat_id": "-100222", "name": "Canal Concursos", "kind": "canal", "is_forum": False},
        ]

    async def _fake_list_topics(p, cid):
        return [{"topic_id": 10, "title": "Matemática"}, {"topic_id": 20, "title": "Mangás"}] if str(cid) == "-100111" else []

    async def _fake_get_client(p, require_authorized=True):
        return _FakeClient()

    monkeypatch.setattr(tg_lib.telegram_manager, "status", _fake_status)
    monkeypatch.setattr(tg_lib.telegram_manager, "list_dialogs", _fake_list_dialogs)
    monkeypatch.setattr(tg_lib.telegram_manager, "list_topics", _fake_list_topics)
    monkeypatch.setattr(tg_lib.telegram_manager, "get_client", _fake_get_client)

    # List sources & preview forum topics
    sources = client.get(f"/api/profiles/{pid}/library/telegram-sources").json()
    assert sources["connected"] is True
    assert len(sources["dialogs"]) == 2
    assert sources["dialogs"][0]["type_label"] == "Supergrupo (com Tópicos)"
    assert sources["dialogs"][1]["type_label"] == "Canal"

    prev = client.get(f"/api/profiles/{pid}/library/telegram-preview?chat_id=-100111").json()
    assert prev["is_forum"] is True
    assert [t["topic_id"] for t in prev["topics"]] == [10, 20]

    # A) Import specific topic (only topic 10 -> Guidorizzi PDF + Apostila Poliedro; ignores mp4, Simulado, .exe, .doc & topic 20)
    j1 = client.post(f"/api/profiles/{pid}/library/telegram-import", json={"chat_id": "-100111", "topic_ids": [10]}).json()
    for _ in range(40):
        st1 = client.get(f"/api/profiles/{pid}/library/telegram-import/{j1['job_id']}").json()
        if st1["status"] != "running":
            break
        time.sleep(0.05)
    assert st1["status"] == "done"
    assert st1["imported_count"] == 2
    assert st1["skipped_filtered"] == 4  # mp4 + Simulado + .exe + .doc

    # B) Import Full Supergroup (topic_ids=[]) -> skips already imported 2 PDFs and imports One Piece EPUB from topic 20!
    j2 = client.post(f"/api/profiles/{pid}/library/telegram-import", json={"chat_id": "-100111", "topic_ids": []}).json()
    for _ in range(40):
        st2 = client.get(f"/api/profiles/{pid}/library/telegram-import/{j2['job_id']}").json()
        if st2["status"] != "running":
            break
        time.sleep(0.05)
    assert st2["status"] == "done"
    assert st2["skipped_existing"] == 2
    assert st2["imported_count"] == 1

    # C) Import Channel (-100222)
    j3 = client.post(f"/api/profiles/{pid}/library/telegram-import", json={"chat_id": "-100222", "topic_ids": []}).json()
    for _ in range(40):
        st3 = client.get(f"/api/profiles/{pid}/library/telegram-import/{j3['job_id']}").json()
        if st3["status"] != "running":
            break
        time.sleep(0.05)
    assert st3["status"] == "done"
    assert st3["imported_count"] == 1

    all_lib = client.get(f"/api/profiles/{pid}/library/books").json()
    assert all_lib["total"] == 4  # Guidorizzi (estudos), Direito (estudos), Poliedro (apostilas), One Piece (leitura)
    assert all_lib["estudos_count"] == 2
    assert all_lib["apostilas_count"] == 1
    assert all_lib["leitura_count"] == 1
    assert all(b["title"].lower().find("simulado") == -1 for b in all_lib["books"])

    # Direct local upload must also reject simulado / .exe / .doc
    sim_pdf = tmp_path / "Simulado_FUVEST_2026.pdf"
    sim_pdf.write_bytes(pdf_bytes)
    assert client.post(f"/api/profiles/{pid}/library/books/local", json={"local_path": str(sim_pdf)}).status_code == 400
    bad_doc = tmp_path / "arquivo.doc"
    bad_doc.write_bytes(b"doc")
    assert client.post(f"/api/profiles/{pid}/library/books/local", json={"local_path": str(bad_doc)}).status_code == 400
    bad_exe = tmp_path / "setup.exe"
    bad_exe.write_bytes(b"exe")
    assert client.post(f"/api/profiles/{pid}/library/books/local", json={"local_path": str(bad_exe)}).status_code == 400


def test_book_covers_pdf_epub_and_lesson_telegram_thumbs(client: TestClient, tmp_path: Path, monkeypatch):
    """Generates and caches real JPEG covers for PDF/EPUB books and real Telegram thumbnails for lessons."""
    import io
    import zipfile
    from types import SimpleNamespace
    from PIL import Image
    from fpdf import FPDF
    from app import library_service, telegram_service

    pid = client.post("/api/profiles", json={"name": "Covers Test", "goal": "ENEM"}).json()["id"]
    monkeypatch.setattr(library_service, "LIBRARY_STORAGE_DIR", tmp_path / "lib")
    monkeypatch.setattr(library_service, "COVERS_BOOKS_DIR", tmp_path / "covers_books")
    monkeypatch.setattr(library_service, "COVERS_LESSONS_DIR", tmp_path / "covers_lessons")

    # 1) PDF book cover (page 1 rendered via pdftoppm)
    pdf_path = tmp_path / "Fisica_Capa.pdf"
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=18)
    pdf.cell(0, 20, "CAPA FISICA")
    pdf.output(str(pdf_path))
    b_pdf = client.post(f"/api/profiles/{pid}/library/books/local", json={"local_path": str(pdf_path)}).json()
    cov_pdf = client.get(f"/api/profiles/{pid}/library/books/{b_pdf['id']}/cover")
    assert cov_pdf.status_code == 200
    assert cov_pdf.headers["content-type"] == "image/jpeg"
    assert cov_pdf.content.startswith(b"\xff\xd8\xff")

    # 2) EPUB book cover (extracted directly from EPUB cover image)
    img_buf = io.BytesIO()
    Image.new("RGB", (200, 300), color=(30, 80, 140)).save(img_buf, format="PNG")
    epub_path = tmp_path / "Capa_Epub.epub"
    with zipfile.ZipFile(epub_path, "w") as zf:
        zf.writestr("META-INF/container.xml", '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        zf.writestr("OEBPS/content.opf", '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Livro Com Capa</dc:title><dc:creator>Autor Teste</dc:creator><meta name="cover" content="cov-img"/></metadata><manifest><item id="cov-img" href="images/cover.png" media-type="image/png"/><item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="c1"/></spine></package>')
        zf.writestr("OEBPS/images/cover.png", img_buf.getvalue())
        zf.writestr("OEBPS/c1.xhtml", "<html><body><h1>Cap 1</h1><p>Texto</p></body></html>")
    b_epub = client.post(f"/api/profiles/{pid}/library/books/local", json={"local_path": str(epub_path)}).json()
    cov_epub = client.get(f"/api/profiles/{pid}/library/books/{b_epub['id']}/cover")
    assert cov_epub.status_code == 200
    assert cov_epub.headers["content-type"] == "image/jpeg"
    assert cov_epub.content.startswith(b"\xff\xd8\xff")

    # 3) Lesson real Telegram thumbnail (downloads lightweight thumb=-1 and caches locally)
    area = client.post(f"/api/profiles/{pid}/areas", json={"name": "Biologia"}).json()
    lesson = client.post(
        f"/api/profiles/{pid}/lessons",
        json={
            "area_id": area["id"],
            "title": "Aula 01 — Citologia",
            "video_source": "telegram",
            "video_chat_id": "-100777",
            "video_message_id": 555,
        },
    ).json()

    tg_thumb_buf = io.BytesIO()
    Image.new("RGB", (320, 180), color=(20, 120, 90)).save(tg_thumb_buf, format="JPEG")
    tg_thumb_bytes = tg_thumb_buf.getvalue()

    class _FakeThumbClient:
        async def get_entity(self, cid):
            return SimpleNamespace(id=int(cid))

        async def get_messages(self, entity, ids=None):
            return SimpleNamespace(id=ids, document=SimpleNamespace(thumbs=[SimpleNamespace(type="m")]), photo=None)

        async def download_media(self, msg, thumb=None, file=None):
            assert thumb == -1
            Path(file).write_bytes(tg_thumb_bytes)
            return file

    async def _fake_st(p):
        return {"connected": True}

    async def _fake_gc(p, require_authorized=True):
        return _FakeThumbClient()

    monkeypatch.setattr(telegram_service.telegram_manager, "status", _fake_st)
    monkeypatch.setattr(telegram_service.telegram_manager, "get_client", _fake_gc)

    th_resp = client.get(f"/api/profiles/{pid}/lessons/{lesson['id']}/thumb")
    assert th_resp.status_code == 200
    assert th_resp.headers["content-type"] == "image/jpeg"
    assert th_resp.content.startswith(b"\xff\xd8\xff")


def test_anki_question_error_rating_and_simulados_four_niches(client: TestClient):
    """Verifies Anki-style rating (Errei/Difícil/Médio/Fácil) on missed questions and 4-niche Simulados (ENEM/Concurso/Vestibular/Militar) with redo & delete."""
    from app import database as db

    p = client.post(
        "/api/profiles",
        json={"name": "Anki & Simulados", "exam_categories": ["enem", "concurso", "vestibular", "militar"]},
    ).json()
    pid = p["id"]
    assert set(p["exam_categories"]) == {"enem", "concurso", "vestibular", "militar"}

    # 1) Create a question, answer it wrong -> enters question_error_reviews, then rate Anki-style
    db.insert_questions_bulk(
        [
            {
                "code": "ANKI-ERR-Q01",
                "exam_name": "ENEM",
                "exam_category": "enem",
                "exam_year": 2025,
                "subject": "Física",
                "topic": "Ondulatória",
                "difficulty": "medio",
                "statement": "Qual a equação fundamental da ondulatória?",
                "options": {"A": "v = λ · f", "B": "F = m · a", "C": "E = m · c²", "D": "P = U · i", "E": "Q = m · c · ΔT"},
                "correct_option": "A",
            }
        ],
        profile_id=pid,
    )
    qid = client.get(f"/api/profiles/{pid}/questions?code=ANKI-ERR-Q01").json()["items"][0]["id"]
    att = client.post(f"/api/profiles/{pid}/questions/{qid}/attempt", json={"selected_option": "B"}).json()
    assert att["is_correct"] is False

    # Rate Difícil -> 24h (+1d)
    r_dif = client.post(f"/api/profiles/{pid}/reviews/question-errors/{qid}/rate", json={"rating": "dificil"}).json()
    assert r_dif["stage"] == "24h"
    assert r_dif["status"] == "pendente"

    # Rate Médio -> 1_semana (+7d)
    r_med = client.post(f"/api/profiles/{pid}/reviews/question-errors/{qid}/rate", json={"rating": "medio"}).json()
    assert r_med["stage"] == "1_semana"

    # Rate Fácil -> 1_mes (+30d), then Fácil again -> concluida (Dominada)
    r_fac1 = client.post(f"/api/profiles/{pid}/reviews/question-errors/{qid}/rate", json={"rating": "facil"}).json()
    assert r_fac1["stage"] == "1_mes"
    assert r_fac1["status"] == "pendente"
    r_fac2 = client.post(f"/api/profiles/{pid}/reviews/question-errors/{qid}/rate", json={"rating": "facil"}).json()
    assert r_fac2["status"] == "concluida"

    # Rate Errei -> resets back to horas (pendente)
    r_err = client.post(f"/api/profiles/{pid}/reviews/question-errors/{qid}/rate", json={"rating": "errei"}).json()
    assert r_err["stage"] == "horas"
    assert r_err["status"] == "pendente"

    # 2) Simulados across all 4 niches (including Concurso), counts_by_category, redo & delete
    s_conc = client.post(
        f"/api/profiles/{pid}/simulados",
        json={
            "title": "Simulado TRF 2026",
            "exam_type": "Concurso — Prova Objetiva (60 q.)",
            "exam_category": "concurso",
            "total_questions": 60,
            "duration_minutes": 240,
        },
    )
    assert s_conc.status_code == 201
    sid = s_conc.json()["id"]

    listed = client.get(f"/api/profiles/{pid}/simulados?category=concurso").json()
    assert listed["all_niches"] == ["enem", "concurso", "vestibular", "militar"]
    assert listed["counts_by_category"]["concurso"] == 1
    assert len(listed["simulados"]) == 1

    # Edit existing simulado (change title, niche, questions, duration)
    upd = client.patch(
        f"/api/profiles/{pid}/simulados/{sid}",
        json={"title": "Simulado TRF 2026 Editado", "exam_category": "vestibular", "total_questions": 90, "duration_minutes": 300},
    )
    assert upd.status_code == 200
    assert upd.json()["title"] == "Simulado TRF 2026 Editado"
    assert upd.json()["exam_category"] == "vestibular"
    assert upd.json()["total_questions"] == 90

    # Start, finish, redo, then delete simulado
    st1 = client.post(f"/api/profiles/{pid}/simulados/{sid}/start", json={"force_new": False}).json()
    st2 = client.post(f"/api/profiles/{pid}/simulados/{sid}/start", json={"force_new": True, "clear_annotations": True}).json()
    assert st2["attempt"]["id"] != st1["attempt"]["id"]
    assert client.delete(f"/api/profiles/{pid}/simulados/{sid}").status_code == 200
    assert client.get(f"/api/profiles/{pid}/simulados?category=vestibular").json()["counts_by_category"]["vestibular"] == 0


def test_shared_library_catalog_sync_on_demand_download_and_owner_release_guard(
    client, tmp_path: Path, monkeypatch
) -> None:
    """Tests GitHub Releases shared library catalog sync, on-demand PDF download/caching, dismiss/restore, and owner-only publish guard."""
    import json
    from app import library_service
    from app import main as app_main

    prof = client.post(
        "/api/profiles",
        json={"name": "Leitor Acervo", "daily_goal_minutes": 90, "target_exam": "ENEM"},
    ).json()
    pid = prof["id"]

    fake_catalog_path = tmp_path / "acervo_biblioteca.json"
    fake_cache_dir = tmp_path / "shared_cache"
    fake_catalog_path.write_text(
        json.dumps(
            {
                "version": 1,
                "repo": "bentonydev/MedInteli",
                "updated_at": "2026-12-24T20:00:00Z",
                "books": [
                    {
                        "catalog_id": "abc123def456",
                        "title": "Tópicos de Física Vol. 1",
                        "author": "Gualter, Newton e Helou",
                        "section": "estudos",
                        "category": "Física",
                        "series_name": "Tópicos de Física",
                        "chapter_number": 1,
                        "chapter_label": "Vol. 1",
                        "file_format": "pdf",
                        "file_size": 1024,
                        "total_pages": 420,
                        "release_tag": "library-acervo-v1",
                        "asset_name": "lib_abc123def456.pdf",
                        "remote_url": "https://github.com/bentonydev/MedInteli/releases/download/library-acervo-v1/lib_abc123def456.pdf",
                        "cover_url": "",
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(library_service, "SHARED_LIBRARY_CATALOG_PATH", fake_catalog_path)
    monkeypatch.setattr(library_service, "SHARED_LIBRARY_CACHE_DIR", fake_cache_dir)

    # 1) Opening Library auto-syncs the shared catalog for any user (cloud mode before first open)
    r_list = client.get(f"/api/profiles/{pid}/library/books")
    assert r_list.status_code == 200
    d_list = r_list.json()
    assert d_list["shared_catalog_count"] == 1
    assert d_list["total"] == 1
    b = d_list["books"][0]
    assert b["catalog_id"] == "abc123def456"
    assert b["is_shared"] is True
    assert b["is_cached_locally"] is False
    bid = b["id"]

    # 2) Opening /file triggers on-demand download from GitHub Release URL and caches locally
    sample_pdf = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"

    def _fake_download(url: str, dest_path: Path, timeout: int = 120, max_bytes: int = 0) -> Path:
        assert "releases/download/library-acervo-v1/lib_abc123def456.pdf" in url
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(sample_pdf)
        return dest_path

    monkeypatch.setattr(library_service, "_download_url_to_file_sync", _fake_download)

    r_file = client.get(f"/api/profiles/{pid}/library/books/{bid}/file")
    assert r_file.status_code == 200
    assert r_file.content.startswith(b"%PDF-1.4")

    # Subsequent listing shows it is now cached locally for offline reading
    r_list2 = client.get(f"/api/profiles/{pid}/library/books").json()
    assert r_list2["books"][0]["is_cached_locally"] is True

    # 3) Deleting a shared book remembers dismissal so it won't reappear until restored
    assert client.delete(f"/api/profiles/{pid}/library/books/{bid}").status_code == 200
    assert client.get(f"/api/profiles/{pid}/library/books").json()["total"] == 0

    r_sync = client.post(f"/api/profiles/{pid}/library/sync-catalog", json={"restore_dismissed": True})
    assert r_sync.status_code == 200
    assert r_sync.json()["synced"] == 1
    assert client.get(f"/api/profiles/{pid}/library/books").json()["total"] == 1

    # 4) Owner-only GitHub Releases publisher endpoints are strictly 403 for non-owners
    monkeypatch.setattr(app_main, "_is_owner_question_admin", lambda: False)
    assert client.get(f"/api/profiles/{pid}/library/books").json()["can_publish_library_releases"] is False
    assert client.get(f"/api/profiles/{pid}/library/releases/status").status_code == 403
    assert client.post(f"/api/profiles/{pid}/library/releases/publish", json={}).status_code == 403

    # 5) Book page annotations (pen, highlighter, inline text) persist under source_kind='library'
    b_restored = client.get(f"/api/profiles/{pid}/library/books").json()["books"][0]
    save_an = client.put(
        f"/api/profiles/{pid}/annotations/library/{b_restored['id']}/1",
        json={
            "strokes": [
                {"type": "highlighter", "color": "#facc15", "size": 18, "alpha": 0.34, "points": [{"x": 0.1, "y": 0.2}, {"x": 0.4, "y": 0.2}]},
                {"type": "text", "color": "#3b82f6", "size": 16, "x": 0.3, "y": 0.5, "text": "Revisar fórmula de Newton"},
            ]
        },
    )
    assert save_an.status_code == 200
    got_an = client.get(f"/api/profiles/{pid}/annotations/library/{b_restored['id']}").json()
    assert len(got_an["pages"]["1"]) == 2
    assert got_an["pages"]["1"][1]["text"] == "Revisar fórmula de Newton"

    # 6) Smart book title/author semantic parsing (handles both Author - Title and Title - Author without swapping!)
    t1, a1 = library_service.parse_title_author_from_filename("24_Nussenzveig - Ótica_ Relatividade_ Física Moderna.pdf")
    assert t1 == "Ótica, Relatividade, Física Moderna"
    assert a1 == "Nussenzveig"
    t2, a2 = library_service.parse_title_author_from_filename("5_Lições de Cálculo - Felipe Guisoli e Prof. Engenheiro.pdf")
    assert t2 == "Lições de Cálculo"
    assert a2 == "Felipe Guisoli e Prof. Engenheiro"
    t3, a3 = library_service.parse_title_author_from_filename("7_Geo. Anali_tica - Charles H. Lehmann (Portugue_s).pdf")
    assert a3 == "Charles H. Lehmann"
    sec3, cat3 = library_service.classify_book_section_and_category(t3, a3, filename="7_Geo. Anali_tica - Charles H. Lehmann (Portugue_s).pdf")
    assert sec3 == "estudos" and cat3 == "Matemática"
    t4, a4 = library_service.parse_title_author_from_filename("Construções Geométricas - Célio Pinto de Almeida.pdf")
    assert t4 == "Construções Geométricas"
    assert a4 == "Célio Pinto de Almeida"


def test_question_bank_accent_insensitive_fts_text_and_option_search(client: TestClient) -> None:
    """Tests fast FTS5 question lookup by accent-insensitive statement snippet, alternative text, and pasted punctuation."""
    prof = client.post(
        "/api/profiles",
        json={"name": "Buscador Texto", "daily_goal_minutes": 60, "target_exam": "FUVEST"},
    ).json()
    pid = prof["id"]

    db.insert_questions_bulk(
        [
            {
                "code": "FTS-DEMO-01",
                "exam_name": "FUVEST",
                "exam_year": 2026,
                "exam_category": "vestibular",
                "difficulty": "facil",
                "subject": "Filosofia",
                "topic": "História da Filosofia",
                "statement": "Aristóteles produziu aquela que é considerada a primeira classificação dos organismos vivos. A Escola Filogenética (cladística) analisa características compartilhadas.",
                "options": {
                    "A": "Busca ancestrais comuns por cladística.",
                    "B": "Desconsidera convergência adaptativa entre linhagens.",
                    "C": "Abandona princípios biológicos.",
                    "D": "Propõe evolução linear.",
                    "E": "Exclui parentesco.",
                },
                "correct_option": "A",
            }
        ]
    )

    # 1) Search WITHOUT accents & with non-adjacent words
    r1 = client.get(f"/api/profiles/{pid}/questions?search=aristoteles+cladistica").json()
    assert r1["total"] == 1
    assert r1["items"][0]["code"] == "FTS-DEMO-01"

    # 2) Search text inside an ALTERNATIVE (options_json) without accents
    r2 = client.get(f"/api/profiles/{pid}/questions?search=convergencia+adaptativa").json()
    assert r2["total"] == 1
    assert r2["items"][0]["code"] == "FTS-DEMO-01"

    # 3) Search pasted snippet with parentheses/punctuation
    r3 = client.get(f"/api/profiles/{pid}/questions", params={"search": "Escola Filogenética (cladística) analisa"}).json()
    assert r3["total"] == 1
    assert r3["items"][0]["code"] == "FTS-DEMO-01"


def test_question_bank_unicode_accented_topic_filters_and_taxonomy_canonicalization(client: TestClient) -> None:
    """Ensures uppercase-accented Portuguese topics/subtopics (e.g. Álgebra e Funções, Óptica Geométrica) never return 0."""
    from app import questions_bank as qb

    prof = client.post(
        "/api/profiles",
        json={"name": "Filtro Taxonomia", "daily_goal_minutes": 60, "target_exam": "ENEM"},
    ).json()
    pid = prof["id"]

    db.insert_questions_bulk(
        [
            {
                "code": "UNI-PAPG-01",
                "exam_name": "ENEM",
                "exam_year": 2025,
                "exam_category": "enem",
                "difficulty": "medio",
                "subject": "Matemática",
                "topic": "Álgebra e Funções",
                "subtopic": "Progressões (PA e PG)",
                "statement": "Em uma progressão aritmética (PA) de razão 3 e primeiro termo 2, qual é o décimo termo?",
                "options": {"A": "26", "B": "29", "C": "30", "D": "32", "E": "35"},
                "correct_option": "B",
            },
            {
                "code": "UNI-OPT-01",
                "exam_name": "FUVEST",
                "exam_year": 2025,
                "exam_category": "vestibular",
                "difficulty": "facil",
                "subject": "Física",
                "topic": "Ondulatória e Óptica",
                "subtopic": "Óptica Geométrica",
                "statement": "Um raio luminoso incide sobre um espelho plano formando ângulo de 30 graus com a normal.",
                "options": {"A": "15°", "B": "30°", "C": "45°", "D": "60°", "E": "90°"},
                "correct_option": "B",
            },
        ]
    )

    # 1) Uppercase accented topic + subtopic via real HTTP query string (Álgebra -> 'Á')
    r_papg = client.get(
        f"/api/profiles/{pid}/questions",
        params={"subject": "Matemática", "topics": "Álgebra e Funções::Progressões (PA e PG)"},
    ).json()
    assert r_papg["total"] >= 1
    assert any(q["code"] == "UNI-PAPG-01" for q in r_papg["items"])

    # 2) Topic-only uppercase accented filter (Álgebra e Funções)
    r_alg = client.get(
        f"/api/profiles/{pid}/questions",
        params={"subject": "Matemática", "topics": "Álgebra e Funções"},
    ).json()
    assert r_alg["total"] >= 1
    assert any(q["code"] == "UNI-PAPG-01" for q in r_alg["items"])

    # 3) Uppercase accented subtopic (Óptica Geométrica -> 'Ó')
    r_opt = client.get(
        f"/api/profiles/{pid}/questions",
        params={"subject": "Física", "topics": "Ondulatória e Óptica::Óptica Geométrica"},
    ).json()
    assert r_opt["total"] >= 1
    assert any(q["code"] == "UNI-OPT-01" for q in r_opt["items"])

    # 4) Canonical taxonomy normalizer prevents fragmented micro-topics
    assert qb.canonicalize_topic_subtopic(
        "Matemática", "Sequências", "Progressão Aritmética (PA)", "Calcule a soma dos 20 termos de uma PA"
    ) == ("Álgebra e Funções", "Progressões (PA e PG)")
    assert qb.canonicalize_topic_subtopic(
        "Matemática", "Aritmética", "Conjuntos Numéricos", "Interseção de conjuntos A e B"
    ) == ("Aritmética e Matemática Básica", "Divisibilidade e Conjuntos")
    assert qb.canonicalize_topic_subtopic(
        "Química", "Fisico-Química", "Estequiometria", "Massa molar e cálculo estequiométrico"
    ) == ("Físico-Química", "Estequiometria e Mol")
    assert qb.canonicalize_topic_subtopic(
        "Química", "Átomo", "Modelos Atômicos", "Distribuição eletrônica no átomo de carbono"
    ) == ("Química Geral e Inorgânica", "Atomística e Tabela Periódica")


def test_pdf_formatting_embedded_options_extraction_edition_cleanup_and_placeholder_strip(client: TestClient) -> None:
    """Verifies clean editorial PDF export: extracts embedded options, cleans slugs/headers, hides 'Alternativa A' placeholders."""
    from app import questions_bank as qb

    # 1) Embedded options (including 2-col scrambled a,c,b,d) + ordinal header + tall bracket orphan
    raw_ime = "10ª QUESTÃO\nConsidere as matrizes reais.\n⎛\n⎞\nA = 1 0\n⎠,\nA soma é:\n(A) −4\n(B) −1\n(C) 1"
    clean_stmt = db.sanitize_question_text(raw_ime)
    assert "10ª QUESTÃO" not in clean_stmt
    assert ")," not in clean_stmt
    stmt_out, opts_out = db._extract_embedded_options(
        clean_stmt,
        {"A": "Alternativa A", "B": "Alternativa B", "C": "Alternativa C", "D": "Alternativa D", "E": "Alternativa E"},
    )
    assert "(A)" not in stmt_out
    assert opts_out == {"A": "−4", "B": "−1", "C": "1"}

    # 2) Scrambled 2-column AFA options get reordered A, B, C, D cleanly
    afa_stmt = "Qual o rendimento da máquina térmica ideal abaixo?\na) 0,25\nc) 0,60\nb) 0,40\nd) 0,75"
    afa_clean, afa_opts = db._extract_embedded_options(
        afa_stmt,
        {"A": "Alternativa A", "B": "Alternativa B", "C": "Alternativa C", "D": "Alternativa D", "E": "Alternativa E"},
    )
    assert afa_opts == {"A": "0,25", "B": "0,40", "C": "0,60", "D": "0,75"}
    assert "0,25" not in afa_clean

    # 3) Human-readable edition label cleanup
    assert db.format_exam_edition("prova1fase2025objetiva") == "1ª Fase"
    assert db.format_exam_edition("f2") == "2ª Fase"
    assert db.format_exam_edition("banco de questoes") == ""

    # 4) PDF generation with figure-only placeholder options never outputs "Alternativa A"
    pdf_bytes = qb.generate_questions_pdf_bytes(
        "Lista Editorial IME/AFA",
        [
            {
                "id": 1,
                "code": "IME-2025-Q010",
                "exam_name": "IME",
                "exam_year": 2025,
                "exam_edition": "prova1fase2025objetiva",
                "difficulty": "facil",
                "subject": "Matemática",
                "statement": raw_ime,
                "options": {"A": "Alternativa A", "B": "Alternativa B", "C": "Alternativa C", "D": "Alternativa D", "E": "Alternativa E"},
                "correct_option": "A",
                "detailed_solution": "Calculando os determinantes em PA obtemos soma −4.",
            },
            {
                "id": 2,
                "code": "AFA-2026-Q051",
                "exam_name": "AFA",
                "exam_year": 2026,
                "exam_edition": "prova",
                "difficulty": "medio",
                "subject": "Física",
                "statement": "Dentre as figuras abaixo, assinale a correta para o equilíbrio da barra.",
                "options": {"A": "Alternativa A", "B": "Alternativa B", "C": "Alternativa C", "D": "Alternativa D", "E": "Alternativa E"},
                "correct_option": "B",
                "detailed_solution": "Equilíbrio estático pela soma de torques.",
            },
        ],
        include_answers=True,
    )
    assert pdf_bytes.startswith(b"%PDF")
    assert len(pdf_bytes) > 2000


def test_question_image_serving_and_pdf_image_embedding(client: TestClient, tmp_path: Path, monkeypatch) -> None:
    """Verifies local question image serving (/api/question-images/local/...) and embedding images inside exported PDFs."""
    from PIL import Image as _PILImage
    from app import questions_bank as qb

    img_dir = tmp_path / "q_imgs"
    img_dir.mkdir(parents=True, exist_ok=True)
    demo_img = img_dir / "DEMO-GRAPH-01.webp"
    _PILImage.new("RGB", (240, 120), color=(240, 245, 255)).save(demo_img, format="WEBP")
    monkeypatch.setattr(qb, "QUESTION_IMAGES_ASSETS_DIR", img_dir)

    resp = client.get("/api/question-images/local/DEMO-GRAPH-01.webp")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/webp"
    assert len(resp.content) > 40

    # Path traversal / invalid source rejected
    assert client.get("/api/question-images/local/../../etc/passwd").status_code == 404
    assert client.get("/api/question-images/invalid/foo.png").status_code == 404

    # Exported PDF cleanly embeds the question image without error
    pdf_bytes = qb.generate_questions_pdf_bytes(
        "Lista com Gráfico",
        [
            {
                "id": 99,
                "code": "DEMO-GRAPH-01",
                "exam_name": "ENEM",
                "exam_year": 2026,
                "difficulty": "facil",
                "subject": "Linguagens e Interpretação",
                "statement": "Analise o infográfico abaixo sobre a Lei Rouanet.",
                "image_url": "/api/question-images/local/DEMO-GRAPH-01.webp",
                "options": {"A": "Opção A", "B": "Opção B", "C": "Opção C", "D": "Opção D", "E": "Opção E"},
                "correct_option": "E",
                "detailed_solution": "O infográfico evidencia o impacto positivo.",
            }
        ],
        include_answers=True,
    )
    assert pdf_bytes.startswith(b"%PDF")
    assert len(pdf_bytes) > 3000


def test_library_brand_collection_grouping_and_junk_pdfinfo_rejection() -> None:
    """Ensures Poliedro, Lições (Universo Narrado), RevisaVest group into unified collections and junk pdfinfo titles are rejected."""
    from app import library_service as ls

    # 1) Reject software/field-leak titles from pdfinfo
    assert ls._is_junk_pdf_meta("Author: Adobe InDesign 15.0 (Macintosh)") is True
    assert ls._is_junk_pdf_meta("Creator: wkhtmltopdf 0.12.6") is True
    assert ls._is_junk_pdf_meta("Subject:") is True

    # 2) Green helmet Universo Narrado — Lições de Física
    ov_lf = ls.detect_brand_collection(
        title="10. Geradores e Receptores",
        filename="730_10. Geradores e Receptores.pdf",
        cover_text="COD: LF-23EL10-3  Geradores e Receptores",
    )
    assert ov_lf["series_name"] == "Lições de Física — Universo Narrado"
    assert ov_lf["category"] == "Física"
    assert ov_lf["author"] == "Universo Narrado"
    assert ov_lf["chapter_number"] == 10.0

    # 3) Universo Narrado — Lições de Matemática
    ov_lm = ls.detect_brand_collection(
        title="Teoria de Conjuntos",
        filename="640_Teoria de Conjuntos.pdf",
        cover_text="COD: LM-23CNJ01-3  Teoria de Conjuntos",
    )
    assert ov_lm["series_name"] == "Lições de Matemática — Universo Narrado"
    assert ov_lm["category"] == "Matemática"

    # 4) Coleção Poliedro (both classic Nelson D'Ávila address AND Octa/PV InDesign volumes)
    ov_p1 = ls.detect_brand_collection(
        title="Matemática - Livro 1",
        filename="356_Matemática - Livro 1.pdf",
        cover_text="MAT PRÉ-VESTIBULAR MATEMÁTICA 1 Avenida Dr Nelson D'Ávila, 811 Jardim São Dimas",
        category="Matemática",
    )
    ov_p2 = ls.detect_brand_collection(
        title="Física III",
        filename="374_Física III.pdf",
        cover_text="stockphoto mania/Shutterstock.com FRENTE 1 CAPÍTULO 9 Força de atrito",
        category="Física",
    )
    assert ov_p1["series_name"] == "Coleção Poliedro"
    assert ov_p2["series_name"] == "Coleção Poliedro"
    assert ov_p2["author"] == "Sistema Poliedro"

    # 5) RevisaVest
    ov_rv = ls.detect_brand_collection(
        title="Revisavest - Resumos - Biologia",
        filename="87_Revisavest - Resumos - Biologia.pdf",
        cover_text="RevisaVest Resumos Biologia",
        category="Biologia",
    )
    assert ov_rv["series_name"] == "RevisaVest"
    assert ov_rv["author"] == "RevisaVest"


def test_repair_merged_option_e_inside_d_preserves_four_option_exams_and_symbols() -> None:
    """Splits option E accidentally glued onto D without corrupting A-D exams or physics/math symbols like (e) = ..."""
    # 1) Glued (E), ( E), and compact e)7 are cleanly separated into D and E
    r1 = db.repair_merged_options({"A": "I", "B": "II", "C": "III", "D": "I e II (E) I e III"})
    assert r1 == {"A": "I", "B": "II", "C": "III", "D": "I e II", "E": "I e III"}

    r2 = db.repair_merged_options({"A": "1", "B": "2", "C": "3", "D": "5 e)7"})
    assert r2 == {"A": "1", "B": "2", "C": "3", "D": "5", "E": "7"}

    r3 = db.repair_merged_options(
        {"A": "Old", "B": "Cheap", "C": "Slow", "D": "Fashionable and new. ( E) Clever but possibly dishonest."}
    )
    assert r3["D"] == "Fashionable and new."
    assert r3["E"] == "Clever but possibly dishonest."

    # 2) Embedded line "d) 42°  e) 72°" inside statement extracts both D and E cleanly
    stmt_glued = "Qual o ângulo formado pelos ponteiros?\na) 21°\nb) 30°\nc) 36°\nd) 42°  e) 72°"
    s_out, o_out = db._extract_embedded_options(
        stmt_glued,
        {"A": "Alternativa A", "B": "Alternativa B", "C": "Alternativa C", "D": "Alternativa D", "E": "Alternativa E"},
    )
    assert o_out == {"A": "21°", "B": "30°", "C": "36°", "D": "42°", "E": "72°"}
    assert "42°" not in s_out

    # 3) Genuine 4-option (A-D) question stays A-D (no fake E created)
    r4 = db.repair_merged_options({"A": "0,25", "B": "0,40", "C": "0,60", "D": "0,75"})
    assert list(r4.keys()) == ["A", "B", "C", "D"]

    # 4) Scientific symbols "(e) = ..." and "energia elétrica (E) é ..." are NOT falsely split
    r5 = db.repair_merged_options({"A": "1", "B": "2", "C": "3", "D": "carga elementar (e) = 1,6 x 10^-19 C"})
    assert list(r5.keys()) == ["A", "B", "C", "D"]
    r6 = db.repair_merged_options(
        {"A": "a", "B": "b", "C": "c", "D": "O consumo de energia elétrica (E) é inversamente proporcional à corrente."}
    )
    assert list(r6.keys()) == ["A", "B", "C", "D"]












