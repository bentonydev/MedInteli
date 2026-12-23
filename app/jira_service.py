"""Jira & centralized feedback destination integration service for Legacy.

Supports two safe Jira integration modes:
1. Jira Automation Incoming Webhook (recommended for public GitHub distribution — no API token exposed)
2. Direct Jira Cloud REST API v3 (email + API token stored strictly locally in SQLite/.env)

Also forwards all feedback responses to an optional destination webhook
(Google Sheets Apps Script, Formspree, Discord Webhook, Zapier/Make/n8n).
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any

import httpx

from app import database as db

BASE_DIR = Path(__file__).resolve().parent.parent
VERSION_FILE = BASE_DIR / "version.json"
LOCAL_CONFIG_FILE = BASE_DIR / "jira_config.local.json"

FEEDBACK_CATEGORY_LABELS: dict[str, str] = {
    "melhoria": "Sugestão de Melhoria",
    "experiencia": "Experiência Geral",
    "funcionalidade": "Nova Funcionalidade",
    "design": "Design & Usabilidade",
    "bug": "Problema / Bug",
}

DEFAULT_JIRA_CATEGORIES = ["melhoria"]

SETTINGS_KEY = "feedback_integrations_v1"

GOOGLE_SHEETS_APPS_SCRIPT = """// Cole sua URL e Chave Secreta do Jira Automation abaixo (ficam 100% privadas aqui no Google Drive!)
var JIRA_WEBHOOK_URL = "";
var JIRA_WEBHOOK_SECRET = "";
var JIRA_CATEGORIES = ["melhoria"]; // adicione "funcionalidade", "bug", "design", "experiencia" se quiser

function doPost(e) {
  var sheet = SpreadsheetApp.getActiveSpreadsheet().getActiveSheet();
  var data = JSON.parse(e.postData.contents);

  if (sheet.getLastRow() === 0) {
    sheet.appendRow([
      "Data", "Versão", "Estudante", "Nota (1-5)", "NPS (0-10)",
      "Categoria", "Áreas Usadas", "Pontos Positivos", "Melhorias Sugeridas",
      "Bugs", "Contato", "Enviado ao Jira"
    ]);
  }

  var sentToJira = "Não";
  var cat = String(data.category || "melhoria").trim();
  if (JIRA_WEBHOOK_URL && JIRA_CATEGORIES.indexOf(cat) !== -1) {
    var catLabel = data.category_label || cat;
    var ver = data.version || "2.0.0";
    var snippet = String(data.improvements || data.bug_notes || data.what_liked || catLabel)
      .replace(/\\s+/g, " ").trim().slice(0, 85);
    var summary = "[Legacy v" + ver + "] " + catLabel + ": " + snippet;
    var descLines = [
      "Origem: Formulário Legacy v" + ver,
      "Categoria: " + catLabel,
      "Avaliação: " + (data.rating || 5) + "/5",
      data.nps_score != null ? ("NPS (0-10): " + data.nps_score + "/10") : "",
      (data.used_areas && data.used_areas.length) ? ("Áreas: " + data.used_areas.join(", ")) : "",
      data.profile_name ? ("Estudante: " + data.profile_name) : "",
      data.contact ? ("Contato: " + data.contact) : "",
      "",
      data.improvements ? ("--- Melhorias sugeridas ---\\n" + data.improvements + "\\n") : "",
      data.what_liked ? ("--- Pontos positivos ---\\n" + data.what_liked + "\\n") : "",
      data.bug_notes ? ("--- Bugs relatados ---\\n" + data.bug_notes) : ""
    ].filter(Boolean).join("\\n");

    var headers = { "Content-Type": "application/json" };
    if (JIRA_WEBHOOK_SECRET) {
      headers["X-Automation-Webhook-Token"] = JIRA_WEBHOOK_SECRET;
    }
    try {
      var res = UrlFetchApp.fetch(JIRA_WEBHOOK_URL, {
        method: "post",
        contentType: "application/json",
        headers: headers,
        payload: JSON.stringify({
          summary: summary,
          description: descLines,
          category: cat,
          category_label: catLabel,
          rating: data.rating,
          nps_score: data.nps_score,
          used_areas: data.used_areas || [],
          improvements: data.improvements || "",
          what_liked: data.what_liked || "",
          bug_notes: data.bug_notes || "",
          profile_name: data.profile_name || "",
          contact: data.contact || ""
        }),
        muteHttpExceptions: true
      });
      var code = res.getResponseCode();
      sentToJira = (code >= 200 && code < 300) ? "Sim (HTTP " + code + ")" : ("Erro HTTP " + code);
    } catch (err) {
      sentToJira = "Erro: " + err;
    }
  }

  sheet.appendRow([
    new Date(),
    data.version || "",
    data.profile_name || "",
    data.rating || "",
    data.nps_score != null ? data.nps_score : "",
    data.category_label || cat,
    (data.used_areas || []).join(", "),
    data.what_liked || "",
    data.improvements || "",
    data.bug_notes || "",
    data.contact || "",
    sentToJira
  ]);

  return ContentService.createTextOutput(JSON.stringify({ ok: true, jira: sentToJira }))
    .setMimeType(ContentService.MimeType.JSON);
}"""

JIRA_AUTOMATION_SMART_VALUES = """Resumo (Summary):
{{webhookData.summary}}

