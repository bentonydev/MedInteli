"""Edital parser & role-based subject filter for Brazilian Concursos Públicos (100% local + optional Gemini refinement)."""

from __future__ import annotations

import base64
import io
import json
import re
import shutil
import subprocess
import tempfile
import zlib
from pathlib import Path
from typing import Any

import httpx

from app import database as db

# Canonical Brazilian Concurso Público subjects and matching keywords
CONCURSO_SUBJECT_CATALOG: list[tuple[str, list[str]]] = [
    ("Língua Portuguesa", ["lingua portuguesa", "portugues", "interpretacao de textos", "ortografia", "morfossintaxe", "crase", "concordancia verbal", "regencia verbal"]),
    ("Redação / Prova Discursiva", ["redacao oficial", "prova discursiva", "discursiva", "estudo de caso", "peca tecnica", "redacao"]),
    ("Raciocínio Lógico-Matemático", ["raciocinio logico", "logica proposicional", "matematica basica", "analise combinatoria", "probabilidade", "raciocinio matematico", "matematica"]),
    ("Matemática Financeira", ["matematica financeira", "juros compostos", "juros simples", "amortizacao", "taxa interna de retorno"]),
    ("Estatística", ["estatistica", "estatistica descritiva", "inferencia estatistica", "distribuicao normal", "desvio padrao"]),
    ("Informática", ["nocoes de informatica", "informatica basica", "informatica", "windows", "linux", "microsoft office", "libreoffice", "excel", "navegadores", "seguranca da informacao"]),
    ("Tecnologia da Informação / TI", ["engenharia de software", "desenvolvimento de sistemas", "programacao", "estrutura de dados", "algoritmos", "python", "java", "arquitetura de sistemas", "devops", "scrum", "itil", "cobit"]),
    ("Banco de Dados e Redes", ["banco de dados", "sql", "modelagem de dados", "redes de computadores", "tcp/ip", "cloud computing", "ciencia de dados"]),
    ("Direito Constitucional", ["direito constitucional", "constituicao federal", "direitos e garantias fundamentais", "organizacao do estado", "controle de constitucionalidade", "poder judiciario"]),
    ("Direito Administrativo", ["direito administrativo", "atos administrativos", "licitacoes", "lei 14.133", "lei 8.112", "improbidade administrativa", "poderes administrativos", "servidores publicos", "responsabilidade civil do estado"]),
    ("Direito Penal", ["direito penal", "codigo penal", "crimes contra a administracao publica", "teoria do crime", "ilicitude", "culpabilidade"]),
    ("Direito Processual Penal", ["direito processual penal", "processo penal", "inquerito policial", "prisao em flagrante", "codigo de processo penal", "acao penal"]),
    ("Direito Civil", ["direito civil", "codigo civil", "negocio juridico", "obrigacoes", "contratos civis", "direito das coisas"]),
    ("Direito Processual Civil", ["direito processual civil", "processo civil", "codigo de processo civil", "cpc", "recursos civeis", "peticao inicial"]),
    ("Direito Tributário", ["direito tributario", "sistema tributario nacional", "codigo tributario nacional", "ctn", "impostos", "obrigacao tributaria", "credito tributario"]),
    ("Direito do Trabalho", ["direito do trabalho", "clt", "contrato de trabalho", "relacao de emprego", "fgts"]),
    ("Direito Processual do Trabalho", ["direito processual do trabalho", "processo do trabalho", "justica do trabalho"]),
    ("Direito Previdenciário", ["direito previdenciario", "seguridade social", "inss", "rgps", "beneficios previdenciarios", "lei 8.213", "lei 8.212"]),
    ("Direito Eleitoral", ["direito eleitoral", "codigo eleitoral", "justica eleitoral", "partidos politicos", "inelegibilidades"]),
    ("Direito Empresarial", ["direito empresarial", "direito comercial", "sociedades empresarias", "titulos de credito", "falencia"]),
    ("Direitos Humanos", ["direitos humanos", "declaracao universal dos direitos humanos", "pacto de san jose"]),
    ("Legislação Especial / Extravagante", ["legislacao especial", "legislacao penal especial", "lei de drogas", "lei maria da penha", "estatuto do desarmamento", "abuso de autoridade", "legislacao especifica", "legislacao institucional"]),
    ("Legislação de Trânsito (CTB)", ["legislacao de transito", "codigo de transito brasileiro", "ctb", "resolucoes contran", "infracoes de transito"]),
    ("Administração Geral", ["administracao geral", "teoria geral da administracao", "planejamento estrategico", "gestao por processos", "gestao da qualidade", "pdca"]),
    ("Administração Pública", ["administracao publica", "governanca publica", "gestao publica", "modelo gerencial", "burocracia"]),
    ("AFO (Orçamento Público)", ["administracao financeira e orcamentaria", "orcamento publico", "lei de responsabilidade fiscal", "lrf", "ppa", "ldo", "loa", "despesa publica", "receita publica", "afo"]),
    ("Gestão de Pessoas", ["gestao de pessoas", "comportamento organizacional", "lideranca", "gestao por competencias", "clima organizacional"]),
    ("Arquivologia", ["arquivologia", "gestao de documentos", "tabela de temporalidade", "arquivo permanente", "arquivo corrente"]),
    ("Contabilidade Geral", ["contabilidade geral", "balanco patrimonial", "dre", "lancamentos contabeis", "patrimonio liquido", "cpc"]),
    ("Contabilidade Pública", ["contabilidade publica", "contabilidade aplicada ao setor publico", "casp", "mcasp", "pcasp"]),
    ("Auditoria", ["auditoria governamental", "auditoria fiscal", "auditoria contabil", "auditoria", "controle interno", "controle externo"]),
    ("Economia e Finanças", ["economia", "microeconomia", "macroeconomia", "financas publicas", "politica monetaria", "politica fiscal"]),
    ("Conhecimentos Bancários", ["conhecimentos bancarios", "sistema financeiro nacional", "banco central", "bacen", "selic", "mercado de capitais", "lavagem de dinheiro", "pix"]),
    ("Vendas e Negociação", ["vendas e negociacao", "atendimento ao publico", "tecnicas de vendas", "crm", "codigo de defesa do consumidor"]),
    ("Ética no Serviço Público", ["etica no servico publico", "codigo de etica", "decreto 1.171", "etica e cidadania", "etica"]),
    ("Atualidades", ["atualidades", "conhecimentos gerais", "realidade brasileira", "geopolitica contemporanea"]),
    ("Saúde Pública / SUS", ["saude publica", "sistema unico de saude", "sus", "lei 8.080", "lei 8.142", "epidemiologia", "vigilancia sanitaria"]),
    ("Enfermagem / Clínica", ["enfermagem", "semiologia", "farmacologia", "clinica medica", "urgencia e emergencia", "biosseguranca"]),
    ("Pedagogia / Educação", ["pedagogia", "ldb", "lei 9.394", "bncc", "didatica", "legislacao educacional", "eca", "psicologia da educacao"]),
    ("Língua Inglesa", ["lingua inglesa", "ingles", "compreensao de texto em lingua inglesa"]),
    ("Língua Espanhola", ["lingua espanhola", "espanhol"]),
    ("Física Aplicada", ["fisica aplicada", "cinematica", "dinamica", "leis de newton", "fisica"]),
]

