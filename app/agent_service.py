"""Study Agent powered by the Gemini Interactions API with real local tools."""

from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timedelta
from typing import Any

from app import database as db
from app import scheduler

try:
    from google import genai

    GENAI_AVAILABLE = True
except ImportError:  # pragma: no cover
    GENAI_AVAILABLE = False
    genai = None  # type: ignore[assignment]


AGENT_TOOLS = [
    {
        "type": "function",
        "name": "listar_estrutura_estudos",
        "description": (
            "Retorna todos os cursos (importados do Telegram ou locais), módulos, aulas e progresso atual do perfil. "
            "Use antes de reorganizar cursos ou montar cronogramas."
        ),
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "type": "function",
        "name": "listar_cronograma",
        "description": "Lista os itens do cronograma do estudante em um intervalo de datas.",
        "parameters": {
            "type": "object",
            "properties": {
                "data_inicio": {"type": "string", "description": "Data inicial YYYY-MM-DD (opcional)"},
                "data_fim": {"type": "string", "description": "Data final YYYY-MM-DD (opcional)"},
                "area_id": {"type": "integer", "description": "Filtrar por ID da área (opcional)"},
            },
        },
    },
    {
        "type": "function",
        "name": "criar_area",
        "description": "Cria um novo curso em Meus Cursos para o perfil do usuário.",
        "parameters": {
            "type": "object",
            "properties": {
                "nome": {"type": "string", "description": "Nome do curso (ex: Cardiologia, Clínica Médica)"},
                "descricao": {"type": "string", "description": "Descrição curta do curso"},
                "cor": {"type": "string", "description": "Cor hex (ex: #10b981, #2563eb, #8b5cf6, #eab308)"},
                "icone": {"type": "string", "description": "Ícone opcional"},
                "meta_semanal_min": {"type": "integer", "description": "Meta semanal em minutos (padrão 180)"},
                "prioridade": {"type": "integer", "description": "1=baixa, 2=média, 3=alta"},
            },
            "required": ["nome"],
        },
    },
    {
        "type": "function",
        "name": "criar_modulo",
        "description": "Cria um novo módulo dentro de uma área existente.",
        "parameters": {
            "type": "object",
            "properties": {
                "area_id": {"type": "integer", "description": "ID da área"},
                "titulo": {"type": "string", "description": "Título do módulo"},
                "descricao": {"type": "string", "description": "Descrição opcional"},
            },
            "required": ["area_id", "titulo"],
        },
    },
    {
        "type": "function",
        "name": "reorganizar_aulas",
        "description": (
            "Atualiza área, módulo, título, ordem ou tempo estimado de uma ou mais aulas "
            "para adequar a estrutura do curso ao uso específico do estudante."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "atualizacoes": {
                    "type": "array",
                    "description": "Lista de alterações em aulas existentes",
                    "items": {
                        "type": "object",
                        "properties": {
                            "lesson_id": {"type": "integer"},
                            "area_id": {"type": "integer"},
                            "module_id": {"type": "integer"},
                            "title": {"type": "string"},
                            "position": {"type": "integer"},
                            "estimated_minutes": {"type": "integer"},
                        },
                        "required": ["lesson_id"],
                    },
                }
            },
            "required": ["atualizacoes"],
        },
    },
    {
        "type": "function",
        "name": "gerar_cronograma_automatico",
        "description": (
            "Gera ou reconstrói automaticamente o cronograma sob demanda distribuindo aulas pendentes "
            "das áreas escolhidas conforme dias da semana e minutos disponíveis por dia."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "area_ids": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "description": "IDs das áreas a incluir (vazio = todas as áreas)",
                },
                "data_inicio": {"type": "string", "description": "Data inicial YYYY-MM-DD (padrão: hoje)"},
                "dias_semana": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "description": "Dias da semana de estudo: 0=Seg, 1=Ter, 2=Qua, 3=Qui, 4=Sex, 5=Sáb, 6=Dom",
                },
                "minutos_por_dia": {"type": "integer", "description": "Carga diária em minutos"},
                "substituir_pendentes": {
                    "type": "boolean",
                    "description": "Se true, limpa itens pendentes a partir de data_inicio antes de recriar",
                },
                "incluir_revisoes": {
                    "type": "boolean",
                    "description": "Se true, insere blocos de revisão ativa periodicamente",
                },
                "intercalar_areas": {
                    "type": "boolean",
                    "description": "Se true, alterna entre as áreas priorizando as de maior prioridade",
                },
            },
        },
    },
    {
        "type": "function",
        "name": "definir_itens_cronograma",
        "description": (
            "Adiciona itens sob medida no cronograma (aulas específicas, revisões ou listas de exercícios "
            "em datas exatas pedidas pelo usuário)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "substituir_pendentes_a_partir_de": {
                    "type": "string",
                    "description": "Se informado (YYYY-MM-DD), apaga itens pendentes a partir dessa data antes de inserir",
                },
                "area_id_para_limpar": {
                    "type": "integer",
                    "description": "Opcional: restringe a limpeza apenas a uma área específica",
                },
                "itens": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "area_id": {"type": "integer"},
                            "lesson_id": {"type": "integer"},
                            "title": {"type": "string"},
                            "scheduled_date": {"type": "string", "description": "YYYY-MM-DD"},
                            "planned_minutes": {"type": "integer"},
                            "item_type": {"type": "string", "enum": ["aula", "revisao", "exercicio", "custom"]},
                            "notes": {"type": "string"},
                        },
                        "required": ["area_id", "title", "scheduled_date"],
                    },
                },
            },
            "required": ["itens"],
        },
    },
    {
        "type": "function",
        "name": "reagendar_atrasadas",
        "description": "Move todas as tarefas atrasadas do cronograma para frente a partir de hoje ou data informada.",
        "parameters": {
            "type": "object",
            "properties": {
                "data_inicio": {"type": "string", "description": "YYYY-MM-DD (padrão: hoje)"},
                "dias_semana": {"type": "array", "items": {"type": "integer"}},
                "minutos_por_dia": {"type": "integer"},
            },
        },
    },
]