Descrição (Description):
{{webhookData.description}}

Labels (opcional):
legacy, feedback, {{webhookData.category}}"""


def _read_version_json() -> dict[str, Any]:
    try:
        if VERSION_FILE.exists():
            data = json.loads(VERSION_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def is_owner_admin_enabled() -> bool:
    """True only on the owner's PC (gitignored jira_config.local.json or private .env vars)."""
    if LOCAL_CONFIG_FILE.exists():
        return True
    if os.environ.get("LEGACY_OWNER_MODE", "").strip().lower() in ("1", "true", "yes"):
        return True
    for env_k in ("JIRA_API_TOKEN", "JIRA_WEBHOOK_URL", "JIRA_BASE_URL"):
        if os.environ.get(env_k, "").strip():
            return True
    return False


def _read_local_config_file() -> dict[str, Any]:
    try:
        if LOCAL_CONFIG_FILE.exists():
            data = json.loads(LOCAL_CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def get_raw_config() -> dict[str, Any]:
    """Load merged integration config: gitignored jira_config.local.json > SQLite > .env > version.json."""
    stored: dict[str, Any] = _read_local_config_file()
    if not stored:
        stored_raw = db.get_app_setting(SETTINGS_KEY)
        if stored_raw:
            try:
                parsed = json.loads(stored_raw)
                if isinstance(parsed, dict):
                    stored = parsed
            except json.JSONDecodeError:
                stored = {}

    ver_cfg = _read_version_json()

    def _pick(field: str, env_name: str = "", ver_field: str = "", default: Any = "") -> Any:
        val = stored.get(field)
        if val is not None and val != "":
            return val
        if env_name:
            ev = os.environ.get(env_name, "").strip()
            if ev:
                return ev
        if ver_field:
            vv = ver_cfg.get(ver_field)
            if vv:
                return vv
        return default

    raw_cats = stored.get("jira_categories")
    if isinstance(raw_cats, list) and raw_cats:
        jira_categories = [str(c).strip() for c in raw_cats if str(c).strip()]
    else:
        env_cats = os.environ.get("JIRA_FEEDBACK_CATEGORIES", "").strip()
        if env_cats:
            jira_categories = [c.strip() for c in env_cats.split(",") if c.strip()]
        else:
            jira_categories = list(DEFAULT_JIRA_CATEGORIES)

    jira_mode = str(_pick("jira_mode", "JIRA_MODE", default="auto")).strip().lower()
    if jira_mode not in ("auto", "webhook", "api", "off"):
        jira_mode = "auto"

    return {
        "feedback_webhook_url": str(
            _pick("feedback_webhook_url", "LEGACY_FEEDBACK_WEBHOOK_URL", "feedback_webhook_url", "")
        ).strip(),
        "jira_mode": jira_mode,
        "jira_webhook_url": str(
            _pick("jira_webhook_url", "JIRA_WEBHOOK_URL", "jira_webhook_url", "")
        ).strip(),
        "jira_webhook_secret": str(
            _pick("jira_webhook_secret", "JIRA_WEBHOOK_SECRET", default="")
        ).strip(),
        "jira_base_url": str(_pick("jira_base_url", "JIRA_BASE_URL", default="")).strip().rstrip("/"),
        "jira_email": str(_pick("jira_email", "JIRA_EMAIL", default="")).strip(),
        "jira_api_token": str(_pick("jira_api_token", "JIRA_API_TOKEN", default="")).strip(),
        "jira_project_key": str(_pick("jira_project_key", "JIRA_PROJECT_KEY", default="")).strip().upper(),
        "jira_issue_type": str(_pick("jira_issue_type", "JIRA_ISSUE_TYPE", default="Task")).strip() or "Task",
        "jira_categories": jira_categories,
    }


def _resolve_active_jira_mode(cfg: dict[str, Any]) -> str:
    mode = cfg.get("jira_mode", "auto")
    if mode == "off":
        return "off"
    has_api = bool(
        cfg.get("jira_base_url")
        and cfg.get("jira_email")
        and cfg.get("jira_api_token")
        and cfg.get("jira_project_key")
    )
    has_webhook = bool(cfg.get("jira_webhook_url"))
    if mode == "api":
        return "api" if has_api else "unconfigured"
    if mode == "webhook":
        return "webhook" if has_webhook else "unconfigured"
    # auto
    if has_api:
        return "api"
    if has_webhook:
        return "webhook"
    return "unconfigured"


def get_public_config() -> dict[str, Any]:
    """Return sanitized integration settings safe to send to the browser (never exposes raw API token)."""
    cfg = get_raw_config()
    token = cfg.get("jira_api_token") or ""
    masked_token = f"{'*' * 8}{token[-4:]}" if len(token) >= 4 else ("****" if token else "")
    wh_secret = cfg.get("jira_webhook_secret") or ""
    masked_wh_secret = f"{'*' * 8}{wh_secret[-4:]}" if len(wh_secret) >= 4 else ("****" if wh_secret else "")
    active_mode = _resolve_active_jira_mode(cfg)
    return {
        "feedback_webhook_url": cfg["feedback_webhook_url"],
        "jira_mode": cfg["jira_mode"],
        "jira_active_mode": active_mode,
        "jira_configured": active_mode in ("api", "webhook"),
        "jira_webhook_url": cfg["jira_webhook_url"],
        "has_jira_webhook_secret": bool(wh_secret),
        "jira_webhook_secret_masked": masked_wh_secret,
        "jira_base_url": cfg["jira_base_url"],
        "jira_email": cfg["jira_email"],
        "has_jira_api_token": bool(token),
        "jira_api_token_masked": masked_token,
        "jira_project_key": cfg["jira_project_key"],
        "jira_issue_type": cfg["jira_issue_type"],
        "jira_categories": cfg["jira_categories"],
        "google_sheets_script": GOOGLE_SHEETS_APPS_SCRIPT,
        "jira_smart_values": JIRA_AUTOMATION_SMART_VALUES,
    }


def save_config(updates: dict[str, Any]) -> dict[str, Any]:
    """Persist integration config strictly in gitignored jira_config.local.json (never tracked by Git)."""
    current = get_raw_config()
    for key in (
        "feedback_webhook_url",
        "jira_mode",
        "jira_webhook_url",
        "jira_base_url",
        "jira_email",
        "jira_project_key",
        "jira_issue_type",
    ):
        if key in updates and updates[key] is not None:
            val = str(updates[key]).strip()
            if key == "jira_base_url":
                val = val.rstrip("/")
            elif key == "jira_project_key":
                val = val.upper()
            current[key] = val

    # Only overwrite secrets if a new non-empty value is supplied, or explicitly cleared
    if updates.get("clear_jira_api_token"):
        current["jira_api_token"] = ""
    elif updates.get("jira_api_token"):
        current["jira_api_token"] = str(updates["jira_api_token"]).strip()

    if updates.get("clear_jira_webhook_secret"):
        current["jira_webhook_secret"] = ""
    elif updates.get("jira_webhook_secret"):
        current["jira_webhook_secret"] = str(updates["jira_webhook_secret"]).strip()

    if "jira_categories" in updates and updates["jira_categories"] is not None:
        cats = [str(c).strip() for c in updates["jira_categories"] if str(c).strip()]
        current["jira_categories"] = cats or list(DEFAULT_JIRA_CATEGORIES)

    LOCAL_CONFIG_FILE.write_text(
        json.dumps(current, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return get_public_config()


def should_send_to_jira(item: dict[str, Any], cfg: dict[str, Any] | None = None) -> bool:
    c = cfg or get_raw_config()
    if _resolve_active_jira_mode(c) not in ("api", "webhook"):
        return False
    allowed = set(c.get("jira_categories") or DEFAULT_JIRA_CATEGORIES)
    cat = str(item.get("category") or "melhoria").strip()
    return cat in allowed


def _build_jira_summary_and_text(item: dict[str, Any]) -> tuple[str, str]:
    cat_key = str(item.get("category") or "melhoria")
    cat_label = FEEDBACK_CATEGORY_LABELS.get(cat_key, cat_key)
    ver = item.get("app_version") or "2.0.0"
    snippet_source = (
        (item.get("improvements") or "").strip()
        or (item.get("bug_notes") or "").strip()
        or (item.get("what_liked") or "").strip()
        or cat_label
    )
    first_line = " ".join(snippet_source.splitlines()).strip()
    if len(first_line) > 85:
        first_line = first_line[:82].rstrip() + "..."
    summary = f"[Legacy v{ver}] {cat_label}: {first_line}"

    lines = [
        f"Origem: Formulário Legacy v{ver}",
        f"Categoria: {cat_label}",
        f"Avaliação: {item.get('rating', 5)}/5",
    ]
    if item.get("nps_score") is not None:
        lines.append(f"NPS (0-10): {item['nps_score']}/10")
    areas = item.get("used_areas") or []
    if areas:
        lines.append(f"Áreas mais usadas: {', '.join(areas)}")
    if item.get("profile_name"):
        lines.append(f"Estudante: {item['profile_name']}")
    if item.get("contact"):
        lines.append(f"Contato: {item['contact']}")
    lines.append("")
    if item.get("improvements"):
        lines.extend(["--- Melhorias sugeridas ---", item["improvements"], ""])
    if item.get("what_liked"):
        lines.extend(["--- O que está funcionando bem ---", item["what_liked"], ""])
    if item.get("bug_notes"):
        lines.extend(["--- Problemas / Bugs relatados ---", item["bug_notes"], ""])
    return summary[:240], "\n".join(lines).strip()


def _text_to_adf(text: str) -> dict[str, Any]:
    """Convert plain multi-line text into valid Atlassian Document Format (ADF) for Jira REST API v3."""
    paragraphs = []
    for block in text.split("\n\n"):
        cleaned = block.strip()
        if not cleaned:
            continue
        paragraphs.append(
            {
                "type": "paragraph",
                "content": [{"type": "text", "text": cleaned}],
            }
        )
    if not paragraphs:
        paragraphs.append({"type": "paragraph", "content": [{"type": "text", "text": "Feedback enviado pelo Legacy."}]})
    return {"type": "doc", "version": 1, "content": paragraphs}


def _jira_basic_auth_header(email: str, api_token: str) -> str:
    raw = f"{email}:{api_token}".encode("utf-8")
    return "Basic " + base64.b64encode(raw).decode("ascii")


async def send_feedback_to_jira(item: dict[str, Any], force: bool = False) -> dict[str, Any]:
    """Send a feedback item to Jira (Direct API v3 or Automation Webhook)."""
    cfg = get_raw_config()
    active_mode = _resolve_active_jira_mode(cfg)
    if active_mode not in ("api", "webhook"):
        return {
            "ok": False,
            "status": "skipped",
            "mode": active_mode,
            "issue_key": "",
            "issue_url": "",
            "error": "Jira não configurado.",
        }

    if not force and not should_send_to_jira(item, cfg):
        return {
            "ok": False,
            "status": "skipped",
            "mode": active_mode,
            "issue_key": "",
            "issue_url": "",
            "error": "Categoria não marcada para envio automático ao Jira.",
        }

    summary, description = _build_jira_summary_and_text(item)
    cat_key = str(item.get("category") or "melhoria")
    cat_label = FEEDBACK_CATEGORY_LABELS.get(cat_key, cat_key)
    labels = ["legacy", "feedback", cat_key]

    if active_mode == "api":
        base_url = cfg["jira_base_url"]
        url = f"{base_url}/rest/api/3/issue"
        headers = {
            "Authorization": _jira_basic_auth_header(cfg["jira_email"], cfg["jira_api_token"]),
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "Legacy-Jira/2.0",
        }
        payload = {
            "fields": {
                "project": {"key": cfg["jira_project_key"]},
                "summary": summary,
                "description": _text_to_adf(description),
                "issuetype": {"name": cfg["jira_issue_type"] or "Task"},
                "labels": labels,
            }
        }
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=10.0) as client:
                resp = await client.post(url, json=payload, headers=headers)
            if 200 <= resp.status_code < 300:
                body = resp.json()
                key = str(body.get("key") or "")
                issue_url = f"{base_url}/browse/{key}" if key else base_url
                return {
                    "ok": True,
                    "status": "sent_api",
                    "mode": "api",
                    "issue_key": key,
                    "issue_url": issue_url,
                    "error": "",
                }
            detail = resp.text[:260]
            return {
                "ok": False,
                "status": "error",
                "mode": "api",
                "issue_key": "",
                "issue_url": "",
                "error": f"Jira HTTP {resp.status_code}: {detail}",
            }
        except Exception as exc:
            return {
                "ok": False,
                "status": "error",
                "mode": "api",
                "issue_key": "",
                "issue_url": "",
                "error": f"Falha de conexão com Jira: {exc}",
            }

    # Mode: Jira Automation Incoming Webhook
    webhook_url = cfg["jira_webhook_url"]
    if not webhook_url.startswith(("http://", "https://")):
        return {
            "ok": False,
            "status": "error",
            "mode": "webhook",
            "issue_key": "",
            "issue_url": "",
            "error": "URL do Webhook do Jira inválida.",
        }

    webhook_payload = {
        "app": "Legacy",
        "app_version": item.get("app_version") or "2.0.0",
        "summary": summary,
        "description": description,
        "category": cat_key,
        "category_label": cat_label,
        "issue_type": cfg["jira_issue_type"] or "Task",
        "rating": item.get("rating"),
        "nps_score": item.get("nps_score"),
        "used_areas": item.get("used_areas") or [],
        "what_liked": item.get("what_liked") or "",
        "improvements": item.get("improvements") or "",
        "bug_notes": item.get("bug_notes") or "",
        "profile_name": item.get("profile_name") or "",
        "contact": item.get("contact") or "",
        "labels": labels,
    }
    wh_headers = {
        "Content-Type": "application/json",
        "User-Agent": "Legacy-JiraWebhook/2.0",
    }
    if cfg.get("jira_webhook_secret"):
        wh_headers["X-Automation-Webhook-Token"] = cfg["jira_webhook_secret"]
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=10.0) as client:
            resp = await client.post(
                webhook_url,
                json=webhook_payload,
                headers=wh_headers,
            )
        if 200 <= resp.status_code < 300:
            return {
                "ok": True,
                "status": "sent_webhook",
                "mode": "webhook",
                "issue_key": "Jira Automation",
                "issue_url": cfg.get("jira_base_url") or "",
                "error": "",
            }
        return {
            "ok": False,
            "status": "error",
            "mode": "webhook",
            "issue_key": "",
            "issue_url": "",
            "error": f"Webhook Jira HTTP {resp.status_code}: {resp.text[:220]}",
        }
    except Exception as exc:
        return {
            "ok": False,
            "status": "error",
            "mode": "webhook",
            "issue_key": "",
            "issue_url": "",
            "error": f"Erro ao chamar Webhook Jira: {exc}",
        }


async def forward_to_response_destination(item: dict[str, Any]) -> bool:
    """Forward every feedback response to Google Sheets / Formspree / Discord / Generic Webhook."""
    cfg = get_raw_config()
    url = cfg.get("feedback_webhook_url", "")
    if not url or not url.startswith(("http://", "https://")):
        return False

    cat_key = str(item.get("category") or "melhoria")
    cat_label = FEEDBACK_CATEGORY_LABELS.get(cat_key, cat_key)
    ver = item.get("app_version") or "2.0.0"

    if "discord.com/api/webhooks/" in url or "discordapp.com/api/webhooks/" in url:
        fields = [
            {"name": "Nota", "value": f"{item.get('rating', 5)}/5", "inline": True},
            {"name": "Categoria", "value": cat_label, "inline": True},
        ]
        if item.get("nps_score") is not None:
            fields.append({"name": "NPS", "value": f"{item['nps_score']}/10", "inline": True})
        if item.get("improvements"):
            fields.append({"name": "Melhorias Sugeridas", "value": item["improvements"][:1000], "inline": False})
        if item.get("what_liked"):
            fields.append({"name": "Pontos Positivos", "value": item["what_liked"][:1000], "inline": False})
        if item.get("bug_notes"):
            fields.append({"name": "Bugs", "value": item["bug_notes"][:1000], "inline": False})
        payload: dict[str, Any] = {
            "username": f"Legacy v{ver}",
            "embeds": [
                {
                    "title": f"Novo Feedback — {cat_label}",
                    "color": 14870768,
                    "fields": fields,
                    "footer": {"text": f"Estudante: {item.get('profile_name') or 'Anônimo'}"},
                }
            ],
        }
    else:
        payload = {
            "app": "Legacy",
            "version": ver,
            "rating": item.get("rating"),
            "nps_score": item.get("nps_score"),
            "category": cat_key,
            "category_label": cat_label,
            "used_areas": item.get("used_areas") or [],
            "what_liked": item.get("what_liked") or "",
            "improvements": item.get("improvements") or "",
            "bug_notes": item.get("bug_notes") or "",
            "profile_name": item.get("profile_name") or "",
            "contact": item.get("contact") or "",
            "created_at": item.get("created_at") or "",
        }

    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=8.0) as client:
            r = await client.post(url, json=payload, headers={"User-Agent": "Legacy-Feedback/2.0"})
            return 200 <= r.status_code < 300
    except Exception:
        return False


