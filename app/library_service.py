"""Library service for PDF & EPUB books: metadata extraction, study vs leisure classification, chapter grouping, and native EPUB reader."""

from __future__ import annotations

import asyncio
import hashlib
import html
import io
import json
import re
import shutil
import subprocess
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

from app import database as db

LIBRARY_STORAGE_DIR = db.BASE_DIR / "data" / "library"
SHARED_LIBRARY_CACHE_DIR = LIBRARY_STORAGE_DIR / "shared"
SHARED_LIBRARY_CATALOG_PATH = db.BASE_DIR / "assets" / "acervo_biblioteca.json"
COVERS_BOOKS_DIR = db.BASE_DIR / "data" / "covers" / "books"
COVERS_LESSONS_DIR = db.BASE_DIR / "data" / "covers" / "lessons"
_TG_THUMB_SEMAPHORE = asyncio.Semaphore(4)
_BOOK_DOWNLOAD_LOCKS: dict[str, asyncio.Lock] = {}
_COVER_DOWNLOAD_SEMAPHORE = asyncio.Semaphore(6)

# Study categories (normal academic & concurso subjects)
STUDY_CATEGORIES = [
    "Matemática",
    "Física",
    "Química",
    "Biologia",
    "Português",
    "Literatura",
    "História",
    "Geografia",
    "Filosofia",
    "Sociologia",
    "Inglês",
    "Espanhol",
    "Concursos",
    "Direito",
    "Informática",
    "Raciocínio Lógico",
    "Geral",
]

# General / leisure reading categories (separate from study books)
LEISURE_CATEGORIES = [
    "Romance",
    "Mangá",
    "Ficção & Fantasia",
    "Clássicos",
    "Biografia",
    "Desenvolvimento Pessoal",
    "Quadrinhos & HQs",
    "Outros",
]

_STUDY_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("Matemática", ("matematica", "matematico", "calculo", "licoes de calculo", "algebra", "geometria", "geometrica", "geometricas", "conicas", "geo. analitica", "geo analitica", "trigonometria", "iezz", "fundamentos de matematica", "morgado", "rufino", "arefs", "analise combinatoria", "probabilidade", "lehmann", "guisoli", "guidorizzi", "stewart", "leithold", "spivak", "apostol", "victor lins", "tecnicas de demonstracao")),
    ("Física", ("fisica", "mecanica", "termodinamica", "eletromagnet", "eletrostatica", "eletrodinamica", "optica", "otica", "ondulatoria", "fluidos", "oscilacoes", "ondas", "calor", "relatividade", "quantica", "cinematica", "dinamica", "hidrostatica", "gravitacao", "nussenzveig", "halliday", "moyses", "ramalho", "topicos de fisica", "renato brito", "saraeva", "irodov", "tipler", "sears", "zemansky", "griffiths", "landau", "feynman")),
    ("Química", ("quimica", "estequiometria", "organica", "inorganica", "fisico-quimica", "feltre", "usberco", "atkins", "tito e canto", "martha reis")),
    ("Biologia", ("biologia", "citologia", "genetica", "ecologia", "fisiologia", "amabis", "sonia lopes", "campbell", "anatomia", "botanica", "zoologia")),
    ("Português", ("lingua portuguesa", "portugues", "gramatica", "bechara", "cegalla", "cegall", "pestana", "sintaxe", "morfologia", "redacao", "interpretacao de texto")),
    ("Literatura", ("literatura brasileira", "teoria literaria", "candido", "bosi", "cereja", "escolas literarias")),
    ("História", ("historia do brasil", "historia geral", "historia contemporanea", "boris fausto", "cotrim", "vicentino", "guerra fria")),
    ("Geografia", ("geografia", "geopolitica", "cartografia", "climatologia", "demetrio magnoli", "milton santos", "sidao")),
    ("Filosofia", ("filosofia", "etica", "epistemologia", "platao", "aristoteles", "kant", "nietzsche", "marilena chaui", "historia da filosofia")),
    ("Sociologia", ("sociologia", "durkheim", "max weber", "karl marx", "bauman", "bourdieu", "antropologia")),
    ("Inglês", ("english grammar", "lingua inglesa", "grammar in use", "raymond murphy", "vocabulary", "toefl", "ielts")),
    ("Espanhol", ("lingua espanhola", "gramatica espanola")),
    ("Direito", ("direito constitucional", "direito administrativo", "direito penal", "direito civil", "codigo penal", "constituicao", "vade mecum", "alexandre de moraes", "di pietro")),
    ("Informática", ("informatica", "algoritmos", "programacao", "python", "redes de computadores", "banco de dados", "sistemas operacionais", "tanenbaum", "cormen")),
    ("Raciocínio Lógico", ("raciocinio logico", "logica matematica", "tabela verdade")),
    ("Concursos", ("concurso", "edital", "cespe", "cebraspe", "fcc", "fgv", "estrategia", "gran cursos", "enem", "fuvest", "ita", "ime", "afa", "espcex", "apostila")),
]

_LEISURE_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("Mangá", ("manga", "mangá", "naruto", "one piece", "berserk", "vagabond", "bleach", "jujutsu", "chainsaw", "attack on titan", "shingeki", "death note", "dragon ball", "kimetsu", "demon slayer", "fullmetal", "vinland", "monster", "tokyo ghoul", "solo leveling", "manhwa", "tankobon")),
    ("Quadrinhos & HQs", ("hq", "quadrinho", "comic", "batman", "spider-man", "sandman", "watchmen", "turma da monica", "graphic novel")),
    ("Romance", ("romance", "amor", "orgulho e preconceito", "jane austen", "colleen hoover", "nicholas sparks", "paixao", "coracao", "diario de uma paixao", "e assim que acaba", "crepusculo", "culpa das estrelas")),
    ("Ficção & Fantasia", ("harry potter", "senhor dos aneis", "tolkien", "duna", "dune", "game of thrones", "cronicas de gelo", "percy jackson", "narnia", "star wars", "asimov", "fundacao", "1984", "admiravel mundo novo", "fahrenheit", "stephen king", "lovecraft", "ficcao", "fantasia", "distopia", "mistborn", "sanderson", "witcher")),
    ("Biografia", ("biografia", "autobiografia", "memorias de", "diario de anne frank", "steve jobs", "elon musk")),
    ("Desenvolvimento Pessoal", ("habitos atomicos", "pai rico", "poder do habito", "mindset", "como fazer amigos", "estoicismo", "meditacoes", "seneca", "autoajuda", "produtividade", "essencialismo", "foco", "trabalho focado", "deep work")),
    ("Clássicos", ("machado de assis", "dom casmurro", "memorias postumas", "clarice lispector", "dostoievski", "crime e castigo", "tolstoi", "kafka", "metamorfose", "pequeno principe", "grande sertao", "vidas secas", "graciliano ramos", "guimaraes rosa", "jorge amado", "capitaes da areia", "o cortico", "iracema", "memorias de um sargento", "eça de queiros", "shakespeare")),
]


_ROMAN_VOL_MAP = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10}


def _roman_or_int_to_float(val: str) -> float:
    s = str(val or "").strip().lower()
    if s in _ROMAN_VOL_MAP:
        return float(_ROMAN_VOL_MAP[s])
    try:
        return float(s.replace(",", "."))
    except ValueError:
        return 0.0


