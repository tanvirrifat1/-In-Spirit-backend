from django.urls import path
from .views import (
    ChatRoomListView, 
    ChatRoomDetailView, 
    ChatRoomMessagesView,
    MessageListView, 
    MessageDetailView, 
    MessageCreateAPIView, 
    MessageListAPIView,
    ChatRoomAddParticipantView,
    ChatRoomRemoveParticipantView,
    ChatRoomLeaveView,
    ChatRoomMediaView,
    ChatRoomMuteView,
    ChatRoomClearView,
)

urlpatterns = [
    # Chat room endpoints
    path('chat-rooms/', ChatRoomListView.as_view(), name='chatroom-list'),
    path('chat-rooms/<int:pk>/', ChatRoomDetailView.as_view(), name='chatroom-detail'),
    path('chat-rooms/<int:pk>/messages/', ChatRoomMessagesView.as_view(), name='chatroom-messages'),
    path('chat-rooms/<int:pk>/add-participant/', ChatRoomAddParticipantView.as_view(), name='chatroom-add-participant'),
    path('chat-rooms/<int:pk>/remove-participant/', ChatRoomRemoveParticipantView.as_view(), name='chatroom-remove-participant'),
    path('chat-rooms/<int:pk>/leave/', ChatRoomLeaveView.as_view(), name='chatroom-leave'),
    path('chat-rooms/<int:pk>/media/', ChatRoomMediaView.as_view(), name='chatroom-media'),
    path('chat-rooms/<int:pk>/mute/', ChatRoomMuteView.as_view(), name='chatroom-mute'),
    path('chat-rooms/<int:pk>/clear/', ChatRoomClearView.as_view(), name='chatroom-clear'),
    
    # Message endpoints
    path('messages/', MessageListView.as_view(), name='message-list'),
    path('messages/<int:pk>/', MessageDetailView.as_view(), name='message-detail'),
    
    # Additional message endpoints
    # path('message/send/', MessageCreateAPIView.as_view(), name='message-create'),
    path('message/history/', MessageListAPIView.as_view(), name='message-history'),
]