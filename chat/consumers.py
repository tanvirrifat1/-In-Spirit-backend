import json
import logging
import os
import uuid
from urllib.parse import parse_qs

from channels.generic.websocket import AsyncWebsocketConsumer
from channels.db import database_sync_to_async
from django.contrib.auth.models import AnonymousUser
from django.utils import timezone
from django.core.files.base import ContentFile
from django.conf import settings

from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError

from . import live
from .models import ChatRoom, Message


from subscriptions.access import has_full_access, subscription_required_body

logger = logging.getLogger(__name__)


class ChatConsumer(AsyncWebsocketConsumer):
    
    def get_filename_from_binary(self, bytes_data):
        """
        Detect file type from binary data and generate appropriate filename
        """
        # Check file signatures (magic numbers)
        if bytes_data.startswith(b'\x89PNG\r\n\x1a\n'):
            return f"{uuid.uuid4().hex}.png"
        elif bytes_data.startswith(b'\xff\xd8\xff'):
            return f"{uuid.uuid4().hex}.jpg"
        elif bytes_data.startswith(b'GIF87a') or bytes_data.startswith(b'GIF89a'):
            return f"{uuid.uuid4().hex}.gif"
        elif bytes_data.startswith(b'RIFF') and b'WEBP' in bytes_data[:12]:
            return f"{uuid.uuid4().hex}.webp"
        elif bytes_data.startswith(b'%PDF'):
            return f"{uuid.uuid4().hex}.pdf"
        elif bytes_data.startswith(b'PK\x03\x04'):
            return f"{uuid.uuid4().hex}.zip"
        elif bytes_data.startswith(b'ID3') or bytes_data.startswith(b'\xff\xfb'):
            return f"{uuid.uuid4().hex}.mp3"
        elif bytes_data[4:8] == b'ftyp' and (
            bytes_data[8:12] in (b'M4A ', b'M4B ')
            # Android records voice as a generic MPEG-4 (mp42/isom): it is
            # audio when it has a sound track and no video track.
            or (b'soun' in bytes_data and b'vide' not in bytes_data)
        ):
            # AAC audio in an MPEG-4 container: phone voice recordings.
            return f"{uuid.uuid4().hex}.m4a"
        elif bytes_data.startswith(b'ftyp') or bytes_data[4:8] == b'ftyp':
            return f"{uuid.uuid4().hex}.mp4"
        elif bytes_data.startswith(b'RIFF') and b'WAVE' in bytes_data[:12]:
            return f"{uuid.uuid4().hex}.wav"
        elif bytes_data[:2] in (b'\xff\xf1', b'\xff\xf9'):
            # Raw AAC (ADTS).
            return f"{uuid.uuid4().hex}.aac"
        elif bytes_data.startswith(b'OggS'):
            return f"{uuid.uuid4().hex}.ogg"
        else:
            # Default to .bin if type cannot be detected
            return f"{uuid.uuid4().hex}.bin"
    
    def detect_file_type(self, filename):
        """
        Determine if file should be stored as image, audio, or general file
        """
        ext = filename.lower().split('.')[-1]
        
        image_extensions = ['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'svg']
        audio_extensions = ['mp3', 'wav', 'ogg', 'aac', 'm4a', 'flac']
        
        if ext in image_extensions:
            return 'image'
        elif ext in audio_extensions:
            return 'audio'
        else:
            return 'file'
    async def connect(self):
        # 1) Extract room_id
        self.room_id = self.scope['url_route']['kwargs']['room_id']
        self.room_group_name = f"chat_{self.room_id}"

        # 2) Pull token from query string
        query_string = self.scope.get('query_string', b'').decode()
        token = parse_qs(query_string).get('token', [None])[0]

        # 3) Default to Anonymous
        self.scope['user'] = AnonymousUser()

        # 4) Validate JWT and set self.scope['user']
        if token:
            try:
                validated_token = JWTAuthentication().get_validated_token(token)
                user = await database_sync_to_async(JWTAuthentication().get_user)(validated_token)
                self.scope['user'] = user
            except (InvalidToken, TokenError):
                return await self.close()

        # 5) Check that user is authenticated and a room participant
        user = self.scope['user']
        if not user.is_authenticated:
            return await self.close()

        try:
            room = await database_sync_to_async(ChatRoom.objects.get)(pk=self.room_id)
        except ChatRoom.DoesNotExist:
            return await self.close()

        is_participant = await database_sync_to_async(
            room.participants.filter(pk=user.pk).exists
        )()
        if not is_participant:
            return await self.close()

        # A one-to-one chat closes when either side blocked the other.
        if await self._blocked_in_room(user):
            return await self.close()

        # 6) All checks passed
        await self.channel_layer.group_add(self.room_group_name, self.channel_name)
        await self.accept()
        # The chat is open on screen: it counts as read.
        await database_sync_to_async(live.mark_room_read)(room, user)

    MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB

    def _mark_read(self):
        room = ChatRoom.objects.filter(pk=self.room_id).first()
        if room:
            live.mark_room_read(room, self.scope['user'])

    @database_sync_to_async
    def _blocked_in_room(self, user):
        from users.access import is_blocked_between
        room = ChatRoom.objects.get(pk=self.room_id)
        others = list(room.participants.exclude(pk=user.pk))
        return len(others) == 1 and is_blocked_between(user, others[0])

    @database_sync_to_async
    def _is_member(self, user):
        return ChatRoom.objects.filter(pk=self.room_id, participants=user).exists()

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard(self.room_group_name, self.channel_name)

    async def receive(self, text_data=None, bytes_data=None):
        """
        Handle both JSON text messages and binary file uploads.
        """

        user = self.scope['user']

        # Membership is re-checked: a removed or departed member's open
        # socket must not keep posting into the room.
        if not await self._is_member(user):
            return await self.close()

        if await self._blocked_in_room(user):
            return await self.send(text_data=json.dumps({"error": "You cannot message this user."}))

        # Free accounts can only view (see subscriptions/middleware.py).
        if not await database_sync_to_async(has_full_access)(user):
            return await self.send(text_data=json.dumps(subscription_required_body()))

        # CASE 1: JSON text messages
        if text_data:
            try:
                data = json.loads(text_data)
            except ValueError:
                return await self.send(text_data=json.dumps({"error": "Invalid JSON"}))

            content = data.get("message", "").strip()
            if not content:
                # Files come as binary frames; never save an empty message.
                return
            timestamp = timezone.now().isoformat()

            # Get the room object
            room = await database_sync_to_async(ChatRoom.objects.get)(pk=self.room_id)
            
            message_obj = await database_sync_to_async(Message.objects.create)(
                room=room,
                sender=user,
                content=content,
            )

            await self.channel_layer.group_send(
                self.room_group_name,
                {
                    "type": "chat_message",
                    "message": message_obj.content,
                    "sender": user.username,
                    "sender_id": user.pk,
                    **_sender_details(user),
                    "timestamp": message_obj.timestamp.isoformat(),
                    "image": message_obj.image.url if message_obj.image else None,
                    "audio": message_obj.audio.url if message_obj.audio else None,
                    "file": message_obj.file.url if message_obj.file else None,
                },
            )
            return

        # CASE 2: Binary file uploads
        if bytes_data:
            if len(bytes_data) > self.MAX_UPLOAD_BYTES:
                return await self.send(text_data=json.dumps({"error": "File is too large (max 10 MB)."}))
            try:
                # Try to detect file type from binary data
                filename = self.get_filename_from_binary(bytes_data)

                # Wrap into Django ContentFile
                file_obj = ContentFile(bytes_data, name=filename)

                # Determine which field to use based on file type
                file_type = self.detect_file_type(filename)
                
                # Get the room object
                room = await database_sync_to_async(ChatRoom.objects.get)(pk=self.room_id)
                
                # Create message with appropriate field
                if file_type == 'image':
                    message_obj = await database_sync_to_async(Message.objects.create)(
                        room=room,
                        sender=user,
                        content="",
                        image=file_obj,
                    )
                elif file_type == 'audio':
                    message_obj = await database_sync_to_async(Message.objects.create)(
                        room=room,
                        sender=user,
                        content="",
                        audio=file_obj,
                    )
                else:
                    message_obj = await database_sync_to_async(Message.objects.create)(
                        room=room,
                        sender=user,
                        content="",
                        file=file_obj,
                    )

                await self.channel_layer.group_send(
                    self.room_group_name,
                    {
                        "type": "chat_message",
                        "message": "",
                        "sender": user.username,
                        "sender_id": user.pk,
                        **_sender_details(user),
                        "timestamp": message_obj.timestamp.isoformat(),
                        "image": message_obj.image.url if message_obj.image else None,
                        "audio": message_obj.audio.url if message_obj.audio else None,
                        "file": message_obj.file.url if message_obj.file else None,
                    },
                )
            except Exception:
                logger.exception('Chat file upload failed in room %s', self.room_id)
                await self.send(text_data=json.dumps({"error": "File upload failed. Please try again."}))
                return

    async def chat_message(self, event):
        # Removed or departed members stop receiving the room's messages.
        if not await self._is_member(self.scope['user']):
            await self.channel_layer.group_discard(self.room_group_name, self.channel_name)
            return await self.close()
        # A message from someone else arrives while this chat is open: the
        # user sees it, so it is read.
        if event.get("sender_id") != self.scope['user'].pk:
            await database_sync_to_async(self._mark_read)()
        await self.send(text_data=json.dumps({
            "message": event["message"],
            "sender": event["sender"],
            "sender_id": event.get("sender_id"),
            "sender_name": event.get("sender_name"),
            "sender_photo": event.get("sender_photo"),
            "timestamp": event["timestamp"],
            "image": event.get("image"),
            "audio": event.get("audio"),
            "file": event.get("file"),
        }))



def _sender_details(user):
    """Name and photo of a message's sender, shown in group chats."""
    return {
        "sender_name": user.name or user.username,
        "sender_photo": user.profile_photo.url if user.profile_photo else None,
    }


class InboxConsumer(AsyncWebsocketConsumer):
    """One socket per logged-in app (users/inbox/?token=...). Carries the
    live updates in chat/live.py, and while open the user counts as online.
    The app sends "ping" every 25 s."""

    async def connect(self):
        query_string = self.scope.get('query_string', b'').decode()
        token = parse_qs(query_string).get('token', [None])[0]
        if not token:
            return await self.close()
        try:
            validated_token = JWTAuthentication().get_validated_token(token)
            user = await database_sync_to_async(JWTAuthentication().get_user)(validated_token)
        except (InvalidToken, TokenError):
            return await self.close()
        if not user.is_authenticated:
            return await self.close()
        self.user_id = user.pk
        self.group_name = live.inbox_group(user.pk)
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()
        await database_sync_to_async(live.socket_opened)(user.pk)
        # Start the bell badge right away (it may have changed while away).
        count = await database_sync_to_async(live.unread_notification_count)(user.pk)
        await self.send(text_data=json.dumps({"type": "notification", "unread_count": count}))

    async def disconnect(self, close_code):
        if hasattr(self, 'group_name'):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)
            await database_sync_to_async(live.socket_closed)(self.user_id)

    async def receive(self, text_data=None, bytes_data=None):
        if text_data and text_data.strip() == 'ping':
            await database_sync_to_async(live.socket_pinged)(self.user_id)
            await self.send(text_data=json.dumps({"type": "pong"}))

    async def inbox_event(self, event):
        await self.send(text_data=json.dumps(event["payload"]))