def _execute_tool(
    profile_id: int, tool_name: str, args: dict[str, Any], action_log: list[dict[str, Any]]
) -> dict[str, Any]:
    if tool_name == "listar_estrutura_estudos":
        areas = db.list_areas(profile_id)
        modules = db.list_modules(profile_id)
        lessons = db.list_lessons(profile_id)
        return {
            "areas": [
                {
                    "id": a["id"],
                    "nome": a["name"],
                    "prioridade": a["priority"],
                    "meta_semanal_min": a["weekly_goal_min"],
                    "aulas_total": a["lessons_count"],
                    "aulas_concluidas": a["completed_count"],
                }
                for a in areas
            ],
            "modulos": [
                {"id": m["id"], "area_id": m["area_id"], "titulo": m["title"], "posicao": m["position"]}
                for m in modules
            ],
            "aulas": [
                {
                    "id": l["id"],
                    "area_id": l["area_id"],
                    "module_id": l["module_id"],
                    "titulo": l["title"],
                    "minutos": l["estimated_minutes"],
                    "concluida": bool(l["completed"]),
                    "tem_video": bool(l["video_source"]),
                    "tem_pdf": bool(l["pdf_source"]),
                }
                for l in lessons
            ],
        }

    if tool_name == "listar_cronograma":
        items = db.list_schedule(
            profile_id,
            start_date=args.get("data_inicio"),
            end_date=args.get("data_fim"),
            area_id=args.get("area_id"),
        )
        return {
            "hoje": datetime.now().date().isoformat(),
            "total": len(items),
            "itens": [
                {
                    "id": i["id"],
                    "data": i["scheduled_date"],
                    "area_id": i["area_id"],
                    "area": i["area_name"],
                    "lesson_id": i["lesson_id"],
                    "titulo": i["title"],
                    "minutos": i["planned_minutes"],
                    "tipo": i["item_type"],
                    "status": i["status"],
                }
                for i in items
            ],
        }

    if tool_name == "criar_area":
        area = db.create_area(
            profile_id,
            {
                "name": args["nome"],
                "description": args.get("descricao", ""),
                "color": args.get("cor", "#6366f1"),
                "icon": args.get("icone", "📚"),
                "weekly_goal_min": args.get("meta_semanal_min", 180),
                "priority": args.get("prioridade", 2),
            },
        )
        action_log.append({"type": "area_created", "label": f"Curso criado: {area['name']}"})
        return {"ok": True, "area": area}

    if tool_name == "criar_modulo":
        mod = db.create_module(
            profile_id,
            {
                "area_id": int(args["area_id"]),
                "title": args["titulo"],
                "description": args.get("descricao", ""),
            },
        )
        action_log.append({"type": "module_created", "label": f"Módulo criado: {mod['title']}"})
        return {"ok": True, "modulo": mod}

    if tool_name == "reorganizar_aulas":
        updated_count = 0
        for upd in args.get("atualizacoes", []):
            lesson_id = int(upd["lesson_id"])
            payload = {k: v for k, v in upd.items() if k != "lesson_id"}
            if db.update_lesson(profile_id, lesson_id, payload):
                updated_count += 1
        action_log.append(
            {"type": "lessons_reorganized", "label": f"{updated_count} aula(s) reorganizada(s)"}
        )
        return {"ok": True, "atualizadas": updated_count}

    if tool_name == "gerar_cronograma_automatico":
        res = scheduler.generate_on_demand_schedule(
            profile_id=profile_id,
            area_ids=args.get("area_ids") or None,
            start_date_str=args.get("data_inicio"),
            study_days=args.get("dias_semana"),
            daily_minutes=args.get("minutos_por_dia"),
            replace_pending=args.get("substituir_pendentes", True),
            include_reviews=args.get("incluir_revisoes", True),
            interleave_areas=args.get("intercalar_areas", True),
        )
        action_log.append(
            {
                "type": "schedule_updated",
                "label": f"Cronograma gerado ({res.get('created', 0)} itens)",
            }
        )
        return {
            "ok": True,
            "criados": res.get("created", 0),
            "data_inicio": res.get("start_date"),
            "data_fim": res.get("end_date"),
            "mensagem": res.get("message", ""),
        }

    if tool_name == "definir_itens_cronograma":
        clear_from = args.get("substituir_pendentes_a_partir_de")
        if clear_from:
            db.clear_pending_schedule(
                profile_id,
                area_id=args.get("area_id_para_limpar"),
                from_date=clear_from,
            )
        created = []
        for idx, item in enumerate(args.get("itens", [])):
            created.append(
                db.create_schedule_item(
                    profile_id,
                    {
                        "area_id": int(item["area_id"]),
                        "lesson_id": item.get("lesson_id"),
                        "title": item["title"],
                        "scheduled_date": item["scheduled_date"],
                        "planned_minutes": item.get("planned_minutes", 30),
                        "item_type": item.get("item_type", "aula"),
                        "notes": item.get("notes", ""),
                        "position": idx,
                    },
                )
            )
        action_log.append(
            {"type": "schedule_updated", "label": f"{len(created)} item(ns) no cronograma"}
        )
        return {"ok": True, "criados": len(created)}

    if tool_name == "reagendar_atrasadas":
        res = scheduler.reschedule_overdue_items(
            profile_id=profile_id,
            start_date_str=args.get("data_inicio"),
            study_days=args.get("dias_semana"),
            daily_minutes=args.get("minutos_por_dia"),
        )
        action_log.append(
            {
                "type": "schedule_updated",
                "label": f"{res.get('rescheduled', 0)} atrasada(s) reagendada(s)",
            }
        )
        return res

    return {"error": f"Ferramenta desconhecida: {tool_name}"}


