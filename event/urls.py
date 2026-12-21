# urls.py
from django.urls import path
from .views import (
    EventFeedView,
    EventListView, 
    EventDetailView, 
    EventImageDeleteView,
    EventImageListView, 
    EventImageDetailView,
    UserEventView
)

urlpatterns = [
    # Event endpoints
    path('events/', EventListView.as_view(), name='event-list'),
    path('events/<int:pk>/', EventDetailView.as_view(), name='event-detail'),
    path('events/<int:pk>/images/<int:image_pk>/', EventImageDeleteView.as_view(), name='event-image-delete'),
    path('events/feed/', EventFeedView.as_view(), name='event-feed'),
    path('events/user/<int:pk>/', UserEventView.as_view(), name='user-events'),

    # Event Image endpoints
    path('event-images/', EventImageListView.as_view(), name='event-image-list'),
    path('event-images/<int:pk>/', EventImageDetailView.as_view(), name='event-image-detail'),
]
