import json
import re

from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

CHAT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,50}$")
MAX_CHAT_MESSAGES = 500
MAX_CHAT_BYTES = 512 * 1024


# --- auth ---------------------------------------------------------------- #
class RegisterSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=150)
    password = serializers.CharField(max_length=128, write_only=True, trim_whitespace=False)
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    phone_number = serializers.RegexField(
        r"^[0-9+() -]{7,15}$", required=False, allow_blank=True, default="",
        error_messages={"invalid": "Enter a valid phone number (7-15 digits/symbols)."},
    )
    favorite_team = serializers.CharField(max_length=50, required=False, allow_blank=True, default="")

    def validate_email(self, value):
        return value.strip().lower()

    def validate(self, attrs):
        candidate = User(
            username=attrs["email"], email=attrs["email"],
            first_name=attrs.get("first_name", ""), last_name=attrs.get("last_name", ""),
        )
        try:
            validate_password(attrs["password"], candidate)  # runs AUTH_PASSWORD_VALIDATORS
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": list(exc.messages)})
        return attrs


class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField()


class DeleteAccountSerializer(serializers.Serializer):
    password = serializers.CharField(trim_whitespace=False)


# --- AI ------------------------------------------------------------------ #
class HistoryMessageSerializer(serializers.Serializer):
    role = serializers.CharField(max_length=20, required=False, default="user")
    content = serializers.CharField(allow_blank=True, required=False, default="", trim_whitespace=False)

    def validate_content(self, value):
        return value[:1500]  # truncate rather than reject long assistant answers


class AskAISerializer(serializers.Serializer):
    question = serializers.CharField(max_length=1000)
    history = serializers.ListField(child=HistoryMessageSerializer(), required=False, default=list)

    def validate_history(self, value):
        return value[-6:]  # the pipeline only ever uses the most recent messages


class FeedbackSerializer(serializers.Serializer):
    cache_id = serializers.IntegerField(min_value=1)
    helpful = serializers.BooleanField()


# --- chats --------------------------------------------------------------- #
class ChatSessionSerializer(serializers.Serializer):
    id = serializers.CharField(max_length=50, required=False, allow_null=True, allow_blank=True)
    title = serializers.CharField(max_length=255)
    messages = serializers.ListField(child=serializers.JSONField(), required=False, default=list, max_length=MAX_CHAT_MESSAGES)

    def validate_id(self, value):
        if value and not CHAT_ID_RE.match(value):
            raise serializers.ValidationError("Chat id may only contain letters, digits, '-' and '_'.")
        return value or None

    def validate_messages(self, value):
        if len(json.dumps(value)) > MAX_CHAT_BYTES:
            raise serializers.ValidationError("Chat is too large.")
        return value