def detect_brand_collection(
    title: str,
    filename: str = "",
    cover_text: str = "",
    author: str = "",
    section: str = "estudos",
    category: str = "Geral",
) -> dict[str, Any]:
    """
    Detects well-known Brazilian study collections from cover/front-matter text & filename
    (Poliedro, Lições de Física/Matemática - Universo Narrado, RevisaVest, Lista Oficialato,
    Física Clássica, Tópicos de Física, Rufino, Halliday, Nussenzveig, FME, etc.) so all
    volumes/chapters of the same collection stay cleanly grouped side-by-side.
    """
    stem = _clean_filename_stem(filename) if filename else ""
    t_low = (title or "").lower()
    f_low = (filename or "").lower().replace("_", " ")
    c_low = (cover_text or "").lower()
    blob = f"{t_low} {f_low} {c_low[:3500]}"

    # Extract leading numeric prefix (e.g. "1. MRU", "10. Geradores") or trailing Roman/int volume ("Física III", "Livro 2")
    lead_num = 0.0
    m_lead = re.match(r"^\s*0*(\d{1,3})\s*[.)\-–]", (title or stem).strip())
    if m_lead:
        lead_num = float(m_lead.group(1))
    vol_num = 0.0
    m_vol = re.search(
        r"\b(?:vol(?:ume)?\.?|cap(?:[íi]tulo)?\.?|livro|caderno|parte|v\.?|m[oó]dulo|desafio)\s*0*(\d{1,3}|[ivx]{1,4})\b|\b(i{1,3}|iv|v|vi{0,3})\s*$",
        f"{title} {stem}",
        flags=re.IGNORECASE,
    )
    if m_vol:
        vol_num = _roman_or_int_to_float(m_vol.group(1) or m_vol.group(2) or "0")

    # 1) Lições de Física — Universo Narrado (green military helmet cover, COD: LF-...)
    if re.search(r"\bcod:\s*lf[-_]", c_low) or ("lições de física" in blob and "universo narrado" in blob):
        return {
            "series_name": "Lições de Física — Universo Narrado",
            "chapter_number": lead_num or vol_num,
            "chapter_label": f"Lição {int(lead_num)}" if lead_num else "Lição",
            "author": "Universo Narrado",
            "section": "apostilas",
            "category": "Física",
        }

    # 2) Lições de Matemática — Universo Narrado (COD: LM-... or Lições de Matemática / Cálculo)
    if (
        re.search(r"\bcod:\s*lm[-_]", c_low)
        or ("lições de matemática" in blob and "universo narrado" in blob)
        or "lições de cálculo" in blob
        or "licoes de calculo" in blob
    ):
        return {
            "series_name": "Lições de Matemática — Universo Narrado",
            "chapter_number": lead_num or vol_num,
            "chapter_label": f"Lição {int(lead_num)}" if lead_num else "Lição",
            "author": author if (author and author != "Autor desconhecido") else "Universo Narrado",
            "section": "apostilas",
            "category": "Matemática",
        }

    # 3) Desafios — Universo Narrado
    if "questão de desafio" in c_low or re.search(r"\bdesafio\s+0*\d{1,2}\b", f"{t_low} {f_low}"):
        return {
            "series_name": "Desafios — Universo Narrado",
            "chapter_number": vol_num or lead_num,
            "chapter_label": f"Desafio {int(vol_num or lead_num)}" if (vol_num or lead_num) else "Desafio",
            "author": "Universo Narrado",
            "section": "apostilas",
            "category": category if category != "Geral" else "Física",
        }

    # 4) Coleção Poliedro (Sistema de Ensino Poliedro — Pré-Vestibular & Ensino Médio Octa/PV volumes)
    is_poliedro_addr = "nelson d’ávila, 811" in c_low or "nelson d'ávila, 811" in c_low or "nelson d'avila, 811" in c_low
    is_poliedro_brand = any(
        k in blob
        for k in ("sistema de ensino poliedro", "editora poliedro", "poliedro educação", "coleção poliedro", "sistema poliedro")
    ) or ("poliedro" in blob and "poliedros" not in f_low and "poliedros" not in t_low)
    is_poliedro_pv_vol = bool(
        re.match(r"^(?:f[ií]sica|qu[ií]mica|matem[aá]tica|biologia|hist[oó]ria|geografia|portugu[eê]s|gram[aá]tica|literatura|ingl[eê]s)\s+(?:i{1,3}|iv|[1-4])$", stem.strip(), re.I)
        and ("frente 1" in c_low or "shutterstock.com" in c_low or "istockphoto.com" in c_low or "_pv_p" in c_low)
    )
    if is_poliedro_addr or is_poliedro_brand or is_poliedro_pv_vol:
        # Order Poliedro volumes cleanly by subject group + volume number
        subj_offset = {"Matemática": 10, "Física": 20, "Química": 30, "Biologia": 40, "História": 50, "Geografia": 60}.get(category, 80)
        return {
            "series_name": "Coleção Poliedro",
            "chapter_number": float(subj_offset) + (vol_num or 0.0),
            "chapter_label": f"Vol. {int(vol_num)}" if vol_num else "Livro",
            "author": "Sistema Poliedro",
            "section": "apostilas",
            "category": category,
        }

    # 5) RevisaVest
    if "revisavest" in blob:
        return {
            "series_name": "RevisaVest",
            "chapter_number": vol_num or lead_num,
            "chapter_label": category if category != "Geral" else "Resumo",
            "author": "RevisaVest",
            "section": "apostilas",
            "category": category,
        }

    # 6) Revisaço ENEM
    if "revisaço enem" in blob or "revisaco enem" in blob:
        return {
            "series_name": "Revisaço ENEM",
            "chapter_number": vol_num or lead_num,
            "chapter_label": "Guia",
            "author": author,
            "section": "apostilas",
            "category": category,
        }

    # 7) Lista Oficialato
    if "lista oficialato" in blob or "lista_oficialato" in f_low:
        return {
            "series_name": "Lista Oficialato",
            "chapter_number": vol_num or lead_num,
            "chapter_label": "Lista",
            "author": "Lista Oficialato",
            "section": "apostilas",
            "category": "Matemática" if category == "Geral" else category,
        }

    # 8) Resumos à Mão
    if "resumo de matemática a mão" in blob or "resumo de física a mão" in blob or "resumo de fisica a mao" in blob:
        subj_cat = "Física" if "física" in blob or "fisica" in blob else "Matemática"
        subj_off = 10.0 if subj_cat == "Matemática" else 20.0
        return {
            "series_name": "Resumos à Mão",
            "chapter_number": subj_off + (vol_num or lead_num),
            "chapter_label": f"{subj_cat} {int(vol_num)}" if vol_num else subj_cat,
            "author": author,
            "section": "apostilas",
            "category": subj_cat,
        }

    # 9) Mapas da Lulu 3.0
    if "mapas da lulu" in blob:
        return {
            "series_name": "Mapas da Lulu 3.0",
            "chapter_number": vol_num or lead_num,
            "chapter_label": "Mapa Mental",
            "author": "Mapas da Lulu",
            "section": "apostilas",
            "category": category,
        }

    # 10) Curso de Física Básica — Nussenzveig (before Física Clássica so Vol 4 stays with Vols 1-3!)
    if "nussenzveig" in blob or "curso de física básica" in blob or "curso de fisica basica" in blob:
        return {
            "series_name": "Curso de Física Básica — Nussenzveig",
            "chapter_number": vol_num or lead_num,
            "chapter_label": f"Vol. {int(vol_num)}" if vol_num else "Vol.",
            "author": "H. Moysés Nussenzveig",
            "section": "estudos",
            "category": "Física",
        }

    # 11) Um Curso de Cálculo — Guidorizzi (unify casing "cálculo" vs "Cálculo")
    if "um curso de cálculo" in blob or "um curso de calculo" in blob or "guidorizzi" in blob:
        return {
            "series_name": "Um Curso de Cálculo — Guidorizzi",
            "chapter_number": vol_num or lead_num,
            "chapter_label": f"Vol. {int(vol_num)}" if vol_num else "Vol.",
            "author": author if author != "Autor desconhecido" else "Hamilton Luiz Guidorizzi",
            "section": "estudos",
            "category": "Matemática",
        }

    # 12) Física Clássica (unify Volumes + Resoluções + Manual do Professor)
    if "física clássica" in f_low or "fisica classica" in f_low or "física clássica" in t_low or "fisica classica" in t_low:
        return {
            "series_name": "Física Clássica",
            "chapter_number": vol_num or lead_num,
            "chapter_label": f"Vol. {int(vol_num)}" if vol_num else "Vol.",
            "author": author if author != "Autor desconhecido" else "Caio Sérgio Calçada e José Luiz Sampaio",
            "section": "estudos",
            "category": "Física",
        }

    # 11) Coleção Rufino (Elementos da Matemática)
    if "rufino" in f_low or "rufino" in t_low:
        return {
            "series_name": "Coleção Rufino — Elementos da Matemática",
            "chapter_number": vol_num,
            "chapter_label": f"Vol. {int(vol_num)}" if vol_num or "0" in f_low else "Vol.",
            "author": "Marcelo Rufino de Oliveira",
            "section": "estudos",
            "category": "Matemática",
        }

    # 12) POR ASSUNTO — ITA / IME
    if "por assunto" in f_low or "por_assunto" in f_low or "por assunto" in t_low:
        return {
            "series_name": "POR ASSUNTO — ITA / IME",
            "chapter_number": {"Matemática": 1.0, "Física": 2.0, "Química": 3.0}.get(category, 4.0),
            "chapter_label": category,
            "author": author,
            "section": "apostilas",
            "category": category,
        }

    # 13) Tópicos de Física
    if "tópicos de física" in f_low or "topicos de fisica" in f_low or "tópicos de física" in t_low:
        return {
            "series_name": "Tópicos de Física",
            "chapter_number": vol_num,
            "chapter_label": f"Vol. {int(vol_num)}" if vol_num else "Vol.",
            "author": author if author != "Autor desconhecido" else "Gualter, Newton e Helou",
            "section": "estudos",
            "category": "Física",
        }

    # 14) Fundamentos da Matemática Elementar (Iezzi)
    if "fundamentos da matemática elementar" in blob or "fundamentos de matemática elementar" in blob:
        return {
            "series_name": "Fundamentos da Matemática Elementar",
            "chapter_number": vol_num,
            "chapter_label": f"Vol. {int(vol_num)}" if vol_num else "Vol.",
            "author": "Gelson Iezzi",
            "section": "estudos",
            "category": "Matemática",
        }

    # 15) Fundamentos de Física — Halliday & Resnick
    if "halliday" in blob or ("fundamentos de física" in blob and "resnick" in blob):
        return {
            "series_name": "Fundamentos de Física — Halliday & Resnick",
            "chapter_number": vol_num,
            "chapter_label": f"Vol. {int(vol_num)}" if vol_num else "Vol.",
            "author": "Halliday, Resnick e Walker",
            "section": "estudos",
            "category": "Física",
        }

    return {}


