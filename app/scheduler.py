"""Strategic on-demand study schedule generator, diagnostic learning-level evaluator, and viability analyzer."""

from __future__ import annotations

from collections import deque
from datetime import date, datetime, timedelta
from typing import Any

from app import database as db

# Exact syllabus subjects per specific exam / military concurso (no irrelevant subjects!)
EXAM_SPECIFIC_SUBJECTS: dict[str, dict[str, Any]] = {
    # Carreiras Militares
    "ita": {
        "label": "ITA",
        "track": "militar",
        "keywords": ["ita"],
        "subjects": ["Matemática", "Física", "Química", "Língua Portuguesa", "Inglês", "Redação"],
    },
    "ime": {
        "label": "IME",
        "track": "militar",
        "keywords": ["ime"],
        "subjects": ["Matemática", "Física", "Química", "Língua Portuguesa", "Inglês", "Redação"],
    },
    "afa": {
        "label": "AFA",
        "track": "militar",
        "keywords": ["afa"],
        "subjects": ["Matemática", "Física", "Língua Portuguesa", "Inglês", "Redação"],
    },
    "espcex": {
        "label": "EsPCEx",
        "track": "militar",
        "keywords": ["espcex"],
        "subjects": ["Matemática", "Física", "Química", "Língua Portuguesa", "Redação", "Inglês", "História", "Geografia"],
    },
    "efomm": {
        "label": "EFOMM",
        "track": "militar",
        "keywords": ["efomm"],
        "subjects": ["Matemática", "Física", "Língua Portuguesa", "Inglês", "Redação"],
    },
    "escola_naval": {
        "label": "Escola Naval",
        "track": "militar",
        "keywords": ["escola naval"],
        "subjects": ["Matemática", "Física", "Língua Portuguesa", "Inglês", "Redação"],
    },
    "epcar": {
        "label": "EPCAR",
        "track": "militar",
        "keywords": ["epcar"],
        "subjects": ["Língua Portuguesa", "Matemática", "Inglês", "Redação"],
    },
    "colegio_naval": {
        "label": "Colégio Naval",
        "track": "militar",
        "keywords": ["colegio naval"],
        "subjects": ["Matemática", "Inglês", "Língua Portuguesa", "Redação", "Estudos Sociais (História e Geografia)", "Ciências (Física, Química e Biologia)"],
    },
    "esa": {
        "label": "ESA",
        "track": "militar",
        "keywords": ["esa"],
        "subjects": ["Matemática", "Língua Portuguesa", "Redação", "História do Brasil", "Geografia do Brasil", "Inglês"],
    },
    "eear": {
        "label": "EEAR (CFS)",
        "track": "militar",
        "keywords": ["eear", "cfs"],
        "subjects": ["Língua Portuguesa", "Inglês", "Matemática", "Física"],
    },
    "eam": {
        "label": "EAM",
        "track": "militar",
        "keywords": ["eam", "aprendizes marinheiros"],
        "subjects": ["Língua Portuguesa", "Matemática", "Ciências (Física e Química)", "Inglês"],
    },
    # ENEM
    "enem": {
        "label": "ENEM",
        "track": "enem",
        "keywords": ["enem"],
        "subjects": [
            "Redação",
            "Linguagens e Interpretação",
            "Matemática",
            "Física",
            "Química",
            "Biologia",
            "História",
            "Geografia",
            "Filosofia e Sociologia",
            "Língua Estrangeira (Inglês/Espanhol)",
        ],
    },
    # Vestibulares Tradicionais
    "fuvest": {
        "label": "FUVEST (USP)",
        "track": "vestibular",
        "keywords": ["fuvest", "usp"],
        "subjects": ["Redação", "Língua Portuguesa e Literatura", "Obras Literárias (FUVEST)", "Matemática", "Física", "Química", "Biologia", "História", "Geografia", "Inglês"],
    },
    "unicamp": {
        "label": "UNICAMP",
        "track": "vestibular",
        "keywords": ["unicamp", "comvest"],
        "subjects": ["Redação", "Língua Portuguesa e Literatura", "Obras Literárias (UNICAMP)", "Matemática", "Física", "Química", "Biologia", "História", "Geografia", "Filosofia e Sociologia", "Inglês"],
    },
    "unesp": {
        "label": "UNESP",
        "track": "vestibular",
        "keywords": ["unesp", "vunesp"],
        "subjects": ["Redação", "Língua Portuguesa e Literatura", "Matemática", "Física", "Química", "Biologia", "História", "Geografia", "Filosofia e Sociologia", "Inglês"],
    },
    "uerj": {
        "label": "UERJ",
        "track": "vestibular",
        "keywords": ["uerj"],
        "subjects": ["Redação", "Língua Portuguesa e Literatura", "Obras Literárias (UERJ)", "Matemática", "Física", "Química", "Biologia", "História", "Geografia", "Língua Estrangeira"],
    },
    "uece": {
        "label": "UECE",
        "track": "vestibular",
        "keywords": ["uece"],
        "subjects": ["Redação", "Língua Portuguesa e Literatura", "Matemática", "Física", "Química", "Biologia", "História", "Geografia", "Filosofia e Sociologia", "Língua Estrangeira"],
    },
    "ufpr": {
        "label": "UFPR",
        "track": "vestibular",
        "keywords": ["ufpr"],
        "subjects": ["Redação", "Língua Portuguesa e Literatura", "Obras Literárias (UFPR)", "Matemática", "Física", "Química", "Biologia", "História", "Geografia", "Filosofia e Sociologia", "Língua Estrangeira"],
    },
    "ufrgs": {
        "label": "UFRGS",
        "track": "vestibular",
        "keywords": ["ufrgs"],
        "subjects": ["Redação", "Língua Portuguesa e Literatura", "Obras Literárias (UFRGS)", "Matemática", "Física", "Química", "Biologia", "História", "Geografia", "Língua Estrangeira"],
    },
    "ufsc": {
        "label": "UFSC",
        "track": "vestibular",
        "keywords": ["ufsc"],
        "subjects": ["Redação", "Língua Portuguesa e Literatura", "Obras Literárias (UFSC)", "Matemática", "Física", "Química", "Biologia", "História", "Geografia", "Filosofia e Sociologia", "Língua Estrangeira"],
    },
    "unb": {
        "label": "UnB (Cebraspe)",
        "track": "vestibular",
        "keywords": ["unb", "cebraspe"],
        "subjects": ["Redação", "Língua Portuguesa e Literatura", "Matemática", "Física", "Química", "Biologia", "História", "Geografia", "Filosofia e Sociologia", "Língua Estrangeira"],
    },
    "famerp": {
        "label": "FAMERP / Medicina SP",
        "track": "vestibular",
        "keywords": ["famerp", "famema", "santa casa", "einstein", "unifesp", "puc", "mackenzie"],
        "subjects": ["Redação", "Língua Portuguesa e Literatura", "Matemática", "Física", "Química", "Biologia", "História", "Geografia", "Inglês"],
    },
    # Concursos Públicos (presets comuns — sobrescritos automaticamente pelo Edital/Vaga quando importado!)
    "pf": {
        "label": "Polícia Federal",
        "track": "concurso",
        "keywords": ["policia federal", "pf"],
        "subjects": ["Língua Portuguesa", "Informática", "Contabilidade Geral", "Estatística", "Raciocínio Lógico-Matemático", "Direito Administrativo", "Direito Constitucional", "Direito Penal", "Direito Processual Penal", "Legislação Especial / Extravagante", "Redação / Prova Discursiva"],
    },
    "prf": {
        "label": "PRF",
        "track": "concurso",
        "keywords": ["prf", "policia rodoviaria federal"],
        "subjects": ["Língua Portuguesa", "Raciocínio Lógico-Matemático", "Informática", "Física Aplicada", "Ética no Serviço Público", "Legislação de Trânsito (CTB)", "Direito Administrativo", "Direito Constitucional", "Direito Penal", "Direito Processual Penal", "Direitos Humanos", "Redação / Prova Discursiva"],
    },
    "receita_federal": {
        "label": "Receita Federal / Fiscal",
        "track": "concurso",
        "keywords": ["receita federal", "auditor fiscal", "sefaz", "fiscal"],
        "subjects": ["Língua Portuguesa", "Raciocínio Lógico-Matemático", "Estatística", "Economia e Finanças", "Administração Pública", "Direito Constitucional", "Direito Administrativo", "Direito Tributário", "Contabilidade Geral", "Auditoria", "Legislação Especial / Extravagante"],
    },
    "tribunais": {
        "label": "Tribunais (TRT / TJ / TRE / TRF)",
        "track": "concurso",
        "keywords": ["tribunal", "tribunais", "trt", "tj", "tre", "trf", "analista judiciario", "tecnico judiciario"],
        "subjects": ["Língua Portuguesa", "Raciocínio Lógico-Matemático", "Informática", "Direito Constitucional", "Direito Administrativo", "Direito Civil", "Direito Processual Civil", "Direito Penal", "Direito Processual Penal", "Ética no Serviço Público", "Redação / Prova Discursiva"],
    },
    "bancaria": {
        "label": "Carreira Bancária (BB / Caixa)",
        "track": "concurso",
        "keywords": ["banco do brasil", "caixa", "bancaria", "escriturario", "bnb"],
        "subjects": ["Língua Portuguesa", "Língua Inglesa", "Matemática Financeira", "Raciocínio Lógico-Matemático", "Atualidades", "Conhecimentos Bancários", "Informática", "Vendas e Negociação", "Redação / Prova Discursiva"],
    },
    "inss": {
        "label": "INSS",
        "track": "concurso",
        "keywords": ["inss", "previdenciaria", "seguro social"],
        "subjects": ["Língua Portuguesa", "Ética no Serviço Público", "Direito Constitucional", "Direito Administrativo", "Informática", "Raciocínio Lógico-Matemático", "Direito Previdenciário"],
    },
}


