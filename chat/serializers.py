# chat/serializers.py
from rest_framework import serializers
from .models import ChatRoom, Message
from users.models import User

class MessageSerializer(serializers.ModelSerializer):
    sender = serializers.StringRelatedField(read_only=True)
    # Who sent it, for group chats (sender is the username).
    sender_id = serializers.IntegerField(source='sender.id', read_only=True)
    sender_name = serializers.SerializerMethodField()
    sender_photo = serializers.SerializerMethodField()
    image = serializers.SerializerMethodField()
    audio = serializers.SerializerMethodField()
    file = serializers.SerializerMethodField()

    class Meta:
        model  = Message
        fields = ['id', 'room', 'sender', 'sender_id', 'sender_name', 'sender_photo', 'content', 'image', 'audio', 'file', 'timestamp', 'is_read']
        read_only_fields = ['id', 'sender', 'sender_id', 'sender_name', 'sender_photo', 'timestamp', 'is_read', 'image', 'audio', 'file']

    def get_sender_name(self, obj):
        return obj.sender.name or obj.sender.username

    def get_sender_photo(self, obj):
        photo = obj.sender.profile_photo
        if not photo:
            return None
        request = self.context.get('request')
        return request.build_absolute_uri(photo.url) if request else photo.url

    def get_image(self, obj):
        if obj.image:
            request = self.context.get('request')
            if request:
                return request.build_absolute_uri(obj.image.url)
            return obj.image.url
        return None

    def get_audio(self, obj):
        if obj.audio:
            request = self.context.get('request')
            if request:
                return request.build_absolute_uri(obj.audio.url)
            return obj.audio.url
        return None

    def get_file(self, obj):
        if obj.file:
            request = self.context.get('request')
            if request:
                return request.build_absolute_uri(obj.file.url)
            return obj.file.url
        return None


class ChatRoomSerializer(serializers.ModelSerializer):
    participants = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=User.objects.all()
    )
    admin = serializers.StringRelatedField(read_only=True)
    admin_id = serializers.IntegerField(source='admin.id', read_only=True)
    admin_name = serializers.CharField(source='admin.name', read_only=True)
    admin_username = serializers.CharField(source='admin.username', read_only=True)
    messages = MessageSerializer(many=True, read_only=True)
    participants_count = serializers.SerializerMethodField()
    is_admin = serializers.SerializerMethodField()
    members = serializers.SerializerMethodField()
    photo = serializers.ImageField(write_only=True, required=False, allow_null=True)
    photo_url = serializers.SerializerMethodField()

    class Meta:
        model = ChatRoom
        fields = [
            'id', 'participants', 'admin', 'admin_id', 'admin_name', 
            'admin_username', 'created_at', 'messages', 'participants_count', 'is_admin',
            'is_group', 'name', 'bio', 'photo', 'photo_url', 'is_public', 'members',
        ]
        read_only_fields = ['id', 'admin', 'admin_id', 'admin_name', 'admin_username', 'created_at', 'messages', 'participants_count', 'is_admin', 'photo_url', 'members']

    def get_photo_url(self, obj):
        if obj.photo:
            request = self.context.get('request')
            if request:
                return request.build_absolute_uri(obj.photo.url)
            return obj.photo.url
        return None

    def get_members(self, obj):
        """Everyone in the room, with the admin flagged (for group info)."""
        request = self.context.get('request')
        out = []
        for user in obj.participants.all().order_by('name', 'username'):
            photo = user.profile_photo
            out.append({
                'id': user.id,
                'username': user.username,
                'name': user.name,
                'profile_photo': (request.build_absolute_uri(photo.url) if request else photo.url) if photo else None,
                'is_admin': obj.admin_id == user.id,
            })
        return out

    def get_participants_count(self, obj):
        """Get the number of participants in the chat room"""
        return obj.participants.count()

    def get_is_admin(self, obj):
        """Check if the requesting user is the admin of this chat room"""
        request = self.context.get('request')
        if request and request.user.is_authenticated and obj.should_have_admin():
            return obj.admin == request.user
        return False

    def validate(self, data):
        """Custom validation to handle admin assignment"""
        request = self.context.get('request')
        if self.instance is None:
            participants = data.get('participants', [])
            others = {p.pk for p in participants}
            if request:
                others.discard(request.user.pk)
            if data.get('is_group'):
                # The creator is added by the view.
                if not (data.get('name') or '').strip():
                    raise serializers.ValidationError({'name': 'A group needs a name.'})
                if not others:
                    raise serializers.ValidationError({'participants': 'Add at least one member.'})
            elif len(participants) < 2:
                raise serializers.ValidationError({'participants': 'A chat room must have at least 2 participants.'})
        else:
            # A room cannot change between group and one-to-one, and members
            # change through add/remove participant.
            data.pop('is_group', None)
            data.pop('participants', None)
        participants = data.get('participants', [])
        
        # If we're creating/updating and have 3+ participants, we need to ensure admin is set
        if len(participants) >= 3:
            request = self.context.get('request')
            if request and not data.get('admin'):
                # If no admin specified and we need one, set current user as admin
                data['admin'] = request.user
        
        return data