def _build_system_instruction(
    profile: dict[str, Any], lesson: dict[str, Any] | None, pdf_excerpt: str | None
) -> str:
    today = datetime.now().date()
    weekday_names = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
    days = scheduler.parse_study_days(profile.get("study_days"))
    days_label = ", ".join(weekday_names[d] for d in days)

    diag = profile.get("diagnostic") or {}
    subject_diffs = diag.get("subject_difficulties") or {}
    calos_criticos = [s for s, l in subject_diffs.items() if l == "critico"]
    calos_dif = [s for s, l in subject_diffs.items() if l == "dificuldade"]
    learning = scheduler.evaluate_learning_level(profile)
    reality_lbl = scheduler.STUDY_REALITY_LABELS.get(
        profile.get("study_only") or "somente_estuda", {}
    ).get("label", "Somente estuda")

    ctx_lines = [
        "Você é o Agente de Estudos pessoal integrado ao MedInteli (aplicativo local do estudante).",
        "Responda sempre em português do Brasil, de forma clara, didática, acolhedora, estratégica e objetiva.",
        "Fale sempre em 'Meus Cursos', 'cursos', 'módulos' e 'aulas' (não use o termo 'áreas').",
        f"Data de hoje: {today.isoformat()} ({weekday_names[today.weekday()]}).",
        f"Perfil ativo: {profile['name']}.",
        f"Trilha de Prova: {profile.get('exam_name') or 'ENEM'} ({profile.get('exam_category') or 'enem'}) | Segmento pretendido: {profile.get('target_segment') or 'Não informado'} | Corte: {profile.get('cutoff_level') or 'medio'}.",
        f"Realidade/Rotina: {reality_lbl} • {profile.get('daily_minutes', 90)} min/dia nos dias: {days_label}. Data-alvo: {profile.get('exam_date') or 'não definida'}.",
        f"Nível de Aprendizado (Simulados Diagnósticos): {learning['tier']} ({learning['source_label']}).",
        f"Calos críticos (precisa muito melhorar): {', '.join(calos_criticos) if calos_criticos else 'nenhum informado'}.",
        f"Outras dificuldades: {', '.join(calos_dif) if calos_dif else 'nenhuma informada'}.",
        f"Empecilhos sentidos pelo estudante: {', '.join(diag.get('blockers') or []) or 'não informado'} | Relato: {diag.get('blockers_feeling') or '—'}.",
        "",
        "Suas capacidades reais (use as ferramentas quando o usuário pedir ações práticas):",
        "1. Tirar dúvidas de conteúdo, resumir tópicos, criar exercícios/flashcards e explicar trechos do PDF/aula.",
        "2. Adaptar e montar cronogramas estratégicos sob demanda respeitando calos críticos, realidade de trabalho/rotina, nível diagnóstico e incidência da prova.",
        "3. Organizar e reestruturar cursos importados do Telegram em módulos lógicos de acordo com o uso do estudante.",
        "",
        "Regras importantes:",
        "- Sempre consulte `listar_estrutura_estudos` ou `listar_cronograma` antes de modificar cursos ou cronogramas.",
        "- Leve muito a sério os calos críticos, empecilhos emocionais/rotina e nível diagnóstico do estudante.",
        "- Quando executar alterações no cronograma ou módulos, explique claramente o que foi ajustado e por quê.",
    ]

    if lesson:
        ctx_lines.extend(
            [
                "",
                "--- CONTEXTO DA AULA ABERTA AGORA ---",
                f"Curso: {lesson.get('area_name')} (course_id={lesson.get('area_id')})",
                f"Módulo: {lesson.get('module_title') or 'Sem módulo'}",
                f"Aula: {lesson.get('title')} (lesson_id={lesson.get('id')})",
                f"Descrição: {lesson.get('description') or '—'}",
                f"Progresso: {'Concluída' if lesson.get('completed') else 'Em andamento'} | "
                f"Vídeo em {int(lesson.get('video_position_sec') or 0)}s | Página do PDF: {lesson.get('pdf_page') or 1}",
                f"Anotações do estudante nesta aula:\n{lesson.get('notes') or '(vazio)'}",
            ]
        )
    if pdf_excerpt:
        ctx_lines.extend(
            [
                "",
                "--- TRECHO DA PÁGINA ATUAL DO PDF ---",
                pdf_excerpt[:3500],
            ]
        )

    return "\n".join(ctx_lines)


