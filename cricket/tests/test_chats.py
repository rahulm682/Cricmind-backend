from django.contrib.auth.models import User
from django.core.cache import cache
from django.urls import reverse
from rest_framework.test import APITestCase

from cricket.models import ChatSession


class ChatTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.alice = User.objects.create_user("alice@example.com", password="x")
        self.bob = User.objects.create_user("bob@example.com", password="x")
        self.url = reverse("chat-history")

    def test_requires_authentication(self):
        self.assertEqual(self.client.get(self.url).status_code, 401)

    def test_server_generates_id_when_none_sent(self):
        self.client.force_authenticate(self.alice)
        response = self.client.post(self.url, {"title": "Hello", "messages": []}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["chat_id"]), 32)
        self.assertTrue(response.data["created"])

    def test_owner_can_update_with_client_id(self):
        self.client.force_authenticate(self.alice)
        self.client.post(self.url, {"id": "1700000000000", "title": "v1", "messages": []}, format="json")
        response = self.client.post(self.url, {"id": "1700000000000", "title": "v2", "messages": [{"a": 1}]}, format="json")
        self.assertEqual(response.data["chat_id"], "1700000000000")
        self.assertFalse(response.data["created"])
        self.assertEqual(ChatSession.objects.get(pk="1700000000000").title, "v2")

    def test_colliding_id_gets_fresh_id_and_other_users_chat_is_untouched(self):
        ChatSession.objects.create(id="same", user=self.bob, title="bob's", messages=[])
        self.client.force_authenticate(self.alice)
        response = self.client.post(self.url, {"id": "same", "title": "alice's", "messages": []}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(response.data["chat_id"], "same")
        self.assertEqual(ChatSession.objects.get(pk="same").title, "bob's")
        self.assertEqual(ChatSession.objects.get(pk=response.data["chat_id"]).user, self.alice)

    def test_invalid_id_and_oversized_payload_rejected(self):
        self.client.force_authenticate(self.alice)
        self.assertEqual(self.client.post(self.url, {"id": "a/b", "title": "t"}, format="json").status_code, 400)
        huge = [{"t": "x" * 1000}] * 600
        self.assertEqual(self.client.post(self.url, {"title": "t", "messages": huge}, format="json").status_code, 400)

    def test_list_is_scoped_to_user_and_reports_total(self):
        ChatSession.objects.create(id="a1", user=self.alice, title="A", messages=[])
        ChatSession.objects.create(id="b1", user=self.bob, title="B", messages=[])
        self.client.force_authenticate(self.alice)
        response = self.client.get(self.url)
        self.assertEqual([c["id"] for c in response.data], ["a1"])
        self.assertEqual(response["X-Total-Count"], "1")

    def test_cannot_delete_someone_elses_chat(self):
        ChatSession.objects.create(id="b1", user=self.bob, title="B", messages=[])
        self.client.force_authenticate(self.alice)
        self.assertEqual(self.client.delete(self.url, {"id": "b1"}, format="json").status_code, 404)
        self.assertTrue(ChatSession.objects.filter(pk="b1").exists())
        self.client.force_authenticate(self.bob)
        self.assertEqual(self.client.delete(self.url + "?id=b1").status_code, 200)