def resolve_exam_subjects(
    exam_categories: list[str] | None,
    exam_name: str = "",
    target_segment: str = "",
) -> dict[str, Any]:
    """
    Returns ONLY the subjects that actually appear on the specific exam/concurso chosen by the candidate.
    """
    cats = [c.lower() for c in (exam_categories or ["enem"]) if c]
    haystack = f" {db._normalize_text(exam_name)} {db._normalize_text(target_segment)} "

    matched_keys: list[str] = []
    for key, spec in EXAM_SPECIFIC_SUBJECTS.items():
        if spec["track"] not in cats:
            continue
        for kw in spec["keywords"]:
            kw_norm = db._normalize_text(kw)
            if kw_norm and f" {kw_norm} " in haystack:
                if key not in matched_keys:
                    matched_keys.append(key)
                break

    subjects: list[str] = []
    labels: list[str] = []
    covered_tracks: set[str] = set()

    for key in matched_keys:
        spec = EXAM_SPECIFIC_SUBJECTS[key]
        covered_tracks.add(spec["track"])
        labels.append(spec["label"])
        for subj in spec["subjects"]:
            if subj not in subjects:
                subjects.append(subj)

    for cat in cats:
        if cat not in covered_tracks:
            track_info = TRACK_CATALOG.get(cat, TRACK_CATALOG["enem"])
            labels.append(track_info["label"])
            for subj in track_info["subjects"]:
                if subj not in subjects:
                    subjects.append(subj)

    return {
        "exam_label": " + ".join(dict.fromkeys(labels)) if labels else "ENEM",
        "matched_exams": matched_keys,
        "subjects": subjects,
    }


