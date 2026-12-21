from inspirit.params import int_param
from django.core.paginator import EmptyPage, PageNotAnInteger
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from django.shortcuts import get_object_or_404
from django.core.paginator import Paginator
from django.db.models import Q

from .models import Notification, FCMDevice
from .serializers import (
    NotificationSerializer, 
    FCMDeviceSerializer, 
    NotificationMarkReadSerializer
)

class NotificationListView(APIView):
    """
    GET /notifications/ - List notifications for current user
    """
    permission_classes = [IsAuthenticated]
    
    def get(self, request):
        """List notifications for current user with pagination and filtering"""
        # Get query parameters
        notification_type = request.GET.get('type', None)
        is_read = request.GET.get('is_read', None)
        page_size = int_param(request, 'page_size', 20, maximum=100)
        page_number = int_param(request, 'page', 1)
        
        # Limit page size
        if page_size > 100:
            page_size = 100
        
        # Base queryset
        queryset = Notification.objects.filter(recipient=request.user)
        
        # Apply filters
        if notification_type:
            queryset = queryset.filter(notification_type=notification_type)
        
        if is_read is not None:
            is_read_bool = is_read.lower() in ['true', '1', 'yes']
            queryset = queryset.filter(is_read=is_read_bool)
        
        # Order by newest first
        queryset = queryset.order_by('-created_at')
        
        # Pagination
        paginator = Paginator(queryset, page_size)
        
        try:
            notifications_page = paginator.page(page_number)
        except (EmptyPage, PageNotAnInteger):
            notifications_page = paginator.page(1)
        
        # Serialize data
        serializer = NotificationSerializer(
            notifications_page.object_list, 
            many=True, 
            context={'request': request}
        )
        
        # Get unread count
        unread_count = Notification.objects.filter(
            recipient=request.user, 
            is_read=False
        ).count()
        
        return Response({
            'notifications': serializer.data,
            'pagination': {
                'current_page': notifications_page.number,
                'total_pages': paginator.num_pages,
                'total_notifications': paginator.count,
                'has_next': notifications_page.has_next(),
                'has_previous': notifications_page.has_previous(),
                'page_size': page_size
            },
            'unread_count': unread_count
        })

class NotificationDetailView(APIView):
    """
    GET /notifications/{id}/ - Get specific notification
    DELETE /notifications/{id}/ - Delete notification
    """
    permission_classes = [IsAuthenticated]
    
    def get_object(self, pk, user):
        """Get notification object, ensuring user is the recipient"""
        return get_object_or_404(Notification, pk=pk, recipient=user)
    
    def get(self, request, pk):
        """Retrieve a specific notification"""
        notification = self.get_object(pk, request.user)
        serializer = NotificationSerializer(notification, context={'request': request})
        return Response(serializer.data)
    
    def delete(self, request, pk):
        """Delete a notification"""
        notification = self.get_object(pk, request.user)
        notification.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

class NotificationMarkReadView(APIView):
    """
    POST /notifications/{id}/mark_read/ - Mark specific notification as read
    """
    permission_classes = [IsAuthenticated]
    
    def post(self, request, pk):
        """Mark a specific notification as read"""
        notification = get_object_or_404(
            Notification, 
            pk=pk, 
            recipient=request.user
        )
        
        notification.is_read = True
        notification.save(update_fields=['is_read'])
        
        serializer = NotificationSerializer(notification, context={'request': request})
        return Response({
            'message': 'Notification marked as read',
            'notification': serializer.data
        })

class NotificationMarkAllReadView(APIView):
    """
    POST /notifications/mark_all_read/ - Mark all or selected notifications as read
    """
    permission_classes = [IsAuthenticated]
    
    def post(self, request):
        """Mark notifications as read"""
        serializer = NotificationMarkReadSerializer(data=request.data)
        if serializer.is_valid():
            notification_ids = serializer.validated_data.get('notification_ids', [])
            
            if notification_ids:
                # Mark specific notifications as read
                updated_count = Notification.objects.filter(
                    id__in=notification_ids,
                    recipient=request.user,
                    is_read=False
                ).update(is_read=True)
                message = f"Marked {updated_count} notifications as read"
            else:
                # Mark all notifications as read
                updated_count = Notification.objects.filter(
                    recipient=request.user,
                    is_read=False
                ).update(is_read=True)
                message = f"Marked all {updated_count} notifications as read"
            
            return Response({
                'message': message,
                'updated_count': updated_count
            })
        
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

class FCMDeviceListView(APIView):
    """
    GET /notifications/devices/ - List FCM devices
    POST /notifications/devices/ - Register FCM device
    """
    permission_classes = [IsAuthenticated]
    
    def get(self, request):
        """List user's FCM devices"""
        devices = FCMDevice.objects.filter(user=request.user)
        serializer = FCMDeviceSerializer(devices, many=True)
        return Response(serializer.data)
    
    def post(self, request):
        """Registers this device's FCM token for the signed-in user.

        A phone keeps one token whichever account is signed in. If another
        account registered it (it switched accounts without the old one being
        removed), the token moves to this user; otherwise the old account
        would keep getting its notifications on this phone.
        """
        token = request.data.get('registration_token')
        existing = FCMDevice.objects.filter(registration_token=token).first() if token else None
        if existing:
            serializer = FCMDeviceSerializer(existing, data=request.data, partial=True)
            if not serializer.is_valid():
                return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
            device = serializer.save(user=request.user, is_active=True)
            return Response({
                'message': 'Device updated successfully',
                'device': FCMDeviceSerializer(device).data
            })

        serializer = FCMDeviceSerializer(
            data=request.data,
            context={'request': request}
        )
        if serializer.is_valid():
            device = serializer.save()
            return Response({
                'message': 'Device registered successfully',
                'device': FCMDeviceSerializer(device).data
            }, status=status.HTTP_201_CREATED)

        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

class FCMDeviceDetailView(APIView):
    """
    DELETE /notifications/devices/{id}/ - Unregister FCM device
    """
    permission_classes = [IsAuthenticated]
    
    def delete(self, request, pk):
        """Unregister FCM device"""
        device = get_object_or_404(FCMDevice, pk=pk, user=request.user)
        device.delete()
        return Response({
            'message': 'Device unregistered successfully'
        }, status=status.HTTP_204_NO_CONTENT)

class NotificationStatsView(APIView):
    """
    GET /notifications/stats/ - Get notification statistics
    """
    permission_classes = [IsAuthenticated]
    
    def get(self, request):
        """Get notification statistics for the user"""
        total_notifications = Notification.objects.filter(recipient=request.user).count()
        unread_notifications = Notification.objects.filter(
            recipient=request.user, 
            is_read=False
        ).count()
        
        # Count by type
        type_counts = {}
        for choice_value, choice_label in Notification.NOTIFICATION_TYPES:
            count = Notification.objects.filter(
                recipient=request.user,
                notification_type=choice_value
            ).count()
            if count > 0:
                type_counts[choice_value] = {
                    'label': choice_label,
                    'count': count
                }
        
        return Response({
            'total_notifications': total_notifications,
            'unread_notifications': unread_notifications,
            'read_notifications': total_notifications - unread_notifications,
            'notification_types': type_counts,
            'active_devices': FCMDevice.objects.filter(
                user=request.user, 
                is_active=True
            ).count()
        })
