"""End-to-end verification tests for Estudo Local."""

from __future__ import annotations

import os
import socket
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import agent_service, database as db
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
    assert "MedInteli" in html.text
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