KNOWN_BANCAS: list[tuple[str, list[str]]] = [
    ("Cebraspe (CESPE)", ["cebraspe", "cespe"]),
    ("FGV", ["fundacao getulio vargas", "fgv"]),
    ("FCC", ["fundacao carlos chagas", "fcc"]),
    ("VUNESP", ["vunesp", "fundacao vunesp"]),
    ("CESGRANRIO", ["cesgranrio"]),
    ("IBFC", ["ibfc"]),
    ("Instituto AOCP", ["aocp"]),
    ("QUADRIX", ["quadrix"]),
    ("IADES", ["iades"]),
    ("IDECAN", ["idecan"]),
    ("CONSULPLAN", ["consulplan", "instituto consulplan"]),
    ("FUNDATEC", ["fundatec"]),
    ("FUVEST", ["fuvest"]),
]

_ROLE_HEADER_RE = re.compile(
    r"^(?:"
    r"(?:CARGO|VAGA|PERFIL|EMPREGO|FUN[ÇC][ÃA]O|OP[ÇC][ÃA]O)\s*(?:N[º°.]?\s*)?[A-Z0-9]{0,5}\s*[:\-–—.]\s*(.+)"
    r"|(?:CONHECIMENTOS\s+ESPEC[ÍI]FICOS)\s*[:\-–—]\s*(.+)"
    r"|(?:[0-9]{1,2}(?:\.[0-9]{1,2})?\s*[\-–—.)]\s*)?((?:ANALISTA|T[ÉE]CNICO|AGENTE|DELEGADO|ESCRIV[ÃA]O|PAPILOSCOPISTA|PERITO|AUDITOR|ESCRITUR[ÁA]RIO|PROFESSOR|ENFERMEIRO|M[ÉE]DICO|ADVOGADO|PROCURADOR|DEFENSOR|PROMOTOR|JUIZ|OFICIAL|ASSISTENTE|AUXILIAR|ENGENHEIRO|CONTADOR|PSIC[ÓO]LOGO|POLICIAL|INSPETOR|ESPECIALISTA|GESTOR|PESQUISADOR|BIBLIOTEC[ÁA]RIO|FARMAC[ÊE]UTICO|NUTRICIONISTA|FISCAL)\b[^\n]{2,95})"
    r")$",
    flags=re.IGNORECASE,
)

