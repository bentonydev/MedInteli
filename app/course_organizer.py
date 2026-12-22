"""Smart Course Summary & Sub-topic Organizer for Meus Cursos (e.g. Física → Mecânica: Cinemática, Dinâmica...)."""

from __future__ import annotations

import re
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
    {"module": "Física Moderna e Fundamentos", "subject": "fisica", "keywords": ["fisica moderna", "relatividade", "quantica", "fotoeletrico", "fisica basica", "ordem de grandeza", "analise dimensional"]},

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
    raw = m.group(1).strip()
    if re.match(r"^(20\d\d|parte\s*\d+|hd|full|live|aula\s*\d+)$", raw, flags=re.I):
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
        return tag.strip().title()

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