# Complete catalog per Exam Track (ENEM, Vestibular, Carreira Militar)
TRACK_CATALOG: dict[str, dict[str, Any]] = {
    "enem": {
        "label": "ENEM",
        "default_exam": "ENEM",
        "segments": [
            "Medicina",
            "Direito",
            "Psicologia",
            "Engenharia",
            "Ciência da Computação",
            "Odontologia",
            "Arquitetura",
            "Enfermagem / Saúde",
            "Administração / Economia",
        ],
        "subjects": [
            "Redação",
            "Matemática",
            "Biologia",
            "Química",
            "Física",
            "Linguagens e Interpretação",
            "História",
            "Geografia",
            "Filosofia e Sociologia",
        ],
    },
    "vestibular": {
        "label": "Vestibular Específico",
        "default_exam": "FUVEST / UECE / UNICAMP",
        "segments": [
            "Medicina",
            "Direito",
            "Psicologia",
            "Engenharia",
            "Ciência da Computação",
            "Odontologia",
            "Economia / Relações Internacionais",
            "Arquitetura",
        ],
        "subjects": [
            "Redação",
            "Língua Portuguesa e Literatura",
            "Obras Literárias",
            "Matemática",
            "Biologia",
            "Química",
            "Física",
            "História",
            "Geografia",
            "Inglês / Língua Estrangeira",
        ],
    },
    "militar": {
        "label": "Carreira Militar",
        "default_exam": "EsPCEx",
        "segments": [
            "ITA",
            "IME",
            "AFA",
            "EsPCEx",
            "EFOMM",
            "Escola Naval",
            "EPCAR",
            "Colégio Naval",
            "ESA",
            "EEAR (CFS)",
            "EAM",
        ],
        "subjects": [
            "Matemática",
            "Física",
            "Química",
            "Língua Portuguesa",
            "Redação",
            "Inglês",
            "História",
            "Geografia",
        ],
    },
    "concurso": {
        "label": "Concursos Públicos",
        "default_exam": "Concurso Público (via Edital)",
        "segments": [
            "Polícia Federal (PF)",
            "PRF",
            "Tribunais (TRT / TJ / TRE / TRF)",
            "Receita Federal / Auditor Fiscal",
            "Banco do Brasil / Caixa",
            "INSS",
            "Técnico / Analista Administrativo",
            "Tecnologia da Informação (TI)",
            "Saúde / Enfermagem / SUS",
            "Magistério / Educação",
        ],
        "subjects": [
            "Língua Portuguesa",
            "Raciocínio Lógico-Matemático",
            "Informática",
            "Direito Constitucional",
            "Direito Administrativo",
            "Ética no Serviço Público",
            "Administração Pública",
            "Atualidades",
            "Redação / Prova Discursiva",
        ],
    },
}

STUDY_REALITY_LABELS: dict[str, dict[str, Any]] = {
    "somente_estuda": {
        "label": "Somente estuda (dedicação integral)",
        "recommended_block_max": 90,
        "fatigue_note": "Você tem dedicação exclusiva — dá para combinar blocos mais profundos de teoria + prática diária e simulados regulares.",
    },
    "escola_faculdade": {
        "label": "Estuda + Ensino Médio ou Faculdade",
        "recommended_block_max": 60,
        "fatigue_note": "Como você concilia com aulas regulares, o cronograma evita sobrecarga e prioriza seus maiores calos e revisões objetivas.",
    },
    "trabalho_parcial": {
        "label": "Estuda + Trabalho (meio período)",
        "recommended_block_max": 50,
        "fatigue_note": "Rotina dividida com trabalho exige foco máximo em alta incidência, blocos curtos de 45–50 min e revisões rápidas.",
    },
    "trabalho_integral": {
        "label": "Estuda + Trabalho (tempo integral)",
        "recommended_block_max": 40,
        "fatigue_note": "Com trabalho em tempo integral, a consistência vence o volume: blocos enxutos de 30–40 min nos dias úteis e aprofundamento no fim de semana.",
    },
}

BLOCKER_STRATEGIES: dict[str, str] = {
    "procrastinacao": "Quebrar tarefas grandes em micro-blocos de entrada (25–35 min) começando por revisão rápida ou aula mais fluida.",
    "constancia": "Manter carga diária realista com margem de folga e usar o reagendamento automático em vez de acumular culpa.",
    "ansiedade_cansaco": "Intercalar matérias pesadas com mais leves e respeitar pausas obrigatórias para preservar clareza mental.",
    "distracoes": "Estudar em tela cheia no player local (sem abas de redes sociais) usando blocos cronometrados.",
    "falta_base": "Dedicar peso extra aos seus calos críticos: assistir com calma, ler o PDF anexado e resolver questões de base antes de avançar.",
    "tempo_prova": "Praticar simulados diagnósticos e parciais cronometrados na aba Simulados controlando min/questão.",
    "retencao": "Seguir rigorosamente os 4 ciclos de Revisão Espaçada (Ebbinghaus: horas depois, 24h, 1 semana e 1 mês).",
    "medo_errar": "Tratar cada erro de questão ou simulado como mapa direto de revisão — errar no treino economiza pontos na prova.",
}

CUTOFF_CONFIG: dict[str, dict[str, Any]] = {
    "baixo": {
        "label": "Baixo corte",
        "practice_multiplier": 1.15,
        "review_every_n": 5,
        "description": "Ritmo sustentável focado em concluir as aulas essenciais e revisões básicas.",
    },
    "medio": {
        "label": "Médio corte",
        "practice_multiplier": 1.35,
        "review_every_n": 4,
        "description": "Equilíbrio entre aulas, leitura de PDFs, exercícios diários e revisões espaçadas.",
    },
    "alto": {
        "label": "Alto corte",
        "practice_multiplier": 1.60,
        "review_every_n": 3,
        "description": "Preparação de alta concorrência (ex.: Medicina / ITA / IME) com foco cirúrgico em calos, questões, Ebbinghaus e simulados.",
    },
}

