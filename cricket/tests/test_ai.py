from contextlib import ExitStack
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from rest_framework.test import APITestCase
from rest_framework.throttling import SimpleRateThrottle

from cricket.ai_service import extract_chart
from cricket.models import SemanticCache

VECTOR = [0.1] * 768
GOOD_CHART = '```json\n{"chart_type": "bar", "title": "Runs", "labels": ["A", "B"], "datasets": [{"label": "Runs", "data": [10, 20.5]}]}\n```'


class ExtractChartTests(SimpleTestCase):
    def test_no_block(self):
        self.assertEqual(extract_chart("Plain answer."), ("Plain answer.", None, True))

    def test_valid_chart_is_extracted_and_removed_from_text(self):
        text, chart, ok = extract_chart("Kohli leads.\n" + GOOD_CHART)
        self.assertEqual(text, "Kohli leads.")
        self.assertTrue(ok)
        self.assertEqual(chart["labels"], ["A", "B"])
        self.assertEqual(chart["datasets"][0]["data"], [10, 20.5])

    def test_malformed_json_is_discarded(self):
        text, chart, ok = extract_chart("Answer\n```json\n{not json}\n```")
        self.assertEqual(text, "Answer")
        self.assertIsNone(chart)
        self.assertFalse(ok)

    def test_length_mismatch_and_non_numeric_are_rejected(self):
        bad_len = '```json\n{"labels": ["A","B"], "datasets": [{"label": "x", "data": [1]}]}\n```'
        bad_val = '```json\n{"labels": ["A"], "datasets": [{"label": "x", "data": ["abc"]}]}\n```'
        self.assertFalse(extract_chart(bad_len)[2])
        self.assertFalse(extract_chart(bad_val)[2])


@override_settings(EXPOSE_SQL=False, AI_GLOBAL_DAILY_LIMIT=2000)
class AskAIViewTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user("ai@example.com", password="x")
        self.client.force_authenticate(self.user)
        self.url = reverse("ask-ai")

    def patch_pipeline(self, **agent_overrides):
        result = {"success": True, "answer": "Kohli has 8000 runs.", "sql_queries": ["SELECT 1"], "had_data": True}
        result.update(agent_overrides)
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.agent = stack.enter_context(patch("cricket.ai_service.ask_cricmind", return_value=result))
        stack.enter_context(patch("cricket.ai_service.embed_text", return_value=VECTOR))
        stack.enter_context(patch("cricket.ai_service.contextualize_query", side_effect=lambda q, h: q))

    def ask(self, question="How many runs has Kohli scored?", **extra):
        return self.client.post(self.url, {"question": question, **extra}, format="json")

    def test_requires_auth(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.post(self.url, {"question": "hi"}, format="json").status_code, 401)

    def test_input_validation(self):
        self.patch_pipeline()
        self.assertEqual(self.client.post(self.url, {}, format="json").status_code, 400)
        self.assertEqual(self.ask("x" * 1001).status_code, 400)
        self.assertEqual(self.client.post(self.url, {"question": "ok", "history": "nope"}, format="json").status_code, 400)
        self.agent.assert_not_called()

    def test_fresh_answer_is_cached_then_served_from_cache(self):
        self.patch_pipeline()
        first = self.ask()
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.data["cached_via"], "fresh_llm_generation")
        self.assertIsNotNone(first.data["cache_id"])
        self.assertIsNone(first.data["sql_used"])  # SQL is not exposed in production

        second = self.ask()
        self.assertEqual(second.data["cached_via"], "semantic_cache")
        self.assertEqual(second.data["cache_id"], first.data["cache_id"])
        self.assertEqual(self.agent.call_count, 1)

    def test_answers_without_data_are_not_cached(self):
        self.patch_pipeline(had_data=False, answer="I could not find data for that player in the database.")
        self.assertIsNone(self.ask().data["cache_id"])
        self.ask()
        self.assertEqual(SemanticCache.objects.count(), 0)
        self.assertEqual(self.agent.call_count, 2)

    def test_invalid_chart_is_stripped_and_not_cached(self):
        self.patch_pipeline(answer="Here you go.\n```json\n{broken}\n```")
        response = self.ask()
        self.assertEqual(response.data["answer"], "Here you go.")
        self.assertIsNone(response.data["chart_config"])
        self.assertEqual(SemanticCache.objects.count(), 0)

    def test_agent_failure_returns_generic_502(self):
        self.patch_pipeline(success=False, code="agent_error", error="secret internal detail")
        response = self.ask()
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("secret", str(response.data))

    def test_agent_not_configured_returns_503(self):
        self.patch_pipeline(success=False, code="not_configured")
        self.assertEqual(self.ask().status_code, 503)

    @override_settings(AI_GLOBAL_DAILY_LIMIT=1)
    def test_global_daily_budget_stops_fresh_generations(self):
        self.patch_pipeline(had_data=False)  # uncached, so every call needs the budget
        self.assertEqual(self.ask().status_code, 200)
        self.assertEqual(self.ask().status_code, 503)
        self.assertEqual(self.agent.call_count, 1)

    def test_thumbs_down_blocks_the_cached_answer(self):
        self.patch_pipeline()
        cache_id = self.ask().data["cache_id"]
        feedback = self.client.post(reverse("ask-ai-feedback"), {"cache_id": cache_id, "helpful": False}, format="json")
        self.assertEqual(feedback.status_code, 200)
        self.assertTrue(SemanticCache.objects.get(pk=cache_id).is_blocked)
        self.ask()
        self.assertEqual(self.agent.call_count, 2)  # re-generated instead of served from cache

    def test_feedback_for_unknown_answer_is_404(self):
        response = self.client.post(reverse("ask-ai-feedback"), {"cache_id": 999999, "helpful": True}, format="json")
        self.assertEqual(response.status_code, 404)

    def test_per_user_burst_throttle(self):
        self.patch_pipeline()
        with patch.dict(SimpleRateThrottle.THROTTLE_RATES, {"ask_ai_burst": "2/min"}):
            self.assertEqual(self.ask().status_code, 200)
            self.assertEqual(self.ask().status_code, 200)
            self.assertEqual(self.ask().status_code, 429)
