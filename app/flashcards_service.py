"""Flashcards generator from lesson PDF/DOCX/PPTX materials and lesson notes (Gemini + offline fallback)."""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from app import database as db
from app import material_renderer
from app.telegram_service import telegram_manager

try:
    from google import genai

    GENAI_AVAILABLE = True
except ImportError:  # pragma: no cover
    GENAI_AVAILABLE = False
    genai = None  # type: ignore[assignment]


def _extract_pdf_text(raw: bytes, max_pages: int = 20) -> str:
    """Extracts text from up to max_pages of a PDF using pdftotext (low RAM)."""
    pdftotext_bin = shutil.which("pdftotext")
    if not pdftotext_bin:
        return ""
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=True) as tmp:
        tmp.write(raw)
        tmp.flush()
        proc = subprocess.run(
            [pdftotext_bin, "-f", "1", "-l", str(max_pages), tmp.name, "-"],
            capture_output=True,
            timeout=25,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout:
            return proc.stdout.decode("utf-8", errors="ignore")
    return ""


def _extract_docx_text(raw: bytes) -> str:
    try:
        from docx import Document

        doc = Document(io.BytesIO(raw))
        parts = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
        for table in doc.tables[:8]:
            for row in table.rows[:25]:
                cells = [c.text.strip() for c in row.cells if c.text and c.text.strip()]
                if cells:
                    parts.append(" | ".join(cells))
        return "\n".join(parts)
    except Exception:
        return ""


def _extract_pptx_text(raw: bytes) -> str:
    try:
        from pptx import Presentation

        prs = Presentation(io.BytesIO(raw))
        parts: list[str] = []
        for idx, slide in enumerate(prs.slides, start=1):
            lines: list[str] = []
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False):
                    txt = shape.text_frame.text.strip()
                    if txt:
                        lines.append(txt)
            if lines:
                parts.append(f"Slide {idx}: " + " — ".join(lines))
        return "\n".join(parts)
    except Exception:
        return ""


def _extract_bytes_text(raw: bytes, filename: str, mime_type: str = "") -> str:
    ext = Path(filename or "").suffix.lower()
    mime = (mime_type or "").lower()
    if raw[:4] == b"%PDF" or ext == ".pdf" or "pdf" in mime:
        return _extract_pdf_text(raw)
    if ext == ".docx" or "wordprocessingml" in mime:
        return _extract_docx_text(raw)
    if ext == ".pptx" or "presentationml" in mime:
        return _extract_pptx_text(raw)
    if ext in {".txt", ".md", ".csv", ".log"} or mime.startswith("text/"):
        return raw.decode("utf-8", errors="ignore")
    return ""


async def extract_lesson_material_text(
    profile_id: int, lesson: dict[str, Any], prefer_source: str = "auto", max_chars: int = 16000
) -> tuple[str, str, str]:
    """
    Extracts readable text from a lesson's attached PDF/DOCX/PPTX/TXT (local, Telegram, or URL)
    when prefer_source is 'auto' or 'pdf'.
    Returns (material_text, source_type, source_label).
    """
    pdf_source = (lesson.get("pdf_source") or "").strip().lower()
    filename = lesson.get("pdf_title") or lesson.get("pdf_path") or "material.pdf"
    mime = lesson.get("pdf_mime") or ""

    if prefer_source == "aula" or not pdf_source:
        return "", "aula", lesson.get("title") or "Aula"

    raw: bytes | None = None
    try:
        if pdf_source == "local":
            p = Path(lesson.get("pdf_path", "").strip()).expanduser()
            if p.is_file() and p.stat().st_size <= 25 * 1024 * 1024:
                raw = p.read_bytes()
        elif pdf_source == "telegram":
            chat_id = lesson.get("pdf_chat_id", "")
            msg_id = lesson.get("pdf_message_id")
            if chat_id and msg_id:
                cache_key = f"tg-raw:{profile_id}:{chat_id}:{msg_id}"
                raw = material_renderer.get_cached_bytes(cache_key)
                if raw is None:
                    raw, dl_mime = await telegram_manager.download_message_bytes(
                        profile_id, str(chat_id), int(msg_id), max_bytes=20 * 1024 * 1024
                    )
                    mime = mime or dl_mime
                    if len(raw) <= material_renderer.MAX_SINGLE_CACHE_ITEM_BYTES:
                        material_renderer.put_cached_bytes(cache_key, raw)
    except Exception:
        raw = None

    if not raw:
        return "", "aula", lesson.get("title") or "Aula"

    extracted = _extract_bytes_text(raw, filename, mime)
    cleaned = re.sub(r"[ \t]+", " ", extracted)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    if len(cleaned) < 40:
        return "", "aula", lesson.get("title") or "Aula"
    return cleaned[:max_chars], "pdf", Path(filename).name


