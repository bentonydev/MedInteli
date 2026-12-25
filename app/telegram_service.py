"""Multi-profile Telethon client, efficient channel/topic course import, and HTTP 206 streaming."""

from __future__ import annotations

import asyncio
import mimetypes
import os
from pathlib import Path
from typing import Any, AsyncIterator

from app import database as db

try:
    from telethon import TelegramClient
    from telethon.errors import FloodWaitError, SessionPasswordNeededError
    from telethon.tl.types import (
        DocumentAttributeAudio,
        DocumentAttributeFilename,
        DocumentAttributeVideo,
    )

    try:
        from telethon.tl.functions.messages import GetForumTopicsRequest

        _FORUM_TOPIC_PARAM = "peer"
    except ImportError:
        from telethon.tl.functions.channels import GetForumTopicsRequest  # type: ignore[no-redef]

        _FORUM_TOPIC_PARAM = "channel"

    TELETHON_AVAILABLE = True
except ImportError:  # pragma: no cover
    TELETHON_AVAILABLE = False
    _FORUM_TOPIC_PARAM = "peer"
    TelegramClient = Any  # type: ignore[misc, assignment]

    class FloodWaitError(Exception):  # type: ignore[no-redef]
        seconds: int = 1

    DocumentAttributeAudio = None  # type: ignore[misc, assignment]
    DocumentAttributeFilename = None  # type: ignore[misc, assignment]
    DocumentAttributeVideo = None  # type: ignore[misc, assignment]

BASE_DIR = Path(__file__).resolve().parent.parent
SESSIONS_DIR = BASE_DIR / "sessions"
SESSIONS_DIR.mkdir(parents=True, exist_ok=True)

# Telegram MTProto requires offset to be aligned to 4 KB (4096 bytes)
ALIGN_BYTES = 4096
STREAM_CHUNK_SIZE = 256 * 1024  # 256 KB chunks: smooth streaming with minimal RAM footprint


