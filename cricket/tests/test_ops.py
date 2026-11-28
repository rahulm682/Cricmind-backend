import json
import os
import tempfile
from datetime import timedelta

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from cricket.models import Delivery, Match, SemanticCache

SAMPLE_DIR = os.path.join(settings.BASE_DIR, "jsons", "ipl_json")


class HealthTests(TestCase):
    def test_health_and_ready(self):
        self.assertEqual(self.client.get(reverse("health")).json(), {"status": "ok"})
        ready = self.client.get(reverse("ready"))
        self.assertEqual(ready.status_code, 200)
        self.assertEqual(ready.json()["checks"]["database"], "ok")

    def test_request_id_header_is_echoed_and_generated(self):
        self.assertEqual(self.client.get(reverse("health"), HTTP_X_REQUEST_ID="abc12345-trace").headers["X-Request-ID"], "abc12345-trace")
        self.assertEqual(len(self.client.get(reverse("health"), HTTP_X_REQUEST_ID="bad id!").headers["X-Request-ID"]), 32)


class IngestTests(TestCase):
    def setUp(self):
        if not os.path.isdir(SAMPLE_DIR) or not any(f.endswith(".json") for f in os.listdir(SAMPLE_DIR)):
            self.skipTest("no sample Cricsheet file in jsons/ipl_json")

    def test_ingest_is_idempotent_and_refreshes_views(self):
        call_command("ingest_cricsheet", SAMPLE_DIR, verbosity=0)
        self.assertEqual(Match.objects.count(), len([f for f in os.listdir(SAMPLE_DIR) if f.endswith(".json")]))
        self.assertGreater(Delivery.objects.count(), 0)
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM vw_match_summary")
            self.assertGreaterEqual(cursor.fetchone()[0], 1)

        deliveries = Delivery.objects.count()
        call_command("ingest_cricsheet", SAMPLE_DIR, "--skip-refresh", verbosity=0)  # second run: nothing new
        self.assertEqual(Delivery.objects.count(), deliveries)

    def test_bad_file_fails_loudly_and_leaves_no_partial_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "999.json"), "w") as handle:
                json.dump({"info": {"dates": ["2024-01-01"], "teams": ["A", "B"]}, "innings": [
                    {"team": "A", "overs": [{"over": 0, "deliveries": [{"batter": "Ghost", "bowler": "X", "non_striker": "Y", "runs": {}}]}]}
                ]}, handle)
            with self.assertRaises(CommandError):
                call_command("ingest_cricsheet", tmp, "--skip-refresh", verbosity=0, stderr=open(os.devnull, "w"))
        self.assertFalse(Match.objects.filter(match_id="999").exists())


class CleanupCacheTests(TestCase):
    def make(self, age_days, **extra):
        entry = SemanticCache.objects.create(
            original_question=f"q{age_days}{extra}", question_embedding=[0.0] * 768, response_payload={}, **extra
        )
        SemanticCache.objects.filter(pk=entry.pk).update(created_at=timezone.now() - timedelta(days=age_days))
        return entry

    def test_deletes_old_entries_but_keeps_recent_and_upvoted(self):
        old, recent, upvoted = self.make(30), self.make(1), self.make(30, upvotes=3)
        call_command("cleanup_cache", "--days", "7", verbosity=0)
        remaining = set(SemanticCache.objects.values_list("pk", flat=True))
        self.assertEqual(remaining, {recent.pk, upvoted.pk})
        self.assertNotIn(old.pk, remaining)
