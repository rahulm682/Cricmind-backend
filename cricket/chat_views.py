import logging
import uuid

from django.db import IntegrityError
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import ChatSession
from .serializers import ChatSessionSerializer
from .throttles import BASE_THROTTLES, ChatThrottle

logger = logging.getLogger(__name__)

DEFAULT_PAGE_SIZE = 100
MAX_PAGE_SIZE = 200
MAX_CHATS_PER_USER = 500


def _int_param(request, name, default, minimum=0, maximum=None):
    try:
        value = int(request.query_params.get(name, default))
    except (TypeError, ValueError):
        return default
    value = max(minimum, value)
    return min(value, maximum) if maximum else value


class ChatHistoryView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [*BASE_THROTTLES, ChatThrottle]

    @extend_schema(
        parameters=[OpenApiParameter("limit", int), OpenApiParameter("offset", int)],
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        """The caller's chats, newest first. Total count is in the X-Total-Count header."""
        limit = _int_param(request, "limit", DEFAULT_PAGE_SIZE, minimum=1, maximum=MAX_PAGE_SIZE)
        offset = _int_param(request, "offset", 0)
        queryset = ChatSession.objects.filter(user=request.user)
        total = queryset.count()
        chats = queryset[offset:offset + limit]
        data = [{"id": c.id, "title": c.title, "messages": c.messages} for c in chats]
        return Response(data, status=status.HTTP_200_OK, headers={"X-Total-Count": str(total)})

    @extend_schema(request=ChatSessionSerializer, responses={200: OpenApiTypes.OBJECT})
    def post(self, request):
        """Create or update a chat.

        Send no `id` (preferred) to get a server-generated one. If a client-supplied `id` already
        belongs to another user, a fresh id is issued: ALWAYS use the returned `chat_id`.
        """
        serializer = ChatSessionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        chat_id = data.get("id")

        owned = ChatSession.objects.filter(user=request.user)
        is_update = bool(chat_id) and owned.filter(pk=chat_id).exists()
        if not is_update and owned.count() >= MAX_CHATS_PER_USER:
            return Response({"error": "Chat limit reached. Delete an old chat first."}, status=status.HTTP_409_CONFLICT)

        defaults = {"title": data["title"].strip(), "messages": data["messages"]}
        for _ in range(3):
            if not chat_id or (not is_update and ChatSession.objects.filter(pk=chat_id).exists()):
                chat_id = uuid.uuid4().hex  # new chat, or the id belongs to someone else
            try:
                chat, created = ChatSession.objects.update_or_create(id=chat_id, user=request.user, defaults=defaults)
                return Response({"status": "success", "chat_id": chat.id, "created": created}, status=status.HTTP_200_OK)
            except IntegrityError:  # id collided with another user's chat between check and write
                chat_id = None
                is_update = False
        return Response({"error": "Could not save chat."}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def delete(self, request):
        """Delete one of the caller's chats. The id may be in the JSON body or the ?id= query string."""
        chat_id = request.data.get("id") if isinstance(request.data, dict) else None
        chat_id = chat_id or request.query_params.get("id")
        if not chat_id:
            return Response({"error": "Missing chat ID."}, status=status.HTTP_400_BAD_REQUEST)

        deleted, _ = ChatSession.objects.filter(id=str(chat_id)[:50], user=request.user).delete()
        if not deleted:
            return Response({"error": "Chat not found"}, status=status.HTTP_404_NOT_FOUND)
        return Response({"status": "deleted"}, status=status.HTTP_200_OK)
