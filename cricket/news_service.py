import logging

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

TIMEOUT = (3, 8)  # connect, read


def _redact(message: str) -> str:
    """Never let the provider API key reach the logs (requests puts the URL in exception text)."""
    key = settings.NEWS_API_KEY
    return message.replace(key, "***") if key else message


class BaseNewsProvider:
    """The blueprint for all future news providers."""

    def fetch_news(self, query):
        raise NotImplementedError("Subclasses must implement fetch_news")


class GNewsProvider(BaseNewsProvider):
    def fetch_news(self, query):
        try:
            response = requests.get(
                "https://gnews.io/api/v4/search",
                params={"q": query, "lang": "en", "max": 10, "apikey": settings.NEWS_API_KEY},
                timeout=TIMEOUT,
            )
            response.raise_for_status()
            data = response.json()
            return [
                {
                    "title": article.get("title"),
                    "description": article.get("description"),
                    "url": article.get("url"),
                    "image_url": article.get("image"),
                    "source": (article.get("source") or {}).get("name"),
                    "published_at": article.get("publishedAt"),
                }
                for article in data.get("articles", [])
            ]
        except Exception as exc:
            logger.error("GNews API failed: %s", _redact(f"{type(exc).__name__}: {exc}"))
            return []


class NewsAPIProvider(BaseNewsProvider):
    def fetch_news(self, query):
        try:
            response = requests.get(
                "https://newsapi.org/v2/everything",
                params={"q": query, "language": "en", "pageSize": 10},
                headers={"X-Api-Key": settings.NEWS_API_KEY or ""},
                timeout=TIMEOUT,
            )
            response.raise_for_status()
            data = response.json()
            return [
                {
                    "title": article.get("title"),
                    "description": article.get("description"),
                    "url": article.get("url"),
                    "image_url": article.get("urlToImage"),
                    "source": (article.get("source") or {}).get("name"),
                    "published_at": article.get("publishedAt"),
                }
                for article in data.get("articles", [])
            ]
        except Exception as exc:
            logger.error("NewsAPI failed: %s", _redact(f"{type(exc).__name__}: {exc}"))
            return []


def get_news_provider():
    """Factory function to easily swap providers via the NEWS_PROVIDER env var."""
    if (settings.NEWS_PROVIDER or "gnews").lower() == "newsapi":
        return NewsAPIProvider()
    return GNewsProvider()
