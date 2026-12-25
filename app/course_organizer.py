"""Smart Course Summary & Sub-topic Organizer for Meus Cursos (e.g. Física → Mecânica: Cinemática, Dinâmica...)."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from app import database as db


# Hierarchical Brazilian curriculum taxonomy for detailed module organization
SUBJECT_TAXONOMIES: list[dict[str, Any]] = [
    # FÍSICA
    {"module": "Mecânica — Cinemática", "subject": "fisica", "keywords": ["cinematica", "mru", "mruv", "velocidade", "aceleracao", "queda livre", "lancamento", "mcu", "movimento circular", "grafico horario", "vetores"]},
    {"module": "Mecânica — Dinâmica", "subject": "fisica", "keywords": ["dinamica", "newton", "forca", "atrito", "plano inclinado", "polia", "roldana", "centripeta", "tracao"]},
    {"module": "Mecânica — Trabalho, Energia e Impulso", "subject": "fisica", "keywords": ["trabalho", "energia", "potencia", "impulso", "quantidade de movimento", "colisao", "colisoes", "conservacao"]},
    {"module": "Mecânica — Estática, Gravitação e Hidrostática", "subject": "fisica", "keywords": ["estatica", "torque", "momento", "alavanca", "gravitacao", "kepler", "hidrostatica", "empuxo", "pascal", "arquimedes", "pressao"]},
    {"module": "Termologia e Termodinâmica", "subject": "fisica", "keywords": ["termologia", "calorimetria", "termometria", "dilatacao", "gases", "termodinamica", "calor", "entropia", "carnot"]},
    {"module": "Óptica Geométrica e Física", "subject": "fisica", "keywords": ["optica", "espelho", "espelhos", "lente", "lentes", "refracao", "reflexao", "snell", "olho humano", "miopia"]},
    {"module": "Ondulatória e Acústica", "subject": "fisica", "keywords": ["ondulatoria", "onda", "ondas", "periodo", "frequencia", "acustica", "som", "doppler", "interferencia", "difracao", "ressonancia", "mhs"]},
    {"module": "Eletromagnetismo — Eletrostática", "subject": "fisica", "keywords": ["eletrostatica", "carga eletrica", "coulomb", "campo eletrico", "potencial eletrico", "capacitor"]},
    {"module": "Eletromagnetismo — Eletrodinâmica e Circuitos", "subject": "fisica", "keywords": ["eletrodinamica", "circuito", "circuitos", "resistor", "resistores", "ohm", "corrente", "gerador", "receptor", "kirchhoff", "potencia eletrica"]},
    {"module": "Eletromagnetismo — Magnetismo e Indução", "subject": "fisica", "keywords": ["eletromag", "magnetismo", "campo magnetico", "lorentz", "faraday", "lenz", "inducao", "transformador"]},
    {"module": "Física Moderna e Fundamentos", "subject": "fisica", "keywords": ["fisica moderna", "relatividade", "quantica", "fotoeletrico", "fisica basica", "ordem de grandeza", "analise dimensional", "operacoes basicas", "potenciacao", "radiciacao", "notacao cientifica", "unidades de medida", "sistema internacional", "algarismos significativos"]},

    # MATEMÁTICA
    {"module": "Matemática Básica e Aritmética", "subject": "matematica", "keywords": ["aritmetica", "fracao", "porcentagem", "razao", "proporcao", "regra de tres", "potenciacao", "radiciacao", "mmc", "mdc"]},
    {"module": "Álgebra e Funções", "subject": "matematica", "keywords": ["funcao", "funcoes", "afim", "quadratica", "exponencial", "logaritmo", "modular", "equacao", "inequacao", "polinomio", "pa", "pg", "sequencia"]},
    {"module": "Geometria Plana", "subject": "matematica", "keywords": ["geometria plana", "triangulo", "poligono", "circunferencia", "area", "pitagoras", "tales", "semelhanca"]},
    {"module": "Geometria Espacial", "subject": "matematica", "keywords": ["geometria espacial", "prisma", "piramide", "cilindro", "cone", "esfera", "volume", "poliedro"]},
    {"module": "Geometria Analítica", "subject": "matematica", "keywords": ["geometria analitica", "ponto", "reta", "conica", "elipse", "parabola", "hiperbole", "plano cartesiano"]},
    {"module": "Trigonometria", "subject": "matematica", "keywords": ["trigonometria", "seno", "cosseno", "tangente", "ciclo trigonometrico"]},
    {"module": "Combinatória, Probabilidade e Estatística", "subject": "matematica", "keywords": ["combinatoria", "permutacao", "arranjo", "combinacao", "probabilidade", "estatistica", "media", "mediana", "desvio"]},
    {"module": "Matrizes, Sistemas e Números Complexos", "subject": "matematica", "keywords": ["matriz", "matrizes", "determinante", "sistema linear", "complexo", "complexos"]},

    # QUÍMICA
    {"module": "Química Geral e Atomística", "subject": "quimica", "keywords": ["atomistica", "modelo atomico", "tabela periodica", "ligacao", "ligacoes", "geometria molecular", "polaridade", "forcas intermoleculares", "inorganica", "acido", "base", "sal", "oxido"]},
    {"module": "Estequiometria e Soluções", "subject": "quimica", "keywords": ["estequiometria", "mol", "solucoes", "concentracao", "titulacao", "diluicao", "coligativas"]},
    {"module": "Físico-Química (Termo, Cinética e Equilíbrio)", "subject": "quimica", "keywords": ["termoquimica", "entalpia", "hess", "cinetica", "velocidade de reacao", "equilibrio", "le chatelier", "ph", "poh", "hidrolise", "tampao"]},
    {"module": "Eletroquímica e Radioatividade", "subject": "quimica", "keywords": ["eletroquimica", "pilha", "eletrolise", "oxirreducao", "nox", "radioatividade", "meia vida"]},
    {"module": "Química Orgânica", "subject": "quimica", "keywords": ["organica", "hidrocarboneto", "funcoes organicas", "isomeria", "reacoes organicas", "polimero", "esterificacao", "saponificacao"]},

    # BIOLOGIA
    {"module": "Citologia e Bioquímica", "subject": "biologia", "keywords": ["citologia", "celula", "organela", "membrana", "mitose", "meiose", "bioquimica", "proteina", "enzima", "respiracao celular", "fotossintese"]},
    {"module": "Genética e Biotecnologia", "subject": "biologia", "keywords": ["genetica", "mendel", "dna", "rna", "heranca", "biotecnologia", "transgenico", "crispr", "mutacao"]},
    {"module": "Ecologia e Meio Ambiente", "subject": "biologia", "keywords": ["ecologia", "cadeia alimentar", "ciclo biogeoquimico", "eutrofizacao", "sucessao", "relacoes ecologicas", "bioma"]},
    {"module": "Fisiologia Humana e Saúde", "subject": "biologia", "keywords": ["fisiologia", "digestorio", "respiratorio", "circulatorio", "nervoso", "endocrino", "imunologia", "vacina", "parasitologia", "virose", "bacteriose"]},
    {"module": "Evolução, Botânica e Zoologia", "subject": "biologia", "keywords": ["evolucao", "darwin", "lamarck", "botanica", "briofita", "angiosperma", "zoologia", "artropode", "vertebrado"]},

    # REDAÇÃO & LINGUAGENS
    {"module": "Fundamentos e Proposta de Redação", "subject": "redacao", "keywords": ["inaugural", "desafio", "proposta", "adequacao", "tipos de texto", "projeto de texto", "tema"]},
    {"module": "Estrutura Dissertativa (Introdução, Desenvolvimento e Conclusão)", "subject": "redacao", "keywords": ["introducao", "paragrafo", "desenvolvimento", "argumentacao", "conclusao", "intervencao"]},
    {"module": "Repertório e Estilo", "subject": "redacao", "keywords": ["repertorio", "coesao", "coerencia", "competencia", "banca", "fuvest", "vunesp"]},
    {"module": "Comunicação, Funções e Gêneros Textuais", "subject": "linguagens", "keywords": ["comunicacao", "funcoes da linguagem", "generos textuais", "tipos textuais", "publico alvo", "estrategias argumentativas", "humor", "intertextuais", "intertextualidade", "tecnologias da informacao"]},
    {"module": "Literatura e Escolas Literárias", "subject": "linguagens", "keywords": ["quinhentismo", "barroco", "arcadismo", "romantismo", "realismo", "naturalismo", "parnasianismo", "simbolismo", "modernismo", "literatura", "poesia", "prosa", "obras literarias"]},
    {"module": "Gramática, Variação e Semântica", "subject": "linguagens", "keywords": ["lingua culta", "coloquial", "variacao linguistica", "pronome", "pronomes", "crase", "sintaxe", "morfologia", "pontuacao", "concordancia", "regencia", "semantica"]},

    # HISTÓRIA & GEOGRAFIA
    {"module": "História do Brasil", "subject": "historia", "keywords": ["brasil colonia", "imperio", "segundo reinado", "vargas", "republica", "ditadura", "escravidao", "independencia", "paraguai"]},
    {"module": "História Geral", "subject": "historia", "keywords": ["antiguidade", "idade media", "feudalismo", "renascimento", "iluminismo", "revolucao francesa", "revolucao industrial", "guerra mundial", "guerra fria"]},
    {"module": "Geografia Física", "subject": "geografia", "keywords": ["clima", "climatologia", "relevo", "geomorfologia", "hidrografia", "cartografia", "vegetacao", "solo"]},
    {"module": "Geografia Humana e Geopolítica", "subject": "geografia", "keywords": ["urbanizacao", "demografia", "populacao", "globalizacao", "geopolitica", "agraria", "industrializacao", "migracao"]},
]


def _extract_parenthetical_tag(title: str) -> str | None:
    """Extracts explicit topic tags like '(Ondulatória)' or '(Eletromag)' from Telegram filenames."""
    m = re.search(r"\(([^()]{3,36})\)", title or "")
    if not m:
        return None
    raw = unicodedata.normalize("NFC", m.group(1)).strip()
    if re.match(
        r"^(20\d\d|\d{1,2}/\d{1,2}(?:/\d{2,4})?|parte\s*[0-9ivx]+|hd|full|live|aula\s*\d+|amarelo|azul|rosa|branco|cinza|verde|objetivas?|discursivas?|tipo\s*[a-z0-9]+|caderno\s*[a-z0-9]+|dia\s*\d+|ppl|libras|digital|simulado\s*\d*|\d+[ªº°]?\s*(?:fase|resolu[çc][ãa]o|aplica[çc][ãa]o|etapa|chamada|edi[çc][ãa]o))$",
        raw,
        flags=re.I,
    ):
        return None
    return raw


def _word_match(kw: str, norm_text: str) -> bool:
    """Whole-word boundary match so short keywords like 'pa', 'som', 'mol' never false-match inside words."""
    return bool(re.search(rf"\b{re.escape(kw)}\b", norm_text))


def _infer_course_subject(course_name: str, lessons: list[dict[str, Any]]) -> str | None:
    """Infers the course's primary subject from its name + sample lesson titles."""
    c_norm = db._normalize_text(course_name)
    direct_map = {
        "fisica": ("fisica", "mecanica", "eletromag", "ondulatoria", "optica", "termologia"),
        "matematica": ("matematica", "geometria", "algebra", "trigonometria", "calculo"),
        "quimica": ("quimica", "organica", "estequiometria", "fisico quimica"),
        "biologia": ("biologia", "citologia", "genetica", "ecologia", "fisiologia"),
        "redacao": ("redacao", "dissertacao", "proposta de redacao"),
        "linguagens": ("linguagens", "portugues", "literatura", "gramatica", "interpretacao"),
        "historia": ("historia", "brasil colonia", "era vargas"),
        "geografia": ("geografia", "geopolitica", "climatologia"),
    }
    for subj, kws in direct_map.items():
        if any(_word_match(k, c_norm) for k in kws):
            return subj

    # Vote across lesson titles (handles stylized Unicode course titles like ᄂΛЦЯӨ ᄂIПGЦΛGΣПƧ!)
    votes: dict[str, int] = {}
    for l in lessons[:80]:
        ln = db._normalize_text(f"{l.get('title', '')} {l.get('pdf_title', '')}")
        for entry in SUBJECT_TAXONOMIES:
            for kw in entry["keywords"]:
                if len(kw) >= 5 and _word_match(kw, ln):
                    votes[entry["subject"]] = votes.get(entry["subject"], 0) + 1
    if votes:
        top_subj, top_cnt = max(votes.items(), key=lambda kv: kv[1])
        if top_cnt >= 3:
            return top_subj
    return None


