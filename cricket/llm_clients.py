"""Lazily-created, shared Groq / Gemini clients with timeouts and retries.

Clients are created on first use (not at import time) so that a missing API key
no longer crashes the whole Django process on startup.
"""
import logging
import time
from functools import lru_cache

from django.conf import settings

logger = logging.getLogger(__name__)


class LLMNotConfigured(RuntimeError):
    pass


@lru_cache(maxsize=1)
def get_groq_client():
    from groq import Groq

    if not settings.GROQ_API_KEY:
        raise LLMNotConfigured("GROQ_API_KEY is not set.")
    return Groq(api_key=settings.GROQ_API_KEY, timeout=settings.LLM_TIMEOUT_SECONDS, max_retries=2)


@lru_cache(maxsize=1)
def get_gemini_client():
    from google import genai
    from google.genai import types

    if not settings.GEMINI_API_KEY:
        raise LLMNotConfigured("GEMINI_API_KEY is not set.")
    return genai.Client(
        api_key=settings.GEMINI_API_KEY,
        http_options=types.HttpOptions(timeout=int(settings.LLM_TIMEOUT_SECONDS * 1000)),
    )


def chat_completion(prompt: str, temperature: float = 0.0) -> str:
    """Single-turn Groq chat completion. Raises on failure (callers decide the fallback)."""
    response = get_groq_client().chat.completions.create(
        model=settings.GROQ_MODEL,
        messages=[{"role": "user", "content": prompt}],
        temperature=temperature,
    )
    return (response.choices[0].message.content or "").strip()


def embed_text(text: str, attempts: int = 2) -> list:
    """Return a 768-dim embedding for `text`. Retries once on transient failure."""
    from google.genai import types

    last_exc = None
    for attempt in range(1, attempts + 1):
        try:
            response = get_gemini_client().models.embed_content(
                model=settings.EMBEDDING_MODEL,
                contents=text,
                config=types.EmbedContentConfig(output_dimensionality=settings.EMBEDDING_DIMENSIONS),
            )
            values = list(response.embeddings[0].values)
            if len(values) != settings.EMBEDDING_DIMENSIONS:
                raise ValueError(f"Unexpected embedding size {len(values)}")
            return values
        except LLMNotConfigured:
            raise
        except Exception as exc:  # network / quota / provider errors
            last_exc = exc
            logger.warning("Embedding attempt %s/%s failed: %s", attempt, attempts, type(exc).__name__)
            if attempt < attempts:
                time.sleep(0.5 * attempt)
    raise last_exc
