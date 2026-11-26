from django.urls import path

from .auth_views import LoginView, LogoutView, MeView, RefreshView, RegisterView
from .chat_views import ChatHistoryView
from .views import (
    AskAIFeedbackView, AskAIView, LiveMatchesView, NewsHubView, PlayerProfileView, PlayerSearchView,
)

urlpatterns = [
    path('auth/register/', RegisterView.as_view(), name='register'),
    path('auth/login/', LoginView.as_view(), name='token_obtain_pair'),
    path('auth/refresh/', RefreshView.as_view(), name='token_refresh'),
    path('auth/logout/', LogoutView.as_view(), name='logout'),
    path('auth/me/', MeView.as_view(), name='me'),

    path('ask-ai/', AskAIView.as_view(), name='ask-ai'),
    path('ask-ai/feedback/', AskAIFeedbackView.as_view(), name='ask-ai-feedback'),
    path('news/', NewsHubView.as_view(), name='news-hub'),
    path('player/', PlayerProfileView.as_view(), name='player-profile'),
    path('player-search/', PlayerSearchView.as_view(), name='player-search'),
    path('live-matches/', LiveMatchesView.as_view(), name='live-matches'),

    path('chats/', ChatHistoryView.as_view(), name='chat-history'),
]