_BASIC_HEADER_RE = re.compile(
    r"(?:CONHECIMENTOS\s+B[ÁA]SICOS|CONHECIMENTOS\s+GERAIS|PROVA\s+COMUM|COMUM\s+A\s+TODOS\s+OS\s+CARGOS)",
    flags=re.IGNORECASE,
)


def _word_hit(kw: str, norm_text: str) -> bool:
    if not kw:
        return False
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", norm_text))


def detect_subjects_in_text(text: str) -> list[str]:
    norm = db._normalize_text(text)
    if not norm:
        return []
    found: list[tuple[int, str]] = []
    for subj, keywords in CONCURSO_SUBJECT_CATALOG:
        first_pos = None
        for kw in keywords:
            m = re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", norm)
            if m:
                if first_pos is None or m.start() < first_pos:
                    first_pos = m.start()
        if first_pos is not None:
            found.append((first_pos, subj))
    found.sort(key=lambda x: x[0])
    return [s for _, s in found]


def detect_banca(text: str) -> str:
    head = db._normalize_text(text[:12000])
    for label, kws in KNOWN_BANCAS:
        if any(_word_hit(k, head) for k in kws):
            return label
    return ""


def detect_organ_and_title(text: str, explicit_title: str = "") -> tuple[str, str]:
    clean_title = explicit_title.strip()
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()][:25]
    organ = ""
    for ln in lines:
        if re.search(
            r"\b(pol[íi]cia|tribunal|minist[ée]rio|secretaria|prefeitura|receita|banco\s+do\s+brasil|caixa\s+econ[ôo]mica|inss|ibge|banco\s+central|universidade|instituto\s+federal|c[âa]mara|senado|defensoria|procuradoria|conselho|ag[êe]ncia)\b",
            ln,
            flags=re.I,
        ):
            organ = re.sub(r"\s+", " ", ln)[:110]
            break
    if not clean_title:
        for ln in lines:
            if 6 <= len(ln) <= 120 and not re.match(r"^(edital\s+n[º°.]?\s*\d+|p[áa]gina\s+\d+)$", ln, flags=re.I):
                clean_title = re.sub(r"\s+", " ", ln)[:110]
                break
        if not clean_title:
            clean_title = organ or "Edital de Concurso Público"
    return clean_title, organ


def _clean_role_name(raw: str) -> str:
    s = re.sub(r"\s+", " ", raw or "").strip(" :.-–—•\t")
    # Remove trailing page numbers or table-of-contents dots ("..... 42")
    s = re.sub(r"\.{3,}\s*\d+$", "", s).strip()
    s = re.sub(r"\s+\(\d+\s*vagas?\)$", "", s, flags=re.I).strip()
    return s[:110]