def _parse_json_cards(raw_text: str) -> list[dict[str, str]]:
    if not raw_text:
        return []
    text = raw_text.strip()
    # Strip markdown code fences if present
    fence = re.search(r"```(?:json)?\s*(\[[\s\S]*?\])\s*```", text, flags=re.I)
    if fence:
        text = fence.group(1)
    else:
        arr = re.search(r"\[[\s\S]*\]", text)
        if arr:
            text = arr.group(0)
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    cards: list[dict[str, str]] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        front = str(item.get("front") or item.get("frente") or item.get("pergunta") or "").strip()
        back = str(item.get("back") or item.get("verso") or item.get("resposta") or "").strip()
        hint = str(item.get("hint") or item.get("dica") or "").strip()
        if front and back:
            cards.append({"front": front[:380], "back": back[:700], "hint": hint[:180]})
    return cards


def _generate_cards_with_gemini_sync(
    api_key: str,
    model: str,
    profile: dict[str, Any],
    lesson: dict[str, Any],
    material_text: str,
    extra_notes: str,
    count: int,
    source_label: str,
) -> list[dict[str, str]]:
    client = genai.Client(api_key=api_key)
    tracks = ", ".join(profile.get("exam_categories") or [profile.get("exam_category") or "enem"]).upper()
    segment = profile.get("target_segment") or "aprovação"

    context_parts = [
        f"Curso: {lesson.get('course_name') or lesson.get('area_name') or ''}",
        f"Aula: {lesson.get('title') or ''}",
    ]
    if lesson.get("description"):
        context_parts.append(f"Descrição da aula: {lesson['description']}")
    if lesson.get("notes"):
        context_parts.append(f"Anotações do estudante: {lesson['notes']}")
    if extra_notes:
        context_parts.append(f"Foco pedido pelo estudante: {extra_notes}")
    if material_text:
        context_parts.append(f"Conteúdo extraído do material ({source_label}):\n{material_text[:12000]}")

    prompt = (
        f"Crie exatamente {count} flashcards de revisão ativa (alta retenção) em português do Brasil "
        f"para um estudante focado em {tracks} ({segment}).\n"
        "Regras:\n"
        "- Cada flashcard deve testar UM conceito, fórmula, regra, pegadinha de prova ou relação de causa/efeito.\n"
        "- 'front': pergunta curta, objetiva e desafiadora (sem entregar a resposta).\n"
        "- 'back': resposta direta, completa e didática (até 3 frases).\n"
        "- 'hint': dica curta ou palavra-chave de gatilho mental (opcional).\n"
        "- Responda SOMENTE com um array JSON válido no formato: "
        '[{"front": "...", "back": "...", "hint": "..."}].\n\n'
        + "\n\n".join(context_parts)
    )

    interaction = client.interactions.create(
        model=model,
        input=prompt,
        generation_config={"temperature": 0.4, "max_output_tokens": 2200},
    )
    texts = [
        getattr(out, "text", "")
        for out in (getattr(interaction, "outputs", None) or [])
        if getattr(out, "type", None) == "text" and getattr(out, "text", "")
    ]
    return _parse_json_cards("\n".join(texts))