def _offline_fallback(
    profile_id: int, message: str, action_log: list[dict[str, Any]]
) -> str:
    """Helpful local assistant fallback when no Gemini API key is configured yet."""
    lower = message.lower()

    if any(k in lower for k in ("atrasad", "reagend", "empurr")):
        res = scheduler.reschedule_overdue_items(profile_id)
        count = res.get("rescheduled", 0)
        if count > 0:
            action_log.append({"type": "schedule_updated", "label": f"{count} atrasada(s) reagendada(s)"})
            return (
                f"Reagendei **{count} aula(s) atrasada(s)** automaticamente usando sua rotina configurada!\n\n"
                "💡 *Para habilitar respostas com IA para dúvidas de conteúdo e ajustes personalizados por conversa, "
                "adicione sua chave gratuita da Gemini API em Configurações do Perfil.*"
            )
        return "Verifiquei seu cronograma e não há nenhuma aula atrasada no momento! 🎉"

    if any(k in lower for k in ("cronograma", "agenda", "montar", "gerar", "distribu")):
        res = scheduler.generate_on_demand_schedule(profile_id)
        count = res.get("created", 0)
        if count > 0:
            action_log.append({"type": "schedule_updated", "label": f"Cronograma gerado ({count} itens)"})
            return (
                f"Montei seu cronograma automaticamente com **{count} bloco(s) de estudo** "
                f"(de `{res['start_date']}` até `{res['end_date']}`, limite de {res['daily_minutes']} min/dia)!\n\n"
                "💡 *Para conversar livremente sobre dúvidas de aulas e pedir adaptações detalhadas ao Agente IA, "
                "cole sua chave da Gemini API nas Configurações do Perfil.*"
            )
        return (
            f"{res.get('message', 'Importe um canal ou tópico do Telegram em Meus Cursos primeiro para montar o cronograma.')}\n\n"
            "*Você também pode configurar uma chave da Gemini API nas Configurações do Perfil para ativar o tutor IA completo.*"
        )

    return (
        "O **Agente de Estudos IA** está pronto para tirar dúvidas, estruturar seus cursos e adaptar seu cronograma!\n\n"
        "Para ativar a inteligência artificial:\n"
        "1. Gere uma chave gratuita em **aistudio.google.com/apikey**\n"
        "2. Clique em **Configurações do Perfil** (ícone ⚙️) e cole a chave em **Chave Gemini API**.\n\n"
        "Enquanto isso, já consigo executar localmente comandos rápidos como **\"montar meu cronograma\"** ou **\"reagendar atrasadas\"**."
    )