def detect_series_and_chapter(title: str, filename: str = "", cover_text: str = "") -> tuple[str, float, str]:
    """
    Detects whether a book is part of a chapter/volume/brand collection so volumes render side-by-side.
    Returns (series_name, chapter_number, chapter_label).
    """
    brand = detect_brand_collection(title=title, filename=filename, cover_text=cover_text)
    if brand.get("series_name"):
        return (
            str(brand["series_name"])[:180],
            float(brand.get("chapter_number") or 0.0),
            str(brand.get("chapter_label") or "")[:60],
        )
    base = Path(filename).stem if filename else title
    candidate = (title or base).strip()
    patterns = [
        r"^(?P<series>.+?)\s*[-–—:.,]?\s*(?P<kind>cap[ií]tulo|cap\.?|vol(?:ume)?\.?|tomo|parte|pt\.?|livro|m[oó]dulo|ed(?:i[cç][aã]o)?|v\.?)\s*0*(?P<num>\d+(?:[.,]\d+)?)\b.*$",
        r"^(?P<series>.+?),\s*0*(?P<num>\d+)\s*[:–—-]\s*.+$",
        r"^(?P<series>.+?)\s*#\s*0*(?P<num>\d+(?:[.,]\d+)?)\b.*$",
        r"^(?P<series>.+?)\s*\(\s*(?P<kind>vol\.?|cap\.?|parte)\s*0*(?P<num>\d+)\s*\).*$",
    ]
    for pat in patterns:
        m = re.match(pat, candidate, flags=re.IGNORECASE)
        if m:
            series = re.sub(r"[\s\-–—:._]+$", "", m.group("series")).strip()
            if len(series) >= 3:
                num_str = m.group("num").replace(",", ".")
                try:
                    num_val = float(num_str)
                except ValueError:
                    num_val = 0.0
                kind_raw = (m.groupdict().get("kind") or "Vol.").strip().rstrip(".")
                k_low = kind_raw.lower()
                if k_low.startswith("cap"):
                    label = f"Cap. {num_str}"
                elif k_low.startswith("vol") or k_low == "v":
                    label = f"Vol. {num_str}"
                elif k_low.startswith("part") or k_low == "pt":
                    label = f"Parte {num_str}"
                elif k_low.startswith("tomo"):
                    label = f"Tomo {num_str}"
                elif k_low.startswith("liv"):
                    label = f"Livro {num_str}"
                else:
                    label = f"{kind_raw.title()} {num_str}"
                return series[:180], num_val, label[:60]
    return "", 0.0, ""


_APOSTILA_KEYWORDS: tuple[str, ...] = (
    "apostila",
    "apostilas",
    "poliedro",
    "bernoulli",
    "hexag",
    "etapa",
    "sistema anglo",
    "anglo ",
    "objetivo",
    "farias brito",
    "ari de sa",
    "sistema sas",
    "sas ",
    "ferretto",
    "estrategia",
    "gran cursos",
    "direcao concursos",
    "material didatico",
    "caderno de aula",
    "livro do aluno",
    "resumao",
    "resumo completo",
    "frente a",
    "frente b",
    "frente c",
    "frente 1",
    "frente 2",
    "frente 3",
    "modulo ",
    "pre-vestibular",
    "pre vestibular",
    "cursinho",
)

_BLOCKED_EXTENSIONS_RX = re.compile(
    r"(?:\.(?:exe|doc|docx|msi|bat|cmd|sh|com|scr|dll|apk|dmg|zip|rar|7z|tar|gz|ppt|pptx|xls|xlsx|odt|rtf|mp4|mkv|avi|mov|mp3|wav|ogg|jpg|jpeg|png|webp|gif))(?:\b|$)",
    flags=re.IGNORECASE,
)

_SIMULADO_BLOCK_RX = re.compile(
    r"(?:\bsimulad[oa]s?\b|\bgabarit[oa]s?\b|\bcaderno\s+de\s+(?:prova|quest[oõ]es)\b|"
    r"\bcart[aã]o[\s_-]?resposta\b|\bfolha\s+de\s+resposta\b|"
    r"\bprova\s+(?:aplicada|objetiva|discursiva|dia\s*\d|azul|amarela|rosa|branca|cinza|verde|fase\s*\d)\b|"
    r"\b(?:1[ªa]|2[ªa]|primeira|segunda)\s+fase\s+(?:19|20)\d{2}\b|"
    r"\b(?:enem|fuvest|unicamp|unesp|ita|ime|afa|espcex|efomm)\s+(?:19|20)\d{2}\s*(?:dia|prova|fase|caderno|gabarito|ppl|libras)\b)",
    flags=re.IGNORECASE,
)


def is_blocked_library_file(
    filename: str,
    topic_hint: str = "",
    caption: str = "",
) -> tuple[bool, str]:
    """
    Strictly blocks non-book files from entering the Library:
    - Rejects .exe, .doc, .docx and anything that is not .pdf or .epub (even double extensions like book.doc.pdf or book.pdf.exe)
    - Rejects simulados, official exams, answer keys (gabaritos), and answer sheets.
    """
    fname = str(filename or "").strip()
    low = fname.lower()
    if _BLOCKED_EXTENSIONS_RX.search(low):
        return True, "Formato bloqueado (.exe/.doc/não-livro)"
    if not low.endswith((".pdf", ".epub")):
        return True, "Apenas arquivos .pdf e .epub são aceitos"

    check_text = db._normalize_text(f"{fname} {topic_hint} {caption}")
    if _SIMULADO_BLOCK_RX.search(check_text):
        return True, "Simulado / prova / gabarito ignorado na Biblioteca"
    return False, ""


def classify_book_section_and_category(
    title: str,
    author: str = "",
    topic_hint: str = "",
    filename: str = "",
) -> tuple[str, str]:
    """Automatically separates 'apostilas', 'estudos' (textbooks by subject), and 'leitura' (Romance, Mangá, etc.)."""
    clean_fname = _strip_language_and_edition_tags(filename)
    hay = db._normalize_text(f"{topic_hint} {title} {author} {clean_fname}")

    # 1) Detect study subject first so both 'apostilas' and 'estudos' get the right subject category
    detected_study_cat = ""
    for cat, kws in _STUDY_KEYWORDS:
        for kw in kws:
            if db._normalize_text(kw) in hay:
                detected_study_cat = cat
                break
        if detected_study_cat:
            break

    th = db._normalize_text(topic_hint)
    if not detected_study_cat and th:
        for cat in STUDY_CATEGORIES:
            if db._normalize_text(cat) in th:
                detected_study_cat = cat
                break

    # 2) Detect Apostilas (separate section from textbooks and leisure reading!)
    is_apostila = any(db._normalize_text(ak) in hay for ak in _APOSTILA_KEYWORDS)
    if is_apostila:
        return "apostilas", (detected_study_cat or "Geral")

    # 3) Detect Leisure / General Reading (Mangá, Romance, Ficção, Clássicos, Biografia...)
    for cat, kws in _LEISURE_KEYWORDS:
        for kw in kws:
            if db._normalize_text(kw) in hay:
                if cat == "Clássicos" and any(x in hay for x in ("enem", "fuvest", "vestibular", "exercicios", "questoes")):
                    return "estudos", "Literatura"
                return "leitura", cat

    if th and any(w in th for w in ("leitura", "romance", "manga", "ficcao", "lazer", "hq", "quadrinho", "literatura geral")):
        return "leitura", "Outros"

    # 4) Study textbook by subject
    if detected_study_cat:
        return "estudos", detected_study_cat

    return "estudos", "Geral"


_LANGUAGE_OR_FORMAT_TAG_RX = re.compile(
    r"\s*[\(\[]\s*(?:portugu[eê]s|portugue_?s|pt[\s_-]?br|pt|ingl[eê]s|english|espanhol|espa[nñ]ol|traduzid[oa]|completo|completa|pdf|epub|ocr|digital|colorido|revisad[oa]|atualizad[oa]|editad[oa]|nova\s+edi[cç][aã]o|\d+[ªaº]?\s*ed\.?)\s*[\)\]]",
    flags=re.IGNORECASE,
)

_JUNK_META_RX = re.compile(
    r"(?:camscanner|adobe\s*scan|tapscanner|scanner|microsoft|word\b|powerpoint|libreoffice|"
    r"untitled|sem\s+t[ií]tulo|document\b|distribu[ií]do\s+por|digitalizado\s+por|escaneado|"
    r"telegram|t\.me/|https?://|www\.|calibre|latex|pdftex|ghostscript|acrobat|"
    r"^(?:admin|user|usuario|usuário|owner|pc|windows|mac|hp|epson|canon|brother|unknown|desconhecido|\d+)$)",
    flags=re.IGNORECASE,
)