def _extract_topics_preview(block: str, limit: int = 8) -> list[str]:
    out: list[str] = []
    for ln in block.splitlines():
        s = re.sub(r"\s+", " ", ln).strip(" -•*:\t")
        if 8 <= len(s) <= 105 and not _ROLE_HEADER_RE.match(s):
            if s not in out:
                out.append(s)
            if len(out) >= limit:
                break
    return out


def parse_edital_text(raw_text: str, explicit_title: str = "") -> dict[str, Any]:
    """
    Parses a Brazilian Concurso Público edital into:
    - title, organ, banca
    - basic_subjects (common to all cargos)
    - roles: list of available vagas/cargos, each with its filtered subjects!
    """
    text = (raw_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    title, organ = detect_organ_and_title(text, explicit_title=explicit_title)
    banca = detect_banca(text)

    lines = text.splitlines()

    # Segment into Basic section + Role sections
    basic_chunks: list[str] = []
    role_blocks: list[tuple[str, list[str]]] = []
    current_mode = "preamble"
    current_role_name = ""
    current_lines: list[str] = []

    def _flush():
        nonlocal current_lines
        if not current_lines:
            return
        joined = "\n".join(current_lines)
        if current_mode == "basic":
            basic_chunks.append(joined)
        elif current_mode == "role" and current_role_name:
            role_blocks.append((current_role_name, list(current_lines)))
        current_lines = []

    for ln in lines:
        stripped = ln.strip()
        if not stripped:
            current_lines.append("")
            continue

        # Check Conhecimentos Básicos header (without a specific cargo attached)
        if _BASIC_HEADER_RE.search(stripped) and len(stripped) <= 95 and not re.search(r"espec[íi]fico", stripped, flags=re.I):
            _flush()
            current_mode = "basic"
            current_role_name = ""
            current_lines = [stripped]
            continue

        # Check Role / Cargo header
        if len(stripped) <= 120:
            m = _ROLE_HEADER_RE.match(stripped)
            if m:
                candidate = _clean_role_name(m.group(1) or m.group(2) or m.group(3) or "")
                # Ignore false-positive full sentences
                if candidate and len(candidate) >= 4 and len(candidate.split()) <= 14 and not candidate.endswith("."):
                    _flush()
                    current_mode = "role"
                    current_role_name = candidate
                    current_lines = []
                    continue

        current_lines.append(stripped)

    _flush()

    basic_subjects = detect_subjects_in_text("\n".join(basic_chunks))

    # Merge duplicate role names (e.g., if a cargo appears in table of vagas and later in conteúdo programático)
    merged_roles: dict[str, dict[str, Any]] = {}
    role_order: list[str] = []
    for r_name, r_lines in role_blocks:
        r_key = db._normalize_text(r_name)
        block_txt = "\n".join(r_lines)
        spec_subjs = detect_subjects_in_text(block_txt)
        if r_key not in merged_roles:
            role_order.append(r_key)
            merged_roles[r_key] = {
                "name": r_name,
                "basic_subjects": list(basic_subjects),
                "specific_subjects": list(spec_subjs),
                "topics_preview": _extract_topics_preview(block_txt),
            }
        else:
            existing = merged_roles[r_key]
            for s in spec_subjs:
                if s not in existing["specific_subjects"]:
                    existing["specific_subjects"].append(s)
            if not existing["topics_preview"]:
                existing["topics_preview"] = _extract_topics_preview(block_txt)

    roles_out: list[dict[str, Any]] = []
    for r_key in role_order:
        r = merged_roles[r_key]
        combined = list(dict.fromkeys(r["basic_subjects"] + r["specific_subjects"]))
        if not combined:
            continue
        r["subjects"] = combined
        roles_out.append(r)

    # Fallback: if no separate cargos were found with subjects, create 1 general role with all detected subjects
    all_detected = detect_subjects_in_text(text)
    if not roles_out:
        fallback_subjects = list(dict.fromkeys(basic_subjects + all_detected)) or [
            "Língua Portuguesa",
            "Raciocínio Lógico-Matemático",
            "Informática",
            "Direito Constitucional",
            "Direito Administrativo",
        ]
        roles_out.append(
            {
                "name": f"Cargo Geral — {title[:60]}",
                "basic_subjects": list(basic_subjects or fallback_subjects[:3]),
                "specific_subjects": [s for s in fallback_subjects if s not in basic_subjects],
                "subjects": fallback_subjects,
                "topics_preview": _extract_topics_preview(text),
            }
        )

    return {
        "title": title,
        "organ": organ,
        "banca": banca,
        "basic_subjects": basic_subjects,
        "roles": roles_out[:25],
    }


def extract_text_from_file_bytes(file_bytes: bytes, filename: str) -> str:
    """Extracts plain text from DOCX, TXT/MD, or PDF bytes without requiring heavy dependencies."""
    ext = Path(filename or "").suffix.lower()
    if ext in (".txt", ".md", ".csv"):
        for enc in ("utf-8", "latin-1", "cp1252"):
            try:
                return file_bytes.decode(enc)
            except UnicodeDecodeError:
                continue
        return file_bytes.decode("utf-8", errors="ignore")

    if ext == ".docx":
        try:
            import docx  # type: ignore

            doc = docx.Document(io.BytesIO(file_bytes))
            parts = [p.text for p in doc.paragraphs if p.text.strip()]
            for tbl in doc.tables:
                for row in tbl.rows:
                    cells = [c.text.strip() for c in row.cells if c.text.strip()]
                    if cells:
                        parts.append(" | ".join(cells))
            return "\n".join(parts)
        except Exception as exc:
            raise ValueError(f"Não foi possível ler o arquivo DOCX: {exc}") from exc

    if ext == ".pdf":
        # Prefer pdftotext when available (fast & exact)
        if shutil.which("pdftotext"):
            with tempfile.TemporaryDirectory(prefix="legacy_edital_") as tmp:
                pdf_p = Path(tmp) / "edital.pdf"
                pdf_p.write_bytes(file_bytes)
                proc = subprocess.run(
                    ["pdftotext", "-layout", str(pdf_p), "-"],
                    capture_output=True,
                    timeout=30,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    return proc.stdout.decode("utf-8", errors="ignore")
        # Pure-Python fallback: decompress FlateDecode streams & extract PDF literal strings
        chunks: list[str] = []
        for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", file_bytes, flags=re.S):
            raw_stream = m.group(1)
            try:
                dec = zlib.decompress(raw_stream)
            except Exception:
                dec = raw_stream
            for tm in re.finditer(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*Tj", dec):
                txt = tm.group(1).decode("latin-1", errors="ignore")
                chunks.append(txt)
        extracted = " ".join(chunks).strip()
        if extracted:
            return extracted
        raise ValueError(
            "Não foi possível extrair texto deste PDF no servidor. Envie o PDF pelo botão do navegador (que usa PDF.js) ou cole o texto do edital."
        )

    return file_bytes.decode("utf-8", errors="ignore")


async def extract_text_from_url(url: str) -> tuple[str, str]:
    clean_url = (url or "").strip()
    if not clean_url.startswith(("http://", "https://")):
        raise ValueError("URL inválida para o edital.")
    async with httpx.AsyncClient(follow_redirects=True, timeout=20.0) as client:
        resp = await client.get(clean_url, headers={"User-Agent": "Legacy-Edital/2.1"})
        if resp.status_code >= 400:
            raise ValueError(f"Erro ao baixar edital da URL (HTTP {resp.status_code}).")
        ct = (resp.headers.get("content-type") or "").lower()
        name = Path(clean_url.split("?")[0]).name or "edital"
        if "pdf" in ct or name.lower().endswith(".pdf"):
            return extract_text_from_file_bytes(resp.content, name if name.lower().endswith(".pdf") else "edital.pdf"), name
        if "word" in ct or name.lower().endswith(".docx"):
            return extract_text_from_file_bytes(resp.content, "edital.docx"), name
        # Strip HTML tags if it's a web page
        text = resp.text
        if "<html" in text.lower() or "<body" in text.lower():
            text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
            text = re.sub(r"(?s)<[^>]+>", "\n", text)
        return text, name


def decode_base64_file(file_b64: str) -> bytes:
    if "," in file_b64 and file_b64.startswith("data:"):
        file_b64 = file_b64.split(",", 1)[1]
    return base64.b64decode(file_b64)
