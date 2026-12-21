from django.db.models import Q
# views.py
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from django.shortcuts import get_object_or_404

from .models import Condolence
from .serializers import CondolenceSerializer
from memory.access import get_visible_person, viewable_persons
from users.access import blocked_user_ids


def _notify_owner(condolence, sender):
    """Tell the memorial's owner that a condolence was left."""
    owner = condolence.person.user
    if owner is None or owner == sender:
        return
    try:
        from notifications.firebase_service import send_notification_to_user
        send_notification_to_user(
            recipient=owner,
            notification_type='system',
            title='Condolence Received',
            message=f'{sender.name or sender.username or "Someone"} left a condolence for {condolence.person.full_name}',
            actor=sender,
            target_object=condolence,
            extra_data={
                'condolence_id': condolence.id,
                'person_id': condolence.person_id,
                'action': 'condolence_received',
            },
        )
    except Exception:
        pass  # never fail the request because of a notification

class CondolenceListView(APIView):
    """
    Handle GET /condolences/ and POST /condolences/
    """
    permission_classes = [IsAuthenticated]
    
    def get(self, request):
        """List all condolences for the current user"""
        condolences = Condolence.objects.filter(user=request.user)
        serializer = CondolenceSerializer(condolences, many=True, context={'request': request})
        return Response(serializer.data)
    
    def post(self, request):
        """Create a new condolence"""
        serializer = CondolenceSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            person = serializer.validated_data['person']
            if not viewable_persons(request.user).filter(pk=person.pk).exists():
                return Response({'error': 'Person not found.'}, status=status.HTTP_404_NOT_FOUND)
            condolence = serializer.save(user=request.user)
            _notify_owner(condolence, request.user)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

class CondolenceDetailView(APIView):
    """
    Handle GET /condolences/{id}/, PUT /condolences/{id}/, PATCH /condolences/{id}/, DELETE /condolences/{id}/
    """
    permission_classes = [IsAuthenticated]
    
    def get_object(self, pk, user):
        """Get condolence object, ensuring user owns it"""
        condolence = get_object_or_404(Condolence, pk=pk, user=user)
        return condolence
    
    def get(self, request, pk):
        """Retrieve a specific condolence"""
        condolence = self.get_object(pk, request.user)
        serializer = CondolenceSerializer(condolence, context={'request': request})
        return Response(serializer.data)
    
    def put(self, request, pk):
        """Update a condolence (full update)"""
        condolence = self.get_object(pk, request.user)
        serializer = CondolenceSerializer(condolence, data=request.data, context={'request': request})
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    def patch(self, request, pk):
        """Update a condolence (partial update)"""
        condolence = self.get_object(pk, request.user)
        serializer = CondolenceSerializer(condolence, data=request.data, partial=True, context={'request': request})
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    def delete(self, request, pk):
        """Delete a condolence: its author, or the memorial's owner or a
        manager (moderation of messages left on the memorial). 200, not 204:
        empty 204s broke through the dev tunnel."""
        from memory.access import managed_persons
        condolence = get_object_or_404(
            Condolence.objects.filter(
                Q(user=request.user) | Q(person__in=managed_persons(request.user))
            ).distinct(),
            pk=pk,
        )
        condolence.delete()
        return Response({'message': 'Condolence deleted'}, status=status.HTTP_200_OK)
    
class CondolencePersonView(APIView):
    """
    Handle GET /person/{user_id}/condolences/
    """
    permission_classes = [IsAuthenticated]
    
    def get(self, request, person_id):
        """List condolences of a memorial the user can see"""
        get_visible_person(request.user, person_id)
        condolences = Condolence.objects.filter(person=person_id).exclude(
            user__in=blocked_user_ids(request.user)
        ).order_by('-created_at')
        serializer = CondolenceSerializer(condolences, many=True, context={'request': request})
        return Response(serializer.data)
    def post(self, request, person_id):
        """Create a new condolence for a memorial the user can see"""
        get_visible_person(request.user, person_id)
        data = request.data.copy()
        data['person'] = person_id
        serializer = CondolenceSerializer(data=data, context={'request': request})
        if serializer.is_valid():
            condolence = serializer.save(user=request.user)
            _notify_owner(condolence, request.user)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)