def _run_gemini_sync(
    api_key: str,
    model_name: str,
    profile_id: int,
    system_instruction: str,
    user_message: str,
    previous_interaction_id: str,
) -> tuple[str, list[dict[str, Any]], str]:
    client = genai.Client(api_key=api_key)
    action_log: list[dict[str, Any]] = []

    kwargs: dict[str, Any] = {
        "model": model_name,
        "system_instruction": system_instruction,
        "input": user_message,
        "tools": AGENT_TOOLS,
    }
    if previous_interaction_id:
        kwargs["previous_interaction_id"] = previous_interaction_id

    try:
        interaction = client.interactions.create(**kwargs)
    except Exception:
        # If previous_interaction_id expired or became invalid, retry stateless cleanly
        if "previous_interaction_id" in kwargs:
            kwargs.pop("previous_interaction_id")
            interaction = client.interactions.create(**kwargs)
        else:
            raise

    # Tool-calling loop (capped to avoid runaway calls)
    for _ in range(6):
        steps = getattr(interaction, "steps", None) or []
        function_calls = [s for s in steps if getattr(s, "type", None) == "function_call"]
        if not function_calls:
            break

        tool_results = []
        for fc in function_calls:
            name = getattr(fc, "name", "")
            call_id = getattr(fc, "id", "")
            raw_args = getattr(fc, "arguments", None) or {}
            if isinstance(raw_args, str):
                try:
                    raw_args = json.loads(raw_args)
                except json.JSONDecodeError:
                    raw_args = {}
            try:
                result = _execute_tool(profile_id, name, dict(raw_args), action_log)
                is_error = False
            except Exception as exc:
                result = {"error": str(exc)}
                is_error = True

            tool_results.append(
                {
                    "type": "function_result",
                    "call_id": call_id,
                    "name": name,
                    "result": json.dumps(result, ensure_ascii=False),
                    "is_error": is_error,
                }
            )

        interaction = client.interactions.create(
            model=model_name,
            system_instruction=system_instruction,
            tools=AGENT_TOOLS,
            previous_interaction_id=interaction.id,
            input=tool_results,
        )

    reply_text = (getattr(interaction, "output_text", None) or "").strip()
    if not reply_text:
        reply_text = "Concluí as alterações solicitadas no seu plano de estudos!"
    return reply_text, action_log, getattr(interaction, "id", "") or ""