def _classify_lesson_division(
    lesson: dict[str, Any], course_name: str, course_subject: str | None = None
) -> str | None:
    text = f"{lesson.get('title', '')} {lesson.get('pdf_title', '')} {lesson.get('description', '')}"
    norm = db._normalize_text(text)

    candidates = (
        [e for e in SUBJECT_TAXONOMIES if e["subject"] == course_subject]
        if course_subject
        else SUBJECT_TAXONOMIES
    )
    if course_subject == "linguagens":
        candidates = [e for e in SUBJECT_TAXONOMIES if e["subject"] in ("linguagens", "redacao")]

    best_module: str | None = None
    best_score = 0

    for entry in candidates:
        score = 0
        for kw in entry["keywords"]:
            if _word_match(kw, norm):
                score += 2 if len(kw) >= 6 else 1
        if score > best_score:
            best_score = score
            best_module = entry["module"]

    if best_module:
        return best_module

    # Check explicit parenthetical tag like "(Ondulatória)" or "(Eletromag)"
    tag = _extract_parenthetical_tag(text)
    if tag:
        tag_norm = db._normalize_text(tag)
        for entry in candidates:
            if any(_word_match(kw, tag_norm) or tag_norm == kw for kw in entry["keywords"]):
                return entry["module"]
        return unicodedata.normalize("NFC", tag).strip().title()

    return None


