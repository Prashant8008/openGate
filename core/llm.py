"""Shared Gemini access for AI-powered skills.

    from core.llm import generate_structured
    result = await generate_structured(MyPydanticModel, [prompt, *parts])

* Async (``client.aio``), so a slow model call never blocks other tenants.
* Structured output: the response is validated against a Pydantic model.
* Every failure becomes a ``ToolError`` with a user-facing message, and the
  caller only charges credits after this returns, so failed calls are free.
"""

from __future__ import annotations

import asyncio
import logging
from functools import lru_cache
from typing import Any, TypeVar

from google import genai
from google.genai import errors, types
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, ValidationError

from core.config import get_settings

logger = logging.getLogger("opengate.llm")

T = TypeVar("T", bound=BaseModel)

# Inline uploads are limited to ~20 MB per request by the Gemini API.
MAX_INLINE_BYTES = 18 * 1024 * 1024
_RETRYABLE = {429, 500, 502, 503, 504}


@lru_cache
def _client() -> genai.Client:
    key = get_settings().gemini_api_key
    if not key:
        raise ToolError("AI features are not configured on this gateway (GEMINI_API_KEY is missing).")
    return genai.Client(api_key=key, http_options=types.HttpOptions(timeout=25_000))


def file_part(data: bytes, mime_type: str) -> types.Part:
    if len(data) > MAX_INLINE_BYTES:
        raise ToolError("The file is too large for AI processing (max 18 MB).")
    return types.Part.from_bytes(data=data, mime_type=mime_type)


async def generate_structured(model_cls: type[T], contents: list[Any], *, temperature: float = 0.1) -> T:
    settings = get_settings()
    client = _client()
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=model_cls,
        temperature=temperature,
    )
    # Busy/overloaded answers (429, 500, 503, 504) are common and short-lived:
    # retry the main model with a short wait, then try the fallback model once.
    attempts = [settings.gemini_model, settings.gemini_model]
    if settings.gemini_fallback_model and settings.gemini_fallback_model != settings.gemini_model:
        attempts.append(settings.gemini_fallback_model)

    response = None
    for index, model in enumerate(attempts):
        last = index == len(attempts) - 1
        try:
            response = await client.aio.models.generate_content(model=model, contents=contents, config=config)
            break
        except errors.APIError as exc:
            code = getattr(exc, "code", None)
            logger.warning("Gemini %s attempt %d failed: %s", model, index + 1, exc)
            if code in _RETRYABLE and not last:
                await asyncio.sleep(1.5 * (index + 1))
                continue
            if code in _RETRYABLE:
                raise ToolError("The AI service is very busy right now. Try again in a minute.") from exc
            if isinstance(exc, errors.ClientError):
                raise ToolError("The AI service could not process this input.") from exc
            raise ToolError("The AI service had an error. Try again shortly.") from exc
        except Exception as exc:  # network errors, timeouts
            logger.warning("Gemini %s attempt %d failed: %r", model, index + 1, exc)
            if not last:
                await asyncio.sleep(1.0)
                continue
            raise ToolError("Could not reach the AI service. Try again shortly.") from exc
    assert response is not None

    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, model_cls):
        return parsed
    try:
        return model_cls.model_validate_json(response.text or "")
    except (ValidationError, ValueError) as exc:
        raise ToolError("The AI returned an unreadable answer. Try again.") from exc
