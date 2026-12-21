from rest_framework import serializers
from .models import Notification, FCMDevice
from django.contrib.contenttypes.models import ContentType

class NotificationSerializer(serializers.ModelSerializer):
    actor_name = serializers.SerializerMethodField()
    actor_profile_photo = serializers.SerializerMethodField()
    target_type = serializers.SerializerMethodField()
    target_id = serializers.IntegerField(source='target_object_id', read_only=True)
    time_ago = serializers.SerializerMethodField()

    class Meta:
        model = Notification
        fields = [
            'id', 'notification_type', 'title', 'message',
            'actor_name', 'actor_profile_photo',
            'target_type', 'target_id', 'extra_data',
            'is_read', 'is_sent', 'time_ago',
            'created_at', 'updated_at'
        ]
        read_only_fields = [
            'id', 'actor_name', 'actor_profile_photo', 'target_type', 
            'target_id', 'is_sent', 'time_ago', 'created_at', 'updated_at'
        ]

    def get_actor_name(self, obj):
        if obj.actor:
            return obj.actor.name or obj.actor.username
        return None

    def get_actor_profile_photo(self, obj):
        if obj.actor and obj.actor.profile_photo:
            request = self.context.get('request')
            if request:
                return request.build_absolute_uri(obj.actor.profile_photo.url)
            return obj.actor.profile_photo.url
        return None

    def get_target_type(self, obj):
        if obj.target_content_type:
            return obj.target_content_type.model
        return None

    def get_time_ago(self, obj):
        from django.utils import timezone
        now = timezone.now()
        diff = now - obj.created_at
        
        if diff.total_seconds() < 60:
            return "Just now"
        elif diff.total_seconds() < 3600:
            minutes = int(diff.total_seconds() // 60)
            return f"{minutes}m ago"
        elif diff.total_seconds() < 86400:
            hours = int(diff.total_seconds() // 3600)
            return f"{hours}h ago"
        elif diff.total_seconds() < 604800:
            days = int(diff.total_seconds() // 86400)
            return f"{days}d ago"
        else:
            return obj.created_at.strftime("%b %d")

class FCMDeviceSerializer(serializers.ModelSerializer):
    class Meta:
        model = FCMDevice
        fields = [
            'id', 'registration_token', 'device_type', 
            'device_name', 'is_active', 'created_at', 'last_used'
        ]
        read_only_fields = ['id', 'created_at', 'last_used']

    def create(self, validated_data):
        # Update last_used when creating/updating device
        user = self.context['request'].user
        validated_data['user'] = user
        
        # Deactivate old tokens for the same device type
        FCMDevice.objects.filter(
            user=user,
            device_type=validated_data.get('device_type')
        ).update(is_active=False)
        
        return super().create(validated_data)

class NotificationMarkReadSerializer(serializers.Serializer):
    """Serializer for marking notifications as read"""
    notification_ids = serializers.ListField(
        child=serializers.IntegerField(),
        required=False,
        help_text="List of notification IDs to mark as read. If empty, marks all as read."
    )
