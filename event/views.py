from inspirit.params import int_param
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from django.shortcuts import get_object_or_404
from django.core.paginator import Paginator
from django.db.models import Q

from .models import Event, EventImage
from .serializers import EventSerializer, EventImageSerializer

class EventListView(APIView):
    """
    Handle GET /events/ and POST /events/
    """
    permission_classes = [IsAuthenticated]
    
    def get(self, request):
        """List all events for the current user"""
        events = Event.objects.filter(user=request.user)
        serializer = EventSerializer(events, many=True, context={'request': request})
        return Response(serializer.data)
    
    def post(self, request):
        """Create a new event"""
        serializer = EventSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            serializer.save(user=request.user)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

class EventDetailView(APIView):
    """
    Handle GET /events/{id}/, PUT /events/{id}/, PATCH /events/{id}/, DELETE /events/{id}/
    """
    permission_classes = [IsAuthenticated]
    
    def get_object(self, pk, user):
        """Get event object, ensuring user owns it"""
        event = get_object_or_404(Event, pk=pk, user=user)
        return event
    
    def get(self, request, pk):
        """Retrieve a specific event"""
        event = self.get_object(pk, request.user)
        serializer = EventSerializer(event, context={'request': request})
        return Response(serializer.data)
    
    def put(self, request, pk):
        """Update an event (full update)"""
        event = self.get_object(pk, request.user)
        serializer = EventSerializer(event, data=request.data, context={'request': request})
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    def patch(self, request, pk):
        """Update an event (partial update)"""
        event = self.get_object(pk, request.user)
        # print(request.data)
        serializer = EventSerializer(event, data=request.data, partial=True, context={'request': request})
        # print(serializer)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    def delete(self, request, pk):
        """Delete an event"""
        event = self.get_object(pk, request.user)
        event.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

class EventImageDeleteView(APIView):
    """
    Handle DELETE /events/{pk}/images/{image_pk}/
    """
    permission_classes = [IsAuthenticated]
    
    def delete(self, request, pk, image_pk):
        """Delete a specific image from an event"""
        try:
            img = EventImage.objects.get(
                pk=image_pk,
                event__pk=pk,
                event__user=request.user
            )
        except EventImage.DoesNotExist:
            return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)
        
        img.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

class EventImageListView(APIView):
    """
    Handle GET /event-images/
    """
    permission_classes = [IsAuthenticated]
    
    def get(self, request):
        """List all event images for the current user's events"""
        images = EventImage.objects.filter(event__user=request.user)
        serializer = EventImageSerializer(images, many=True, context={'request': request})
        return Response(serializer.data)

class EventImageDetailView(APIView):
    """
    Handle DELETE /event-images/{pk}/
    """
    permission_classes = [IsAuthenticated]
    
    def get_object(self, pk, user):
        """Get event image object, ensuring user owns the parent event"""
        image = get_object_or_404(EventImage, pk=pk, event__user=user)
        return image
    
    def delete(self, request, pk):
        """Delete an event image"""
        image = self.get_object(pk, request.user)
        image.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
    
class EventFeedView(APIView):
    permission_classes = [IsAuthenticated]
    
    def get(self, request):
        """Get paginated feed of events (own and friends)"""
        # Get query parameters
        page = int_param(request, 'page', 1)
        page_size = int_param(request, 'page_size', 10, maximum=100)
        
        # Get events from user and their friends
        # Get friend user IDs from Friendlist model
        from users.models import Friendlist
        friend_ids = Friendlist.objects.filter(user=request.user).values_list('friends', flat=True)
        
        from users.access import blocked_user_ids
        events = Event.objects.filter(
            Q(user=request.user) | Q(user__in=friend_ids)
        ).exclude(user__in=blocked_user_ids(request.user)).order_by('-date')
        
        # Paginate the results
        paginator = Paginator(events, page_size)
        page_obj = paginator.get_page(page)
        
        # Serialize the events
        serializer = EventSerializer(page_obj, many=True, context={'request': request})
        
        # Return paginated response
        return Response({
            'events': serializer.data,
            'pagination': {
                'current_page': page_obj.number,
                'total_pages': paginator.num_pages,
                'total_count': paginator.count,
                'page_size': page_size,
                'has_next': page_obj.has_next(),
                'has_previous': page_obj.has_previous(),
            }
        })
    
class UserEventView(APIView):
    permission_classes = [IsAuthenticated]
    
    def get(self, request, pk):
        """Get paginated list of events for a specific user"""
        from django.shortcuts import get_object_or_404
        from users.models import User
        
        # Get query parameters
        page = int_param(request, 'page', 1)
        page_size = int_param(request, 'page_size', 10, maximum=100)
        
        # Get the target user
        target_user = get_object_or_404(User, pk=pk)
        from users.access import is_blocked_between
        if target_user != request.user and is_blocked_between(request.user, target_user):
            return Response({'error': 'User not found'}, status=404)
        
        # Get events for the specific user
        events = Event.objects.filter(user=target_user).order_by('-date')
        
        # Paginate the results
        paginator = Paginator(events, page_size)
        page_obj = paginator.get_page(page)
        
        # Serialize the events
        serializer = EventSerializer(page_obj, many=True, context={'request': request})
        
        # Return paginated response
        return Response({
            'user': {
                'id': target_user.id,
                'username': target_user.username,
                'name': target_user.name
            },
            'events': serializer.data,
            'pagination': {
                'current_page': page_obj.number,
                'total_pages': paginator.num_pages,
                'total_count': paginator.count,
                'page_size': page_size,
                'has_next': page_obj.has_next(),
                'has_previous': page_obj.has_previous(),
            }
        })