async def chat_with_agent(
    profile_id: int,
    message: str,
    lesson_id: int | None = None,
    pdf_excerpt: str | None = None,
    reset_conversation: bool = False,
) -> dict[str, Any]:
    profile = db.get_profile(profile_id, include_secrets=True)
    if not profile:
        raise ValueError("Perfil não encontrado.")

    if reset_conversation:
        db.clear_chat_messages(profile_id)

    db.add_chat_message(profile_id, "user", message, lesson_id=lesson_id)

    api_key = (profile.get("gemini_api_key") or os.getenv("GEMINI_API_KEY") or "").strip()
    model_name = (profile.get("gemini_model") or os.getenv("GEMINI_MODEL") or "gemini-4-hydrogen").strip()
    lesson = db.get_lesson(profile_id, lesson_id) if lesson_id else None

    if not api_key or not GENAI_AVAILABLE:
        action_log: list[dict[str, Any]] = []
        reply = _offline_fallback(profile_id, message, action_log)
        db.add_chat_message(profile_id, "assistant", reply, lesson_id=lesson_id, actions=action_log)
        return {"reply": reply, "actions": action_log, "used_ai": False, "model": "local-fallback"}

    system_instruction = _build_system_instruction(profile, lesson, pdf_excerpt)
    prev_id = "" if reset_conversation else db.get_last_interaction_id(profile_id)

    try:
        reply, action_log, interaction_id = await asyncio.to_thread(
            _run_gemini_sync,
            api_key,
            model_name,
            profile_id,
            system_instruction,
            message,
            prev_id,
        )
    except Exception as exc:
        err_msg = f"Não foi possível consultar a Gemini API ({type(exc).__name__}: {exc}). Verifique sua chave ou modelo nas configurações."
        db.add_chat_message(profile_id, "assistant", err_msg, lesson_id=lesson_id)
        return {"reply": err_msg, "actions": [], "used_ai": False, "model": model_name}

    db.add_chat_message(
        profile_id,
        "assistant",
        reply,
        lesson_id=lesson_id,
        actions=action_log,
        interaction_id=interaction_id,
    )
    return {"reply": reply, "actions": action_log, "used_ai": True, "model": model_name}