_TITLE_INDICATOR_WORDS = (
    "fisica", "mecanica", "eletromagnetismo", "eletrostatica", "eletrodinamica", "otica", "optica",
    "relatividade", "quantica", "termodinamica", "fluidos", "oscilacoes", "ondas", "calor",
    "cinematica", "dinamica", "estatica", "hidrostatica", "gravitacao", "acustica",
    "matematica", "calculo", "algebra", "geometria", "geometricas", "geometrica", "construcoes", "conicas",
    "geo.", "trigonometria", "estatistica", "probabilidade", "combinatoria", "aritmetica", "analise",
    "equacoes", "funcoes", "polinomios", "matrizes", "vetores", "complexos", "limites", "derivadas", "integrais", "demonstracao",
    "quimica", "organica", "inorganica", "estequiometria", "fisico-quimica", "atomistica",
    "biologia", "citologia", "genetica", "ecologia", "fisiologia", "anatomia", "botanica", "zoologia",
    "historia", "geografia", "filosofia", "sociologia", "gramatica", "literatura", "redacao",
    "direito", "constitucional", "administrativo", "penal", "civil", "informatica", "algoritmos",
    "licoes", "curso", "fundamentos", "topicos", "introducao", "principios", "elementos",
    "manual", "tratado", "compendio", "exercicios", "problemas", "questoes", "resolucoes",
    "teoria", "volume", "vol.", "capitulo", "cap.", "parte", "tomo", "edicao", "colecao",
    "moderna", "classica", "basica", "avancada", "elementar", "analitica", "geral", "aplicada",
    "por assunto", "apostila", "resumo", "ita", "ime", "enem", "fuvest", "unicamp", "afa", "espcex",
)

_KNOWN_AUTHOR_HINTS = (
    "nussenzveig", "moyses", "halliday", "resnick", "walker", "tipler", "mosca", "sears", "zemansky",
    "young", "freedman", "ramalho", "nicolau", "toledo", "gualter", "helou", "iezzi", "morgado",
    "guidorizzi", "stewart", "leithold", "lehmann", "spivak", "apostol", "atkins", "feltre",
    "usberco", "salvador", "amabis", "martho", "sonia lopes", "campbell", "bechara", "cegalla",
    "pestana", "guisoli", "renato brito", "rufino", "irodov", "krotov", "saraeva", "feynman",
    "griffiths", "goldstein", "landau", "lifshitz", "alonso", "finn", "boulos", "steinbruch",
    "winterle", "elon", "machado de assis", "clarice lispector", "dostoievski", "tolstoi",
    "tolkien", "asimov", "kafka", "shakespeare", "boris fausto", "marilena chaui", "prof.", "dr.",
)


def _strip_language_and_edition_tags(text: str) -> str:
    s = str(text or "")
    s = _LANGUAGE_OR_FORMAT_TAG_RX.sub(" ", s)
    return re.sub(r"\s{2,}", " ", s).strip()


def _clean_filename_stem(filename: str) -> str:
    """Cleans Telegram message ID prefix, underscore artifacts, and language tags from filename."""
    stem = Path(filename or "").stem
    # Strip leading numeric Telegram message id like '24_Nussenzveig - ...'
    stem = re.sub(r"^\d{1,7}_(?=[A-Za-zÀ-ÿ])", "", stem)
    stem = _strip_language_and_edition_tags(stem)
    # Restore ', ' when filenames replaced commas with '_ ' (e.g. 'Ótica_ Relatividade_ Física Moderna')
    stem = re.sub(r"_\s+", ", ", stem)
    # Repair common ASCII-stripped lowercase Portuguese accents like 'Anali_tica' -> 'Analítica' (never glue ALL-CAPS words like IME_MATEMÁTICA)
    stem = re.sub(r"([a-z])_([a-z])", lambda m: f"{m.group(1)}{m.group(2)}" if m.group(1) in "aeiou" and m.group(2) in "stcdlmnr" else f"{m.group(1)} {m.group(2)}", stem)
    stem = re.sub(r"[_]+", " ", stem)
    stem = re.sub(r"\s{2,}", " ", stem).strip(" -–—.,")
    return stem


def _is_junk_pdf_meta(value: str) -> bool:
    v = str(value or "").strip()
    if not v or len(v) < 2 or len(v) > 180:
        return True
    if re.match(r"^(?:author|creator|producer|title|subject|keywords|moddate|creationdate)\s*:", v, re.I):
        return True
    if re.search(r"\b(?:adobe\s+indesign|wkhtmltopdf|canon\s+ir|acrobat|pdfcreator|ghostscript|calibre|cs[456]\.indd)\b", v, re.I):
        return True
    if v.lower().endswith((".pdf", ".epub", ".doc", ".docx", ".indd", ".ai", ".cdr", ".psd", ".tex", ".odt", ".rtf")):
        return True
    return bool(_JUNK_META_RX.search(v))


def _segment_author_score(segment: str) -> int:
    """
    Positive score => looks like an Author name.
    Negative score => looks like a Book Title / Academic Subject.
    """
    raw = str(segment or "").strip()
    if not raw:
        return 0
    norm = db._normalize_text(raw)
    words = raw.split()
    score = 0

    # Check known textbook/classic author surnames or academic titles (Prof., Dr.)
    for hint in _KNOWN_AUTHOR_HINTS:
        if re.search(rf"(?:^|\W){re.escape(db._normalize_text(hint))}(?:$|\W)", norm):
            score += 5

    # Initials pattern like "H. Moysés", "C. H. Lehmann", "J. R. Taylor"
    if re.search(r"\b[A-Z]\.\s*[A-ZÀ-Ÿ]", raw):
        score += 4

    # Check strong title/subject indicators
    title_hits = 0
    for kw in _TITLE_INDICATOR_WORDS:
        kw_n = db._normalize_text(kw)
        if re.search(rf"(?:^|\W){re.escape(kw_n)}(?:$|\W)", norm):
            title_hits += 1
    if title_hits:
        score -= 5 * title_hits

    # Digits strongly indicate volume/edition/year -> title
    if re.search(r"\d", raw):
        score -= 3

    # Comma-separated list of topics vs authors: if any comma part has title words, strongly title
    if "," in raw and title_hits > 0:
        score -= 4

    # If zero title hits, 1..5 capitalized words looks like a name (especially Brazilian/Portuguese names with de/da/do)
    if title_hits == 0 and 1 <= len(words) <= 5 and not re.search(r"\d", raw):
        cap_words = sum(1 for w in words if w[:1].isupper() or w.lower() in ("e", "de", "da", "do", "dos", "das", "prof.", "dr."))
        if cap_words >= max(1, len(words) - 1):
            score += 2
        if len(words) >= 3 and any(w.lower() in ("de", "da", "do", "dos", "das") for w in words[1:-1]):
            score += 2
        if re.search(r"\be\b", norm) and len(words) <= 6:
            # e.g. "Felipe Guisoli e Prof. Engenheiro" or "Halliday e Resnick"
            score += 1

    return score


def parse_title_author_from_filename(filename: str) -> tuple[str, str]:
    """
    Intelligently extracts (title, author) from filename regardless of whether the filename
    is 'Author - Title', 'Title - Author', 'Title (Author)', or just 'Title'.
    """
    stem = _clean_filename_stem(filename)
    if not stem:
        return "Livro sem título", "Autor desconhecido"

    # Pattern 1: "Title (Author Name)"
    m_paren = re.match(r"^(.{3,}?)\s*\(([A-Za-zÀ-ÿ.\s,&-]{4,70})\)\s*$", stem)
    if m_paren:
        cand_inside = m_paren.group(2).strip()
        if _segment_author_score(cand_inside) >= 2:
            return m_paren.group(1).strip(), cand_inside

    # Pattern 2: "Part A - Part B" (could be Author - Title OR Title - Author OR Title - Subtitle!)
    parts = [p.strip() for p in re.split(r"\s+[-–—]\s+", stem) if p.strip()]
    if len(parts) == 2 and not re.match(r"^(cap|vol|parte|tomo|livro)\b", parts[1], flags=re.I):
        left, right = parts[0], parts[1]
        s_left = _segment_author_score(left)
        s_right = _segment_author_score(right)
        # Left is clearly Author, Right is clearly Title (e.g. "Nussenzveig - Ótica, Relatividade, Física Moderna")
        if s_left >= 2 and s_left > s_right and s_right <= 0:
            return right, left
        # Right is clearly Author, Left is clearly Title (e.g. "Lições de Cálculo - Felipe Guisoli e Prof. Engenheiro")
        if s_right >= 2 and s_right > s_left and s_left <= 0:
            return left, right
        # Tie-breaker if one side has positive author score and other is negative
        if s_left > 0 and s_right < 0:
            return right, left
        if s_right > 0 and s_left < 0:
            return left, right
        # Both sides look like title/subtitle -> keep whole stem as title!
        return stem, "Autor desconhecido"

    return stem, "Autor desconhecido"