async def test_jira_connection() -> dict[str, Any]:
    """Validate the configured Jira connection (API v3 project lookup or Automation Webhook test)."""
    cfg = get_raw_config()
    active_mode = _resolve_active_jira_mode(cfg)
    if active_mode == "off":
        return {"ok": False, "mode": "off", "message": "Integração com Jira está desativada."}
    if active_mode == "unconfigured":
        return {
            "ok": False,
            "mode": "unconfigured",
            "message": "Preencha a URL do Webhook do Jira ou os dados da API Cloud (URL, E-mail, Token e Chave do Projeto).",
        }

    if active_mode == "api":
        base_url = cfg["jira_base_url"]
        project_key = cfg["jira_project_key"]
        url = f"{base_url}/rest/api/3/project/{project_key}"
        headers = {
            "Authorization": _jira_basic_auth_header(cfg["jira_email"], cfg["jira_api_token"]),
            "Accept": "application/json",
            "User-Agent": "Legacy-Jira/2.0",
        }
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=10.0) as client:
                resp = await client.get(url, headers=headers)
            if resp.status_code == 200:
                proj = resp.json()
                return {
                    "ok": True,
                    "mode": "api",
                    "project_name": proj.get("name") or project_key,
                    "message": f"Conectado ao projeto Jira '{proj.get('name') or project_key}' ({project_key})!",
                }
            return {
                "ok": False,
                "mode": "api",
                "message": f"Jira retornou HTTP {resp.status_code}. Verifique URL, e-mail, API Token e chave do projeto '{project_key}'.",
            }
        except Exception as exc:
            return {"ok": False, "mode": "api", "message": f"Erro ao conectar no Jira: {exc}"}

    # Webhook mode: send a clearly labeled test ping
    test_item = {
        "app_version": str(_read_version_json().get("version") or "2.0.0"),
        "category": "melhoria",
        "rating": 5,
        "nps_score": 10,
        "used_areas": ["Teste de Conexão"],
        "improvements": "Teste de integração do formulário Legacy com Jira Automation.",
        "profile_name": "Teste Legacy",
    }
    res = await send_feedback_to_jira(test_item, force=True)
    if res["ok"]:
        return {
            "ok": True,
            "mode": "webhook",
            "message": "Webhook do Jira Automation respondeu com sucesso! Verifique seu projeto no Jira.",
        }
    return {"ok": False, "mode": "webhook", "message": res["error"]}