EXAM_CATEGORY_MULTIPLIER: dict[str, float] = {
    "enem": 1.0,
    "vestibular": 1.05,
    "militar": 1.15,
    "custom": 1.0,
}

# Segment-aware incidence boosters
SEGMENT_INCIDENCE: dict[str, tuple[str, ...]] = {
    "medicina": ("biologia", "quimica", "redacao", "matematica", "fisica"),
    "direito": ("redacao", "portugues", "linguagens", "historia", "filosofia", "sociologia", "geografia"),
    "psicologia": ("redacao", "biologia", "linguagens", "portugues", "historia", "filosofia", "sociologia"),
    "engenharia": ("matematica", "fisica", "quimica", "redacao"),
    "computacao": ("matematica", "fisica", "redacao", "ingles"),
    "ita": ("matematica", "fisica", "quimica", "ingles", "portugues", "redacao"),
    "ime": ("matematica", "fisica", "quimica", "ingles", "portugues", "redacao"),
    "afa": ("matematica", "fisica", "ingles", "portugues", "redacao"),
    "espcex": ("matematica", "fisica", "quimica", "portugues", "redacao", "historia", "geografia", "ingles"),
}


def parse_study_days(raw: str | list[int] | None) -> list[int]:
    if raw is None:
        return [0, 1, 2, 3, 4]
    if isinstance(raw, list):
        days = sorted({int(d) for d in raw if 0 <= int(d) <= 6})
        return days or [0, 1, 2, 3, 4]
    days = sorted({int(x.strip()) for x in str(raw).split(",") if x.strip().isdigit() and 0 <= int(x.strip()) <= 6})
    return days or [0, 1, 2, 3, 4]


def _next_study_date(current: date, study_days: list[int]) -> date:
    d = current
    for _ in range(14):
        if d.weekday() in study_days:
            return d
        d += timedelta(days=1)
    return current


def _count_study_days_between(start_dt: date, end_dt: date, study_days: list[int]) -> int:
    if end_dt < start_dt:
        return 0
    total = 0
    d = start_dt
    while d <= end_dt:
        if d.weekday() in study_days:
            total += 1
        d += timedelta(days=1)
    return total


def evaluate_learning_level(profile: dict[str, Any]) -> dict[str, Any]:
    """
    Combines the student's diagnostic survey + real finished diagnostic/graded simulados
    into a clear, strategic description of their current learning level.
    """
    pid = int(profile["id"])
    diag = profile.get("diagnostic") or {}
    self_level = diag.get("self_level") or "intermediario"
    attempts = db.list_diagnostic_simulado_results(pid)
    graded_attempts = [a for a in attempts if int(a.get("graded_count") or 0) > 0]
    diag_attempts = [a for a in graded_attempts if int(a.get("is_diagnostic") or 0) == 1]

    # Determine diagnostic percentage from real app simulados first, else survey self-reported diagnostic
    accuracy_pct: float | None = None
    source_label = "Autoavaliação inicial"
    latest_sim_title = ""

    if diag_attempts:
        latest = diag_attempts[0]
        accuracy_pct = round((latest["correct_count"] / latest["graded_count"]) * 100.0, 1)
        source_label = f"Simulado Diagnóstico ({latest.get('simulado_title') or latest.get('exam_type')})"
        latest_sim_title = latest.get("simulado_title") or ""
    elif graded_attempts:
        latest = graded_attempts[0]
        accuracy_pct = round((latest["correct_count"] / latest["graded_count"]) * 100.0, 1)
        source_label = f"Último Simulado Corrigido ({latest.get('simulado_title') or latest.get('exam_type')})"
        latest_sim_title = latest.get("simulado_title") or ""
    elif diag.get("diagnostic_done") and diag.get("diagnostic_score_correct") is not None and diag.get("diagnostic_score_total"):
        tot = max(1, int(diag["diagnostic_score_total"]))
        cor = max(0, min(tot, int(diag["diagnostic_score_correct"])))
        accuracy_pct = round((cor / tot) * 100.0, 1)
        source_label = f"Simulado diagnóstico informado ({cor}/{tot})"

    if accuracy_pct is not None:
        if accuracy_pct < 50:
            tier = "Base em Construção"
            tier_code = "base"
            desc = (
                f"Seu diagnóstico atual está em {accuracy_pct}% ({source_label}). "
                "Nesta fase, o maior ganho vem de construir teoria sólida nos fundamentos das matérias de maior peso, "
                "resolver questões guiadas do PDF logo após cada aula e evitar pular etapas."
            )
            recommended_split = "60% teoria + PDF guiado • 25% questões de base • 15% revisão espaçada"
        elif accuracy_pct < 70:
            tier = "Consolidação Intermediária"
            tier_code = "consolidacao"
            desc = (
                f"Seu diagnóstico está em {accuracy_pct}% ({source_label}). "
                "Você já domina parte da base, mas ainda perde pontos importantes nos seus 'calos'. "
                "O foco estratégico é atacar as matérias críticas, manter Ebbinghaus em dia e fazer simulados quinzenais."
            )
            recommended_split = "45% teoria/calos • 35% questões e PDF • 20% revisão + simulados"
        elif accuracy_pct < 82:
            tier = "Nível Competitivo"
            tier_code = "competitivo"
            desc = (
                f"Excelente patamar diagnóstico: {accuracy_pct}% ({source_label}). "
                "Aqui a aprovação se decide nos detalhes, na eliminação dos calos específicos e na gestão do tempo de prova. "
                "Priorize listas difíceis, correção profunda de erros e simulados cronometrados."
            )
            recommended_split = "30% lacunas/calos • 45% questões difíceis e simulados • 25% revisão ativa"
        else:
            tier = "Alta Performance"
            tier_code = "alta_performance"
            desc = (
                f"Nível de ponta: {accuracy_pct}% ({source_label}). "
                "Mantenha retenção máxima com revisões espaçadas, lapide redação e questões de alta complexidade "
                "da banca alvo, simulando condições reais de tempo."
            )
            recommended_split = "20% ajustes finos • 55% simulados e questões difíceis • 25% revisão Ebbinghaus"
    else:
        level_map = {
            "iniciante": (
                "Base em Construção (Sem Simulado Diagnóstico)",
                "base",
                "Você se classificou como iniciante e ainda não registrou um simulado diagnóstico. "
                "Recomendamos iniciar pelos fundamentos dos seus maiores calos e fazer 1 Simulado Diagnóstico na aba Simulados para calibrar seu ponto de partida real.",
                "60% teoria + PDF • 25% questões de base • 15% revisão espaçada",
            ),
            "avancado": (
                "Nível Avançado (Aguardando Simulado Diagnóstico)",
                "competitivo",
                "Você já tem boa base teórica. Faça um Simulado Diagnóstico cronometrado na aba Simulados para mapear com precisão onde estão os últimos pontos que faltam para o corte.",
                "30% lacunas • 45% prática/simulados • 25% revisão ativa",
            ),
            "intermediario": (
                "Consolidação Intermediária (Aguardando Simulado Diagnóstico)",
                "consolidacao",
                "Você possui base parcial. O cronograma vai priorizar seus maiores calos por matéria; faça um Simulado Diagnóstico na aba Simulados para acompanhar sua evolução real em %.",
                "45% teoria/calos • 35% questões/PDF • 20% revisão espaçada",
            ),
        }
        tier, tier_code, desc, recommended_split = level_map.get(self_level, level_map["intermediario"])

    return {
        "tier": tier,
        "tier_code": tier_code,
        "accuracy_pct": accuracy_pct,
        "source_label": source_label,
        "latest_simulado": latest_sim_title,
        "diagnostic_simulados_count": len(diag_attempts),
        "total_graded_simulados": len(graded_attempts),
        "needs_diagnostic_simulado": accuracy_pct is None,
        "description": desc,
        "recommended_split": recommended_split,
    }