def extract_pdf_cip_metadata(file_path: Path) -> dict[str, str]:
    """
    Reads the first 6 pages of a PDF via pdftotext to extract accurate Title and Author
    from standard Brazilian/international Ficha Catalográfica (CIP) blocks, regardless of
    cover layout or messy filenames.
    """
    pdftotext_bin = shutil.which("pdftotext")
    if not pdftotext_bin or not file_path.exists():
        return {}
    try:
        proc = subprocess.run(
            [pdftotext_bin, "-f", "1", "-l", "6", str(file_path), "-"],
            capture_output=True,
            timeout=10,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout:
            return {}
        txt = proc.stdout.decode("utf-8", errors="ignore")
    except Exception:
        return {}

    if len(txt.strip()) < 40:
        return {}

    # 1) Look for standard CIP block: "FICHA CATALOGR..." (tolerate OCR G/C/Q) or "Dados Internacionais de Catalogação"
    cip_match = re.search(
        r"(?:ficha\s+catalo[gcq]r[aá]fica|dados\s+internacionais\s+de\s+cataloga[cç][aã]o|cip[\s-]*brasil)(.{20,1600})",
        txt,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if cip_match:
        block = cip_match.group(1)
        _pub_noise_rx = re.compile(
            r"(?:^\d{5}-\d{3}\b|^tel\.?:|^fone\b|^fax\b|^rua\b|^av\.?\b|^cep\b|www\.|https?://|@|"
            r"^editora\b|^blucher$|^todos os direitos|^é proibida|^segundo o novo|^academia brasileira|"
            r"^s[aã]o paulo\s*-\s*sp\b|^rio de janeiro\s*-\s*rj\b|^contato)",
            flags=re.IGNORECASE,
        )
        lines = [
            re.sub(r"\s+", " ", ln).strip()
            for ln in block.splitlines()
            if ln.strip() and not _pub_noise_rx.search(ln.strip())
        ]
        joined = "\n".join(lines)
        m_aacr = re.search(
            r"(?:^|\n)(?!ISBN|CDD|CDU|Bibliografia|Rua\b|Tel|www\.|http|©|Todos|É proibida|Segundo|Editora|Blucher|1\.\s)"
            r"([A-ZÀ-Ÿ][^\n/]{4,180}(?:\n(?![A-ZÀ-Ÿ][a-zà-ÿ]+,\s+[A-ZÀ-Ÿ]|ISBN|www\.|Rua\b|Tel|Editora)[^\n/]{2,120}){0,2})"
            r"\s*/\s*([A-ZÀ-Ÿ][\s\S]{2,120}?)\.\s*[-–—]\s*(?:\d+\.?\s*ed\.|[A-ZÀ-Ÿ][a-zà-ÿ]+)",
            joined,
            flags=re.MULTILINE,
        )
        if m_aacr:
            raw_title = re.sub(r"\s+", " ", m_aacr.group(1)).strip(" .-–—:")
            raw_author = re.sub(r"\s+", " ", m_aacr.group(2)).strip(" .-–—:")
            if "\n" in m_aacr.group(1):
                t_lines = [x.strip() for x in m_aacr.group(1).splitlines() if x.strip()]
                if len(t_lines) >= 2 and re.match(r"^[A-ZÀ-Ÿ][a-zà-ÿ]+,\s+[A-ZÀ-Ÿ]", t_lines[0]):
                    raw_title = " ".join(t_lines[1:]).strip()
            raw_author = re.sub(r"\s*[-–—]\s*\d+\.?\s*ed.*$", "", raw_author, flags=re.I).strip(" .,-")
            # Fix OCR initial comma like 'H, Moysés' -> 'H. Moysés'
            raw_author = re.sub(r"\b([A-Z]),\s+([A-ZÀ-Ÿ])", r"\1. \2", raw_author)
            if 4 <= len(raw_title) <= 180 and 3 <= len(raw_author) <= 120 and not _is_junk_pdf_meta(raw_title) and not _is_junk_pdf_meta(raw_author):
                raw_title = re.sub(r"\bOtica\b", "Ótica", raw_title)
                raw_title = re.sub(r"\bCurso de f[ií]sica b[aá]sica\b", "Curso de Física Básica", raw_title, flags=re.I)
                return {
                    "title": raw_title,
                    "author": raw_author,
                    "cip_text": block[:500],
                    "cover_text": txt[:3500],
                }

    # 2) Fallback: copyright line "© 2014 H. Moysés Nussenzveig" can supply accurate full author name
    m_copy = re.search(r"©\s*(?:19|20)\d[\d\s]{1,3}\s+([A-ZÀ-Ÿ][A-Za-zÀ-ÿ.,\s]{4,60}?)(?:\n|$|Editora|Ltda|S\.A\.)", txt)
    if m_copy:
        cand_a = re.sub(r"\s+", " ", m_copy.group(1)).strip(" .,-")
        cand_a = re.sub(r"\b([A-Z]),\s+([A-ZÀ-Ÿ])", r"\1. \2", cand_a)
        if _segment_author_score(cand_a) >= 2 and not _is_junk_pdf_meta(cand_a):
            return {"author": cand_a, "cover_text": txt[:3500]}

    return {"cover_text": txt[:3500]}


def extract_pdf_book_metadata(file_path: Path, original_name: str = "") -> dict[str, Any]:
    """Extracts page count, title, and author using CIP (first pages), clean pdfinfo, and semantic filename analysis."""
    fallback_title, fallback_author = parse_title_author_from_filename(original_name or file_path.name)
    title = fallback_title
    author = fallback_author
    total_pages = 1
    extra_hint = ""

    pdfinfo_bin = shutil.which("pdfinfo")
    info_title = ""
    info_author = ""
    if pdfinfo_bin and file_path.exists():
        try:
            proc = subprocess.run(
                [pdfinfo_bin, str(file_path)],
                capture_output=True,
                timeout=12,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout:
                txt = proc.stdout.decode("utf-8", errors="ignore")
                m_pages = re.search(r"^Pages:[ \t]*(\d+)", txt, flags=re.M | re.I)
                if m_pages:
                    total_pages = max(1, int(m_pages.group(1)))
                m_title = re.search(r"^Title:[ \t]*(.+)$", txt, flags=re.M | re.I)
                if m_title:
                    info_title = m_title.group(1).strip()
                m_author = re.search(r"^Author:[ \t]*(.+)$", txt, flags=re.M | re.I)
                if m_author:
                    info_author = m_author.group(1).strip()
        except Exception:
            pass

    # Only trust pdfinfo Title/Author when not junk and not identical spam (e.g. Title == Author == "Distribuido por ...")
    same_spam = bool(info_title and info_author and db._normalize_text(info_title) == db._normalize_text(info_author))
    if not same_spam:
        if info_title and not _is_junk_pdf_meta(info_title):
            title = info_title
        if info_author and not _is_junk_pdf_meta(info_author) and _segment_author_score(info_author) >= 0:
            author = info_author

    # Extract Ficha Catalográfica (CIP) / copyright from first pages — highest accuracy for published books!
    cip = extract_pdf_cip_metadata(file_path)
    if cip.get("title"):
        title = cip["title"]
    if cip.get("author"):
        author = cip["author"]
    if cip.get("cip_text"):
        extra_hint = cip["cip_text"]

    # Final sanity guard: if author accidentally looks much more like a title than title does, swap them!
    if author != "Autor desconhecido":
        s_t = _segment_author_score(title)
        s_a = _segment_author_score(author)
        if s_t >= 3 and s_a <= -3:
            title, author = author, title

    if total_pages <= 1 and file_path.exists():
        # Lightweight regex fallback counting /Type /Page objects
        try:
            raw = file_path.read_bytes()
            cnt = len(re.findall(rb"/Type\s*/Page\b(?!s)", raw))
            if cnt > 0:
                total_pages = cnt
        except Exception:
            pass

    return {
        "title": title,
        "author": author,
        "total_pages": max(1, total_pages),
        "extra_hint": extra_hint,
        "cover_text": str(cip.get("cover_text") or ""),
        "file_format": "pdf",
        "file_size": file_path.stat().st_size if file_path.exists() else 0,
    }


def _epub_find_opf(zf: zipfile.ZipFile) -> tuple[str, ET.Element] | tuple[None, None]:
    names = zf.namelist()
    opf_path = None
    if "META-INF/container.xml" in names:
        try:
            root = ET.fromstring(zf.read("META-INF/container.xml"))
            for el in root.iter():
                if el.tag.endswith("rootfile") and el.attrib.get("full-path"):
                    opf_path = el.attrib["full-path"]
                    break
        except Exception:
            opf_path = None
    if not opf_path:
        for n in names:
            if n.lower().endswith(".opf"):
                opf_path = n
                break
    if not opf_path or opf_path not in names:
        return None, None
    try:
        return opf_path, ET.fromstring(zf.read(opf_path))
    except Exception:
        return None, None


def _epub_resolve_rel(base_opf: str, href: str) -> str:
    href_clean = href.split("#")[0].lstrip("/")
    if "/" not in base_opf:
        return href_clean
    parent = base_opf.rsplit("/", 1)[0]
    parts = (parent + "/" + href_clean).split("/")
    out: list[str] = []
    for p in parts:
        if p in ("", "."):
            continue
        if p == ".." and out:
            out.pop()
        else:
            out.append(p)
    return "/".join(out)


def _strip_html_to_readable_paragraphs(raw_html: str) -> tuple[str, str]:
    """Safely converts EPUB XHTML to clean sanitized HTML (no scripts/styles) and extracts chapter heading."""
    s = re.sub(r"(?is)<(?:script|style|head|svg)[^>]*>.*?</(?:script|style|head|svg)>", "", raw_html)
    # Try to find title from h1/h2/h3
    heading = ""
    mh = re.search(r"(?is)<h[1-3][^>]*>(.*?)</h[1-3]>", s)
    if mh:
        heading = re.sub(r"<[^>]+>", "", mh.group(1))
        heading = html.unescape(re.sub(r"\s+", " ", heading)).strip()[:120]

    # Extract body if present
    mb = re.search(r"(?is)<body[^>]*>(.*)</body>", s)
    if mb:
        s = mb.group(1)

    # Convert block elements into clean paragraph / heading tags (strip attributes to prevent XSS)
    s = re.sub(r"(?is)<h1[^>]*>(.*?)</h1>", lambda m: f"<h2>{html.escape(html.unescape(re.sub(r'<[^>]+>', '', m.group(1))).strip())}</h2>", s)
    s = re.sub(r"(?is)<h[2-6][^>]*>(.*?)</h[2-6]>", lambda m: f"<h3>{html.escape(html.unescape(re.sub(r'<[^>]+>', '', m.group(1))).strip())}</h3>", s)
    # Replace remaining tags with newlines or spacing
    s = re.sub(r"(?i)</?(?:p|div|li|tr|blockquote|br|section|article)[^>]*>", "\n", s)
    # Keep safe inline markers? Simpler and 100% XSS-proof: split paragraphs and escape text, preserving headings
    chunks: list[str] = []
    for line in s.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("<h2>") and line.endswith("</h2>"):
            chunks.append(line)
            continue
        if line.startswith("<h3>") and line.endswith("</h3>"):
            chunks.append(line)
            continue
        plain = html.unescape(re.sub(r"<[^>]+>", "", line))
        plain = re.sub(r"\s+", " ", plain).strip()
        if plain:
            chunks.append(f"<p>{html.escape(plain)}</p>")
    return heading, "\n".join(chunks)


def extract_epub_book_metadata(file_path: Path, original_name: str = "") -> dict[str, Any]:
    """Reads EPUB container/OPF directly via stdlib zipfile + xml.etree (zero extra deps)."""
    fallback_title, fallback_author = parse_title_author_from_filename(original_name or file_path.name)
    title = fallback_title
    author = fallback_author
    total_chars = 0
    chapter_count = 0

    if file_path.exists():
        try:
            with zipfile.ZipFile(file_path, "r") as zf:
                opf_path, root = _epub_find_opf(zf)
                if opf_path and root is not None:
                    for el in root.iter():
                        tag = el.tag.rsplit("}", 1)[-1].lower()
                        txt = (el.text or "").strip()
                        if tag == "title" and txt and title == fallback_title:
                            title = txt[:180]
                        elif tag == "creator" and txt and author == fallback_author:
                            author = txt[:120]
                    manifest: dict[str, str] = {}
                    for el in root.iter():
                        if el.tag.rsplit("}", 1)[-1].lower() == "item":
                            iid = el.attrib.get("id")
                            href = el.attrib.get("href")
                            if iid and href:
                                manifest[iid] = _epub_resolve_rel(opf_path, href)
                    spine_paths: list[str] = []
                    for el in root.iter():
                        if el.tag.rsplit("}", 1)[-1].lower() == "itemref":
                            idref = el.attrib.get("idref")
                            if idref and idref in manifest:
                                spine_paths.append(manifest[idref])
                    chapter_count = len(spine_paths)
                    names_set = set(zf.namelist())
                    for sp in spine_paths[:120]:
                        if sp in names_set:
                            raw = zf.read(sp).decode("utf-8", errors="ignore")
                            plain = re.sub(r"<[^>]+>", " ", raw)
                            total_chars += len(re.sub(r"\s+", " ", plain).strip())
        except Exception:
            pass

    # Standard book page ~= 1,800 characters; at least chapter_count pages
    est_pages = max(1, chapter_count, int(round(total_chars / 1800.0)))
    return {
        "title": title,
        "author": author,
        "total_pages": est_pages,
        "chapter_count": max(1, chapter_count),
        "file_format": "epub",
        "file_size": file_path.stat().st_size if file_path.exists() else 0,
    }


def read_epub_content(file_path: Path, chapter_index: int = 0) -> dict[str, Any]:
    """Returns TOC/chapters list and clean sanitized HTML of the requested EPUB chapter."""
    if not file_path.exists():
        raise ValueError("Arquivo EPUB não encontrado no disco.")
    chapters: list[dict[str, Any]] = []
    with zipfile.ZipFile(file_path, "r") as zf:
        opf_path, root = _epub_find_opf(zf)
        names_set = set(zf.namelist())
        spine_paths: list[str] = []
        if opf_path and root is not None:
            manifest: dict[str, str] = {}
            for el in root.iter():
                if el.tag.rsplit("}", 1)[-1].lower() == "item":
                    iid = el.attrib.get("id")
                    href = el.attrib.get("href")
                    if iid and href:
                        manifest[iid] = _epub_resolve_rel(opf_path, href)
            for el in root.iter():
                if el.tag.rsplit("}", 1)[-1].lower() == "itemref":
                    idref = el.attrib.get("idref")
                    if idref and idref in manifest and manifest[idref] in names_set:
                        spine_paths.append(manifest[idref])
        if not spine_paths:
            spine_paths = sorted(
                n for n in names_set if n.lower().endswith((".xhtml", ".html", ".htm"))
            )
        if not spine_paths:
            raise ValueError("Este EPUB não contém capítulos legíveis.")

        idx = max(0, min(len(spine_paths) - 1, int(chapter_index)))
        current_html = ""
        for i, sp in enumerate(spine_paths):
            raw = zf.read(sp).decode("utf-8", errors="ignore")
            heading, clean_html = _strip_html_to_readable_paragraphs(raw)
            chapters.append(
                {
                    "index": i,
                    "title": heading or f"Capítulo {i + 1}",
                }
            )
            if i == idx:
                current_html = clean_html or "<p>(Capítulo sem texto legível)</p>"

    return {
        "total_chapters": len(chapters),
        "chapter_index": idx,
        "chapter_title": chapters[idx]["title"],
        "chapters": chapters,
        "html": current_html,
    }


def reanalyze_profile_library_books(profile_id: int) -> dict[str, Any]:
    """Re-analyzes title, author, section, category, and series/volume for all local library books of a profile."""
    books = db.list_library_books(profile_id).get("books") or []
    updated_count = 0
    for b in books:
        lp = Path(str(b.get("local_path") or ""))
        if not lp.exists() or not lp.is_file():
            continue
        fmt = str(b.get("file_format") or lp.suffix.lstrip(".")).lower()
        meta = (
            extract_epub_book_metadata(lp, lp.name)
            if fmt == "epub"
            else extract_pdf_book_metadata(lp, lp.name)
        )
        title = str(meta.get("title") or b.get("title") or "Livro").strip()
        author = str(meta.get("author") or "Autor desconhecido").strip()
        cover_txt = str(meta.get("cover_text") or "")
        sec, cat = classify_book_section_and_category(
            title=title,
            author=author,
            topic_hint=f"{meta.get('extra_hint') or ''} {cover_txt[:800]}".strip(),
            filename=lp.name,
        )
        brand_ov = detect_brand_collection(title=title, filename=lp.name, cover_text=cover_txt, author=author, section=sec, category=cat)
        if brand_ov:
            series_name = str(brand_ov.get("series_name") or "")
            ch_num = float(brand_ov.get("chapter_number") or 0.0)
            ch_label = str(brand_ov.get("chapter_label") or "")
            if brand_ov.get("author"):
                author = str(brand_ov["author"])
            if brand_ov.get("section"):
                sec = str(brand_ov["section"])
            if brand_ov.get("category"):
                cat = str(brand_ov["category"])
        else:
            series_name, ch_num, ch_label = detect_series_and_chapter(title, lp.name, cover_txt)
        with db.get_conn() as conn:
            conn.execute(
                """
                UPDATE library_books
                SET title = ?, author = ?, section = ?, category = ?,
                    series_name = ?, chapter_number = ?, chapter_label = ?, total_pages = ?
                WHERE id = ? AND profile_id = ?
                """,
                (
                    title[:220],
                    author[:160],
                    sec,
                    cat[:80],
                    series_name[:180],
                    float(ch_num or 0),
                    ch_label[:60],
                    max(1, int(meta.get("total_pages") or b.get("total_pages") or 1)),
                    int(b["id"]),
                    int(profile_id),
                ),
            )
        updated_count += 1
    return {"checked": len(books), "updated": updated_count}


def register_local_book(
    profile_id: int,
    file_path: Path,
    original_name: str = "",
    title_override: str = "",
    author_override: str = "",
    section_override: str = "",
    category_override: str = "",
    series_override: str = "",
    topic_hint: str = "",
    source_type: str = "local",
    telegram_chat_id: str = "",
    telegram_message_id: int | None = None,
    telegram_topic_id: int | None = None,
) -> dict[str, Any]:
    """Extracts metadata from a PDF or EPUB file and persists it into library_books."""
    blocked, reason = is_blocked_library_file(original_name or file_path.name, topic_hint=topic_hint)
    if blocked:
        raise ValueError(reason)
    ext = (Path(original_name or file_path.name).suffix or file_path.suffix).lower().lstrip(".")
    if ext not in ("pdf", "epub"):
        raise ValueError("A Biblioteca aceita somente arquivos .pdf e .epub.")

    meta = (
        extract_epub_book_metadata(file_path, original_name)
        if ext == "epub"
        else extract_pdf_book_metadata(file_path, original_name)
    )
    title = (title_override or meta["title"] or "Livro").strip()
    author = (author_override or meta["author"] or "Autor desconhecido").strip()

    cover_txt = str(meta.get("cover_text") or "")
    auto_section, auto_category = classify_book_section_and_category(
        title=title,
        author=author,
        topic_hint=f"{topic_hint} {meta.get('extra_hint') or ''} {cover_txt[:800]}".strip(),
        filename=original_name or file_path.name,
    )
    brand_ov = detect_brand_collection(
        title=title,
        filename=original_name or file_path.name,
        cover_text=cover_txt,
        author=author,
        section=auto_section,
        category=auto_category,
    )
    if brand_ov:
        if not author_override and brand_ov.get("author"):
            author = str(brand_ov["author"])
        if brand_ov.get("section"):
            auto_section = str(brand_ov["section"])
        if brand_ov.get("category"):
            auto_category = str(brand_ov["category"])

    sec_ov = section_override.strip().lower()
    section = sec_ov if sec_ov in ("estudos", "apostilas", "leitura") else auto_section
    category = category_override.strip() or auto_category

    auto_series, ch_num, ch_label = detect_series_and_chapter(title, original_name or file_path.name, cover_txt)
    series_name = series_override.strip() or auto_series

    saved = db.create_or_update_library_book(
        profile_id,
        {
            "title": title,
            "author": author,
            "section": section,
            "category": category,
            "series_name": series_name,
            "chapter_number": ch_num,
            "chapter_label": ch_label,
            "file_format": ext,
            "source_type": source_type,
            "local_path": str(file_path.resolve()),
            "telegram_chat_id": telegram_chat_id,
            "telegram_message_id": telegram_message_id,
            "telegram_topic_id": telegram_topic_id,
            "file_size": meta.get("file_size") or 0,
            "total_pages": meta.get("total_pages") or 1,
        },
    )
    # Generate crisp local cover image right away (page 1 of PDF or embedded EPUB cover)
    try:
        cover_path = generate_book_cover_sync(saved)
        if cover_path:
            db.set_library_book_cover_path(profile_id, int(saved["id"]), str(cover_path))
            saved["cover_path"] = str(cover_path)
    except Exception:
        pass
    return saved


def _save_jpeg_resized(raw_bytes: bytes, dest_jpg: Path, max_w: int = 420) -> Path | None:
    try:
        from PIL import Image

        dest_jpg.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(io.BytesIO(raw_bytes)) as im:
            rgb = im.convert("RGB")
            if rgb.width > max_w:
                new_h = max(1, int(round(rgb.height * (max_w / float(rgb.width)))))
                rgb = rgb.resize((max_w, new_h), Image.Resampling.LANCZOS)
            rgb.save(dest_jpg, format="JPEG", quality=84, optimize=True)
        return dest_jpg if dest_jpg.exists() and dest_jpg.stat().st_size > 0 else None
    except Exception:
        return None


def extract_pdf_cover_jpg(pdf_path: Path, dest_jpg: Path, max_size: int = 420) -> Path | None:
    """Renders page 1 of a PDF to a lightweight JPEG cover using pdftoppm."""
    pdftoppm_bin = shutil.which("pdftoppm")
    if not pdftoppm_bin or not pdf_path.exists():
        return None
    dest_jpg.parent.mkdir(parents=True, exist_ok=True)
    stem = str(dest_jpg.with_suffix(""))
    try:
        proc = subprocess.run(
            [pdftoppm_bin, "-jpeg", "-f", "1", "-l", "1", "-scale-to", str(max_size), "-singlefile", str(pdf_path), stem],
            capture_output=True,
            timeout=18,
            check=False,
        )
        if proc.returncode == 0 and dest_jpg.exists() and dest_jpg.stat().st_size > 0:
            return dest_jpg
    except Exception:
        pass
    return None


def extract_epub_cover_jpg(epub_path: Path, dest_jpg: Path, max_w: int = 420) -> Path | None:
    """Extracts the official cover image from inside an EPUB archive and saves it as a compact JPEG."""
    if not epub_path.exists():
        return None
    try:
        with zipfile.ZipFile(epub_path, "r") as zf:
            names = zf.namelist()
            names_set = set(names)
            opf_path, root = _epub_find_opf(zf)
            cover_candidates: list[str] = []

            if opf_path and root is not None:
                cover_meta_id = None
                for el in root.iter():
                    tag = el.tag.rsplit("}", 1)[-1].lower()
                    if tag == "meta" and (el.attrib.get("name") or "").lower() == "cover":
                        cover_meta_id = el.attrib.get("content")
                for el in root.iter():
                    if el.tag.rsplit("}", 1)[-1].lower() != "item":
                        continue
                    href = el.attrib.get("href") or ""
                    media = (el.attrib.get("media-type") or "").lower()
                    props = (el.attrib.get("properties") or "").lower()
                    iid = el.attrib.get("id") or ""
                    if not href:
                        continue
                    resolved = _epub_resolve_rel(opf_path, href)
                    if resolved not in names_set:
                        continue
                    is_img = media.startswith("image/") or href.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))
                    if not is_img:
                        continue
                    if "cover-image" in props or (cover_meta_id and iid == cover_meta_id):
                        cover_candidates.insert(0, resolved)
                    elif "cover" in iid.lower() or "cover" in href.lower() or "capa" in href.lower():
                        cover_candidates.append(resolved)

            if not cover_candidates:
                # Fallback: any image named cover/capa, or first image in the epub
                img_files = [n for n in names if n.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))]
                named = [n for n in img_files if "cover" in n.lower() or "capa" in n.lower()]
                cover_candidates = named + [n for n in img_files if n not in named]

            for cand in cover_candidates[:5]:
                saved = _save_jpeg_resized(zf.read(cand), dest_jpg, max_w=max_w)
                if saved:
                    return saved
    except Exception:
        pass
    return None


