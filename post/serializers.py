from rest_framework import serializers
from .models import Post, PostMedia, Comment, Report
from .access import published_q
from users.access import is_blocked_between
from memory.models import Memory, Person
from django.utils import timezone
import os
from subscriptions.access import check_upload

# Post uploads: photos and short videos (the app limits videos to 60 s).
IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.heic', '.heif'}
VIDEO_EXTENSIONS = {'.mp4', '.mov', '.m4v', '.3gp', '.webm'}
MAX_IMAGE_SIZE = 25 * 1024 * 1024
MAX_VIDEO_SIZE = 100 * 1024 * 1024


def media_type_for(name):
    """'video' or 'image' from a file name's extension."""
    ext = os.path.splitext(name or '')[1].lower()
    return 'video' if ext in VIDEO_EXTENSIONS else 'image'


class PostMediaSerializer(serializers.ModelSerializer):
    file = serializers.SerializerMethodField()
    media_type = serializers.SerializerMethodField()

    class Meta:
        model = PostMedia
        fields = ['id', 'file', 'media_type']

    def get_media_type(self, obj):
        return media_type_for(obj.file.name if obj.file else '')
    
    def get_file(self, obj):
        if obj.file:
            request = self.context.get('request')
            if request:
                return request.build_absolute_uri(obj.file.url)
            return obj.file.url
        return None

