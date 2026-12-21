from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _

from memory.models import Memory, Person

# ----------------------------------------
# Post + Media + Comment + Scheduling
# ----------------------------------------

class Post(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='posts'
    )
    memory = models.ForeignKey(
        Memory,
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='posts'
    )
    # Memorial this post is shared in (shown on the post in the feed).
    memorial = models.ForeignKey(
        Person,
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='posts'
    )
    content= models.TextField()
    react_count = models.PositiveIntegerField(default=0)

    # scheduling fields (optional)
    scheduled_date = models.DateField(null=True, blank=True)
    scheduled_time = models.TimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = _('Post')
        verbose_name_plural = _('Posts')

    def clean(self):
        super().clean()
        has_memory = bool(self.memory)
        has_media  = self.media.exists() if self.pk else False
        has_content = bool(self.content.strip()) if self.content else False

        # Cannot have both memory and media
        if has_memory and has_media:
            raise ValidationError(_("A post cannot have both a linked memory and uploaded media."))
        
        # Must have at least content, memory, or media
        if not has_content and not has_memory and not has_media:
            raise ValidationError(_("A post must have either content, a linked memory, or at least one media file."))

        # if scheduling is partially provided, require both
        if (self.scheduled_date and not self.scheduled_time) or (self.scheduled_time and not self.scheduled_date):
            raise ValidationError(_("Both scheduled_date and scheduled_time must be set together."))

    def __str__(self):
        return f"Post by {self.user} ({'memory' if self.memory else 'media'})"


class PostMedia(models.Model):
    post = models.ForeignKey(
        Post,
        related_name='media',
        on_delete=models.CASCADE
    )
    file = models.FileField(upload_to='posts/media/')

    class Meta:
        verbose_name = _('Post Media')
        verbose_name_plural = _('Post Media')

    def __str__(self):
        return f"Media for post {self.post_id}"


class Comment(models.Model):
    post = models.ForeignKey(
        Post,
        related_name='comments',
        on_delete=models.CASCADE
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE
    )
    text = models.TextField()
    react_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']
        verbose_name = _('Comment')
        verbose_name_plural = _('Comments')

    def __str__(self):
        return f"Comment by {self.user} on post {self.post_id}"


# ----------------------------------------
# Reporting
# ----------------------------------------

class Report(models.Model):
    class ComplaintType(models.TextChoices):
        INAPPROPRIATE = 'INAPPROPRIATE', _('Inappropriate Content')
        MISINFO        = 'MISINFO',        _('Misinformation')
        SPAM           = 'SPAM',           _('Spam')
        HARASSMENT     = 'HARASSMENT',     _('Harassment or Hate Speech')
        PRIVACY        = 'PRIVACY',        _('Privacy Violation')
        OTHERS         = 'OTHERS',         _('Others')

    post = models.ForeignKey(
        Post,
        related_name='reports',
        on_delete=models.CASCADE
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE
    )
    complaint_type = models.CharField(
        max_length=20,
        choices=ComplaintType.choices
    )
    class Status(models.TextChoices):
        PENDING   = 'pending',   _('Pending')
        REVIEWED  = 'reviewed',  _('Reviewed')
        DISMISSED = 'dismissed', _('Dismissed')

    # only required if complaint_type == OTHERS
    details = models.TextField(blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = _('Report')
        verbose_name_plural = _('Reports')
        unique_together = ('post', 'user')  # one report per user/post

    def clean(self):
        super().clean()
        if self.complaint_type == Report.ComplaintType.OTHERS and not self.details.strip():
            raise ValidationError(_("Details are required when complaint_type is 'Others'."))

    def __str__(self):
        return f"Report by {self.user} on post {self.post_id} ({self.complaint_type})"


class PostReaction(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='post_reactions'
    )
    post = models.ForeignKey(
        'Post',
        on_delete=models.CASCADE,
        related_name='reactions'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'post')
        verbose_name = _('Post Reaction')
        verbose_name_plural = _('Post Reactions')

    def __str__(self):
        return f"{self.user} liked post {self.post_id}"

class CommentReaction(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='comment_reactions'
    )
    comment = models.ForeignKey(
        'Comment',
        on_delete=models.CASCADE,
        related_name='reactions'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'comment')
        verbose_name = _('Comment Reaction')
        verbose_name_plural = _('Comment Reactions')

    def __str__(self):
        return f"{self.user} liked comment {self.comment_id}"