def generate_book_cover_sync(book: dict[str, Any]) -> Path | None:
    """Returns existing or newly generated cover JPEG for a library book."""
    existing = str(book.get("cover_path") or "").strip()
    if existing and Path(existing).exists() and Path(existing).stat().st_size > 0:
        return Path(existing)
    fp = Path(book.get("local_path") or "")
    if not fp.exists():
        return None
    dest = COVERS_BOOKS_DIR / f"book_{int(book['id'])}.jpg"
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    if str(book.get("file_format") or "").lower() == "epub":
        return extract_epub_cover_jpg(fp, dest)
    return extract_pdf_cover_jpg(fp, dest)


def make_catalog_id(book: dict[str, Any]) -> str:
    """Builds a stable 12-char catalog ID for a book so shared catalog sync is always idempotent."""
    existing = str(book.get("catalog_id") or "").strip()
    if existing:
        return existing[:64]
    tg_chat = str(book.get("telegram_chat_id") or "").strip()
    tg_msg = book.get("telegram_message_id")
    if tg_chat and tg_msg is not None:
        seed = f"tg:{tg_chat}:{int(tg_msg)}"
    else:
        norm_title = db._normalize_text(str(book.get("title") or ""))
        norm_author = db._normalize_text(str(book.get("author") or ""))
        fmt = str(book.get("file_format") or "pdf").lower()
        size = int(book.get("file_size") or 0)
        seed = f"book:{norm_title}|{norm_author}|{fmt}|{size}"
    return hashlib.sha1(seed.encode("utf-8", errors="ignore")).hexdigest()[:12]