def organize_course_into_divisions(
    profile_id: int, course_id: int, apply: bool = True
) -> dict[str, Any]:
    """
    Performs detailed reading of a course's lessons, PDF filenames, and Telegram numbering blocks
    to group lessons into clean hierarchical divisions (e.g. Mecânica — Cinemática, Dinâmica, Ondulatória...),
    preserving exact Telegram order inside every division.
    """
    course = db.get_course(profile_id, course_id)
    if not course:
        raise ValueError("Curso não encontrado.")
    lessons = db.list_lessons(profile_id, area_id=course_id)
    if not lessons:
        return {"course_id": course_id, "modules_created": 0, "divisions": []}

    # Keep lessons in exact Telegram order while analyzing context blocks
    lessons.sort(key=db._telegram_lesson_sort_key)
    course_subject = _infer_course_subject(course["name"], lessons)

    assigned: list[tuple[dict[str, Any], str]] = []
    last_known_division = "Módulo Inicial / Introdução"
    prev_num: int | None = None
    block_counter = 1

    for l in lessons:
        detected = _classify_lesson_division(l, course["name"], course_subject=course_subject)
        cur_num = db._extract_lesson_number(l.get("title", ""))

        if detected:
            division = detected
            last_known_division = detected
        else:
            # Propagate active block division when a sub-lesson is e.g. "Resumo", "Questão 1", "Introdução"
            title_norm = db._normalize_text(l.get("title", ""))
            if any(k in title_norm for k in ("questao", "exercicio", "resumo", "resolucao", "lista", "guia", "introducao", "definicao", "cenario", "parte")):
                division = last_known_division
            elif cur_num == 1 and prev_num is not None and prev_num > 1:
                block_counter += 1
                division = f"Bloco {block_counter} — {l['title'][:42]}"
                last_known_division = division
            else:
                division = last_known_division

        prev_num = cur_num
        assigned.append((l, division))

    # Group divisions preserving order of first appearance
    division_order: list[str] = []
    division_map: dict[str, list[dict[str, Any]]] = {}
    for l, div in assigned:
        if div not in division_map:
            division_order.append(div)
            division_map[div] = []
        division_map[div].append(l)

    summary_divisions = [
        {"title": div, "lessons_count": len(division_map[div]), "sample": [x["title"] for x in division_map[div][:3]]}
        for div in division_order
    ]

    if not apply:
        return {
            "course_id": course_id,
            "applied": False,
            "divisions_count": len(division_order),
            "divisions": summary_divisions,
        }

    # Create or reuse modules by normalized title, then assign every lesson preserving Telegram order
    existing_mods = db.list_modules(profile_id, area_id=course_id)
    mod_by_norm = {db._normalize_text(m["title"]): m for m in existing_mods}

    created_count = 0
    pos_global = 0
    with db.get_conn() as conn:
        for mod_idx, div_title in enumerate(division_order):
            norm_t = db._normalize_text(div_title)
            mod = mod_by_norm.get(norm_t)
            if not mod:
                cur = conn.execute(
                    """
                    INSERT INTO modules (profile_id, area_id, title, description, position, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        profile_id,
                        course_id,
                        div_title[:155],
                        f"Divisão organizada automaticamente ({len(division_map[div_title])} aula(s))",
                        mod_idx,
                        db.utc_now(),
                    ),
                )
                mod_id = int(cur.lastrowid)
                created_count += 1
            else:
                mod_id = int(mod["id"])
                conn.execute(
                    "UPDATE modules SET position = ? WHERE id = ? AND profile_id = ?",
                    (mod_idx, mod_id, profile_id),
                )

            for l in division_map[div_title]:
                conn.execute(
                    "UPDATE lessons SET module_id = ?, position = ? WHERE id = ? AND profile_id = ?",
                    (mod_id, pos_global, l["id"], profile_id),
                )
                pos_global += 1

        # Remove empty orphaned modules left over from previous structures
        conn.execute(
            """
            DELETE FROM modules
            WHERE profile_id = ? AND area_id = ?
              AND id NOT IN (SELECT DISTINCT module_id FROM lessons WHERE profile_id = ? AND area_id = ? AND module_id IS NOT NULL)
            """,
            (profile_id, course_id, profile_id, course_id),
        )

    return {
        "course_id": course_id,
        "applied": True,
        "modules_created": created_count,
        "divisions_count": len(division_order),
        "divisions": summary_divisions,
    }


def _split_frente_subtopic(division_label: str) -> tuple[str, str]:
    """Splits a division label like 'Mecânica — Cinemática' into ('Mecânica', 'Cinemática')."""
    lbl = (division_label or "").strip()
    for sep in (" — ", " - ", ": "):
        if sep in lbl:
            left, right = lbl.split(sep, 1)
            return left.strip(), right.strip()
    # Map broad single-level labels into logical (Frente, Subtópico)
    frente_map = {
        "Geometria Plana": ("Geometria", "Geometria Plana"),
        "Geometria Espacial": ("Geometria", "Geometria Espacial"),
        "Geometria Analítica": ("Geometria", "Geometria Analítica"),
        "Termologia e Termodinâmica": ("Termologia", "Termologia e Termodinâmica"),
        "Óptica Geométrica e Física": ("Óptica", "Óptica Geométrica e Física"),
        "Ondulatória e Acústica": ("Ondulatória", "Ondulatória e Acústica"),
        "Física Moderna e Fundamentos": ("Física Moderna & Base", "Física Moderna e Fundamentos"),
        "Matemática Básica e Aritmética": ("Matemática Básica", "Aritmética e Operações"),
        "Álgebra e Funções": ("Álgebra", "Funções e Equações"),
        "Trigonometria": ("Trigonometria", "Trigonometria"),
        "Combinatória, Probabilidade e Estatística": ("Combinatória & Estatística", "Combinatória, Probabilidade e Estatística"),
        "Matrizes, Sistemas e Números Complexos": ("Álgebra Linear & Complexos", "Matrizes, Sistemas e Complexos"),
        "Química Geral e Atomística": ("Química Geral", "Atomística, Ligações e Inorgânica"),
        "Estequiometria e Soluções": ("Química Geral", "Estequiometria e Soluções"),
        "Físico-Química (Termo, Cinética e Equilíbrio)": ("Físico-Química", "Termoquímica, Cinética e Equilíbrio"),
        "Eletroquímica e Radioatividade": ("Físico-Química", "Eletroquímica e Radioatividade"),
        "Química Orgânica": ("Química Orgânica", "Funções, Isomeria e Reações Orgânicas"),
        "Citologia e Bioquímica": ("Biologia Celular", "Citologia e Bioquímica"),
        "Genética e Biotecnologia": ("Genética", "Genética e Biotecnologia"),
        "Ecologia e Meio Ambiente": ("Ecologia", "Ecologia e Meio Ambiente"),
        "Fisiologia Humana e Saúde": ("Fisiologia", "Fisiologia Humana e Saúde"),
        "Evolução, Botânica e Zoologia": ("Biodiversidade", "Evolução, Botânica e Zoologia"),
        "Comunicação, Funções e Gêneros Textuais": ("Interpretação & Linguagens", "Comunicação, Funções e Gêneros"),
        "Literatura e Escolas Literárias": ("Literatura", "Escolas e Obras Literárias"),
        "Gramática, Variação e Semântica": ("Gramática", "Variação, Sintaxe e Semântica"),
        "Fundamentos e Proposta de Redação": ("Redação", "Fundamentos e Proposta"),
        "Estrutura Dissertativa (Introdução, Desenvolvimento e Conclusão)": ("Redação", "Estrutura Dissertativa"),
        "Repertório e Estilo": ("Redação", "Repertório e Competências"),
        "Módulo Inicial / Introdução": ("Introdução & Base", "Boas-vindas e Fundamentos"),
    }
    if lbl in frente_map:
        return frente_map[lbl]
    return lbl or "Geral", "Geral"


def _detect_module_header_name(lesson: dict[str, Any]) -> str | None:
    """Detects explicit Telegram module/aula boundary titles like 'Guia - Aula 1 (Ondulatória).pdf' or 'Módulo 02 - ...'."""
    title = unicodedata.normalize("NFC", str(lesson.get("title") or "").strip())
    m_mod = re.match(r"^(?:m[óo]dulo|frente|unidade|cap[íi]tulo|bloco)\s*0*(\d+)[\s:\-–—.]*(.*)$", title, flags=re.I)
    if m_mod:
        num = int(m_mod.group(1))
        rest = re.sub(r"\.[a-z0-9]{2,4}$", "", m_mod.group(2).strip(), flags=re.I)
        return f"Módulo {num:02d}" + (f" — {rest[:48]}" if rest else "")

    m_guide = re.match(r"^(?:\[[^\]]+\]\s*)?guia\s*[-–—:]\s*aula\s*0*(\d+)\s*(?:\(([^)]{2,45})\))?", title, flags=re.I)
    if m_guide:
        num = int(m_guide.group(1))
        topic_tag = (m_guide.group(2) or "").strip()
        return f"Aula {num:02d}" + (f" — {topic_tag}" if topic_tag else "")

    m_aula = re.match(r"^aula\s*0*(\d+)\s*[-–—:]\s*(.+)$", title, flags=re.I)
    if m_aula:
        num = int(m_aula.group(1))
        rest = re.sub(r"\.[a-z0-9]{2,4}$", "", m_aula.group(2).strip(), flags=re.I)
        if len(rest) >= 4:
            return f"Aula {num:02d} — {rest[:48]}"
    return None


def _is_explicit_topic_anchor(lesson: dict[str, Any]) -> bool:
    """True when a lesson is a real Telegram structural header (Guia/Resumo/Lista/Módulo/Capítulo/Frente/Live) rather than an inner video."""
    title = unicodedata.normalize("NFC", str(lesson.get("title") or "").strip())
    if re.match(
        r"^(?:\[[^\]]+\]\s*)?(?:guia|resumo|lista|resolu[çc][ãa]o|exerc[íi]cios?\s+complementares|m[óo]dulo|frente|cap[íi]tulo|unidade|bloco|slides?)\b",
        title,
        flags=re.I,
    ):
        return True
    if re.match(r"^(?:\[[^\]]+\]\s*)?aula\s*0*\d+\s*[-–—:(]", title, flags=re.I):
        return True
    return False


def _normalize_telegram_frente_label(raw_tag: str, course_subject: str | None) -> str:
    """Maps raw Telegram tags like '(Eletromag)', '(Operações Básicas)', '(Ondulatória)' into clean, non-redundant top-level names."""
    tag = unicodedata.normalize("NFC", (raw_tag or "").strip())
    tn = db._normalize_text(tag)
    if not tn:
        return ""
    if course_subject == "fisica":
        if any(k in tn for k in ("operacoes basicas", "potenciacao", "radiciacao", "fisica basica", "unidades", "grandezas", "matematica basica")):
            return "Física Básica"
        if any(k in tn for k in ("termolog", "calorimet", "termodin", "gases", "dilatacao")):
            return "Termologia"
        if any(k in tn for k in ("cinematic", "mru", "mruv", "lancamento", "movimento circular", "mcu", "funcao horaria")):
            return "Cinemática"
        if any(k in tn for k in ("eletrodinamic", "circuito")):
            return "Eletrodinâmica"
        if any(k in tn for k in ("eletrostatic",)):
            return "Eletrostática"
        if any(k in tn for k in ("eletromag", "magnetismo", "inducao")):
            return "Eletromagnetismo"
        if any(k in tn for k in ("dinamica impulsiva", "impulso", "colis")):
            return "Impulso e Quantidade de Movimento"
        if any(k in tn for k in ("trabalho", "energia")):
            return "Trabalho e Energia"
        if "dinamic" in tn:
            return "Dinâmica"
        if "estatic" in tn:
            return "Estática"
        if "hidrostatic" in tn:
            return "Hidrostática"
        if "gravitac" in tn:
            return "Gravitação"
        if any(k in tn for k in ("optic", "espelho", "lente", "reflexao", "refracao", "eclipse")):
            return "Óptica"
        if any(k in tn for k in ("ondulat", "acustic", "mhs")):
            return "Ondulatória"
        if any(k in tn for k in ("moderna", "quantica", "relatividade")):
            return "Física Moderna"
    # Keep clean original tag (e.g. from any other subject/course)
    return tag[:48]


def _lesson_safe_classification_text(lesson: dict[str, Any]) -> str:
    """Uses lesson title and only pairs pdf_title when it actually belongs to the same Telegram neighborhood."""
    title = str(lesson.get("title") or "")
    pdf_title = str(lesson.get("pdf_title") or "")
    v_mid = lesson.get("video_message_id")
    p_mid = lesson.get("pdf_message_id")
    if pdf_title and v_mid and p_mid and abs(int(v_mid) - int(p_mid)) > 25:
        pdf_title = ""
    return f"{title} {pdf_title}".strip()


def _infer_block_frente_lookahead(
    lessons: list[dict[str, Any]],
    start_idx: int,
    course_name: str,
    course_subject: str | None,
) -> str | None:
    """When a 'Guia - Aula 1.pdf' has no parenthetical tag, scans the next ~35 lesson titles to identify the block's real topic."""
    window = lessons[start_idx : start_idx + 35]
    combined = " ".join(
        unicodedata.normalize("NFC", str(x.get("title") or ""))
        for x in window
    )
    norm = db._normalize_text(combined)
    if course_subject == "fisica":
        # Direct strong signals for untagged Replay blocks (Cinemática, Óptica, etc.)
        if any(k in norm for k in ("espelhos planos", "espelho", "feixes", "luz monocromatica", "eclipses", "leis da reflexao", "lentes", "refracao")):
            return "Óptica"
        if any(k in norm for k in ("funcao horaria", "velocidade media", "mru", "mruv", "queda livre", "lancamento horizontal", "lancamento obliquo", "movimento uniforme")):
            return "Cinemática"
    det = _classify_lesson_division({"title": combined, "pdf_title": "", "description": ""}, course_name, course_subject=course_subject)
    if det:
        f_name, sub_name = _split_frente_subtopic(det)
        # Prefer specific subtopic name (e.g. Cinemática, Dinâmica, Óptica) over broad Mecânica
        cand = sub_name if sub_name and sub_name.lower() != "geral" else f_name
        return _normalize_telegram_frente_label(cand, course_subject) or cand
    return None


def build_course_hierarchy(profile_id: int, course_id: int) -> dict[str, Any]:
    """
    Builds a clean, Telegram-faithful navigation tree for Meus Cursos:
      Assunto / Frente (in exact Telegram chronological order) -> Módulos / Aulas
    Eliminates redundant mini-subtopics (e.g. Ondulatória / Ondulatória e Acústica) and NEVER pulls
    inner videos/exercises out of their contiguous Telegram sequence.
    """
    course = db.get_course(profile_id, course_id)
    if not course:
        raise ValueError("Curso não encontrado.")
    lessons = db.list_lessons(profile_id, area_id=course_id)
    db_modules = {int(m["id"]): m["title"] for m in db.list_modules(profile_id, area_id=course_id)}

    if not lessons:
        return {"course_id": course_id, "course_subject": None, "total_lessons": 0, "frentes": []}

    # Strict Telegram top-to-bottom chronological order
    lessons.sort(key=db._telegram_lesson_sort_key)
    course_subject = _infer_course_subject(course["name"], lessons)

    # True only when the course actually uses Telegram "Guia - Aula X (Tema)" / "Módulo X" structural headers
    tagged_anchors = sum(
        1
        for l in lessons
        if _is_explicit_topic_anchor(l)
        and (
            _extract_parenthetical_tag(str(l.get("title") or ""))
            or re.match(r"^(?:\[[^\]]+\]\s*)?(?:guia|m[óo]dulo|cap[íi]tulo|frente)\b", str(l.get("title") or ""), flags=re.I)
        )
    )
    has_explicit_anchors = tagged_anchors >= 3

    # Step 1: Assign every lesson to a clean top-level Frente strictly respecting contiguous Telegram blocks
    frente_order: list[str] = []
    frente_lessons: dict[str, list[dict[str, Any]]] = {}
    active_frente = "Introdução & Início"

    for idx, l in enumerate(lessons):
        mod_id = l.get("module_id")
        if mod_id and int(mod_id) in db_modules:
            raw_mod = db_modules[int(mod_id)]
            f_name, _ = _split_frente_subtopic(raw_mod)
            active_frente = f_name or raw_mod
        elif has_explicit_anchors:
            # Only explicit Telegram block headers can change the active topic!
            if _is_explicit_topic_anchor(l):
                title_clean = unicodedata.normalize("NFC", str(l.get("title") or ""))
                tag = _extract_parenthetical_tag(title_clean)
                if tag:
                    mapped = _normalize_telegram_frente_label(tag, course_subject)
                    if mapped:
                        active_frente = mapped
                elif re.match(r"^(?:\[[^\]]+\]\s*)?guia\s*[-–—:]\s*aula\s*0*1\b", title_clean, flags=re.I):
                    # Untagged "Guia - Aula 1.pdf" starts a new topic block (e.g. Cinemática or Óptica Replay)
                    inferred = _infer_block_frente_lookahead(lessons, idx, course["name"], course_subject)
                    if inferred:
                        active_frente = inferred
                else:
                    safe_l = dict(l, pdf_title="")
                    det = _classify_lesson_division(safe_l, course["name"], course_subject=course_subject)
                    if det:
                        f_name, sub_name = _split_frente_subtopic(det)
                        cand = sub_name if sub_name and sub_name.lower() != "geral" else f_name
                        active_frente = _normalize_telegram_frente_label(cand, course_subject) or cand
        else:
            # Flat course without "Guia -" headers: classify smoothly using safe text
            safe_txt = _lesson_safe_classification_text(l)
            safe_l = dict(l, title=safe_txt, pdf_title="", description="")
            det = _classify_lesson_division(safe_l, course["name"], course_subject=course_subject)
            if det:
                f_name, sub_name = _split_frente_subtopic(det)
                cand = f_name or sub_name
                active_frente = _normalize_telegram_frente_label(cand, course_subject) or cand

        if active_frente not in frente_lessons:
            frente_order.append(active_frente)
            frente_lessons[active_frente] = []
        frente_lessons[active_frente].append(l)

    # Step 2: Inside each Frente, group strictly in Telegram order into clean Módulos (NO redundant subtopic layer!)
    frentes_out: list[dict[str, Any]] = []
    for f_idx, frente_name in enumerate(frente_order):
        flist = frente_lessons[frente_name]
        mod_groups: list[tuple[str, list[dict[str, Any]]]] = []
        cur_mod_name = ""
        cur_mod_lessons: list[dict[str, Any]] = []

        for l in flist:
            hdr = _detect_module_header_name(l)
            if hdr and hdr != cur_mod_name:
                if cur_mod_lessons:
                    mod_groups.append((cur_mod_name or f"Introdução — {frente_name}", cur_mod_lessons))
                cur_mod_name = hdr
                cur_mod_lessons = [l]
            else:
                cur_mod_lessons.append(l)
        if cur_mod_lessons:
            mod_groups.append((cur_mod_name or frente_name, cur_mod_lessons))

        # Avoid pointless 1-lesson mini-modules (e.g. a 17-lesson course where each video is "Aula 1 - ...", "Aula 2 - ...")
        if len(mod_groups) > 1 and (len(flist) / len(mod_groups)) < 2.0:
            mod_groups = [(frente_name, flist)]

        # If a frente has 1 huge flat block (> 24 lessons) with zero headers, split cleanly into sequential parts of 20.
        if len(mod_groups) == 1 and len(mod_groups[0][1]) > 24:
            chunk_size = 20
            all_l = mod_groups[0][1]
            mod_groups = []
            for bi in range(0, len(all_l), chunk_size):
                chunk = all_l[bi : bi + chunk_size]
                part_num = (bi // chunk_size) + 1
                mod_groups.append((f"{frente_name} — Parte {part_num:02d}", chunk))

        modules_out: list[dict[str, Any]] = []
        f_done = 0
        f_min = 0
        for m_idx, (m_name, m_lessons) in enumerate(mod_groups):
            m_done = sum(1 for x in m_lessons if x.get("completed"))
            m_min = sum(int(x.get("estimated_minutes") or 0) for x in m_lessons)
            f_done += m_done
            f_min += m_min
            modules_out.append(
                {
                    "id": f"f{f_idx}_s0_m{m_idx}",
                    "name": m_name,
                    "lessons_count": len(m_lessons),
                    "completed_count": m_done,
                    "duration_minutes": m_min,
                    "lesson_ids": [int(x["id"]) for x in m_lessons],
                }
            )

        subtopics_out = [
            {
                "id": f"f{f_idx}_s0",
                "name": frente_name,
                "lessons_count": len(flist),
                "completed_count": f_done,
                "duration_minutes": f_min,
                "modules_count": len(modules_out),
                "modules": modules_out,
            }
        ]

        frentes_out.append(
            {
                "id": f"f{f_idx}",
                "name": frente_name,
                "lessons_count": len(flist),
                "completed_count": f_done,
                "duration_minutes": f_min,
                "subtopics_count": len(subtopics_out),
                "modules_count": len(modules_out),
                "subtopics": subtopics_out,
            }
        )

    return {
        "course_id": course_id,
        "course_subject": course_subject,
        "total_lessons": len(lessons),
        "frentes": frentes_out,
    }
