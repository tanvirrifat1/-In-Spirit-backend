from django.urls import path
from .views import (
    NotificationListView, 
    NotificationDetailView, 
    NotificationMarkReadView,
    NotificationMarkAllReadView,
    FCMDeviceListView,
    FCMDeviceDetailView,
    NotificationStatsView
)

urlpatterns = [
    # Notification endpoints
    path('notifications/', NotificationListView.as_view(), name='notification-list'),
    path('notifications/stats/', NotificationStatsView.as_view(), name='notification-stats'),
    path('notifications/mark_all_read/', NotificationMarkAllReadView.as_view(), name='notification-mark-all-read'),
    path('notifications/<int:pk>/', NotificationDetailView.as_view(), name='notification-detail'),
    path('notifications/<int:pk>/mark_read/', NotificationMarkReadView.as_view(), name='notification-mark-read'),
    
    # FCM Device endpoints
    path('notifications/devices/', FCMDeviceListView.as_view(), name='fcm-device-list'),
    path('notifications/devices/<int:pk>/', FCMDeviceDetailView.as_view(), name='fcm-device-detail'),
]