def load_shared_library_catalog() -> dict[str, Any]:
    """Reads the versioned shared library catalog (assets/acervo_biblioteca.json)."""
    if not SHARED_LIBRARY_CATALOG_PATH.exists():
        return {"version": 1, "repo": "bentonydev/MedInteli", "updated_at": "", "books": []}
    try:
        raw = json.loads(SHARED_LIBRARY_CATALOG_PATH.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {"version": 1, "repo": "bentonydev/MedInteli", "updated_at": "", "books": []}
        books = raw.get("books")
        if not isinstance(books, list):
            books = []
        return {
            "version": int(raw.get("version") or 1),
            "repo": str(raw.get("repo") or "bentonydev/MedInteli"),
            "updated_at": str(raw.get("updated_at") or ""),
            "books": [b for b in books if isinstance(b, dict) and str(b.get("remote_url") or "").strip()],
        }
    except Exception:
        return {"version": 1, "repo": "bentonydev/MedInteli", "updated_at": "", "books": []}


def sync_shared_library_catalog_for_profile(
    profile_id: int, include_dismissed: bool = False
) -> dict[str, int]:
    """
    Syncs the shared GitHub Releases library catalog into a user's profile DB.
    Preserves each user's local reading progress and already-cached local files.
    """
    catalog = load_shared_library_catalog()
    books = catalog.get("books") or []
    if include_dismissed:
        db.clear_dismissed_library_catalog_ids(profile_id)
    dismissed = set() if include_dismissed else db.get_dismissed_library_catalog_ids(profile_id)

    synced = 0
    skipped_dismissed = 0
    for item in books:
        cid = str(item.get("catalog_id") or "").strip() or make_catalog_id(item)
        if cid in dismissed:
            skipped_dismissed += 1
            continue
        remote_url = str(item.get("remote_url") or "").strip()
        if not remote_url:
            continue
        db.create_or_update_library_book(
            profile_id,
            {
                "catalog_id": cid,
                "title": str(item.get("title") or "Livro"),
                "author": str(item.get("author") or "Autor desconhecido"),
                "section": str(item.get("section") or "estudos"),
                "category": str(item.get("category") or "Geral"),
                "series_name": str(item.get("series_name") or ""),
                "chapter_number": float(item.get("chapter_number") or 0),
                "chapter_label": str(item.get("chapter_label") or ""),
                "file_format": "epub" if str(item.get("file_format") or "").lower() == "epub" else "pdf",
                "source_type": "acervo",
                "local_path": "",
                "file_size": int(item.get("file_size") or 0),
                "total_pages": max(1, int(item.get("total_pages") or 1)),
                "remote_url": remote_url,
                "cover_url": str(item.get("cover_url") or ""),
                "release_tag": str(item.get("release_tag") or ""),
                "is_shared": 1,
            },
        )
        synced += 1
    return {
        "catalog_total": len(books),
        "synced": synced,
        "skipped_dismissed": skipped_dismissed,
    }


def _download_url_to_file_sync(url: str, dest_path: Path, timeout: int = 120, max_bytes: int = 0) -> Path:
    """Streams an HTTPS URL (e.g. GitHub Release asset) to disk atomically with low RAM usage."""
    if not str(url or "").startswith(("https://", "http://")):
        raise ValueError("URL de download inválida.")
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest_path.with_suffix(dest_path.suffix + ".part")
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "LegacyStudyApp/2.3",
            "Accept": "*/*",
        },
    )
    written = 0
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, open(part_path, "wb") as fout:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                written += len(chunk)
                if max_bytes > 0 and written > max_bytes:
                    raise ValueError("Arquivo excedeu o limite máximo permitido.")
                fout.write(chunk)
        if written == 0:
            part_path.unlink(missing_ok=True)
            raise ValueError("Download retornou arquivo vazio.")
        part_path.replace(dest_path)
        return dest_path
    except Exception:
        part_path.unlink(missing_ok=True)
        raise


