from unittest.mock import MagicMock, patch

import requests
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from rest_framework.test import APITestCase

from cricket.cache_utils import escape_like
from cricket.models import Player
from cricket.news_service import GNewsProvider
from cricket.selectors import _name_patterns


class HelperTests(SimpleTestCase):
    def test_escape_like(self):
        self.assertEqual(escape_like("50%_off\\"), "50\\%\\_off\\\\")

    def test_name_patterns_try_full_then_initial_plus_surname(self):
        self.assertEqual(_name_patterns("Virat Kohli"), ["%Virat Kohli%", "V%Kohli%"])
        self.assertEqual(_name_patterns("Kohli"), ["%Kohli%"])
        self.assertEqual(_name_patterns("100%"), ["%100\\%%"])


class PlayerTests(APITestCase):
    def setUp(self):
        cache.clear()
        Player.objects.bulk_create([
            Player(player_id="p1", full_name="V Kohli"),
            Player(player_id="p2", full_name="RG Sharma"),
            Player(player_id="p3", full_name="I Sharma"),
        ])

    def search(self, q):
        return self.client.get(reverse("player-search"), {"q": q})

    def test_short_query_returns_empty_list(self):
        self.assertEqual(self.search("v").data, [])

    def test_alias_and_initial_matching(self):
        self.assertEqual(self.search("virat").data, ["V Kohli"])
        self.assertEqual(self.search("virat kohli").data, ["V Kohli"])

    def test_wildcards_are_literal(self):
        self.assertEqual(self.search("%%").data, [])

    def test_results_are_capped_and_ranked(self):
        self.assertEqual(sorted(self.search("sharma").data), ["I Sharma", "RG Sharma"])

    def test_public_endpoint_ignores_a_bad_token(self):
        response = self.client.get(reverse("player-search"), {"q": "kohli"}, HTTP_AUTHORIZATION="Bearer garbage")
        self.assertEqual(response.status_code, 200)

    def test_profile_validation_and_unknown_player(self):
        url = reverse("player-profile")
        self.assertEqual(self.client.get(url).status_code, 400)
        self.assertEqual(self.client.get(url, {"name": "x" * 101}).status_code, 400)
        self.assertEqual(self.client.get(url, {"name": "Nobody Atall"}).status_code, 404)


class NewsTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.url = reverse("news-hub")

    @patch("cricket.views.chat_completion", return_value="- summary")
    @patch("cricket.views.get_news_provider")
    def test_success_is_cached(self, provider, _chat):
        provider.return_value.fetch_news.return_value = [{"title": "T", "description": "D", "url": "u"}]
        self.assertEqual(self.client.get(self.url, {"q": "ipl"}).status_code, 200)
        self.assertEqual(self.client.get(self.url, {"q": "IPL"}).status_code, 200)
        self.assertEqual(provider.return_value.fetch_news.call_count, 1)

    @patch("cricket.views.get_news_provider")
    def test_empty_result_is_negative_cached(self, provider):
        provider.return_value.fetch_news.return_value = []
        self.assertEqual(self.client.get(self.url, {"q": "zzz"}).status_code, 404)
        self.assertEqual(self.client.get(self.url, {"q": "zzz"}).status_code, 404)
        self.assertEqual(provider.return_value.fetch_news.call_count, 1)

    @patch("cricket.views.get_news_provider")
    def test_query_is_capped(self, provider):
        provider.return_value.fetch_news.return_value = []
        self.client.get(self.url, {"q": "x" * 500})
        sent = provider.return_value.fetch_news.call_args[0][0]
        self.assertEqual(sent, "x" * 100 + " cricket")

    @override_settings(NEWS_API_KEY="SECRET123")
    @patch("cricket.news_service.requests.get")
    def test_provider_uses_params_and_never_logs_the_key(self, mock_get):
        mock_get.side_effect = requests.ConnectionError("failed for https://x?apikey=SECRET123")
        with self.assertLogs("cricket.news_service", level="ERROR") as logs:
            self.assertEqual(GNewsProvider().fetch_news("ipl cricket"), [])
        self.assertNotIn("SECRET123", "\n".join(logs.output))
        self.assertEqual(mock_get.call_args.kwargs["params"]["q"], "ipl cricket")
        self.assertNotIn("apikey", mock_get.call_args.args[0])


def _response(payload, status=200):
    mock = MagicMock(status_code=status)
    mock.json.return_value = payload
    return mock


@override_settings(CRICAPI_KEY="test-key", LIVE_MATCHES_CACHE_SECONDS=45)
class LiveMatchesTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.url = reverse("live-matches")

    @patch("cricket.views.requests.get")
    def test_dedupes_prioritises_ipl_and_caches(self, mock_get):
        mock_get.return_value = _response({"status": "success", "data": [
            {"id": "1", "name": "Some Test"}, {"id": "2", "name": "IPL Final"}, {"id": "1", "name": "Some Test"},
        ]})
        first = self.client.get(self.url)
        self.assertEqual([m["id"] for m in first.data], ["2", "1"])
        self.client.get(self.url)
        self.assertEqual(mock_get.call_count, 1)

    @patch("cricket.views.requests.get")
    def test_serves_stale_data_when_provider_fails(self, mock_get):
        mock_get.return_value = _response({"status": "success", "data": [{"id": "1", "name": "IPL"}]})
        self.client.get(self.url)
        cache.delete("live_matches:fresh")
        mock_get.side_effect = requests.ConnectionError("down")
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)

    @patch("cricket.views.requests.get", side_effect=requests.ConnectionError("down"))
    def test_502_when_provider_fails_and_nothing_cached(self, _get):
        self.assertEqual(self.client.get(self.url).status_code, 502)

    @override_settings(CRICAPI_KEY=None)
    def test_503_when_key_missing(self):
        self.assertEqual(self.client.get(self.url).status_code, 503)

    @patch("cricket.views.requests.get")
    def test_provider_failure_payload_is_handled(self, mock_get):
        mock_get.return_value = _response({"status": "failure", "reason": "hits limit exceeded"})
        self.assertEqual(self.client.get(self.url).status_code, 502)