def _generate_cards_offline(
    lesson: dict[str, Any],
    material_text: str,
    extra_notes: str,
    count: int,
    source_label: str,
) -> list[dict[str, str]]:
    """Heuristic local flashcard extractor from PDF/DOCX/PPTX text and lesson notes (works without API key)."""
    cards: list[dict[str, str]] = []
    seen_fronts: set[str] = set()

    def _add(front: str, back: str, hint: str = "") -> None:
        f = re.sub(r"\s+", " ", front).strip()
        b = re.sub(r"\s+", " ", back).strip()
        if len(f) < 8 or len(b) < 12:
            return
        key = db._normalize_text(f)
        if key in seen_fronts:
            return
        seen_fronts.add(key)
        cards.append({"front": f[:360], "back": b[:650], "hint": hint[:160]})

    combined_source = "\n".join(
        part
        for part in [extra_notes, lesson.get("notes") or "", material_text, lesson.get("description") or ""]
        if part and part.strip()
    )

    lines = [ln.strip() for ln in combined_source.splitlines() if ln.strip()]

    # Pass 1: Explicit "Termo: definição" or "Termo - definição" lines
    for ln in lines:
        if len(cards) >= count:
            break
        cleaned_ln = re.sub(r"^[\-\*•\d.)]+\s*", "", ln)
        m = re.match(r"^([^:–—]{4,65})\s*(?::|—|–)\s*(.{20,420})$", cleaned_ln)
        if m:
            term = m.group(1).strip()
            definition = m.group(2).strip()
            if not re.match(r"^(obs|nota|fonte|pagina|pág|http|aula|slide)\b", term, flags=re.I):
                _add(
                    f"O que é / como funciona: {term}?",
                    definition,
                    f"Fonte: {source_label}",
                )

    # Pass 2: Headings followed by explanatory body paragraphs
    if len(cards) < count and material_text:
        blocks = [b.strip() for b in re.split(r"\n\s*\n", material_text) if len(b.strip()) >= 45]
        for idx, blk in enumerate(blocks):
            if len(cards) >= count:
                break
            sublines = [s.strip() for s in blk.splitlines() if s.strip()]
            if len(sublines) >= 2 and 6 <= len(sublines[0]) <= 80:
                heading = re.sub(r"^[#\d.\-\*•\s]+", "", sublines[0]).strip(" :")
                body = " ".join(sublines[1:])
                if len(heading) >= 6 and len(body) >= 35:
                    _add(
                        f"Quais são os pontos principais sobre \"{heading}\"?",
                        body[:520],
                        f"Seção de {source_label}",
                    )
                    continue
            # Standalone dense concept sentence
            sentences = re.split(r"(?<=[.!?])\s+", blk)
            if sentences and len(sentences[0]) >= 35:
                topic_hint = lesson.get("title") or source_label
                _add(
                    f"Resumo ativo #{idx + 1} ({topic_hint}): explique o conceito-chave abaixo em suas palavras.",
                    " ".join(sentences[:2])[:520],
                    f"Trecho de {source_label}",
                )

    # Pass 3: Ensure at least 3 useful recall cards based on the lesson itself if material had no extractable text
    title = lesson.get("title") or "esta aula"
    course = lesson.get("course_name") or lesson.get("area_name") or "Curso"
    if len(cards) < min(count, 3):
        _add(
            f"Qual é o conceito central apresentado em \"{title}\" ({course})?",
            (lesson.get("description") or lesson.get("notes") or f"Revise os pontos-chave e exemplos trabalhados em {title}."),
            "Recall ativo da aula",
        )
        _add(
            f"Qual erro mais comum ou pegadinha de prova relacionada a \"{title}\"?",
            "Identifique o detalhe que costuma gerar confusão nessa matéria e anote aqui após revisar suas questões.",
            "Prevenção de erro em prova",
        )
        _add(
            f"Como aplicar o conteúdo de \"{title}\" na resolução de uma questão típica da sua prova?",
            "Descreva o passo a passo de resolução (fórmula, critério de análise ou estrutura de resposta).",
            "Aplicação prática",
        )

    return cards[:count]