class PostSerializer(serializers.ModelSerializer):
    media = PostMediaSerializer(many=True, read_only=True)
    image_files = serializers.ListField(
        child=serializers.FileField(),
        write_only=True,
        required=False,
        help_text="Upload one or more files (images/videos)"
    )
    memory = serializers.PrimaryKeyRelatedField(
        queryset=Memory.objects.all(),
        required=False,
        allow_null=True
    )
    memorial = serializers.PrimaryKeyRelatedField(
        queryset=Person.objects.all(),
        required=False,
        allow_null=True
    )
    memorial_detail = serializers.SerializerMethodField()
    # Public link to the post's web page (published posts only).
    share_url = serializers.SerializerMethodField()
    is_liked = serializers.SerializerMethodField()
    comment_count = serializers.SerializerMethodField()
    latest_comment = serializers.SerializerMethodField()
    user_name = serializers.SerializerMethodField()
    user_profile_picture = serializers.SerializerMethodField()
    user_username = serializers.SerializerMethodField()
    created_at = serializers.SerializerMethodField()
    updated_at = serializers.SerializerMethodField()

    class Meta:
        model = Post
        fields = [
            'id', 'user', 'user_name', 'user_profile_picture', 'user_username', 'memory', 'memorial', 'memorial_detail', 'content',
            'media', 'image_files',
            'react_count', 'is_liked', 'comment_count', 'latest_comment',
            'scheduled_date', 'scheduled_time',
            'created_at', 'updated_at', 'share_url',
        ]
        read_only_fields = ['share_url', 'id', 'user', 'media', 'react_count', 'is_liked', 'comment_count', 'latest_comment', 'created_at', 'updated_at', 'user_name', 'user_profile_picture', 'user_username', 'memorial_detail']

    def validate_image_files(self, files):
        """Only photos and videos, within the size limits."""
        for f in files:
            ext = os.path.splitext(f.name or '')[1].lower()
            if ext in VIDEO_EXTENSIONS:
                if f.size > MAX_VIDEO_SIZE:
                    raise serializers.ValidationError('Videos must be 100 MB or smaller.')
            elif ext in IMAGE_EXTENSIONS:
                if f.size > MAX_IMAGE_SIZE:
                    raise serializers.ValidationError('Photos must be 25 MB or smaller.')
            else:
                raise serializers.ValidationError('Only photos and videos can be posted.')
        return files

    def _may_see_memorial(self, person):
        """The memorial card follows the memorial's own privacy: the owner
        always, anyone for public ones, the owner's friends for friends-only
        ones, and nobody else for private ones."""
        request = self.context.get('request')
        viewer = getattr(request, 'user', None)
        if viewer is None or not viewer.is_authenticated:
            return person.privacy == 'public'
        if viewer.is_staff or person.user_id == viewer.id or person.privacy == 'public':
            return True
        if person.privacy == 'friends':
            from users.models import Friendlist
            return Friendlist.objects.filter(user=viewer, friends_id=person.user_id).exists()
        return False

    def validate_memory(self, memory):
        # Only a memory on a memorial the poster may open.
        if memory is not None:
            from memory.access import viewable_persons
            request = self.context.get('request')
            if request is not None and not viewable_persons(request.user).filter(pk=memory.person_id).exists():
                raise serializers.ValidationError('Memory not found.')
        return memory

    def get_share_url(self, obj):
        from django.utils import timezone
        from .sharing import share_token
        if obj.scheduled_date and obj.scheduled_time:
            now = timezone.localtime()
            if (obj.scheduled_date, obj.scheduled_time) > (now.date(), now.time()):
                return None  # not published yet
        request = self.context.get('request')
        path = f'/p/{share_token(obj)}/'
        return request.build_absolute_uri(path) if request else path

    def get_memorial_detail(self, obj):
        person = obj.memorial
        if person is None or not self._may_see_memorial(person):
            return None
        picture = None
        if person.display_picture:
            request = self.context.get('request')
            picture = (request.build_absolute_uri(person.display_picture.url)
                       if request else person.display_picture.url)
        return {
            'id': person.id,
            'full_name': person.full_name,
            'display_picture': picture,
            'date_of_birth': person.date_of_birth,
            'date_of_death': person.date_of_death,
        }

    def get_is_liked(self, obj):
        request = self.context.get('request')
        if request and request.user.is_authenticated:
            return obj.reactions.filter(user=request.user).exists()
        return False

    def _blocked_ids(self):
        if '_blocked_ids' not in self.context:
            from users.access import blocked_user_ids
            request = self.context.get('request')
            self.context['_blocked_ids'] = blocked_user_ids(request.user) if request else set()
        return self.context['_blocked_ids']

    def get_comment_count(self, obj):
        """Comments the viewer can see (blocked users' comments are hidden
        from the comment list, so they are not counted either)."""
        return obj.comments.exclude(user__in=self._blocked_ids()).count()

    def get_latest_comment(self, obj):
        """Newest comment the viewer can see, for the feed preview."""
        comment = (
            obj.comments.exclude(user__in=self._blocked_ids())
            .select_related('user')
            .order_by('-created_at')
            .first()
        )
        if comment is None:
            return None
        return CommentSerializer(comment, context=self.context).data

    def get_user_name(self, obj):
        return obj.user.name if obj.user else None

    def get_user_profile_picture(self, obj):
        if obj.user and obj.user.profile_photo:
            request = self.context.get('request')
            if request:
                return request.build_absolute_uri(obj.user.profile_photo.url)
            return obj.user.profile_photo.url
        return None

    def get_user_username(self, obj):
        return obj.user.username if obj.user else None
    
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

    def get_updated_at(self, obj):
        update_time = obj.updated_at
        time_difference = timezone.now() - update_time
        total_seconds = time_difference.total_seconds()
        
        if total_seconds < 60:
            return "Just now"
        elif total_seconds < 3600:
            minutes = int(total_seconds // 60)
            return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
        elif total_seconds < 86400:
            hours = int(total_seconds // 3600)
            return f"{hours} hour{'s' if hours != 1 else ''} ago"
        elif total_seconds < 604800:
            days = int(total_seconds // 86400)
            return f"{days} day{'s' if days != 1 else ''} ago"
        elif total_seconds < 2419200:  # 4 weeks
            weeks = int(total_seconds // 604800)
            return f"{weeks} week{'s' if weeks != 1 else ''} ago"
        elif total_seconds < 31536000:  # 1 year
            months = int(total_seconds // 2419200)
            return f"{months} month{'s' if months != 1 else ''} ago"
        else:
            years = int(total_seconds // 31536000)
            return f"{years} year{'s' if years != 1 else ''} ago"

    def validate(self, attrs):
        has_memory = attrs.get('memory') is not None
        has_uploads = bool(attrs.get('image_files'))
        content = attrs.get('content')
        if content is None and self.instance is not None:
            content = self.instance.content  # partial update keeps the text
        has_content = bool((content or '').strip())
        if self.instance is not None and 'memory' not in attrs:
            has_memory = self.instance.memory_id is not None
        
        if self.instance:
            has_media = has_uploads or self.instance.media.exists()
        else:
            has_media = has_uploads

        memorial = attrs.get('memorial')
        has_memorial = memorial is not None
        if self.instance is not None and 'memorial' not in attrs:
            has_memorial = self.instance.memorial_id is not None
        if memorial is not None:
            request = self.context.get('request')
            if request is not None and memorial.user_id != request.user.id:
                raise serializers.ValidationError(
                    {'memorial': 'You can only share a post in your own memorial.'}
                )

        # Cannot have both memory and media
        if has_memory and has_media:
            raise serializers.ValidationError("Cannot have both a linked memory and media uploads.")

        # A memorial card and uploaded media are alternatives
        if has_memorial and has_media:
            raise serializers.ValidationError("Cannot have both a memorial and media uploads.")
        
        # Must have at least content, memory, or media
        if not has_content and not has_memory and not has_memorial and not has_media:
            raise serializers.ValidationError("Must provide either content, a linked memory, or at least one media upload.")

        # Validate scheduling
        sd = attrs.get('scheduled_date', getattr(self.instance, 'scheduled_date', None))
        st = attrs.get('scheduled_time', getattr(self.instance, 'scheduled_time', None))
        if bool(sd) ^ bool(st):
            raise serializers.ValidationError("Both scheduled_date and scheduled_time must be set together.")

        return attrs

    def create(self, validated_data):
        files = validated_data.pop('image_files', [])
        # Get user from validated_data (passed from view) or context
        user = validated_data.get('user') or self.context.get('request').user
        validated_data['user'] = user
        check_upload(user, files)
        post = Post.objects.create(**validated_data)
        for f in files:
            PostMedia.objects.create(post=post, file=f)
        return post

    def update(self, instance, validated_data):
        files = validated_data.pop('image_files', [])
        if files:
            check_upload(
                instance.user, files,
                replacing=list(instance.media.values_list('file', flat=True)),
            )
        for attr, val in validated_data.items():
            setattr(instance, attr, val)
        instance.save()
        if files:
            # A new upload replaces the post's photo/video.
            instance.media.all().delete()
        for f in files:
            PostMedia.objects.create(post=instance, file=f)
        return instance

class ScheduledPostSerializer(PostSerializer):
    """A post that must have a date and time in the future (server time
    zone, UTC). On update, new image_files replace the existing media."""

    class Meta(PostSerializer.Meta):
        pass

    def validate(self, attrs):
        attrs = super().validate(attrs)
        sd = attrs.get('scheduled_date', getattr(self.instance, 'scheduled_date', None))
        st = attrs.get('scheduled_time', getattr(self.instance, 'scheduled_time', None))
        if not sd or not st:
            raise serializers.ValidationError("scheduled_date and scheduled_time are required.")
        if 'scheduled_date' in attrs or 'scheduled_time' in attrs:
            from datetime import datetime
            when = timezone.make_aware(datetime.combine(sd, st), timezone.get_current_timezone())
            if when <= timezone.now():
                raise serializers.ValidationError("The scheduled time must be in the future.")
        return attrs

    def update(self, instance, validated_data):
        if validated_data.get('image_files'):
            instance.media.all().delete()
        return super().update(instance, validated_data)

class CommentSerializer(serializers.ModelSerializer):
    is_liked = serializers.SerializerMethodField()
    user_name = serializers.SerializerMethodField()
    user_profile_picture = serializers.SerializerMethodField()
    created_at = serializers.SerializerMethodField()

    class Meta:
        model = Comment
        fields = ['id', 'post', 'user', 'user_name', 'user_profile_picture', 'text', 'react_count', 'is_liked', 'created_at']
        read_only_fields = ['id', 'post', 'user', 'react_count', 'is_liked', 'created_at', 'user_name', 'user_profile_picture']

    def validate_text(self, value):
        value = (value or '').strip()
        if not value:
            raise serializers.ValidationError('Write a comment first.')
        if len(value) > 2000:
            raise serializers.ValidationError('A comment can be at most 2000 characters.')
        return value

    def get_is_liked(self, obj):
        request = self.context.get('request')
        if request and request.user.is_authenticated:
            return obj.reactions.filter(user=request.user).exists()
        return False

    def get_user_name(self, obj):
        return obj.user.name if obj.user else None

    def get_user_profile_picture(self, obj):
        if obj.user and obj.user.profile_photo:
            request = self.context.get('request')
            if request:
                return request.build_absolute_uri(obj.user.profile_photo.url)
            return obj.user.profile_photo.url
        return None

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

class ReportSerializer(serializers.ModelSerializer):
    class Meta:
        model = Report
        fields = ['id', 'post', 'user', 'complaint_type', 'details', 'status', 'created_at']
        read_only_fields = ['id', 'user', 'status', 'created_at']

    def validate(self, attrs):
        user = self.context['request'].user
        post = attrs['post']
        # Only posts the reporter can actually see may be reported.
        hidden = (
            is_blocked_between(user, post.user_id)
            or not Post.objects.filter(published_q(), pk=post.pk).exists()
        )
        if hidden:
            raise serializers.ValidationError('Post not found.')
        if post.user_id == user.id:
            raise serializers.ValidationError("You can't report your own post.")
        if Report.objects.filter(post=post, user=user).exists():
            raise serializers.ValidationError('You have already reported this post.')
        details = attrs.get('details', '').strip()
        if attrs['complaint_type'] == Report.ComplaintType.OTHERS and not details:
            raise serializers.ValidationError({
                'details': "Please describe the problem when choosing 'Other'."
            })
        attrs['details'] = details
        return attrs

    def create(self, validated_data):
        return Report.objects.create(user=self.context['request'].user, **validated_data)
