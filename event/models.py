from django.db import models
from django.conf import settings


# Suggested types shown in the app; "Other" lets the user type their own,
# so event_type accepts any short text.
EVENT_TYPES=[
    ('Funeral', 'Funeral'),
    ('Memorial Service', 'Memorial Service'),
    ('Celebration of Life', 'Celebration of Life'),
    ('Visitation / Wake', 'Visitation / Wake'),
    ('Anniversary Remembrance', 'Anniversary Remembrance'),
    ('Other', 'Other'),
]

class Event(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    event_type = models.CharField(max_length=50)
    title = models.CharField(max_length=255)
    date = models.DateField()
    time = models.TimeField()
    location = models.CharField(max_length=255)
    # Where the event is on the map; empty for events saved before the
    # map picker (the app then looks up the address instead).
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    details = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.title} on {self.date} at {self.time}"
    class Meta:
        
        verbose_name = 'Event'
        verbose_name_plural = 'Events'

class EventImage(models.Model):
    event = models.ForeignKey(Event, related_name='images', on_delete=models.CASCADE)
    image = models.ImageField(upload_to='event_images/')

    def __str__(self):
        return f"Image for {self.event.title}"
    class Meta:
        verbose_name = 'Event Image'
        verbose_name_plural = 'Event Images'