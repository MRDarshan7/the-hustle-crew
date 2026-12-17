"""Multi-key Gemini + Groq LLM router with round-robin, cooldowns, and JSON repair.

Never logs or exposes raw API keys; all telemetry uses masked key slots
such as ``gemini:key#1`` or ``groq:key#2``.
"""

from __future__ import annotations

import asyncio
import json
import mimetypes
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Type, TypeVar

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
        for token in ("429", "resource_exhausted", "quota", "rate limit", "ratelimit")
    ):
        return COOLDOWN_QUOTA_SECONDS
    if any(
        token in text
        for token in ("503", "502", "504", "timeout", "timed out", "unavailable", "connection")
    ):
        return COOLDOWN_TRANSIENT_SECONDS
    return COOLDOWN_TRANSIENT_SECONDS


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


def _render_file_to_image_parts(
    file_path: Path,
    *,
    dpi: int = 190,
    max_pdf_pages: int = 8,
) -> List[types.Part]:
    suffix = file_path.suffix.lower()
    if suffix == ".pdf":
        parts: List[types.Part] = []
        with pymupdf.open(str(file_path)) as doc:
            page_count = min(len(doc), max_pdf_pages)
            for page_idx in range(page_count):
                page = doc[page_idx]
                pix = page.get_pixmap(dpi=dpi, alpha=False)
                parts.append(
                    types.Part.from_bytes(
                        data=pix.tobytes("png"),
                        mime_type="image/png",
                    )
                )
        if not parts:
            raise LLMRouterError(f"PDF '{file_path.name}' contains 0 renderable pages.")
        return parts

    mime_type, _ = mimetypes.guess_type(str(file_path))
    if not mime_type:
        mime_type = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
        }.get(suffix, "image/png")
    return [types.Part.from_bytes(data=file_path.read_bytes(), mime_type=mime_type)]


class LLMRouter:
    """Round-robin multi-key router across Gemini (primary + multimodal) and Groq (text failover)."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        *,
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

        g_keys = gemini_keys if gemini_keys is not None else cfg.gemini_keys_list
        q_keys = groq_keys if groq_keys is not None else cfg.groq_keys_list

        self.gemini_flash_model = gemini_flash_model or cfg.GEMINI_FLASH_MODEL
        self.gemini_pro_model = gemini_pro_model or cfg.GEMINI_PRO_MODEL
        self.groq_model = groq_model or cfg.GROQ_MODEL

        self._gemini_slots: List[KeySlotState] = [
            KeySlotState(provider="gemini", index=i, api_key=k)
            for i, k in enumerate(g_keys, start=1)
        ]
        self._groq_slots: List[KeySlotState] = [
            KeySlotState(provider="groq", index=i, api_key=k)
            for i, k in enumerate(q_keys, start=1)
        ]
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

    def generate_multimodal_structured_sync(
        self,
        *,
        file_path: Path,
        prompt: str,
        model_cls: Type[T],
        system_instruction: Optional[str] = None,
        model_name: Optional[str] = None,
        dpi: int = 190,
        max_pdf_pages: int = 8,
        thinking_level: Optional[str] = "LOW",
        stage: Optional[str] = None,
    ) -> T:
        """Execute multimodal PDF/image extraction using Gemini keys only."""
        if not self._gemini_slots:
            raise LLMQuotaExhaustedError(
                "No Gemini API keys configured for multimodal document extraction."
            )

        target_model = model_name or self.gemini_flash_model
        parts = _render_file_to_image_parts(
            file_path, dpi=dpi, max_pdf_pages=max_pdf_pages
        )
        contents: List[Any] = [*parts, prompt]

        errors: List[str] = []
        attempts = len(self._gemini_slots)
        for _ in range(attempts):
            slot = self._next_healthy_slot(self._gemini_slots, "_gemini_cursor")
            if slot is None:
                break
            t0 = time.perf_counter()
            try:
                result = self._call_gemini_sync(
                    slot=slot,
                    model_name=target_model,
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
                        model=target_model,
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
                errors.append(f"{slot.masked_label}: {err_tag}")

        raise LLMQuotaExhaustedError(
            "All Gemini API keys are exhausted or on cooldown for multimodal extraction"
            + (f" ({'; '.join(errors)})" if errors else ".")
        )

    def generate_text_structured_sync(
        self,
        *,
        prompt: str,
        model_cls: Type[T],
        system_instruction: Optional[str] = None,
        gemini_model: Optional[str] = None,
        groq_model: Optional[str] = None,
        thinking_level: Optional[str] = "LOW",
        stage: Optional[str] = None,
    ) -> T:
        """Execute structured text generation: Gemini primary -> Groq failover."""
        target_gemini = gemini_model or self.gemini_pro_model
        target_groq = groq_model or self.groq_model
        errors: List[str] = []

        # 1. Try Gemini keys first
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
                        fallback_used=False,
                        stage=stage,
                    )
                )
                return result
            except Exception as exc:
                self._mark_cooldown(slot, exc)
                status_info = getattr(getattr(exc, "response", None), "status_code", None)
                err_tag = f"{type(exc).__name__}({status_info})" if status_info else type(exc).__name__
                errors.append(f"{slot.masked_label}: {err_tag}")

        # 2. Fail over to Groq keys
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
                        fallback_used=bool(self._gemini_slots),
                        stage=stage,
                    )
                )
                return result
            except Exception as exc:
                self._mark_cooldown(slot, exc)
                status_info = getattr(getattr(exc, "response", None), "status_code", None)
                err_tag = f"{type(exc).__name__}({status_info})" if status_info else type(exc).__name__
                errors.append(f"{slot.masked_label}: {err_tag}")

        raise LLMQuotaExhaustedError(
            "All Gemini and Groq API keys are missing, cooled down, or exhausted"
            + (f" ({'; '.join(errors)})" if errors else ".")
        )

    async def generate_multimodal_structured(
        self,
        *,
        file_path: Path,
        prompt: str,
        model_cls: Type[T],
        system_instruction: Optional[str] = None,
        model_name: Optional[str] = None,
        dpi: int = 190,
        max_pdf_pages: int = 8,
        thinking_level: Optional[str] = "LOW",
        stage: Optional[str] = None,
    ) -> T:
        return await asyncio.to_thread(
            self.generate_multimodal_structured_sync,
            file_path=file_path,
            prompt=prompt,
            model_cls=model_cls,
            system_instruction=system_instruction,
            model_name=model_name,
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
            gemini_model=gemini_model,
            groq_model=groq_model,
            thinking_level=thinking_level,
            stage=stage,
        )
