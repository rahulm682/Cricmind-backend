"""Rate limits. Rates are defined in settings.REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']."""
from rest_framework.throttling import AnonRateThrottle, SimpleRateThrottle, UserRateThrottle

# Global defaults, repeated on views that declare their own throttle list.
BASE_THROTTLES = [AnonRateThrottle, UserRateThrottle]


class IPRateThrottle(SimpleRateThrottle):
    """Limits by client IP regardless of whether the caller is authenticated."""

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


# --- per-user (LLM cost control) ---
class AskAIBurstThrottle(UserRateThrottle):
    scope = "ask_ai_burst"


class AskAIDailyThrottle(UserRateThrottle):
    scope = "ask_ai_daily"


class ChatThrottle(UserRateThrottle):
    scope = "chat"


class FeedbackThrottle(UserRateThrottle):
    scope = "feedback"


# --- per-IP (public endpoints) ---
class RegisterThrottle(IPRateThrottle):
    scope = "register"


class LoginThrottle(IPRateThrottle):
    scope = "login"


class RefreshThrottle(IPRateThrottle):
    scope = "refresh"


class NewsThrottle(IPRateThrottle):
    scope = "news"


class LiveMatchesThrottle(IPRateThrottle):
    scope = "live_matches"


class PlayerThrottle(IPRateThrottle):
    scope = "player"