async def generate_flashcards_for_lesson(
    profile_id: int,
    lesson_id: int,
    count: int = 8,
    focus_notes: str = "",
    prefer_source: str = "auto",
) -> dict[str, Any]:
    profile = db.get_profile(profile_id, include_secrets=True)
    if not profile:
        raise ValueError("Perfil não encontrado.")
    lesson = db.get_lesson(profile_id, lesson_id)
    if not lesson:
        raise ValueError("Aula não encontrada.")

    count = max(2, min(15, int(count or 8)))
    material_text, source_type, source_label = await extract_lesson_material_text(
        profile_id, lesson, prefer_source=prefer_source
    )

    api_key = (profile.get("gemini_api_key") or os.getenv("GEMINI_API_KEY") or "").strip()
    model = profile.get("gemini_model") or os.getenv("GEMINI_MODEL", "gemini-4-hydrogen")

    generated: list[dict[str, str]] = []
    used_ai = False
    ai_warning = ""

    if GENAI_AVAILABLE and api_key:
        try:
            generated = await asyncio.to_thread(
                _generate_cards_with_gemini_sync,
                api_key,
                model,
                profile,
                lesson,
                material_text,
                focus_notes,
                count,
                source_label,
            )
            if generated:
                used_ai = True
        except Exception as exc:
            ai_warning = str(exc)

    if not generated:
        generated = _generate_cards_offline(
            lesson=lesson,
            material_text=material_text,
            extra_notes=focus_notes,
            count=count,
            source_label=source_label,
        )

    payload_items = [
        {
            "course_id": lesson["area_id"],
            "lesson_id": lesson["id"],
            "front": c["front"],
            "back": c["back"],
            "hint": c.get("hint", ""),
            "card_type": c.get("card_type", "qa"),
            "source_type": source_type,
            "source_label": source_label,
        }
        for c in generated
    ]
    saved = db.create_flashcards_bulk(profile_id, payload_items)

    return {
        "created_count": len(saved),
        "used_ai": used_ai,
        "source_type": source_type,
        "source_label": source_label,
        "extracted_chars": len(material_text),
        "ai_warning": ai_warning,
        "flashcards": saved,
    }