def _match_course_to_subject_difficulty(
    course_name: str, subject_difficulties: dict[str, str]
) -> tuple[str, str]:
    """Matches a course name (e.g. 'Redação - Aníbal') to the user's subject difficulty rating."""
    norm_course = db._normalize_text(course_name)
    if not subject_difficulties or not norm_course:
        return ("", "medio")
    for subj, level in subject_difficulties.items():
        norm_subj = db._normalize_text(subj)
        subj_tokens = [t for t in norm_subj.split() if len(t) >= 4]
        if norm_subj and (norm_subj in norm_course or any(t in norm_course for t in subj_tokens)):
            return (subj, level)
    return ("", "medio")


def _course_strategic_weight(
    course: dict[str, Any],
    exam_category: str,
    target_segment: str,
    subject_difficulties: dict[str, str],
) -> tuple[int, str]:
    """
    Returns (weight 1..4, strategic_reason) blending:
    - Student's 'calos' (critico=4, dificuldade=3, medio=2, forte=1)
    - Target segment & exam incidence (e.g. Medicina -> Biologia/Química/Redação/Matemática)
    - Explicit course priority
    """
    base_prio = int(course.get("priority", 2) or 2)
    matched_subj, diff_level = _match_course_to_subject_difficulty(
        course.get("name", ""), subject_difficulties
    )

    reason_parts: list[str] = []
    weight = base_prio

    if diff_level == "critico":
        weight = 4
        reason_parts.append(f"Calo crítico ({matched_subj})")
    elif diff_level == "dificuldade":
        weight = max(weight, 3)
        reason_parts.append(f"Dificuldade ({matched_subj})")
    elif diff_level == "forte":
        weight = min(weight, 1)
        reason_parts.append(f"Ponto forte ({matched_subj} — manutenção)")

    # Incidence boost based on segment + exam category
    norm_seg = db._normalize_text(target_segment)
    norm_course = db._normalize_text(course.get("name", ""))
    high_keys: tuple[str, ...] = ()
    for seg_k, keys in SEGMENT_INCIDENCE.items():
        if seg_k in norm_seg:
            high_keys = keys
            break
    if not high_keys:
        high_keys = (
            ("matematica", "fisica", "quimica", "redacao")
            if exam_category == "militar"
            else ("redacao", "matematica", "biologia", "quimica", "fisica")
        )

    if any(k in norm_course for k in high_keys[:3]):
        weight = min(4, max(weight, 3))
        reason_parts.append(f"Alta incidência ({target_segment or exam_category.upper()})")

    return weight, (" • ".join(reason_parts) or "Prioridade padrão")