class TelegramManager:
    """Manages one isolated Telethon session per local profile."""

    def __init__(self) -> None:
        self._clients: dict[int, Any] = {}
        self._pending_auth: dict[int, dict[str, Any]] = {}
        self._locks: dict[int, asyncio.Lock] = {}

    def _lock(self, profile_id: int) -> asyncio.Lock:
        if profile_id not in self._locks:
            self._locks[profile_id] = asyncio.Lock()
        return self._locks[profile_id]

    def _session_path(self, profile_id: int) -> str:
        return str(SESSIONS_DIR / f"profile_{profile_id}")

    def _resolve_creds(self, profile_id: int) -> tuple[int, str]:
        profile = db.get_profile(profile_id, include_secrets=True)
        if not profile:
            raise ValueError("Perfil não encontrado.")
        api_id_str = (profile.get("telegram_api_id") or os.getenv("TELEGRAM_API_ID") or "").strip()
        api_hash = (profile.get("telegram_api_hash") or os.getenv("TELEGRAM_API_HASH") or "").strip()
        if not api_id_str or not api_hash:
            raise ValueError(
                "Credenciais do Telegram não configuradas. Informe API ID e API Hash (de https://my.telegram.org)."
            )
        return int(api_id_str), api_hash

    async def get_client(self, profile_id: int, require_authorized: bool = True) -> Any:
        if not TELETHON_AVAILABLE:
            raise RuntimeError(
                "Biblioteca Telethon não instalada neste Python. Execute o app com: ./start.sh ou .venv/bin/python run.py"
            )

        async with self._lock(profile_id):
            client = self._clients.get(profile_id)
            if client is None:
                api_id, api_hash = self._resolve_creds(profile_id)
                client = TelegramClient(self._session_path(profile_id), api_id, api_hash)
                self._clients[profile_id] = client

            if not client.is_connected():
                await client.connect()

            if require_authorized and not await client.is_user_authorized():
                raise PermissionError(
                    "Sessão do Telegram não autenticada para este perfil. Conecte na aba Telegram."
                )
            return client

    async def status(self, profile_id: int) -> dict[str, Any]:
        if not TELETHON_AVAILABLE:
            return {
                "available": False,
                "connected": False,
                "reason": "Telethon não encontrado neste interpretador Python. Inicie usando .venv/bin/python run.py ou ./start.sh.",
            }
        session_file = Path(f"{self._session_path(profile_id)}.session")
        profile = db.get_profile(profile_id, include_secrets=True)
        if not profile:
            return {"available": True, "connected": False, "reason": "Perfil não encontrado"}
        has_creds = bool(
            (profile.get("telegram_api_id") and profile.get("telegram_api_hash"))
            or (os.getenv("TELEGRAM_API_ID") and os.getenv("TELEGRAM_API_HASH"))
        )
        if not has_creds:
            return {"available": True, "connected": False, "has_creds": False}

        client = self._clients.get(profile_id)
        if client is None and not session_file.exists():
            return {"available": True, "connected": False, "has_creds": True}

        try:
            client = await self.get_client(profile_id, require_authorized=False)
            authorized = await client.is_user_authorized()
            user_info = None
            if authorized:
                me = await client.get_me()
                user_info = {
                    "id": me.id,
                    "first_name": getattr(me, "first_name", "") or "",
                    "username": getattr(me, "username", "") or "",
                    "phone": getattr(me, "phone", "") or "",
                }
            return {
                "available": True,
                "connected": authorized,
                "has_creds": True,
                "user": user_info,
            }
        except Exception as exc:
            return {
                "available": True,
                "connected": False,
                "has_creds": has_creds,
                "error": str(exc),
            }

    async def start_auth(
        self, profile_id: int, phone: str, api_id: str | None = None, api_hash: str | None = None
    ) -> dict[str, Any]:
        if not TELETHON_AVAILABLE:
            raise RuntimeError("Biblioteca Telethon não instalada.")
        updates: dict[str, Any] = {"telegram_phone": phone.strip()}
        if api_id:
            updates["telegram_api_id"] = str(api_id).strip()
        if api_hash:
            updates["telegram_api_hash"] = api_hash.strip()
        db.update_profile(profile_id, updates)

        if profile_id in self._clients:
            try:
                await self._clients[profile_id].disconnect()
            except Exception:
                pass
            self._clients.pop(profile_id, None)

        client = await self.get_client(profile_id, require_authorized=False)
        if await client.is_user_authorized():
            return {"already_authorized": True, "message": "Conta já conectada!"}

        sent = await client.send_code_request(phone.strip())
        self._pending_auth[profile_id] = {
            "phone": phone.strip(),
            "phone_code_hash": sent.phone_code_hash,
        }
        return {
            "already_authorized": False,
            "code_sent": True,
            "message": "Código enviado para o seu Telegram. Informe-o abaixo para concluir.",
        }

    async def verify_auth(
        self, profile_id: int, code: str, password: str | None = None
    ) -> dict[str, Any]:
        pending = self._pending_auth.get(profile_id)
        if not pending:
            raise ValueError("Nenhuma autenticação pendente. Solicite o código novamente.")
        client = await self.get_client(profile_id, require_authorized=False)
        try:
            await client.sign_in(
                phone=pending["phone"],
                code=code.strip(),
                phone_code_hash=pending["phone_code_hash"],
            )
        except SessionPasswordNeededError:
            if not password:
                return {
                    "needs_password": True,
                    "connected": False,
                    "message": "Sua conta tem verificação em duas etapas (2FA). Informe a senha.",
                }
            await client.sign_in(password=password)

        self._pending_auth.pop(profile_id, None)
        me = await client.get_me()
        return {
            "connected": True,
            "needs_password": False,
            "user": {
                "id": me.id,
                "first_name": getattr(me, "first_name", "") or "",
                "username": getattr(me, "username", "") or "",
            },
        }

    async def disconnect_profile(self, profile_id: int, logout: bool = False) -> dict[str, Any]:
        client = self._clients.pop(profile_id, None)
        if client is not None:
            try:
                if logout and await client.is_user_authorized():
                    await client.log_out()
                else:
                    await client.disconnect()
            except Exception:
                pass
        if logout:
            session_file = Path(f"{self._session_path(profile_id)}.session")
            if session_file.exists():
                session_file.unlink(missing_ok=True)
        return {"disconnected": True}

    async def list_dialogs(self, profile_id: int, limit: int = 120) -> list[dict[str, Any]]:
        client = await self.get_client(profile_id, require_authorized=True)
        refs = db.list_imported_telegram_refs(profile_id)
        imported_by_chat: dict[str, list[dict[str, Any]]] = {}
        for c in refs["courses"]:
            imported_by_chat.setdefault(str(c["telegram_chat_id"]), []).append(c)

        dialogs = []
        async for d in client.iter_dialogs(limit=limit):
            entity = d.entity
            is_forum = bool(getattr(entity, "forum", False))
            kind = "canal" if d.is_channel and not d.is_group else ("grupo" if d.is_group else "privado")
            cid = str(d.id)
            linked = imported_by_chat.get(cid, [])
            dialogs.append(
                {
                    "chat_id": cid,
                    "name": d.name or "Sem nome",
                    "kind": kind,
                    "is_forum": is_forum,
                    "unread_count": d.unread_count,
                    "imported_courses": linked,
                }
            )
        return dialogs

    async def list_topics(self, profile_id: int, chat_id: str) -> list[dict[str, Any]]:
        client = await self.get_client(profile_id, require_authorized=True)
        entity = await client.get_entity(int(chat_id))
        if not getattr(entity, "forum", False):
            return []

        refs = db.list_imported_telegram_refs(profile_id)
        imported_topic_map: dict[int, dict[str, Any]] = {}
        for c in refs["courses"]:
            if str(c["telegram_chat_id"]) == str(chat_id) and c.get("telegram_topic_id") is not None:
                imported_topic_map[int(c["telegram_topic_id"])] = c

        # Full cursor pagination so forums with >100 topics return 100% of topics
        topics: list[dict[str, Any]] = []
        seen_ids: set[int] = set()
        offset_date = None
        offset_id = 0
        offset_topic = 0

        for _ in range(25):  # up to 2,500 topics safety ceiling
            try:
                result = await client(
                    GetForumTopicsRequest(
                        **{
                            _FORUM_TOPIC_PARAM: entity,
                            "offset_date": offset_date,
                            "offset_id": offset_id,
                            "offset_topic": offset_topic,
                            "limit": 100,
                        }
                    )
                )
            except FloodWaitError as fw:
                await asyncio.sleep(min(int(getattr(fw, "seconds", 2)) + 1, 35))
                continue

            batch = list(getattr(result, "topics", []) or [])
            if not batch:
                break

            added_in_batch = 0
            msg_date_map = {
                int(getattr(m, "id", 0)): getattr(m, "date", None)
                for m in (getattr(result, "messages", []) or [])
            }
            for t in batch:
                tid = int(getattr(t, "id", 0))
                title = getattr(t, "title", None)
                if not tid or not title or tid in seen_ids:
                    continue
                seen_ids.add(tid)
                added_in_batch += 1
                linked = imported_topic_map.get(tid)
                topics.append(
                    {
                        "topic_id": tid,
                        "title": title,
                        "imported_course_id": linked["id"] if linked else None,
                        "imported_lessons_count": linked["lessons_count"] if linked else 0,
                    }
                )

            if len(batch) < 100 or added_in_batch == 0:
                break
            last_t = batch[-1]
            offset_topic = int(getattr(last_t, "id", 0))
            offset_id = int(getattr(last_t, "top_message", 0) or 0)
            offset_date = msg_date_map.get(offset_id) or getattr(last_t, "date", None)
            await asyncio.sleep(0.08)

        return topics

    async def _fetch_messages_resilient(
        self,
        client: Any,
        entity: Any,
        topic_id: int | None = None,
        max_messages: int | None = None,
        fetch_all: bool = False,
    ) -> list[Any]:
        """
        Reliably paginates through 100% of channel or forum-topic messages using offset_id cursor
        (reverse=False), surviving Telegram FloodWaitError and transient network hiccups without
        ever wiping already-fetched messages.
        """
        safety_cap = 50000 if fetch_all else max(500, int(max_messages or 500))
        collected_by_id: dict[int, Any] = {}
        offset_id = 0
        retries = 0

        while len(collected_by_id) < safety_cap:
            remaining = safety_cap - len(collected_by_id)
            batch_limit = min(500, remaining)
            kwargs: dict[str, Any] = {"limit": batch_limit}
            if offset_id > 0:
                kwargs["offset_id"] = offset_id
            if topic_id is not None:
                kwargs["reply_to"] = int(topic_id)

            batch: list[Any] = []
            try:
                async for msg in client.iter_messages(entity, **kwargs):
                    batch.append(msg)
                retries = 0
            except FloodWaitError as fw:
                # Preserve anything already received before rate limit hit
                for m in batch:
                    mid = int(getattr(m, "id", 0) or 0)
                    if mid:
                        collected_by_id[mid] = m
                        if offset_id == 0 or mid < offset_id:
                            offset_id = mid
                wait_s = min(int(getattr(fw, "seconds", 3)) + 1, 45)
                await asyncio.sleep(wait_s)
                retries += 1
                if retries <= 6:
                    continue
                break
            except Exception:
                for m in batch:
                    mid = int(getattr(m, "id", 0) or 0)
                    if mid:
                        collected_by_id[mid] = m
                        if offset_id == 0 or mid < offset_id:
                            offset_id = mid
                retries += 1
                if retries <= 3:
                    await asyncio.sleep(1.5 * retries)
                    continue
                break

            if not batch:
                break

            min_id_in_batch = None
            new_count = 0
            for m in batch:
                mid = int(getattr(m, "id", 0) or 0)
                if not mid:
                    continue
                if min_id_in_batch is None or mid < min_id_in_batch:
                    min_id_in_batch = mid
                if mid not in collected_by_id:
                    collected_by_id[mid] = m
                    new_count += 1

            if min_id_in_batch is None or min_id_in_batch <= 1 or new_count == 0:
                break
            if topic_id is not None and min_id_in_batch <= int(topic_id):
                break
            if len(batch) < batch_limit:
                break
            if min_id_in_batch == offset_id:
                break
            offset_id = min_id_in_batch
            if fetch_all:
                await asyncio.sleep(0.06)

        # Fallback for Forum "General" topic (topic_id == 1) where GetRepliesRequest can return empty
        if topic_id == 1 and not collected_by_id:
            all_msgs = await self._fetch_messages_resilient(
                client, entity, topic_id=None, max_messages=safety_cap, fetch_all=fetch_all
            )
            for m in all_msgs:
                rto = getattr(m, "reply_to", None)
                top_id = getattr(rto, "reply_to_top_id", None) if rto else None
                reply_id = getattr(rto, "reply_to_msg_id", None) if rto else None
                forum_topic = getattr(rto, "forum_topic", False) if rto else False
                if (top_id in (None, 1) and (not forum_topic or reply_id in (None, 1))):
                    collected_by_id[int(m.id)] = m

        return sorted(collected_by_id.values(), key=lambda m: int(m.id))

    async def list_media(
        self,
        profile_id: int,
        chat_id: str,
        topic_id: int | None = None,
        limit: int = 500,
        fetch_all: bool = False,
    ) -> list[dict[str, Any]]:
        client = await self.get_client(profile_id, require_authorized=True)
        entity = await client.get_entity(int(chat_id))
        effective_limit = None if fetch_all else max(1, int(limit or 500))

        refs = db.list_imported_telegram_refs(profile_id)
        imported_msgs = refs["imported_messages"]
        progress_mem = refs["progress_memory"]

        raw_messages = await self._fetch_messages_resilient(
            client=client,
            entity=entity,
            topic_id=topic_id,
            max_messages=effective_limit,
            fetch_all=fetch_all,
        )

        items: list[dict[str, Any]] = []
        for msg in raw_messages:
            if getattr(msg, "sticker", None) or getattr(msg, "gif", None):
                continue
            doc = getattr(msg, "document", None)
            if not doc:
                continue
            mime = (getattr(doc, "mime_type", "") or "").lower()
            if mime in ("application/x-tgsticker",):
                continue
            filename = ""
            duration_sec = 0
            is_sticker_or_anim = False
            is_audio_attr = False
            is_video_attr = False
            for attr in getattr(doc, "attributes", []) or []:
                attr_name = type(attr).__name__
                if attr_name in ("DocumentAttributeSticker", "DocumentAttributeAnimated"):
                    is_sticker_or_anim = True
                    break
                if (DocumentAttributeFilename and isinstance(attr, DocumentAttributeFilename)) or attr_name == "DocumentAttributeFilename":
                    filename = getattr(attr, "file_name", "") or filename
                elif (DocumentAttributeVideo and isinstance(attr, DocumentAttributeVideo)) or attr_name == "DocumentAttributeVideo":
                    is_video_attr = True
                    duration_sec = int(getattr(attr, "duration", 0) or 0)
                elif (DocumentAttributeAudio and isinstance(attr, DocumentAttributeAudio)) or attr_name == "DocumentAttributeAudio":
                    # Ignore voice notes only if they have no filename & are < 15s; include real audio lessons!
                    dur = int(getattr(attr, "duration", 0) or 0)
                    if not getattr(attr, "voice", False) or dur >= 30:
                        is_audio_attr = True
                        duration_sec = dur
            if is_sticker_or_anim:
                continue

            lower_name = filename.lower()
            if lower_name in ("sticker.webp", "animatedsticker.tgs") or (mime == "image/webp" and "sticker" in lower_name):
                continue
            video_exts = (".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v", ".flv", ".ts", ".wmv")
            audio_exts = (".mp3", ".m4a", ".ogg", ".wav", ".opus", ".aac", ".flac")
            material_exts = (
                ".pdf", ".docx", ".doc", ".pptx", ".ppt", ".odp", ".odt", ".rtf",
                ".xlsx", ".xls", ".ods", ".csv", ".txt", ".md", ".epub",
                ".png", ".jpg", ".jpeg", ".webp", ".zip", ".rar", ".7z",
            )
            is_video = is_video_attr or mime.startswith("video/") or lower_name.endswith(video_exts)
            is_audio = (not is_video) and (is_audio_attr or mime.startswith("audio/") or lower_name.endswith(audio_exts))
            is_material = (
                mime == "application/pdf"
                or mime.startswith(("text/", "image/"))
                or any(
                    k in mime
                    for k in (
                        "wordprocessingml", "presentationml", "spreadsheetml",
                        "msword", "ms-powerpoint", "ms-excel", "opendocument",
                        "rtf", "epub", "zip",
                    )
                )
                or lower_name.endswith(material_exts)
            )
            if not (is_material or is_video or is_audio):
                continue

            ext = Path(filename).suffix.lower().lstrip(".") if filename else ""
            if not ext:
                if mime == "application/pdf":
                    ext = "pdf"
                elif "wordprocessingml" in mime:
                    ext = "docx"
                elif "presentationml" in mime:
                    ext = "pptx"
                elif mime.startswith("image/"):
                    ext = mime.split("/")[-1]
                elif mime.startswith("text/"):
                    ext = "txt"
                elif is_audio:
                    ext = "mp3"
                elif is_video:
                    ext = "mp4"

            caption_first_line = (msg.message or "").strip().splitlines()[0] if msg.message else ""
            title = caption_first_line or filename or f"Arquivo #{msg.id}"
            estimated_min = max(5, round(duration_sec / 60)) if duration_sec > 0 else (25 if is_material else 30)
            ref_key = f"{chat_id}:{msg.id}"
            mem = progress_mem.get(ref_key)
            media_kind = "video" if (is_video or is_audio) else "pdf"

            items.append(
                {
                    "chat_id": str(chat_id),
                    "message_id": msg.id,
                    "title": title[:200],
                    "filename": filename or title,
                    "media_kind": media_kind,
                    "file_ext": ext.upper() if ext else ("AUDIO" if is_audio else ("VIDEO" if is_video else "ARQUIVO")),
                    "mime_type": mime or ("audio/mpeg" if is_audio else ("video/mp4" if is_video else guess_mime(filename or "", "application/octet-stream"))),
                    "file_size": int(getattr(doc, "size", 0) or 0),
                    "duration_sec": duration_sec,
                    "estimated_minutes": estimated_min,
                    "date": msg.date.isoformat() if msg.date else "",
                    "already_imported": ref_key in imported_msgs,
                    "lesson_id": imported_msgs.get(ref_key),
                    "saved_progress": mem,
                }
            )
        # Return in chronological order (oldest first = Aula 01 -> Aula N)
        items.sort(key=lambda x: int(x["message_id"]))
        return items

    async def import_source_as_course(
        self,
        profile_id: int,
        chat_id: str,
        chat_name: str = "",
        topic_id: int | None = None,
        topic_name: str = "",
        course_name: str | None = None,
        color: str = "#10b981",
        topics_as_modules: bool = False,
        pair_video_pdf: bool = True,
        max_items: int = 10000,
    ) -> dict[str, Any]:
        """Imports an entire Telegram channel, specific topic, or full forum (topics -> modules) into Meus Cursos."""
        resolved_chat_name = chat_name
        if not resolved_chat_name:
            client = await self.get_client(profile_id, require_authorized=True)
            entity = await client.get_entity(int(chat_id))
            resolved_chat_name = getattr(entity, "title", None) or getattr(entity, "first_name", None) or f"Canal {chat_id}"

        final_name = (
            course_name.strip()
            if course_name and course_name.strip()
            else (f"{topic_name} ({resolved_chat_name})" if topic_id and topic_name else resolved_chat_name)
        )

        # Reuse existing linked course if already imported (acts as incremental sync!)
        existing = db.find_course_by_telegram(profile_id, chat_id, topic_id=topic_id)
        if existing:
            course = existing
            created_course = False
        else:
            desc = (
                f"Importado do tópico \"{topic_name}\" em {resolved_chat_name}"
                if topic_id and topic_name
                else f"Importado do Telegram: {resolved_chat_name}"
            )
            course = db.create_area(
                profile_id,
                {
                    "name": final_name,
                    "description": desc,
                    "color": color,
                    "icon": "telegram",
                    "source_type": "telegram",
                    "telegram_chat_id": str(chat_id),
                    "telegram_topic_id": topic_id,
                    "telegram_chat_name": resolved_chat_name,
                    "telegram_topic_name": topic_name,
                },
            )
            created_course = True

        total_created = 0
        total_paired = 0
        total_skipped = 0
        total_restored = 0

        if topics_as_modules and topic_id is None:
            topics = await self.list_topics(profile_id, chat_id)
            if topics:
                for t in topics:
                    mod = db.find_or_create_topic_module(
                        profile_id, course["id"], int(t["topic_id"]), t["title"]
                    )
                    media = await self.list_media(
                        profile_id, chat_id, topic_id=int(t["topic_id"]), limit=max_items, fetch_all=True
                    )
                    if not media:
                        continue
                    res = db.import_telegram_items_into_course(
                        profile_id,
                        course["id"],
                        media,
                        module_id=mod["id"],
                        pair_video_pdf=pair_video_pdf,
                    )
                    total_created += res["created_count"]
                    total_paired += res["paired_count"]
                    total_skipped += res["skipped_duplicates"]
                    total_restored += res["restored_progress_count"]
            else:
                media = await self.list_media(profile_id, chat_id, topic_id=None, limit=max_items, fetch_all=True)
                res = db.import_telegram_items_into_course(
                    profile_id, course["id"], media, module_id=None, pair_video_pdf=pair_video_pdf
                )
                total_created = res["created_count"]
                total_paired = res["paired_count"]
                total_skipped = res["skipped_duplicates"]
                total_restored = res["restored_progress_count"]
        else:
            media = await self.list_media(profile_id, chat_id, topic_id=topic_id, limit=max_items, fetch_all=True)
            res = db.import_telegram_items_into_course(
                profile_id, course["id"], media, module_id=None, pair_video_pdf=pair_video_pdf
            )
            total_created = res["created_count"]
            total_paired = res["paired_count"]
            total_skipped = res["skipped_duplicates"]
            total_restored = res["restored_progress_count"]

        # Always guarantee clean pairing and exact top-to-bottom Telegram order
        db.repair_course_telegram_order(profile_id, course["id"])

        refreshed = db.get_course(profile_id, course["id"])
        return {
            "course": refreshed,
            "created_course": created_course,
            "imported_count": total_created + total_paired,
            "created_count": total_created,
            "paired_count": total_paired,
            "skipped_duplicates": total_skipped,
            "restored_progress_count": total_restored,
        }

    async def sync_course(self, profile_id: int, course_id: int) -> dict[str, Any]:
        """Synchronizes a Telegram-linked course in Meus Cursos to pull newly added videos/PDFs."""
        course = db.get_course(profile_id, course_id)
        if not course:
            raise ValueError("Curso não encontrado.")
        chat_id = course.get("telegram_chat_id", "")
        if not chat_id:
            raise ValueError("Este curso não está vinculado a um canal ou tópico do Telegram.")
        topic_id = course.get("telegram_topic_id")
        modules = db.list_modules(profile_id, area_id=course_id)
        has_topic_modules = any(m.get("telegram_topic_id") is not None for m in modules)

        return await self.import_source_as_course(
            profile_id=profile_id,
            chat_id=chat_id,
            chat_name=course.get("telegram_chat_name") or course["name"],
            topic_id=topic_id,
            topic_name=course.get("telegram_topic_name") or "",
            course_name=course["name"],
            color=course.get("color", "#10b981"),
            topics_as_modules=has_topic_modules and topic_id is None,
            pair_video_pdf=True,
        )

    async def get_message_media_meta(
        self, profile_id: int, chat_id: str, message_id: int
    ) -> tuple[Any, Any, int, str]:
        client = await self.get_client(profile_id, require_authorized=True)
        entity = await client.get_entity(int(chat_id))
        msg = await client.get_messages(entity, ids=int(message_id))
        if not msg or not getattr(msg, "document", None):
            raise FileNotFoundError("Mídia não encontrada no Telegram para essa mensagem.")
        doc = msg.document
        file_size = int(getattr(doc, "size", 0) or 0)
        mime_type = getattr(doc, "mime_type", None) or "application/octet-stream"
        return client, doc, file_size, mime_type

    async def download_message_bytes(
        self, profile_id: int, chat_id: str, message_id: int, max_bytes: int = 60 * 1024 * 1024
    ) -> tuple[bytes, str]:
        """Downloads a Telegram document into memory (for DOCX/PPTX/TXT/IMG preview) without saving to disk."""
        client, doc, file_size, mime_type = await self.get_message_media_meta(
            profile_id, chat_id, message_id
        )
        if file_size > max_bytes:
            raise ValueError(f"Arquivo muito grande para pré-visualização ({file_size // (1024*1024)} MB).")
        buf = bytearray()
        async for chunk in client.iter_download(doc, request_size=STREAM_CHUNK_SIZE):
            buf.extend(chunk)
        return bytes(buf), mime_type

    async def stream_range(
        self,
        profile_id: int,
        chat_id: str,
        message_id: int,
        start: int,
        end: int,
    ) -> AsyncIterator[bytes]:
        """Streams [start, end] inclusive from Telegram with 4 KB offset alignment."""
        client, doc, file_size, _ = await self.get_message_media_meta(profile_id, chat_id, message_id)
        end = min(end, file_size - 1)
        aligned_offset = (start // ALIGN_BYTES) * ALIGN_BYTES
        skip_bytes = start - aligned_offset
        bytes_needed = (end - start) + 1

        remaining = bytes_needed
        first_chunk = True
        async for chunk in client.iter_download(
            doc,
            offset=aligned_offset,
            request_size=STREAM_CHUNK_SIZE,
        ):
            if first_chunk and skip_bytes > 0:
                chunk = chunk[skip_bytes:]
                first_chunk = False
            else:
                first_chunk = False

            if not chunk:
                continue

            if len(chunk) > remaining:
                yield chunk[:remaining]
                break

            yield chunk
            remaining -= len(chunk)
            if remaining <= 0:
                break

    async def shutdown(self) -> None:
        for client in list(self._clients.values()):
            try:
                await client.disconnect()
            except Exception:
                pass
        self._clients.clear()


telegram_manager = TelegramManager()


def parse_range_header(range_header: str | None, file_size: int) -> tuple[int, int, bool]:
    """Parses HTTP Range header and returns (start, end, is_partial)."""
    if file_size <= 0:
        return 0, 0, False
    if not range_header or not range_header.startswith("bytes="):
        return 0, file_size - 1, False

    spec = range_header.replace("bytes=", "", 1).split(",")[0].strip()
    start_str, _, end_str = spec.partition("-")
    if start_str == "":
        suffix_len = int(end_str)
        start = max(0, file_size - suffix_len)
        end = file_size - 1
    else:
        start = int(start_str)
        end = int(end_str) if end_str else file_size - 1

    start = max(0, min(start, file_size - 1))
    end = max(start, min(end, file_size - 1))
    return start, end, True


async def stream_local_file_range(file_path: Path, start: int, end: int) -> AsyncIterator[bytes]:
    """Async chunked generator for a local file without loading it into memory."""
    remaining = (end - start) + 1
    with file_path.open("rb") as f:
        f.seek(start)
        while remaining > 0:
            chunk = f.read(min(STREAM_CHUNK_SIZE, remaining))
            if not chunk:
                break
            yield chunk
            remaining -= len(chunk)


def guess_mime(path_or_name: str, fallback: str = "application/octet-stream") -> str:
    mime, _ = mimetypes.guess_type(path_or_name)
    return mime or fallback