def _build_offline_gap_flashcards(
    gaps_comment: str,
    topic_label: str,
    count: int = 8,
) -> list[dict[str, str]]:
    """
    Creates high-retention atomic flashcards directly from the student's post-lesson gap comment
    WITHOUT needing AI (active recall, 1 idea per card, Cloze {{...}} support, confusion/error cards).
    """
    cards: list[dict[str, str]] = []
    seen: set[str] = set()

    def _push(front: str, back: str, hint: str = "", card_type: str = "qa") -> None:
        f = re.sub(r"\s+", " ", front).strip()
        b = re.sub(r"\s+", " ", back).strip()
        if not f or not b:
            return
        k = db._normalize_text(f)[:90]
        if k in seen:
            return
        seen.add(k)
        cards.append({"front": f[:360], "back": b[:480], "hint": hint[:180], "card_type": card_type})

    raw_lines = [ln.strip() for ln in re.split(r"[\n;]+", gaps_comment or "") if ln.strip()]
    for ln in raw_lines:
        if len(cards) >= count:
            break
        cleaned = re.sub(r"^[\-\*•\d.)]+\s*", "", ln).strip()
        if len(cleaned) < 6:
            continue

        # 1) Explicit Cloze syntax: "A força resultante é {{F = m · a}}"
        cloze_matches = re.findall(r"\{\{(.+?)\}\}", cleaned)
        if cloze_matches:
            masked = re.sub(r"\{\{(.+?)\}\}", "[...]", cleaned)
            answer_str = " / ".join(m.strip() for m in cloze_matches)
            _push(
                f"Complete a lacuna: {masked}",
                f"{answer_str}\n\nFrase completa: {re.sub(r'\{\{(.+?)\}\}', r'\1', cleaned)}",
                f"Lacuna pós-aula • {topic_label}",
                card_type="cloze",
            )
            continue

        # 2) Explicit "Termo: definição" or "Pergunta? Resposta"
        m_q = re.match(r"^(.{6,160}\?)\s+(.{4,360})$", cleaned)
        if m_q:
            _push(m_q.group(1), m_q.group(2), f"Dúvida pós-aula • {topic_label}", card_type="qa")
            continue

        m_colon = re.match(r"^([^:–—=]{3,70})\s*(?::|—|–|->|=>)\s*(.{4,360})$", cleaned)
        if m_colon:
            lhs, rhs = m_colon.group(1).strip(), m_colon.group(2).strip()
            _push(
                f"Explique com objetividade ({topic_label}): {lhs}?",
                rhs,
                "1 ideia por cartão • Recall ativo",
                card_type="qa",
            )
            continue

        # 3) Confusion / comparison pattern: "confundo X com Y" / "diferença entre X e Y"
        m_conf = re.search(
            r"(?:confund[oi]|mistur[oi]|diferen[cç]a entre|troco)\s+(.{2,60}?)\s+(?:com|e|vs\.?|versus)\s+(.{2,60}?)(?:[.!?]|$)",
            cleaned,
            flags=re.I,
        )
        if m_conf:
            x_term = m_conf.group(1).strip(" ,.")
            y_term = m_conf.group(2).strip(" ,.")
            _push(
                f"Qual é a diferença essencial entre \"{x_term}\" e \"{y_term}\" ({topic_label})?",
                f"Diferencie critério por critério: o que define {x_term} e o que separa de {y_term}. (Lacuna anotada: {cleaned})",
                "Armadilha comum • Compare lado a lado",
                card_type="error",
            )
            continue

        # 4) Formula pattern: "F = m * a" or "esqueci a fórmula de ..."
        m_form = re.search(r"(?:f[oó]rmula|equa[cç][aã]o)\s+(?:de|da|do|para)\s+(.{3,80})", cleaned, flags=re.I)
        if m_form:
            subj = m_form.group(1).strip(" .?!")
            _push(
                f"Qual é a fórmula de {subj} e o significado de cada grandeza?",
                f"Escreva a equação de {subj}, suas unidades no SI e em qual condição ela se aplica. (Sua nota: {cleaned})",
                f"Fórmula-chave • {topic_label}",
                card_type="cloze",
            )
            continue

        # 5) Explicit difficulty / gap statement: "não entendi ...", "travei em ...", "esqueci ...", "tenho dificuldade em ..."
        m_gap = re.match(
            r"^(?:n[aã]o\s+entendi|travei\s+em|esqueci|tenho\s+dificuldade\s+(?:em|com|na|no)|d[uú]vida\s+(?:em|sobre|na|no)|preciso\s+revisar)\s+(.{4,200})$",
            cleaned,
            flags=re.I,
        )
        if m_gap:
            gap_core = m_gap.group(1).strip(" .?!")
            _push(
                f"Lacuna pós-aula ({topic_label}): como funciona \"{gap_core}\" sem olhar o material?",
                f"Explique \"{gap_core}\" em 2 frases simples com um exemplo prático. Dica: revise o trecho da aula e atualize este verso com sua síntese definitiva.",
                "Tente responder em voz alta antes de virar",
                card_type="error",
            )
            continue

        # 6) General gap sentence -> convert to direct active-recall question or Cloze
        if cleaned.endswith("?"):
            _push(
                cleaned,
                f"Responda em suas próprias palavras com base na aula \"{topic_label}\" e confirme no material.",
                "Pergunta ativa criada por você",
                card_type="qa",
            )
        else:
            words = cleaned.split()
            if len(words) >= 6:
                # Hide the most informative tail segment as a Cloze gap
                cut = max(3, int(len(words) * 0.58))
                hidden = " ".join(words[cut:])
                masked = " ".join(words[:cut]) + " [...]"
                _push(
                    f"Complete ({topic_label}): {masked}",
                    f"{hidden}\n\nCompleto: {cleaned}",
                    "Complete mentalmente antes de revelar",
                    card_type="cloze",
                )
            else:
                _push(
                    f"O que você precisa lembrar sobre \"{cleaned}\" ({topic_label})?",
                    f"Sintetize o ponto central de \"{cleaned}\" em 1 ideia clara e objetiva.",
                    "Atomicidade • 1 conceito por cartão",
                    card_type="qa",
                )

    return cards[:count]


