from django.db import models
from django.conf import settings

class ChatRoom(models.Model):
    participants = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="chatrooms")
    admin = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="admin_chatrooms", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    # Group chats: created as a group (with a name), never reused as a
    # one-to-one chat even if only two members are left.
    is_group = models.BooleanField(default=False)
    name = models.CharField(max_length=100, blank=True)
    bio = models.TextField(blank=True)
    photo = models.ImageField(upload_to='chat_groups/', null=True, blank=True)
    is_public = models.BooleanField(default=False)

    def __str__(self):
        return self.name or f"Room {self.id}"

    def should_have_admin(self):
        """Groups always have an admin; other rooms once they have 3+
        participants."""
        return self.is_group or self.participants.count() >= 3

class Message(models.Model):
    room = models.ForeignKey(ChatRoom, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    content = models.TextField()
    image = models.ImageField(upload_to='chat_images/', null=True, blank=True)
    audio = models.FileField(upload_to='chat_audio/', null=True, blank=True)
    file = models.FileField(upload_to='chat_files/', null=True, blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)
    is_read = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.sender} in room {self.room.id}: {self.content[:30]}"


class RoomReadState(models.Model):
    """When a participant last read a room; their unread count is the
    others' messages after it. One row per user and room."""
    room = models.ForeignKey(ChatRoom, on_delete=models.CASCADE, related_name="read_states")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="room_read_states")
    last_read_at = models.DateTimeField()

    class Meta:
        unique_together = ('room', 'user')

    def __str__(self):
        return f"{self.user} read room {self.room_id} at {self.last_read_at}"


class RoomUserSettings(models.Model):
    """One user's own settings for a room: muted (no push notifications or
    bell entries for its messages) and cleared (messages up to cleared_at
    are hidden for this user only)."""
    room = models.ForeignKey(ChatRoom, on_delete=models.CASCADE, related_name="user_settings")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="room_settings")
    is_muted = models.BooleanField(default=False)
    cleared_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ('room', 'user')

    def __str__(self):
        return f"{self.user} settings for room {self.room_id}"