def analyze_schedule_viability(
    profile_id: int,
    area_ids: list[int] | None = None,
    start_date_str: str | None = None,
    study_days: list[int] | None = None,
    daily_minutes: int | None = None,
    exam_category: str | None = None,
    exam_name: str | None = None,
    cutoff_level: str | None = None,
    exam_date_str: str | None = None,
) -> dict[str, Any]:
    """
    Full strategic analysis combining:
    - Course size (pending hours + PDFs)
    - Exam track, target segment & cutoff level
    - Learning level from diagnostic simulados
    - Student's routine reality (study-only vs school/work)
    - Subject difficulties ('calos') and personal blockers
    """
    profile = db.get_profile(profile_id)
    if not profile:
        raise ValueError("Perfil não encontrado.")

    diag = profile.get("diagnostic") or {}
    subject_diffs: dict[str, str] = diag.get("subject_difficulties") or {}
    blockers: list[str] = diag.get("blockers") or []
    study_only = profile.get("study_only") or "somente_estuda"
    reality_cfg = STUDY_REALITY_LABELS.get(study_only, STUDY_REALITY_LABELS["somente_estuda"])
    target_segment = profile.get("target_segment") or ""

    days_allowed = parse_study_days(study_days if study_days is not None else profile.get("study_days"))
    cap_minutes = max(15, int(daily_minutes or profile.get("daily_minutes") or 90))
    cat = (exam_category or profile.get("exam_category") or "enem").lower()
    ename = exam_name or profile.get("exam_name") or "ENEM"
    cutoff = (cutoff_level or profile.get("cutoff_level") or "medio").lower()
    if cutoff not in CUTOFF_CONFIG:
        cutoff = "medio"
    target_date_str = exam_date_str if exam_date_str is not None else (profile.get("exam_date") or "")
    start_dt = date.fromisoformat(start_date_str) if start_date_str else datetime.now().date()

    learning_level = evaluate_learning_level(profile)
    courses = db.list_areas(profile_id)
    if area_ids:
        id_set = set(area_ids)
        courses = [c for c in courses if c["id"] in id_set]

    pending_lesson_minutes = 0
    pending_lessons_count = 0
    pdf_lessons_count = 0
    max_single_lesson_min = 0
    course_breakdown = []

    for c in courses:
        pending = db.list_lessons(profile_id, area_id=c["id"], only_pending=True)
        c_min = sum(int(l.get("estimated_minutes") or 30) for l in pending)
        c_pdfs = sum(1 for l in pending if l.get("pdf_source"))
        for l in pending:
            max_single_lesson_min = max(max_single_lesson_min, int(l.get("estimated_minutes") or 30))
        pending_lesson_minutes += c_min
        pending_lessons_count += len(pending)
        pdf_lessons_count += c_pdfs
        w, reason = _course_strategic_weight(c, cat, target_segment, subject_diffs)
        course_breakdown.append(
            {
                "course_id": c["id"],
                "name": c["name"],
                "pending_lessons": len(pending),
                "pending_hours": round(c_min / 60.0, 1),
                "pdf_count": c_pdfs,
                "incidence_weight": w,
                "strategic_reason": reason,
            }
        )

    cutoff_cfg = CUTOFF_CONFIG[cutoff]
    multiplier = cutoff_cfg["practice_multiplier"] * EXAM_CATEGORY_MULTIPLIER.get(cat, 1.0)
    # Base-building students or high-difficulty calos need ~10% extra reinforcement time
    if learning_level["tier_code"] == "base":
        multiplier += 0.10
    required_minutes = int(round(pending_lesson_minutes * multiplier))
    if pdf_lessons_count > 0:
        required_minutes += pdf_lessons_count * 15

    required_days_needed = max(1, (required_minutes + cap_minutes - 1) // cap_minutes) if required_minutes > 0 else 0
    weekly_capacity_min = len(days_allowed) * cap_minutes
    estimated_weeks = round(required_minutes / max(1, weekly_capacity_min), 1) if required_minutes > 0 else 0.0

    projected_end = start_dt
    if required_days_needed > 0:
        counted = 0
        d = start_dt
        while counted < required_days_needed:
            if d.weekday() in days_allowed:
                counted += 1
                projected_end = d
            d += timedelta(days=1)

    alerts: list[dict[str, Any]] = []
    status = "confortavel"
    available_minutes = None
    study_days_until_exam = None
    deficit_minutes = 0
    recommended_daily_minutes = cap_minutes

    if target_date_str:
        try:
            exam_dt = date.fromisoformat(target_date_str)
            study_days_until_exam = _count_study_days_between(start_dt, exam_dt, days_allowed)
            available_minutes = study_days_until_exam * cap_minutes
            if study_days_until_exam == 0 and required_minutes > 0:
                status = "insuficiente"
                deficit_minutes = required_minutes
                alerts.append(
                    {
                        "level": "danger",
                        "title": "Data-alvo já passou ou sem dias de estudo disponíveis",
                        "message": "Ajuste a data da prova ou inclua mais dias da semana na sua rotina.",
                    }
                )
            elif required_minutes > available_minutes:
                status = "insuficiente"
                deficit_minutes = required_minutes - available_minutes
                recommended_daily_minutes = min(
                    480, max(cap_minutes + 15, (required_minutes + study_days_until_exam - 1) // study_days_until_exam)
                )
                extra_tip = (
                    "Como você concilia estudos com trabalho/aulas, considere priorizar primeiro seus calos críticos e matérias de maior incidência."
                    if study_only != "somente_estuda"
                    else f"Sugestão: elevar para ~{recommended_daily_minutes} min/dia ou adicionar mais dias na semana."
                )
                alerts.append(
                    {
                        "level": "danger",
                        "title": f"Tempo insuficiente para {ename}{' — ' + target_segment if target_segment else ''} ({cutoff_cfg['label']})",
                        "message": (
                            f"Os cursos selecionados exigem ~{round(required_minutes / 60, 1)}h "
                            f"(aulas + PDFs/prática + revisões), mas sua rotina até {target_date_str} "
                            f"oferece {round(available_minutes / 60, 1)}h (faltam ~{round(deficit_minutes / 60, 1)}h). {extra_tip}"
                        ),
                    }
                )
            elif required_minutes > available_minutes * 0.85:
                status = "apertado"
                alerts.append(
                    {
                        "level": "warning",
                        "title": "Margem apertada até a data da prova",
                        "message": (
                            f"Você usará {round((required_minutes / max(1, available_minutes)) * 100)}% do tempo disponível "
                            f"até {target_date_str}. Proteja seus blocos de revisão espaçada."
                        ),
                    }
                )
        except ValueError:
            pass

    if max_single_lesson_min > cap_minutes and pending_lessons_count > 0:
        alerts.append(
            {
                "level": "warning",
                "title": "Aulas maiores que seu bloco diário",
                "message": (
                    f"Há aulas de até {max_single_lesson_min} min nos cursos importados, acima dos seus {cap_minutes} min/dia. "
                    "Divida aulas longas em 2 sessões ou reserve o fim de semana para elas."
                ),
            }
        )

    critical_subjects = [s for s, lvl in subject_diffs.items() if lvl == "critico"]
    difficulty_subjects = [s for s, lvl in subject_diffs.items() if lvl == "dificuldade"]
    strong_subjects = [s for s, lvl in subject_diffs.items() if lvl == "forte"]
    blocker_actions = [
        {"key": k, "strategy": BLOCKER_STRATEGIES[k]} for k in blockers if k in BLOCKER_STRATEGIES
    ]

    return {
        "status": status,
        "exam_category": cat,
        "exam_name": ename,
        "target_segment": target_segment,
        "cutoff_level": cutoff,
        "cutoff_label": cutoff_cfg["label"],
        "cutoff_description": cutoff_cfg["description"],
        "exam_date": target_date_str,
        "study_only": study_only,
        "study_reality_label": reality_cfg["label"],
        "study_reality_note": reality_cfg["fatigue_note"],
        "preferred_shift": diag.get("preferred_shift") or "manha",
        "diagnostic_completed": bool(profile.get("diagnostic_completed")),
        "learning_level": learning_level,
        "critical_subjects": critical_subjects,
        "difficulty_subjects": difficulty_subjects,
        "strong_subjects": strong_subjects,
        "blockers_feeling": diag.get("blockers_feeling") or "",
        "blocker_strategies": blocker_actions,
        "daily_minutes": cap_minutes,
        "study_days": days_allowed,
        "pending_lessons_count": pending_lessons_count,
        "pending_video_hours": round(pending_lesson_minutes / 60.0, 1),
        "required_minutes": required_minutes,
        "required_hours": round(required_minutes / 60.0, 1),
        "available_minutes": available_minutes,
        "available_hours": round(available_minutes / 60.0, 1) if available_minutes is not None else None,
        "deficit_hours": round(deficit_minutes / 60.0, 1) if deficit_minutes > 0 else 0.0,
        "recommended_daily_minutes": recommended_daily_minutes,
        "estimated_weeks": estimated_weeks,
        "projected_end_date": projected_end.isoformat(),
        "courses_breakdown": course_breakdown,
        "alerts": alerts,
    }


def generate_on_demand_schedule(
    profile_id: int,
    area_ids: list[int] | None = None,
    start_date_str: str | None = None,
    study_days: list[int] | None = None,
    daily_minutes: int | None = None,
    replace_pending: bool = True,
    include_reviews: bool = True,
    interleave_areas: bool = True,
    exam_category: str | None = None,
    exam_name: str | None = None,
    cutoff_level: str | None = None,
    exam_date_str: str | None = None,
) -> dict[str, Any]:
    """Generates a truly strategic schedule weighted by 'calos', segment incidence, learning level & routine."""
    profile = db.get_profile(profile_id)
    if not profile:
        raise ValueError("Perfil não encontrado.")

    diag = profile.get("diagnostic") or {}
    subject_diffs: dict[str, str] = diag.get("subject_difficulties") or {}
    blockers: list[str] = diag.get("blockers") or []
    target_segment = profile.get("target_segment") or ""

    days_allowed = parse_study_days(study_days if study_days is not None else profile["study_days"])
    cap_minutes = max(15, int(daily_minutes or profile["daily_minutes"] or 90))
    cat = (exam_category or profile.get("exam_category") or "enem").lower()
    cutoff = (cutoff_level or profile.get("cutoff_level") or "medio").lower()
    if cutoff not in CUTOFF_CONFIG:
        cutoff = "medio"
    cutoff_cfg = CUTOFF_CONFIG[cutoff]
    start_dt = date.fromisoformat(start_date_str) if start_date_str else datetime.now().date()

    viability = analyze_schedule_viability(
        profile_id=profile_id,
        area_ids=area_ids,
        start_date_str=start_date_str,
        study_days=days_allowed,
        daily_minutes=cap_minutes,
        exam_category=cat,
        exam_name=exam_name,
        cutoff_level=cutoff,
        exam_date_str=exam_date_str,
    )

    areas = db.list_areas(profile_id)
    if area_ids:
        area_set = set(area_ids)
        areas = [a for a in areas if a["id"] in area_set]
    if not areas:
        return {
            "created": 0,
            "items": [],
            "viability": viability,
            "message": "Nenhum curso selecionado ou importado do Telegram ainda.",
        }

    # Compute strategic weight for each course (calos críticos get weight 4, dificuldades 3, etc.)
    course_weights: dict[int, tuple[int, str]] = {}
    for a in areas:
        course_weights[a["id"]] = _course_strategic_weight(a, cat, target_segment, subject_diffs)

    areas.sort(key=lambda a: (-course_weights[a["id"]][0], int(a.get("position", 0))))

    if replace_pending:
        if area_ids:
            for aid in area_ids:
                db.clear_pending_schedule(profile_id, area_id=aid, from_date=start_dt.isoformat())
        else:
            db.clear_pending_schedule(profile_id, from_date=start_dt.isoformat())

    queues: list[tuple[dict[str, Any], deque[dict[str, Any]]]] = []
    for area in areas:
        pending_lessons = db.list_lessons(profile_id, area_id=area["id"], only_pending=True)
        if pending_lessons:
            queues.append((area, deque(pending_lessons)))

    if not queues:
        return {
            "created": 0,
            "items": [],
            "viability": viability,
            "message": "Todas as aulas dos cursos selecionados já estão concluídas.",
        }

    ordered_tasks: list[dict[str, Any]] = []
    if interleave_areas:
        while any(q for _, q in queues):
            for area, q in queues:
                weight, reason = course_weights[area["id"]]
                # Critical calos get 2 lessons per rotation; strong subjects get 1
                take = 2 if weight >= 3 else 1
                for _ in range(take):
                    if not q:
                        break
                    lesson = q.popleft()
                    ordered_tasks.append(
                        {"area": area, "lesson": lesson, "type": "aula", "reason": reason, "weight": weight}
                    )
    else:
        for area, q in queues:
            weight, reason = course_weights[area["id"]]
            while q:
                lesson = q.popleft()
                ordered_tasks.append(
                    {"area": area, "lesson": lesson, "type": "aula", "reason": reason, "weight": weight}
                )

    if include_reviews:
        # Increase review cadence if student reports retention blocker
        review_every = max(2, cutoff_cfg["review_every_n"] - (1 if "retencao" in blockers else 0))
        with_reviews: list[dict[str, Any]] = []
        area_counts: dict[int, int] = {}
        for task in ordered_tasks:
            with_reviews.append(task)
            aid = task["area"]["id"]
            area_counts[aid] = area_counts.get(aid, 0) + 1
            # Critical calos get extra frequent review/practice checkpoints
            effective_every = max(2, review_every - 1) if task["weight"] >= 4 else review_every
            if area_counts[aid] % effective_every == 0:
                with_reviews.append(
                    {
                        "area": task["area"],
                        "lesson": None,
                        "type": "revisao",
                        "title": f"Revisão estratégica & Questões — {task['area']['name']} (bloco {area_counts[aid] // effective_every})",
                        "minutes": min(35 if cutoff == "alto" or task["weight"] >= 4 else 25, cap_minutes),
                        "reason": task["reason"],
                        "weight": task["weight"],
                    }
                )
        ordered_tasks = with_reviews

    existing_load: dict[str, int] = {}
    for item in db.list_schedule(profile_id, start_date=start_dt.isoformat()):
        if item["status"] in ("pendente", "em_andamento"):
            existing_load[item["scheduled_date"]] = existing_load.get(item["scheduled_date"], 0) + int(
                item["planned_minutes"]
            )

    current_day = _next_study_date(start_dt, days_allowed)
    day_positions: dict[str, int] = {}
    created_items: list[dict[str, Any]] = []

    for task in ordered_tasks:
        lesson = task["lesson"]
        area = task["area"]
        minutes = int(lesson["estimated_minutes"]) if lesson else int(task.get("minutes", 25))
        title = lesson["title"] if lesson else task["title"]

        while True:
            day_str = current_day.isoformat()
            used = existing_load.get(day_str, 0)
            if used == 0 or used + minutes <= cap_minutes:
                break
            current_day = _next_study_date(current_day + timedelta(days=1), days_allowed)

        day_str = current_day.isoformat()
        pos = day_positions.get(day_str, 0)
        day_positions[day_str] = pos + 1
        existing_load[day_str] = existing_load.get(day_str, 0) + minutes

        notes_parts = []
        if task.get("weight", 2) >= 4:
            notes_parts.append(f"FOCO CRÍTICO ({task.get('reason')})")
        elif task.get("weight", 2) == 3 and task.get("reason") != "Prioridade padrão":
            notes_parts.append(task.get("reason", ""))
        if task["type"] == "revisao":
            notes_parts.append(f"Revisão espaçada ({cutoff_cfg['label']})")
        elif lesson and lesson.get("pdf_source"):
            notes_parts.append(f"PDF: {lesson.get('pdf_title') or 'material anexado'}")

        created = db.create_schedule_item(
            profile_id,
            {
                "area_id": area["id"],
                "lesson_id": lesson["id"] if lesson else None,
                "title": title,
                "scheduled_date": day_str,
                "planned_minutes": minutes,
                "item_type": task["type"],
                "status": "pendente",
                "notes": " • ".join(p for p in notes_parts if p),
                "position": pos,
            },
        )
        created_items.append(created)

    return {
        "created": len(created_items),
        "start_date": start_dt.isoformat(),
        "end_date": created_items[-1]["scheduled_date"] if created_items else start_dt.isoformat(),
        "daily_minutes": cap_minutes,
        "study_days": days_allowed,
        "viability": viability,
        "items": created_items,
    }


def reschedule_overdue_items(
    profile_id: int,
    start_date_str: str | None = None,
    study_days: list[int] | None = None,
    daily_minutes: int | None = None,
) -> dict[str, Any]:
    """Moves all overdue pending items forward starting from today/start_date respecting daily capacity."""
    profile = db.get_profile(profile_id)
    if not profile:
        raise ValueError("Perfil não encontrado.")

    today_dt = datetime.now().date()
    start_dt = date.fromisoformat(start_date_str) if start_date_str else today_dt
    days_allowed = parse_study_days(study_days if study_days is not None else profile["study_days"])
    cap_minutes = max(15, int(daily_minutes or profile["daily_minutes"] or 90))

    all_pending = db.list_schedule(profile_id, status="pendente")
    overdue = [i for i in all_pending if i["scheduled_date"] < start_dt.isoformat()]
    if not overdue:
        return {"rescheduled": 0, "items": [], "message": "Nenhuma aula atrasada encontrada."}

    existing_load: dict[str, int] = {}
    for item in all_pending:
        if item["scheduled_date"] >= start_dt.isoformat():
            existing_load[item["scheduled_date"]] = existing_load.get(item["scheduled_date"], 0) + int(
                item["planned_minutes"]
            )

    current_day = _next_study_date(start_dt, days_allowed)
    updated: list[dict[str, Any]] = []
    for item in overdue:
        minutes = int(item["planned_minutes"])
        while True:
            day_str = current_day.isoformat()
            used = existing_load.get(day_str, 0)
            if used == 0 or used + minutes <= cap_minutes:
                break
            current_day = _next_study_date(current_day + timedelta(days=1), days_allowed)

        day_str = current_day.isoformat()
        existing_load[day_str] = existing_load.get(day_str, 0) + minutes
        res = db.update_schedule_item(profile_id, item["id"], {"scheduled_date": day_str})
        if res:
            updated.append(res)

    return {"rescheduled": len(updated), "items": updated}
