from django.http import QueryDict
from rest_framework import serializers
from .models import Event, EventImage
from subscriptions.access import check_upload

class EventImageSerializer(serializers.ModelSerializer):
    image = serializers.SerializerMethodField()
    
    class Meta:
        model = EventImage
        fields = ['id', 'image']
    
    def get_image(self, obj):
        if obj.image:
            request = self.context.get('request')
            if request:
                return request.build_absolute_uri(obj.image.url)
            return obj.image.url
        return None

def _shallow_copy(data):
    """A changeable copy of request data that shares the uploaded files.
    QueryDict.copy() deep-copies them, which fails (500) for a large image
    Django keeps in a temp file."""
    if isinstance(data, QueryDict):
        copy = QueryDict(mutable=True)
        for key, values in data.lists():
            copy.setlist(key, list(values))
        return copy
    return dict(data)


class EventSerializer(serializers.ModelSerializer):
    images = EventImageSerializer(many=True, read_only=True)
    image_files = serializers.ListField(
        child=serializers.ImageField(),
        write_only=True,
        required=False,
        help_text="Upload one or more images"
    )

    class Meta:
        model = Event
        fields = [
            'id', 'user', 'event_type', 'title', 'date', 'time',
            'location', 'latitude', 'longitude', 'details', 'images',
            'image_files',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'user', 'created_at', 'updated_at']

    def to_internal_value(self, data):
        # Multipart forms send an empty string to clear the coordinates.
        if any(data.get(key) == '' for key in ('latitude', 'longitude')):
            data = _shallow_copy(data)
            for key in ('latitude', 'longitude'):
                if data.get(key) == '':
                    data[key] = None
        return super().to_internal_value(data)

    def validate_event_type(self, value):
        value = (value or '').strip()
        if not value:
            raise serializers.ValidationError('Event type is required.')
        return value

    def validate_title(self, value):
        value = (value or '').strip()
        if not value:
            raise serializers.ValidationError('Title is required.')
        return value

    def validate_latitude(self, value):
        if value is not None and not -90 <= value <= 90:
            raise serializers.ValidationError('Latitude must be between -90 and 90.')
        return value

    def validate_longitude(self, value):
        if value is not None and not -180 <= value <= 180:
            raise serializers.ValidationError('Longitude must be between -180 and 180.')
        return value

    def validate_date(self, value):
        # A new or moved event can't be in the past. The app sends the
        # user's local date without a time zone, so allow one day of slack
        # against the server's UTC date. Existing past events stay editable
        # as long as their date isn't changed.
        from datetime import timedelta
        from django.utils import timezone
        unchanged = self.instance is not None and self.instance.date == value
        if not unchanged and value < timezone.now().date() - timedelta(days=1):
            raise serializers.ValidationError('The event date cannot be in the past.')
        return value

    def create(self, validated_data):
        images = validated_data.pop('image_files', [])
        check_upload(validated_data.get('user') or self.context['request'].user, images)
        event = Event.objects.create(**validated_data)
        for img in images:
            EventImage.objects.create(event=event, image=img)
        return event

    def update(self, instance, validated_data):
        images = validated_data.pop('image_files', [])
        check_upload(instance.user, images)
        for attr, val in validated_data.items():
            setattr(instance, attr, val)
        instance.save()
        for img in images:
            EventImage.objects.create(event=instance, image=img)
        return instance
