"""Multi-key Gemini + Groq LLM router with round-robin, cooldowns, and JSON repair.

Never logs or exposes raw API keys; all telemetry uses masked key slots
such as ``gemini:key#1`` or ``groq:key#2``.
"""

from __future__ import annotations

import asyncio
import base64
import json
import mimetypes
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Type, TypeVar

import pymupdf
import httpx
from google import genai
from google.genai import types
from pydantic import BaseModel, ValidationError

from .config import Settings, get_settings

T = TypeVar("T", bound=BaseModel)

GROQ_CHAT_COMPLETIONS_URL = "https://api.groq.com/openai/v1/chat/completions"
COOLDOWN_QUOTA_SECONDS = 60.0
COOLDOWN_TRANSIENT_SECONDS = 15.0


class LLMRouterError(RuntimeError):
    """Base error for LLM routing failures."""


class LLMQuotaExhaustedError(LLMRouterError):
    """Raised when all configured provider keys are missing, cooled down, or exhausted."""


@dataclass
class KeySlotState:
    provider: str
    index: int
    api_key: str
    cooldown_until: float = 0.0
    last_error: Optional[str] = None

    @property
    def masked_label(self) -> str:
        return f"{self.provider}:key#{self.index}"

    def is_available(self, now: Optional[float] = None) -> bool:
        current = time.monotonic() if now is None else now
        return current >= self.cooldown_until


@dataclass
class CallMetadata:
    provider: str
    key_slot: str
    model: str
    latency_ms: int
    fallback_used: bool = False
    stage: Optional[str] = None


def _classify_cooldown_seconds(exc: Exception) -> float:
    text = f"{type(exc).__name__}: {exc}".lower()
    if any(
        token in text
        for token in (
            "402",
            "429",
            "resource_exhausted",
            "quota",
            "rate limit",
            "ratelimit",
            "payment",
            "insufficient",
        )
    ):
        return COOLDOWN_QUOTA_SECONDS
    if any(
        token in text
        for token in ("503", "502", "504", "timeout", "timed out", "unavailable", "connection")
    ):
        return COOLDOWN_TRANSIENT_SECONDS
    return COOLDOWN_TRANSIENT_SECONDS


def _sanitize_error_text(raw: Any, extra_secrets: Optional[List[str]] = None) -> str:
    s = str(raw or "")
    for sec in extra_secrets or []:
        if sec:
            s = s.replace(sec, "[REDACTED]")
    s = re.sub(r"sk-or-v1-[0-9A-Za-z_-]{8,}", "[REDACTED_OR_KEY]", s)
    s = re.sub(r"AIza[0-9A-Za-z_-]{8,}", "[REDACTED_GEMINI_KEY]", s)
    s = re.sub(r"gsk_[0-9A-Za-z_-]{8,}", "[REDACTED_GROQ_KEY]", s)
    return s


def _compact_schema(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {
            k: _compact_schema(v)
            for k, v in obj.items()
            if k not in ("title", "description")
        }
    if isinstance(obj, list):
        return [_compact_schema(item) for item in obj]
    return obj


def _extract_json_object(raw_text: str) -> str:
    stripped = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", stripped, flags=re.DOTALL)
    if fence_match:
        return fence_match.group(1).strip()
    first_brace = stripped.find("{")
    last_brace = stripped.rfind("}")
    if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
        return stripped[first_brace : last_brace + 1]
    return stripped


def _render_file_to_raw_images(
    file_path: Optional[Path] = None,
    *,
    file_bytes: Optional[bytes] = None,
    filename_hint: Optional[str] = None,
    dpi: int = 190,
    max_pdf_pages: int = 8,
) -> List[Tuple[bytes, str]]:
    name_for_ext = filename_hint or (file_path.name if file_path is not None else "document.pdf")
    suffix = Path(name_for_ext).suffix.lower()
    if suffix in {".pdf", ".tif", ".tiff"}:
        images: List[Tuple[bytes, str]] = []
        fitz_type = "pdf" if suffix == ".pdf" else "tiff"
        doc_cm = (
            pymupdf.open(stream=file_bytes, filetype=fitz_type)
            if file_bytes is not None
            else pymupdf.open(str(file_path))
        )
        with doc_cm as doc:
            page_count = min(len(doc), max_pdf_pages)
            for page_idx in range(page_count):
                page = doc[page_idx]
                pix = page.get_pixmap(dpi=dpi, alpha=False)
                images.append((pix.tobytes("png"), "image/png"))
        if not images:
            raise LLMRouterError(f"Document '{name_for_ext}' contains 0 renderable pages.")
        return images

    mime_type, _ = mimetypes.guess_type(name_for_ext)
    if not mime_type:
        mime_type = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
        }.get(suffix, "image/png")
    if file_bytes is not None:
        return [(file_bytes, mime_type)]
    if file_path is None:
        raise LLMRouterError(f"No path or in-memory bytes supplied for '{name_for_ext}'.")
    return [(file_path.read_bytes(), mime_type)]


