"""The /ask-ai/ pipeline: contextualize -> embed once -> semantic cache -> agent -> validate -> cache."""
import json
import logging
import math
import re
from datetime import timedelta
from typing import Optional

from django.conf import settings
from django.core.cache import cache
from django.db.models import F
from django.utils import timezone
from pgvector.django import CosineDistance

from .llm_agent import ask_cricmind, contextualize_query
from .llm_clients import embed_text
from .models import SemanticCache

logger = logging.getLogger(__name__)

JSON_BLOCK = re.compile(r"```json\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)
NO_DATA_MARKERS = ("could not find data", "couldn't find data")
MAX_CHART_LABELS = 50
MAX_CHART_DATASETS = 8


class AIServiceError(Exception):
    """Failure the API should report to the client with a safe, generic message."""

    status_code = 502
    public_message = "The AI assistant could not answer right now. Please try again."


class AIBudgetExceeded(AIServiceError):
    status_code = 503
    public_message = "The AI assistant is at capacity right now. Please try again later."


# --------------------------------------------------------------------------- #
# Chart extraction / validation
# --------------------------------------------------------------------------- #
def _number(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("non-finite number")
    return int(number) if number.is_integer() else number


def _validate_chart(config) -> Optional[dict]:
    """Returns a cleaned chart config or None if it doesn't match the expected schema."""
    if not isinstance(config, dict):
        return None
    labels = config.get("labels")
    datasets = config.get("datasets")
    if not isinstance(labels, list) or not labels or len(labels) > MAX_CHART_LABELS:
        return None
    if not isinstance(datasets, list) or not datasets or len(datasets) > MAX_CHART_DATASETS:
        return None

    clean_datasets = []
    for ds in datasets:
        if not isinstance(ds, dict) or not isinstance(ds.get("data"), list) or len(ds["data"]) != len(labels):
            return None
        try:
            data = [_number(v) for v in ds["data"]]
        except (TypeError, ValueError):
            return None
        clean_datasets.append({"label": str(ds.get("label", ""))[:80], "data": data})

    return {
        "chart_type": str(config.get("chart_type", "bar"))[:20],
        "title": str(config.get("title", ""))[:120],
        "labels": [str(label)[:80] for label in labels],
        "datasets": clean_datasets,
    }


def extract_chart(raw_answer: str):
    """Returns (text_without_json_block, chart_config_or_None, chart_ok).

    `chart_ok` is False only when the model emitted a JSON block that was malformed/invalid;
    such answers are shown (without the raw JSON) but never cached.
    """
    match = JSON_BLOCK.search(raw_answer)
    if not match:
        return raw_answer.strip(), None, True
    text = JSON_BLOCK.sub("", raw_answer).strip()
    try:
        chart = _validate_chart(json.loads(match.group(1)))
    except json.JSONDecodeError:
        chart = None
    if chart is None:
        logger.warning("Discarded invalid chart JSON from the model.")
        return text, None, False
    return text, chart, True


# --------------------------------------------------------------------------- #
# Budget / cache helpers
# --------------------------------------------------------------------------- #
def _consume_global_budget() -> bool:
    limit = settings.AI_GLOBAL_DAILY_LIMIT
    if not limit:
        return True
    key = f"ai_budget:{timezone.now():%Y-%m-%d}"
    try:
        cache.add(key, 0, timeout=26 * 3600)
        count = cache.incr(key)
    except Exception:
        return True  # fail open if the cache is unavailable
    return count is None or count <= limit


def _safe_embed(text: str) -> Optional[list]:
    try:
        return embed_text(text)
    except Exception as exc:
        logger.warning("Embedding unavailable (%s); skipping semantic cache.", type(exc).__name__)
        return None


def _public_payload(payload: dict) -> dict:
    data = dict(payload)
    if not settings.EXPOSE_SQL:
        data["sql_used"] = None
    return data


def _lookup_cache(vector: list) -> Optional[dict]:
    cutoff = timezone.now() - timedelta(days=settings.SEMANTIC_CACHE_TTL_DAYS)
    match = (
        SemanticCache.objects.filter(is_blocked=False, created_at__gte=cutoff)
        .annotate(distance=CosineDistance("question_embedding", vector))
        .filter(distance__lt=settings.SEMANTIC_CACHE_MAX_DISTANCE)
        .order_by("distance")
        .first()
    )
    if match is None:
        return None
    logger.info("Semantic cache HIT (distance=%.3f, id=%s)", match.distance, match.pk)
    SemanticCache.objects.filter(pk=match.pk).update(hit_count=F("hit_count") + 1)
    payload = _public_payload(match.response_payload)
    payload.update({"cached_via": "semantic_cache", "distance": float(match.distance), "cache_id": match.pk})
    return payload


def _store_cache(question: str, vector: list, payload: dict) -> Optional[int]:
    try:
        entry = SemanticCache.objects.create(
            original_question=question, question_embedding=vector, response_payload=payload
        )
        return entry.pk
    except Exception:
        logger.exception("Could not write to the semantic cache (ignored).")
        return None


# --------------------------------------------------------------------------- #
# Public entry point
# --------------------------------------------------------------------------- #
def answer_question(raw_question: str, history: list) -> dict:
    """Returns the response payload or raises AIServiceError."""
    question = contextualize_query(raw_question, history)
    vector = _safe_embed(question)

    if vector is not None:
        cached = _lookup_cache(vector)
        if cached:
            return cached

    if not _consume_global_budget():
        logger.error("Global daily AI budget exhausted.")
        raise AIBudgetExceeded()

    logger.info("Semantic cache MISS: running the agent.")
    result = ask_cricmind(question, history, query_vector=vector)
    if not result.get("success"):
        logger.error("Agent failed: code=%s", result.get("code"))
        error = AIServiceError()
        if result.get("code") == "not_configured":
            error.status_code = 503
        raise error

    text, chart, chart_ok = extract_chart(result["answer"])
    queries = result.get("sql_queries") or []
    payload = {
        "success": True,
        "answer": text,
        "chart_config": chart,
        "sql_used": queries[-1] if queries else None,
        "cached_via": "fresh_llm_generation",
    }

    cacheable = (
        vector is not None
        and chart_ok
        and result.get("had_data")
        and not any(marker in text.lower() for marker in NO_DATA_MARKERS)
    )
    if cacheable:
        payload["cache_id"] = _store_cache(question, vector, payload)
    else:
        payload["cache_id"] = None
        logger.info("Answer not cached (had_data=%s, chart_ok=%s).", result.get("had_data"), chart_ok)

    return _public_payload(payload)
