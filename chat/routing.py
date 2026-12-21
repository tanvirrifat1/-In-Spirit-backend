from django.urls import re_path
from . import consumers

websocket_urlpatterns = [
    re_path(r"users/chat/(?P<room_id>\d+)/$", consumers.ChatConsumer.as_asgi()),
    re_path(r"users/inbox/$", consumers.InboxConsumer.as_asgi()),
]
