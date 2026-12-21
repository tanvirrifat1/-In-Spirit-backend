# serializers.py
from rest_framework import serializers
from .models import Condolence
from users.models import User
from django.utils import timezone
from rest_framework.reverse import reverse as api_reverse

class CondolenceSerializer(serializers.ModelSerializer):
    user = serializers.PrimaryKeyRelatedField(read_only=True)
    name = serializers.CharField(source='user.name', read_only=True)
    username = serializers.CharField(source='user.username', read_only=True)
    profile_photo = serializers.SerializerMethodField()
    created_at = serializers.SerializerMethodField()

    class Meta:
        model = Condolence
        fields = ['id', 'user', 'name', 'username', 'profile_photo', 'condolence_message', 'created_at', 'person']
        read_only_fields = ['id', 'user', 'created_at']

    MAX_LENGTH = 2000

    def validate_condolence_message(self, value):
        value = (value or '').strip()
        if not value:
            raise serializers.ValidationError('Write a message first.')
        if len(value) > self.MAX_LENGTH:
            raise serializers.ValidationError(f'A message can be at most {self.MAX_LENGTH} characters.')
        return value

    def validate_person(self, person):
        # Editing a condolence must not move it onto another memorial (one
        # the author may not even be allowed to see).
        if self.instance is not None and person.pk != self.instance.person_id:
            raise serializers.ValidationError('A condolence cannot be moved to another memorial.')
        return person

    def get_created_at(self, obj):
        create_time = obj.created_at
        time_difference = timezone.now() - create_time
        total_seconds = time_difference.total_seconds()
        
        if total_seconds < 60:
            return "Just now"
        elif total_seconds < 3600:
            minutes = int(total_seconds // 60)
            return f"{minutes}m"
        elif total_seconds < 86400:
            hours = int(total_seconds // 3600)
            return f"{hours}h"
        elif total_seconds < 604800:
            days = int(total_seconds // 86400)
            return f"{days}d"
        elif total_seconds < 2419200:  # 4 weeks
            weeks = int(total_seconds // 604800)
            return f"{weeks}w"
        elif total_seconds < 31536000:  # 1 year
            months = int(total_seconds // 2419200)
            return f"{months}mon"
        else:
            years = int(total_seconds // 31536000)
            return f"{years}y"
    def get_profile_photo(self, obj):
        if obj.user.profile_photo:
            request = self.context.get('request')
            if request:
                return request.build_absolute_uri(obj.user.profile_photo.url)
            return obj.user.profile_photo.url
        return None