async def ensure_book_local_file(profile_id: int, book: dict[str, Any]) -> Path:
    """
    Returns the local file path of a book, downloading it on-demand from GitHub Releases
    into local cache (data/library/shared/) on first open if needed.
    """
    lp_str = str(book.get("local_path") or "").strip()
    if lp_str:
        lp = Path(lp_str)
        if lp.exists() and lp.is_file() and lp.stat().st_size > 0:
            return lp

    remote_url = str(book.get("remote_url") or "").strip()
    if not remote_url:
        raise ValueError("Arquivo do livro não encontrado no disco e sem link do acervo.")

    cid = str(book.get("catalog_id") or "").strip() or make_catalog_id(book)
    ext = "epub" if str(book.get("file_format") or "").lower() == "epub" else "pdf"
    cache_path = SHARED_LIBRARY_CACHE_DIR / f"{cid}.{ext}"

    lock = _BOOK_DOWNLOAD_LOCKS.setdefault(cid, asyncio.Lock())
    async with lock:
        if cache_path.exists() and cache_path.is_file() and cache_path.stat().st_size > 0:
            db.set_library_book_local_path(
                profile_id, int(book["id"]), str(cache_path.resolve()), cache_path.stat().st_size
            )
            return cache_path

        try:
            downloaded = await asyncio.to_thread(
                _download_url_to_file_sync, remote_url, cache_path, 180, 0
            )
        except Exception as exc:
            raise ValueError(
                f"Não foi possível baixar este livro do Acervo Legacy (verifique sua internet): {exc}"
            )

        size_now = downloaded.stat().st_size if downloaded.exists() else 0
        db.set_library_book_local_path(profile_id, int(book["id"]), str(downloaded.resolve()), size_now)
        # Generate crisp cover if missing
        if not str(book.get("cover_path") or "").strip():
            book_copy = {**book, "local_path": str(downloaded.resolve())}
            try:
                cov = await asyncio.to_thread(generate_book_cover_sync, book_copy)
                if cov:
                    db.set_library_book_cover_path(profile_id, int(book["id"]), str(cov))
            except Exception:
                pass
        return downloaded


async def ensure_book_cover(profile_id: int, book: dict[str, Any]) -> Path | None:
    """Gets/generates book cover (local PDF/EPUB cover, GitHub Release cover_url cache, or Telegram thumbnail fallback)."""
    cached = await asyncio.to_thread(generate_book_cover_sync, book)
    if cached:
        if str(book.get("cover_path") or "") != str(cached):
            db.set_library_book_cover_path(profile_id, int(book["id"]), str(cached))
        return cached

    # Shared catalog cover hosted on GitHub Releases (lightweight ~15 KB JPEG, cached locally)
    cover_url = str(book.get("cover_url") or "").strip()
    if cover_url.startswith(("https://", "http://")):
        cid = str(book.get("catalog_id") or "").strip() or make_catalog_id(book)
        dest = COVERS_BOOKS_DIR / f"shared_{cid}.jpg"
        if dest.exists() and dest.stat().st_size > 0:
            db.set_library_book_cover_path(profile_id, int(book["id"]), str(dest))
            return dest
        try:
            async with _COVER_DOWNLOAD_SEMAPHORE:
                if dest.exists() and dest.stat().st_size > 0:
                    db.set_library_book_cover_path(profile_id, int(book["id"]), str(dest))
                    return dest
                got = await asyncio.to_thread(_download_url_to_file_sync, cover_url, dest, 15, 2 * 1024 * 1024)
                if got and got.exists() and got.stat().st_size > 0:
                    db.set_library_book_cover_path(profile_id, int(book["id"]), str(got))
                    return got
        except Exception:
            pass

    # Fallback: fetch the exact Telegram thumbnail if book came from Telegram
    tg_chat = str(book.get("telegram_chat_id") or "").strip()
    tg_msg = book.get("telegram_message_id")
    if tg_chat and tg_msg:
        dest = COVERS_BOOKS_DIR / f"book_{int(book['id'])}.jpg"
        got = await _download_telegram_message_thumb(profile_id, tg_chat, int(tg_msg), dest)
        if got:
            db.set_library_book_cover_path(profile_id, int(book["id"]), str(got))
            return got
    return None


async def _download_telegram_message_thumb(
    profile_id: int, chat_id: str, message_id: int, dest_jpg: Path
) -> Path | None:
    """Downloads ONLY the lightweight Telegram thumbnail (~10 KB) for a video or document message."""
    from app.telegram_service import telegram_manager

    if dest_jpg.exists() and dest_jpg.stat().st_size > 0:
        return dest_jpg
    try:
        st = await telegram_manager.status(profile_id)
        if not st.get("connected"):
            return None
        async with _TG_THUMB_SEMAPHORE:
            if dest_jpg.exists() and dest_jpg.stat().st_size > 0:
                return dest_jpg
            client = await telegram_manager.get_client(profile_id, require_authorized=True)
            entity = await client.get_entity(int(chat_id))
            msg = await client.get_messages(entity, ids=int(message_id))
            if not msg:
                return None
            doc = getattr(msg, "document", None)
            has_thumbs = bool(doc and getattr(doc, "thumbs", None)) or bool(getattr(msg, "photo", None))
            if not has_thumbs:
                return None
            dest_jpg.parent.mkdir(parents=True, exist_ok=True)
            out = await client.download_media(msg, thumb=-1, file=str(dest_jpg))
            if out and Path(out).exists() and Path(out).stat().st_size > 0:
                return Path(out)
    except Exception:
        return None
    return None


async def ensure_lesson_thumb(profile_id: int, lesson: dict[str, Any]) -> Path | None:
    """Gets/caches the real Telegram thumbnail (video or PDF) or local PDF page 1 for a lesson."""
    existing = str(lesson.get("thumb_path") or "").strip()
    if existing and Path(existing).exists() and Path(existing).stat().st_size > 0:
        return Path(existing)

    lid = int(lesson["id"])
    dest = COVERS_LESSONS_DIR / f"lesson_{lid}.jpg"
    if dest.exists() and dest.stat().st_size > 0:
        db.set_lesson_thumb_path(profile_id, lid, str(dest))
        return dest

    # 1) Try Telegram video thumbnail first (exact same thumb shown in Telegram!)
    if lesson.get("video_source") == "telegram" and lesson.get("video_chat_id") and lesson.get("video_message_id"):
        got = await _download_telegram_message_thumb(
            profile_id, str(lesson["video_chat_id"]), int(lesson["video_message_id"]), dest
        )
        if got:
            db.set_lesson_thumb_path(profile_id, lid, str(got))
            return got

    # 2) Try Telegram PDF/material thumbnail
    if lesson.get("pdf_source") == "telegram" and lesson.get("pdf_chat_id") and lesson.get("pdf_message_id"):
        got = await _download_telegram_message_thumb(
            profile_id, str(lesson["pdf_chat_id"]), int(lesson["pdf_message_id"]), dest
        )
        if got:
            db.set_lesson_thumb_path(profile_id, lid, str(got))
            return got

    # 3) Local PDF page 1 fallback
    if lesson.get("pdf_source") == "local" and lesson.get("pdf_path"):
        lp = Path(str(lesson["pdf_path"]))
        if lp.exists() and lp.suffix.lower() == ".pdf":
            got = await asyncio.to_thread(extract_pdf_cover_jpg, lp, dest, 420)
            if got:
                db.set_lesson_thumb_path(profile_id, lid, str(got))
                return got

    return None