async def generate_flashcards_from_gaps(
    profile_id: int,
    gaps_comment: str,
    lesson_id: int | None = None,
    topic_title: str = "",
    use_ai: bool = False,
    count: int = 8,
) -> dict[str, Any]:
    """
    Generates targeted flashcards from a student's post-lesson gap comment or Feynman gaps.
    Works 100% locally without AI by default, with optional Gemini AI enhancement.
    """
    gaps_clean = str(gaps_comment or "").strip()
    if len(gaps_clean) < 6:
        raise ValueError("Escreva ao menos uma lacuna ou comentário pós-aula para gerar flashcards.")

    profile = db.get_profile(profile_id, include_secrets=True)
    if not profile:
        raise ValueError("Perfil não encontrado.")

    lesson = db.get_lesson(profile_id, int(lesson_id)) if lesson_id else None
    if lesson:
        db.save_lesson_post_gaps(profile_id, int(lesson["id"]), gaps_clean)

    label = (lesson.get("title") if lesson else "") or topic_title or "Estudo Ativo"
    course_id = lesson["area_id"] if lesson else None
    count = max(1, min(15, int(count or 8)))

    generated: list[dict[str, str]] = []
    used_ai = False
    ai_warning = ""

    api_key = (profile.get("gemini_api_key") or os.getenv("GEMINI_API_KEY") or "").strip()
    model = profile.get("gemini_model") or os.getenv("GEMINI_MODEL", "gemini-4-hydrogen")

    if use_ai and GENAI_AVAILABLE and api_key:
        try:
            prompt = (
                f"Você é especialista em aprendizado acelerado e flashcards de alta retenção (Active Recall + Atomicidade).\n"
                f"Tema/Aula: {label}\n"
                f"Lacunas e dúvidas declaradas pelo estudante após estudar:\n{gaps_clean}\n\n"
                f"Crie até {count} flashcards em português do Brasil focados EXCLUSIVAMENTE nas lacunas acima.\n"
                "Regras obrigatórias de qualidade:\n"
                "1) Uma única ideia por cartão (atomicidade — respostas objetivas de 1 a 3 linhas).\n"
                "2) Perguntas diretas e específicas (evite perguntas vagas).\n"
                "3) Varie entre card_type='qa' (pergunta direta), 'cloze' (complete a lacuna [...]) e 'error' (armadilha/diferença que o aluno confunde).\n"
                "Responda APENAS JSON válido: "
                "[{\"front\": \"...\", \"back\": \"...\", \"hint\": \"...\", \"card_type\": \"qa|cloze|error\"}]"
            )

            def _call_ai() -> list[dict[str, str]]:
                client = genai.Client(api_key=api_key)
                resp = client.interactions.create(model=model, input=prompt)
                raw_txt = ""
                for out in getattr(resp, "outputs", None) or []:
                    if getattr(out, "type", None) == "text" and getattr(out, "text", None):
                        raw_txt += out.text
                if not raw_txt:
                    raw_txt = str(resp)
                m = re.search(r"\[[\s\S]*\]", raw_txt)
                if not m:
                    return []
                arr = json.loads(m.group(0), strict=False)
                out_list: list[dict[str, str]] = []
                for item in arr:
                    if isinstance(item, dict) and item.get("front") and item.get("back"):
                        ct = str(item.get("card_type") or "qa").lower()
                        if ct not in ("qa", "cloze", "error"):
                            ct = "qa"
                        out_list.append(
                            {
                                "front": str(item["front"]).strip()[:360],
                                "back": str(item["back"]).strip()[:480],
                                "hint": str(item.get("hint") or "").strip()[:180],
                                "card_type": ct,
                            }
                        )
                return out_list[:count]

            generated = await asyncio.to_thread(_call_ai)
            if generated:
                used_ai = True
        except Exception as exc:
            ai_warning = str(exc)

    if not generated:
        generated = _build_offline_gap_flashcards(gaps_clean, topic_label=label, count=count)

    payload_items = [
        {
            "course_id": course_id,
            "lesson_id": int(lesson["id"]) if lesson else None,
            "front": c["front"],
            "back": c["back"],
            "hint": c.get("hint", ""),
            "card_type": c.get("card_type", "qa"),
            "source_type": "post_lesson_gaps",
            "source_label": f"Lacunas: {label}",
        }
        for c in generated
    ]
    saved = db.create_flashcards_bulk(profile_id, payload_items)
    return {
        "created_count": len(saved),
        "used_ai": used_ai,
        "ai_warning": ai_warning,
        "source_label": f"Lacunas: {label}",
        "flashcards": saved,
    }

