from django.db.models import Count
# chat/views.py
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, permissions
from rest_framework.permissions import IsAuthenticated
from django.shortcuts import get_object_or_404

from django.utils import timezone

from . import live
from .models import ChatRoom, Message, RoomUserSettings
from .serializers import ChatRoomSerializer, MessageSerializer

class IsParticipant(permissions.BasePermission):
    def has_object_permission(self, request, view, obj):
        return obj.participants.filter(pk=request.user.pk).exists()

class IsAdmin(permissions.BasePermission):
    def has_object_permission(self, request, view, obj):
        # If room doesn't need admin, no one is admin
        if not obj.should_have_admin():
            return False
        return obj.admin == request.user

class IsAdminOrReadOnly(permissions.BasePermission):
    def has_object_permission(self, request, view, obj):
        # Read permissions for any participant
        if request.method in permissions.SAFE_METHODS:
            return obj.participants.filter(pk=request.user.pk).exists()
        
        # For rooms with < 3 participants, any participant can modify
        if not obj.should_have_admin():
            return obj.participants.filter(pk=request.user.pk).exists()
        
        # For rooms with 3+ participants, only admin can modify
        return obj.admin == request.user

class ChatRoomListView(APIView):
    """
    Handle GET /chat-rooms/ and POST /chat-rooms/
    """
    permission_classes = [IsAuthenticated]
    
    def get(self, request):
        """List all chat rooms for the current user"""
        rooms = ChatRoom.objects.filter(participants=request.user)
        response=[]
        for room in rooms:
            id = room.id
            participants_data = []
            for participant in room.participants.exclude(id=request.user.id):
                participant_data = {
                    'id': participant.id,
                    'username': participant.username,
                    'name': participant.name,
                    'profile_photo': request.build_absolute_uri(participant.profile_photo.url) if participant.profile_photo else None,
                    **live.presence_of(participant),
                }
                participants_data.append(participant_data)
            
            # Messages this user cleared are hidden from them.
            last_message = live.visible_messages(room, request.user).order_by('-timestamp').first()
            last_message_data = None
            last_message_at = None
            
            if last_message:
                last_message_data = MessageSerializer(last_message).data
                last_message_at = last_message.timestamp
            
            photo_url = request.build_absolute_uri(room.photo.url) if room.photo else None
            response.append({
                'id': id,
                'is_group': room.is_group,
                'name': room.name,
                'bio': room.bio,
                'photo_url': photo_url,
                'is_public': room.is_public,
                'admin_id': room.admin_id,
                'is_admin': room.admin_id == request.user.id,
                'participants_count': room.participants.count(),
                'participants': participants_data,
                'last_message': last_message_data,
                'last_message_at': last_message_at,
                'unread_count': live.unread_count(room, request.user),
                'is_muted': live.is_muted(room, request.user),
                '_sort': last_message_at or room.created_at,
            })
        # Latest chat first (rooms without messages by when they were made).
        response.sort(key=lambda r: r.pop('_sort'), reverse=True)
        return Response(response)

    def post(self, request):
        """Create a new chat room"""
        serializer = ChatRoomSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            participants = serializer.validated_data.get('participants', [])
            from users.access import is_blocked_between
            others = {p for p in participants if p.pk != request.user.pk}
            if any(is_blocked_between(request.user, p) for p in others):
                return Response(
                    {'error': 'You cannot start a chat with this user.'},
                    status=status.HTTP_403_FORBIDDEN,
                )
            is_group = serializer.validated_data.get('is_group', False)
            if is_group:
                room = serializer.save(admin=request.user)
                room.participants.add(request.user)
                live.tell_room_changed(live.member_ids(room), room.id)
                return Response(
                    ChatRoomSerializer(room, context={'request': request}).data,
                    status=status.HTTP_201_CREATED,
                )
            # One-to-one chats are reused instead of creating duplicates.
            if len(others) == 1:
                other = next(iter(others))
                # Count before filtering on participants, otherwise the
                # count only sees the joined rows.
                existing = (
                    ChatRoom.objects.annotate(n=Count('participants', distinct=True))
                    .filter(n=2, is_group=False)
                    .filter(participants=request.user)
                    .filter(participants=other)
                    .order_by('created_at')
                    .first()
                )
                if existing:
                    return Response(
                        ChatRoomSerializer(existing, context={'request': request}).data,
                        status=status.HTTP_200_OK,
                    )
            
            # Only set admin if there are 3+ participants
            if len(participants) >= 3:
                room = serializer.save(admin=request.user)
            else:
                room = serializer.save(admin=None)
            
            # Ensure the creator is added to participants
            room.participants.add(request.user)
            return Response(ChatRoomSerializer(room, context={'request': request}).data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

class ChatRoomDetailView(APIView):
    """
    Handle GET /chat-rooms/{id}/, PUT /chat-rooms/{id}/, PATCH /chat-rooms/{id}/, DELETE /chat-rooms/{id}/
    """
    permission_classes = [IsAuthenticated, IsAdminOrReadOnly]
    
    def get_object(self, pk, user):
        room = get_object_or_404(ChatRoom, pk=pk)
        self.check_object_permissions(self.request, room)
        return room
    
    def get(self, request, pk):
        """Retrieve a specific chat room"""
        room = self.get_object(pk, request.user)
        serializer = ChatRoomSerializer(room, context={'request': request})
        return Response(serializer.data)
    
    def put(self, request, pk):
        """Update a chat room (full update) - Admin only"""
        room = self.get_object(pk, request.user)
        serializer = ChatRoomSerializer(room, data=request.data, context={'request': request})
        if serializer.is_valid():
            serializer.save()
            live.tell_room_changed(live.member_ids(room), room.id)
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    def patch(self, request, pk):
        """Update a chat room (partial update) - Admin only"""
        room = self.get_object(pk, request.user)
        serializer = ChatRoomSerializer(room, data=request.data, partial=True, context={'request': request})
        if serializer.is_valid():
            serializer.save()
            live.tell_room_changed(live.member_ids(room), room.id)
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    def delete(self, request, pk):
        """Delete a chat room - Admin only"""
        room = self.get_object(pk, request.user)
        members, room_id = live.member_ids(room), room.id
        room.delete()
        live.tell_room_changed(members, room_id)
        # 200 with a body: an empty 204 fails through the dev tunnel.
        return Response({'message': 'Chat room deleted'}, status=status.HTTP_200_OK)

class ChatRoomMessagesView(APIView):
    """
    Handle GET /chat-rooms/{pk}/messages/
    """
    permission_classes = [IsAuthenticated, IsParticipant]
    
    def get_object(self, pk, user):
        room = get_object_or_404(ChatRoom, pk=pk)
        self.check_object_permissions(self.request, room)
        return room
    
    def get(self, request, pk):
        """Get messages for a specific chat room"""
        room = self.get_object(pk, request.user)
        # Opening a chat reads it.
        live.mark_room_read(room, request.user)
        msgs = live.visible_messages(room, request.user).order_by('timestamp')
        # The request makes image/audio/file links absolute.
        serializer = MessageSerializer(msgs, many=True, context={'request': request})
        return Response(serializer.data)

class MessageListView(APIView):
    """
    Handle GET /messages/
    """
    permission_classes = [IsAuthenticated]
    
    def get(self, request):
        """List all messages in rooms the user participates in"""
        messages = Message.objects.filter(room__participants=request.user)
        serializer = MessageSerializer(messages, many=True)
        return Response(serializer.data)

class MessageDetailView(APIView):
    """
    Handle GET /messages/{id}/
    """
    permission_classes = [IsAuthenticated]
    
    def get_object(self, pk, user):
        message = get_object_or_404(Message, pk=pk)
        # Check if user is participant in the room
        if not message.room.participants.filter(pk=user.pk).exists():
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("You don't have permission to view this message.")
        return message
    
    def get(self, request, pk):
        """Retrieve a specific message"""
        message = self.get_object(pk, request.user)
        serializer = MessageSerializer(message)
        return Response(serializer.data)

class MessageCreateAPIView(APIView):
    """
    Handle POST /message/send/ (if this route gets enabled)
    """
    permission_classes = [IsAuthenticated]
    
    def post(self, request):
        """Create a new message"""
        serializer = MessageSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save(sender=request.user)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

class MessageListAPIView(APIView):
    """
    Handle GET /message/history/
    """
    permission_classes = [IsAuthenticated]
    
    def get(self, request):
        """Get message history for a specific room"""
        room_id = request.query_params.get('room')
        if not room_id:
            return Response(
                {'error': 'room parameter is required'}, 
                status=status.HTTP_400_BAD_REQUEST
            )
        
        # Check if user is participant in the room
        try:
            room = ChatRoom.objects.get(pk=room_id)
            if not room.participants.filter(pk=request.user.pk).exists():
                return Response(
                    {'error': 'You do not have permission to view messages in this room'}, 
                    status=status.HTTP_403_FORBIDDEN
                )
        except (ChatRoom.DoesNotExist, ValueError, TypeError):
            return Response(
                {'error': 'Room does not exist'},
                status=status.HTTP_404_NOT_FOUND
            )
        
        messages = Message.objects.filter(room_id=room_id).order_by('-timestamp')
        serializer = MessageSerializer(messages, many=True)
        return Response(serializer.data)


class ChatRoomAddParticipantView(APIView):
    """
    Handle POST /chat-rooms/{id}/add-participant/ - Admin only for 3+ participant rooms
    """
    permission_classes = [IsAuthenticated, IsAdminOrReadOnly]
    
    def get_object(self, pk):
        room = get_object_or_404(ChatRoom, pk=pk)
        self.check_object_permissions(self.request, room)
        return room
    
    def post(self, request, pk):
        """Add a participant to the chat room"""
        room = self.get_object(pk)
        user_id = request.data.get('user_id')

        # A one-to-one chat stays private: adding someone would hand them
        # the whole history. Start a group instead.
        if not room.is_group:
            return Response(
                {'error': 'People can only be added to group chats.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        
        if not user_id:
            return Response(
                {'error': 'user_id is required'}, 
                status=status.HTTP_400_BAD_REQUEST
            )
        
        try:
            from users.models import User
            user = User.objects.get(pk=user_id)

            from users.access import is_blocked_between
            if is_blocked_between(request.user, user):
                return Response(
                    {'error': 'You cannot add this user.'},
                    status=status.HTTP_403_FORBIDDEN,
                )
            
            if room.participants.filter(pk=user.pk).exists():
                return Response(
                    {'error': 'User is already a participant'}, 
                    status=status.HTTP_400_BAD_REQUEST
                )
            
            current_count = room.participants.count()
            room.participants.add(user)
            
            # If we're going from 2 to 3 participants, assign an admin
            if current_count == 2 and not room.admin:
                room.admin = request.user
                room.save()

            live.tell_room_changed(live.member_ids(room), room.id)
            return Response(
                {'message': f'User {user.username} added to chat room'}, 
                status=status.HTTP_200_OK
            )
            
        except User.DoesNotExist:
            return Response(
                {'error': 'User not found'}, 
                status=status.HTTP_404_NOT_FOUND
            )


class ChatRoomRemoveParticipantView(APIView):
    """
    Handle POST /chat-rooms/{id}/remove-participant/ - Admin only for 3+ participant rooms
    """
    permission_classes = [IsAuthenticated, IsAdminOrReadOnly]
    
    def get_object(self, pk):
        room = get_object_or_404(ChatRoom, pk=pk)
        self.check_object_permissions(self.request, room)
        return room
    
    def post(self, request, pk):
        """Remove a participant from the chat room"""
        room = self.get_object(pk)
        user_id = request.data.get('user_id')
        
        if not user_id:
            return Response(
                {'error': 'user_id is required'}, 
                status=status.HTTP_400_BAD_REQUEST
            )
        
        try:
            from users.models import User
            user = User.objects.get(pk=user_id)
            
            # Don't allow admin to remove themselves from rooms with 3+ participants
            if room.should_have_admin() and user == room.admin:
                return Response(
                    {'error': 'Admin cannot remove themselves from the chat room'}, 
                    status=status.HTTP_400_BAD_REQUEST
                )
            
            if not room.participants.filter(pk=user.pk).exists():
                return Response(
                    {'error': 'User is not a participant'}, 
                    status=status.HTTP_400_BAD_REQUEST
                )
            
            current_count = room.participants.count()
            room.participants.remove(user)
            
            # If we're going from 3 to 2 participants, remove admin (groups
            # keep theirs).
            if current_count == 3 and room.admin and not room.is_group:
                room.admin = None
                room.save()

            live.tell_room_changed(live.member_ids(room) + [user.pk], room.id)
            return Response(
                {'message': f'User {user.username} removed from chat room'}, 
                status=status.HTTP_200_OK
            )
            
        except User.DoesNotExist:
            return Response(
                {'error': 'User not found'}, 
                status=status.HTTP_404_NOT_FOUND
            )


class ChatRoomLeaveView(APIView):
    """
    Handle POST /chat-rooms/{id}/leave/ - any member leaves a group. If the
    admin leaves, the first remaining member (by name) becomes admin; the
    last member leaving deletes the group.
    """
    permission_classes = [IsAuthenticated, IsParticipant]

    def post(self, request, pk):
        room = get_object_or_404(ChatRoom, pk=pk)
        self.check_object_permissions(request, room)
        if not room.is_group:
            return Response(
                {'error': 'Only group chats can be left.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        members = live.member_ids(room)
        room.participants.remove(request.user)
        remaining = room.participants.order_by('name', 'username')
        if not remaining.exists():
            room.delete()
            live.tell_room_changed(members, pk)
            return Response({'message': 'You left the group', 'deleted': True})
        if room.admin_id == request.user.id:
            room.admin = remaining.first()
            room.save()
        live.tell_room_changed(members, room.id)
        return Response({'message': 'You left the group', 'deleted': False})


class ChatRoomMediaView(APIView):
    """
    Handle GET /chat-rooms/{id}/media/ - photos shared in a room, newest
    first (group info's Media section).
    """
    permission_classes = [IsAuthenticated, IsParticipant]

    def get(self, request, pk):
        room = get_object_or_404(ChatRoom, pk=pk)
        self.check_object_permissions(request, room)
        images = live.visible_messages(room, request.user).exclude(image='').exclude(image__isnull=True).order_by('-timestamp')
        return Response([
            {
                'id': m.id,
                'image': request.build_absolute_uri(m.image.url),
                'sender': m.sender.name or m.sender.username,
                'timestamp': m.timestamp,
            }
            for m in images.select_related('sender')
        ])


class ChatRoomMuteView(APIView):
    """
    Handle POST /chat-rooms/{id}/mute/ {"muted": true|false} - the user's
    own mute: no push notifications or bell entries for this room.
    """
    permission_classes = [IsAuthenticated, IsParticipant]

    def post(self, request, pk):
        room = get_object_or_404(ChatRoom, pk=pk)
        self.check_object_permissions(request, room)
        muted = request.data.get('muted', True)
        if isinstance(muted, str):
            muted = muted.lower() in ('1', 'true', 'yes')
        RoomUserSettings.objects.update_or_create(
            room=room, user=request.user, defaults={'is_muted': bool(muted)}
        )
        return Response({'is_muted': bool(muted)})


class ChatRoomClearView(APIView):
    """
    Handle POST /chat-rooms/{id}/clear/ - hides the room's messages so far
    for this user only (the others still see them).
    """
    permission_classes = [IsAuthenticated, IsParticipant]

    def post(self, request, pk):
        room = get_object_or_404(ChatRoom, pk=pk)
        self.check_object_permissions(request, room)
        RoomUserSettings.objects.update_or_create(
            room=room, user=request.user, defaults={'cleared_at': timezone.now()}
        )
        # Nothing left to read; the list's preview and badge clear.
        live.mark_room_read(room, request.user)
        live.tell_room_changed([request.user.pk], room.id)
        return Response({'message': 'Chat cleared'})
