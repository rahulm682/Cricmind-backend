import logging

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from .models import UserProfile
from .serializers import DeleteAccountSerializer, LogoutSerializer, RegisterSerializer
from .throttles import BASE_THROTTLES, LoginThrottle, RefreshThrottle, RegisterThrottle

logger = logging.getLogger(__name__)


class RegisterView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [RegisterThrottle]

    @extend_schema(request=RegisterSerializer, responses={201: OpenApiTypes.OBJECT})
    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        email = data["email"]

        if User.objects.filter(username__iexact=email).exists():
            return Response({"error": "An account with this email already exists."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            with transaction.atomic():
                user = User.objects.create_user(
                    username=email, email=email, password=data["password"],
                    first_name=data["first_name"], last_name=data["last_name"],
                )
                UserProfile.objects.create(
                    user=user, phone_number=data["phone_number"], favorite_team=data["favorite_team"]
                )
        except IntegrityError:  # lost a race with a concurrent registration
            return Response({"error": "An account with this email already exists."}, status=status.HTTP_400_BAD_REQUEST)

        logger.info("Registered new user id=%s", user.pk)
        return Response({"message": "Account created successfully! You can now log in."}, status=status.HTTP_201_CREATED)


class LoginView(TokenObtainPairView):
    throttle_classes = [LoginThrottle]


class RefreshView(TokenRefreshView):
    throttle_classes = [RefreshThrottle]


class LogoutView(APIView):
    """Blacklists the given refresh token so it can't be used again."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [RefreshThrottle]

    @extend_schema(request=LogoutSerializer, responses={205: None})
    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            RefreshToken(serializer.validated_data["refresh"]).blacklist()
        except TokenError:
            return Response({"error": "Invalid or expired token."}, status=status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_205_RESET_CONTENT)


class MeView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = BASE_THROTTLES

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        user = request.user
        profile = UserProfile.objects.filter(user=user).first()
        return Response({
            "email": user.email,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "phone_number": getattr(profile, "phone_number", None),
            "favorite_team": getattr(profile, "favorite_team", None),
        })

    @extend_schema(request=DeleteAccountSerializer, responses={204: None})
    def delete(self, request):
        """Permanently deletes the account, profile and chats. Requires the current password."""
        serializer = DeleteAccountSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if not request.user.check_password(serializer.validated_data["password"]):
            return Response({"error": "Incorrect password."}, status=status.HTTP_403_FORBIDDEN)
        logger.info("Deleting account id=%s", request.user.pk)
        request.user.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