def _render_file_to_image_parts(
    file_path: Optional[Path] = None,
    *,
    file_bytes: Optional[bytes] = None,
    filename_hint: Optional[str] = None,
    dpi: int = 190,
    max_pdf_pages: int = 8,
) -> List[types.Part]:
    return [
        types.Part.from_bytes(data=raw_bytes, mime_type=mime_type)
        for raw_bytes, mime_type in _render_file_to_raw_images(
            file_path,
            file_bytes=file_bytes,
            filename_hint=filename_hint,
            dpi=dpi,
            max_pdf_pages=max_pdf_pages,
        )
    ]


class LLMRouter:
    """Round-robin multi-key router across OpenRouter (primary if enabled), Gemini, and Groq."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        *,
        openrouter_keys: Optional[List[str]] = None,
        openrouter_enabled: Optional[bool] = None,
        openrouter_base_url: Optional[str] = None,
        openrouter_model: Optional[str] = None,
        gemini_keys: Optional[List[str]] = None,
        groq_keys: Optional[List[str]] = None,
        gemini_flash_model: Optional[str] = None,
        gemini_pro_model: Optional[str] = None,
        groq_model: Optional[str] = None,
        time_fn: Callable[[], float] = time.monotonic,
        gemini_client_factory: Optional[Callable[[str], Any]] = None,
        http_client: Optional[httpx.Client] = None,
    ) -> None:
        cfg = settings or get_settings()
        self._time_fn = time_fn
        self._gemini_client_factory = gemini_client_factory or (
            lambda api_key: genai.Client(
                api_key=api_key,
                http_options=types.HttpOptions(timeout=30000),
            )
        )
        self._external_http_client = http_client

        explicit_override = (
            openrouter_keys is not None or gemini_keys is not None or groq_keys is not None
        )
        or_enabled = (
            openrouter_enabled if openrouter_enabled is not None else cfg.OPENROUTER_ENABLED
        )
        if not or_enabled:
            o_keys: List[str] = []
        elif openrouter_keys is not None:
            o_keys = openrouter_keys
        elif explicit_override:
            o_keys = []
        else:
            o_keys = cfg.openrouter_keys_list

        g_keys = gemini_keys if gemini_keys is not None else cfg.gemini_keys_list
        q_keys = groq_keys if groq_keys is not None else cfg.groq_keys_list

        self.openrouter_base_url = (openrouter_base_url or cfg.OPENROUTER_BASE_URL).rstrip("/")
        self.openrouter_model = openrouter_model or cfg.OPENROUTER_MODEL
        self.gemini_flash_model = gemini_flash_model or cfg.GEMINI_FLASH_MODEL
        self.gemini_pro_model = gemini_pro_model or cfg.GEMINI_PRO_MODEL
        self.groq_model = groq_model or cfg.GROQ_MODEL

        self._openrouter_slots: List[KeySlotState] = [
            KeySlotState(provider="openrouter", index=i, api_key=k)
            for i, k in enumerate(o_keys, start=1)
        ]
        self._gemini_slots: List[KeySlotState] = [
            KeySlotState(provider="gemini", index=i, api_key=k)
            for i, k in enumerate(g_keys, start=1)
        ]
        self._groq_slots: List[KeySlotState] = [
            KeySlotState(provider="groq", index=i, api_key=k)
            for i, k in enumerate(q_keys, start=1)
        ]
        self._openrouter_cursor = 0
        self._gemini_cursor = 0
        self._groq_cursor = 0
        self._lock = threading.Lock()

        self.last_provider_used: Optional[str] = None
        self.last_key_slot: Optional[str] = None
        self.last_model_used: Optional[str] = None
        self.stage_trace: Dict[str, Dict[str, Any]] = {}

    def _next_healthy_slot(
        self, slots: List[KeySlotState], cursor_attr: str
    ) -> Optional[KeySlotState]:
        if not slots:
            return None
        with self._lock:
            now = self._time_fn()
            start = getattr(self, cursor_attr) % len(slots)
            for offset in range(len(slots)):
                idx = (start + offset) % len(slots)
                slot = slots[idx]
                if slot.is_available(now):
                    setattr(self, cursor_attr, (idx + 1) % len(slots))
                    return slot
        return None

    def _mark_cooldown(self, slot: KeySlotState, exc: Exception) -> None:
        duration = _classify_cooldown_seconds(exc)
        with self._lock:
            slot.cooldown_until = self._time_fn() + duration
            slot.last_error = f"{type(exc).__name__}"

    def _record_meta(self, meta: CallMetadata) -> None:
        with self._lock:
            self.last_provider_used = meta.provider
            self.last_key_slot = meta.key_slot
            self.last_model_used = meta.model
            if meta.stage:
                self.stage_trace[meta.stage] = {
                    "provider": meta.provider,
                    "key_slot": meta.key_slot,
                    "model": meta.model,
                    "latency_ms": meta.latency_ms,
                    "fallback_used": meta.fallback_used,
                }

    @staticmethod
    def _is_thinking_unsupported_error(exc: Exception) -> bool:
        low = f"{type(exc).__name__}: {exc}".lower()
        return "thinking" in low and (
            "400" in low
            or "invalid" in low
            or "unsupported" in low
            or "not supported" in low
            or "unknown" in low
        )

    def _call_gemini_sync(
        self,
        *,
        slot: KeySlotState,
        model_name: str,
        contents: List[Any],
        model_cls: Type[T],
        system_instruction: Optional[str] = None,
        thinking_level: Optional[str] = None,
    ) -> T:
        client = self._gemini_client_factory(slot.api_key)
        base_kwargs: Dict[str, Any] = {
            "response_mime_type": "application/json",
            "response_schema": model_cls,
            "system_instruction": system_instruction,
        }
        supports_thinking = bool(
            thinking_level and ("gemini-3" in model_name or "gemini-4" in model_name)
        )
        candidate_levels: List[Optional[str]] = []
        if supports_thinking and thinking_level:
            candidate_levels.append(thinking_level)
            if thinking_level != "LOW":
                candidate_levels.append("LOW")
            if thinking_level != "MINIMAL":
                candidate_levels.append("MINIMAL")
        candidate_levels.append(None)

        response = None
        last_thinking_exc: Optional[Exception] = None
        for lvl in candidate_levels:
            config_kwargs = dict(base_kwargs)
            if lvl is not None:
                config_kwargs["thinking_config"] = types.ThinkingConfig(
                    thinking_level=lvl
                )
            config = types.GenerateContentConfig(**config_kwargs)
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=config,
                )
                break
            except Exception as exc:
                if lvl is not None and self._is_thinking_unsupported_error(exc):
                    last_thinking_exc = exc
                    continue
                raise

        if response is None and last_thinking_exc is not None:
            raise last_thinking_exc
        raw_text = getattr(response, "text", None) or ""
        if not raw_text:
            raise LLMRouterError(f"Empty response from Gemini model '{model_name}'.")
        return model_cls.model_validate_json(_extract_json_object(raw_text))

    def _call_groq_sync(
        self,
        *,
        slot: KeySlotState,
        model_name: str,
        prompt: str,
        model_cls: Type[T],
        system_instruction: Optional[str] = None,
        temperature: float = 0.0,
    ) -> T:
        schema_json = json.dumps(
            _compact_schema(model_cls.model_json_schema()),
            ensure_ascii=False,
            separators=(",", ":"),
        )
        sys_prompt = (
            f"{system_instruction or 'You are a precise legal and land-record analysis assistant.'}\n\n"
            "Return ONLY a valid JSON object strictly matching this JSON Schema:\n"
            f"{schema_json}"
        )
        messages: List[Dict[str, str]] = [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": prompt},
        ]

        def _post_chat(msgs: List[Dict[str, str]], use_json_format: bool = True) -> str:
            payload: Dict[str, Any] = {
                "model": model_name,
                "messages": msgs,
                "temperature": temperature,
                "max_tokens": 4500,
            }
            if use_json_format:
                payload["response_format"] = {"type": "json_object"}
            headers = {"Authorization": f"Bearer {slot.api_key}"}

            def _send(body: Dict[str, Any]) -> httpx.Response:
                if self._external_http_client is not None:
                    return self._external_http_client.post(
                        GROQ_CHAT_COMPLETIONS_URL,
                        headers=headers,
                        json=body,
                        timeout=60.0,
                    )
                with httpx.Client(timeout=60.0) as http:
                    return http.post(
                        GROQ_CHAT_COMPLETIONS_URL,
                        headers=headers,
                        json=body,
                    )

            resp = _send(payload)
            if resp.status_code == 400 and use_json_format and "json_validate_failed" in resp.text:
                # Reasoning models on Groq can emit reasoning tokens before JSON; retry without json_object lock
                fallback_payload = {k: v for k, v in payload.items() if k != "response_format"}
                resp = _send(fallback_payload)
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"]

        raw_text = _post_chat(messages)
        cleaned = _extract_json_object(raw_text)
        try:
            return model_cls.model_validate_json(cleaned)
        except (ValidationError, json.JSONDecodeError) as first_err:
            # 1 repair retry on invalid JSON / schema mismatch
            repair_messages = messages + [
                {"role": "assistant", "content": raw_text},
                {
                    "role": "user",
                    "content": (
                        "Your previous JSON failed schema validation with error:\n"
                        f"{first_err}\n\n"
                        "Repair and return ONLY the corrected valid JSON object."
                    ),
                },
            ]
            repaired_text = _post_chat(repair_messages)
            return model_cls.model_validate_json(_extract_json_object(repaired_text))

    def _all_secrets(self) -> List[str]:
        return [
            s.api_key
            for s in (*self._openrouter_slots, *self._gemini_slots, *self._groq_slots)
            if s.api_key
        ]

    def _call_openrouter_sync(
        self,
        *,
        slot: KeySlotState,
        model_name: str,
        prompt: str,
        model_cls: Type[T],
        system_instruction: Optional[str] = None,
        raw_images: Optional[List[Tuple[bytes, str]]] = None,
    ) -> T:
        schema_json = json.dumps(
            _compact_schema(model_cls.model_json_schema()),
            ensure_ascii=False,
            separators=(",", ":"),
        )
        sys_prompt = (
            f"{system_instruction or 'You are a precise legal and land-record analysis assistant.'}\n\n"
            "Return ONLY a valid JSON object strictly matching this JSON Schema:\n"
            f"{schema_json}"
        )

        if raw_images:
            user_content: Any = [{"type": "text", "text": prompt}]
            for raw_bytes, mime_type in raw_images:
                b64 = base64.b64encode(raw_bytes).decode("ascii")
                user_content.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime_type};base64,{b64}"},
                    }
                )
        else:
            user_content = prompt

        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_content},
        ]
        url = f"{self.openrouter_base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {slot.api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://landtitle.ai",
            "X-Title": "Landtitle AI",
        }

        def _post_chat(msgs: List[Dict[str, Any]]) -> str:
            payload: Dict[str, Any] = {
                "model": model_name,
                "messages": msgs,
                "response_format": {"type": "json_object"},
                "max_tokens": 8192,
            }
            if self._external_http_client is not None:
                resp = self._external_http_client.post(
                    url,
                    headers=headers,
                    json=payload,
                    timeout=90.0,
                )
            else:
                with httpx.Client(timeout=90.0) as http:
                    resp = http.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            msg_content = data["choices"][0]["message"]["content"]
            if isinstance(msg_content, list):
                msg_content = "\n".join(
                    str(part.get("text", ""))
                    for part in msg_content
                    if isinstance(part, dict)
                )
            return str(msg_content or "")

        raw_text = _post_chat(messages)
        cleaned = _extract_json_object(raw_text)
        try:
            return model_cls.model_validate_json(cleaned)
        except (ValidationError, json.JSONDecodeError) as first_err:
            repair_messages = messages + [
                {"role": "assistant", "content": raw_text},
                {
                    "role": "user",
                    "content": (
                        "Your previous JSON failed schema validation with error:\n"
                        f"{first_err}\n\n"
                        "Repair and return ONLY the corrected valid JSON object without markdown fences."
                    ),
                },
            ]
            repaired_text = _post_chat(repair_messages)
            return model_cls.model_validate_json(_extract_json_object(repaired_text))

    def generate_multimodal_structured_sync(
        self,
        *,
        file_path: Optional[Path] = None,
        file_bytes: Optional[bytes] = None,
        filename_hint: Optional[str] = None,
        prompt: str,
        model_cls: Type[T],
        system_instruction: Optional[str] = None,
        model_name: Optional[str] = None,
        openrouter_model: Optional[str] = None,
        dpi: int = 190,
        max_pdf_pages: int = 8,
        thinking_level: Optional[str] = "LOW",
        stage: Optional[str] = None,
    ) -> T:
        """Execute multimodal PDF/image extraction: OpenRouter primary -> Gemini keys fallback (never Groq)."""
        if not self._openrouter_slots and not self._gemini_slots:
            raise LLMQuotaExhaustedError(
                "No OpenRouter or Gemini API keys configured for multimodal document extraction."
            )

        target_openrouter = openrouter_model or self.openrouter_model
        target_gemini = model_name or self.gemini_flash_model
        raw_images = _render_file_to_raw_images(
            file_path,
            file_bytes=file_bytes,
            filename_hint=filename_hint,
            dpi=dpi,
            max_pdf_pages=max_pdf_pages,
        )

        errors: List[str] = []
        secrets = self._all_secrets()

        # 1. Try OpenRouter primary when configured
        for _ in range(len(self._openrouter_slots)):
            slot = self._next_healthy_slot(self._openrouter_slots, "_openrouter_cursor")
            if slot is None:
                break
            t0 = time.perf_counter()
            try:
                result = self._call_openrouter_sync(
                    slot=slot,
                    model_name=target_openrouter,
                    prompt=prompt,
                    model_cls=model_cls,
                    system_instruction=system_instruction,
                    raw_images=raw_images,
                )
                latency_ms = int((time.perf_counter() - t0) * 1000)
                self._record_meta(
                    CallMetadata(
                        provider="openrouter",
                        key_slot=slot.masked_label,
                        model=target_openrouter,
                        latency_ms=latency_ms,
                        fallback_used=False,
                        stage=stage,
                    )
                )
                return result
            except Exception as exc:
                self._mark_cooldown(slot, exc)
                status_info = getattr(getattr(exc, "response", None), "status_code", None)
                err_tag = f"{type(exc).__name__}({status_info})" if status_info else type(exc).__name__
                errors.append(_sanitize_error_text(f"{slot.masked_label}: {err_tag}", secrets))

        # 2. Fall back to direct Gemini keys (never Groq)
        parts = [types.Part.from_bytes(data=b, mime_type=m) for b, m in raw_images]
        contents: List[Any] = [*parts, prompt]
        for _ in range(len(self._gemini_slots)):
            slot = self._next_healthy_slot(self._gemini_slots, "_gemini_cursor")
            if slot is None:
                break
            t0 = time.perf_counter()
            try:
                result = self._call_gemini_sync(
                    slot=slot,
                    model_name=target_gemini,
                    contents=contents,
                    model_cls=model_cls,
                    system_instruction=system_instruction,
                    thinking_level=thinking_level,
                )
                latency_ms = int((time.perf_counter() - t0) * 1000)
                self._record_meta(
                    CallMetadata(
                        provider="gemini",
                        key_slot=slot.masked_label,
                        model=target_gemini,
                        latency_ms=latency_ms,
                        fallback_used=bool(self._openrouter_slots),
                        stage=stage,
                    )
                )
                return result
            except Exception as exc:
                self._mark_cooldown(slot, exc)
                status_info = getattr(getattr(exc, "response", None), "status_code", None)
                err_tag = f"{type(exc).__name__}({status_info})" if status_info else type(exc).__name__
                errors.append(_sanitize_error_text(f"{slot.masked_label}: {err_tag}", secrets))

        raise LLMQuotaExhaustedError(
            "All OpenRouter and Gemini API keys are exhausted or on cooldown for multimodal extraction"
            + (f" ({'; '.join(errors)})" if errors else ".")
        )

    def generate_text_structured_sync(
        self,
        *,
        prompt: str,
        model_cls: Type[T],
        system_instruction: Optional[str] = None,
        openrouter_model: Optional[str] = None,
        gemini_model: Optional[str] = None,
        groq_model: Optional[str] = None,
        thinking_level: Optional[str] = "LOW",
        stage: Optional[str] = None,
    ) -> T:
        """Execute structured text generation: OpenRouter primary -> Gemini -> Groq failover."""
        target_openrouter = openrouter_model or self.openrouter_model
        target_gemini = gemini_model or self.gemini_pro_model
        target_groq = groq_model or self.groq_model
        errors: List[str] = []
        secrets = self._all_secrets()

        # 1. Try OpenRouter keys first when enabled/configured
        for _ in range(len(self._openrouter_slots)):
            slot = self._next_healthy_slot(self._openrouter_slots, "_openrouter_cursor")
            if slot is None:
                break
            t0 = time.perf_counter()
            try:
                result = self._call_openrouter_sync(
                    slot=slot,
                    model_name=target_openrouter,
                    prompt=prompt,
                    model_cls=model_cls,
                    system_instruction=system_instruction,
                )
                latency_ms = int((time.perf_counter() - t0) * 1000)
                self._record_meta(
                    CallMetadata(
                        provider="openrouter",
                        key_slot=slot.masked_label,
                        model=target_openrouter,
                        latency_ms=latency_ms,
                        fallback_used=False,
                        stage=stage,
                    )
                )
                return result
            except Exception as exc:
                self._mark_cooldown(slot, exc)
                status_info = getattr(getattr(exc, "response", None), "status_code", None)
                err_tag = f"{type(exc).__name__}({status_info})" if status_info else type(exc).__name__
                errors.append(_sanitize_error_text(f"{slot.masked_label}: {err_tag}", secrets))

        # 2. Fall back to direct Gemini keys
        for _ in range(len(self._gemini_slots)):
            slot = self._next_healthy_slot(self._gemini_slots, "_gemini_cursor")
            if slot is None:
                break
            t0 = time.perf_counter()
            try:
                result = self._call_gemini_sync(
                    slot=slot,
                    model_name=target_gemini,
                    contents=[prompt],
                    model_cls=model_cls,
                    system_instruction=system_instruction,
                    thinking_level=thinking_level,
                )
                latency_ms = int((time.perf_counter() - t0) * 1000)
                self._record_meta(
                    CallMetadata(
                        provider="gemini",
                        key_slot=slot.masked_label,
                        model=target_gemini,
                        latency_ms=latency_ms,
                        fallback_used=bool(self._openrouter_slots),
                        stage=stage,
                    )
                )
                return result
            except Exception as exc:
                self._mark_cooldown(slot, exc)
                status_info = getattr(getattr(exc, "response", None), "status_code", None)
                err_tag = f"{type(exc).__name__}({status_info})" if status_info else type(exc).__name__
                errors.append(_sanitize_error_text(f"{slot.masked_label}: {err_tag}", secrets))

        # 3. Fail over to Groq keys
        for _ in range(len(self._groq_slots)):
            slot = self._next_healthy_slot(self._groq_slots, "_groq_cursor")
            if slot is None:
                break
            t0 = time.perf_counter()
            try:
                result = self._call_groq_sync(
                    slot=slot,
                    model_name=target_groq,
                    prompt=prompt,
                    model_cls=model_cls,
                    system_instruction=system_instruction,
                )
                latency_ms = int((time.perf_counter() - t0) * 1000)
                self._record_meta(
                    CallMetadata(
                        provider="groq",
                        key_slot=slot.masked_label,
                        model=target_groq,
                        latency_ms=latency_ms,
                        fallback_used=bool(self._openrouter_slots or self._gemini_slots),
                        stage=stage,
                    )
                )
                return result
            except Exception as exc:
                self._mark_cooldown(slot, exc)
                status_info = getattr(getattr(exc, "response", None), "status_code", None)
                err_tag = f"{type(exc).__name__}({status_info})" if status_info else type(exc).__name__
                errors.append(_sanitize_error_text(f"{slot.masked_label}: {err_tag}", secrets))

        raise LLMQuotaExhaustedError(
            "All OpenRouter, Gemini, and Groq API keys are missing, cooled down, or exhausted"
            + (f" ({'; '.join(errors)})" if errors else ".")
        )

    async def generate_multimodal_structured(
        self,
        *,
        file_path: Optional[Path] = None,
        file_bytes: Optional[bytes] = None,
        filename_hint: Optional[str] = None,
        prompt: str,
        model_cls: Type[T],
        system_instruction: Optional[str] = None,
        model_name: Optional[str] = None,
        openrouter_model: Optional[str] = None,
        dpi: int = 190,
        max_pdf_pages: int = 8,
        thinking_level: Optional[str] = "LOW",
        stage: Optional[str] = None,
    ) -> T:
        return await asyncio.to_thread(
            self.generate_multimodal_structured_sync,
            file_path=file_path,
            file_bytes=file_bytes,
            filename_hint=filename_hint,
            prompt=prompt,
            model_cls=model_cls,
            system_instruction=system_instruction,
            model_name=model_name,
            openrouter_model=openrouter_model,
            dpi=dpi,
            max_pdf_pages=max_pdf_pages,
            thinking_level=thinking_level,
            stage=stage,
        )

    async def generate_text_structured(
        self,
        *,
        prompt: str,
        model_cls: Type[T],
        system_instruction: Optional[str] = None,
        openrouter_model: Optional[str] = None,
        gemini_model: Optional[str] = None,
        groq_model: Optional[str] = None,
        thinking_level: Optional[str] = "LOW",
        stage: Optional[str] = None,
    ) -> T:
        return await asyncio.to_thread(
            self.generate_text_structured_sync,
            prompt=prompt,
            model_cls=model_cls,
            system_instruction=system_instruction,
            openrouter_model=openrouter_model,
            gemini_model=gemini_model,
            groq_model=groq_model,
            thinking_level=thinking_level,
            stage=stage,
        )
