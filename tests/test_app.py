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
    db_file = tmp_path / "test_estudos.db"
    monkeypatch.setenv("DB_PATH", str(db_file))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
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
    assert set(tracks["tracks"].keys()) == {"enem", "vestibular", "militar"}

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
                "version": "2.2.0",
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
    assert data["latest_version"] == "2.2.0"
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
