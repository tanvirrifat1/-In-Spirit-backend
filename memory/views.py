# views.py
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from django.shortcuts import get_object_or_404
from django.db.models import Q

from .models import Memory, MemoryImage, Person
from .serializers import MemorySerializer, MemoryImageSerializer, PersonSerializer
from .utils import generate_memory_qr_code
from .access import (
    visible_persons, get_visible_person, get_owned_person, get_managed_person,
    managed_persons, can_manage,
)
from users.access import blocked_user_ids
from django.http import JsonResponse
from django.template.response import TemplateResponse
import logging

logger = logging.getLogger(__name__)

class PersonListView(APIView):
    """
    Handle GET /persons/ and POST /persons/
    """
    permission_classes = [IsAuthenticated]
    
    def get(self, request):
        """List all persons - can be filtered by privacy later if needed"""
        persons = visible_persons(request.user)
        serializer = PersonSerializer(persons, many=True, context={'request': request})
        return Response(serializer.data)
    
    def post(self, request):
        """Create a new person"""
        serializer = PersonSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            serializer.save(user=request.user)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

class PersonDetailView(APIView):
    """
    Handle GET /persons/{id}/, PUT /persons/{id}/, PATCH /persons/{id}/, DELETE /persons/{id}/
    """
    permission_classes = [IsAuthenticated]
    
    def get_object(self, pk):
        """A memorial the current user owns (only owners may change it)."""
        return get_owned_person(self.request.user, pk)
    
    def get(self, request, pk):
        """Retrieve a specific person"""
        person = get_visible_person(request.user, pk)
        serializer = PersonSerializer(person, context={'request': request})
        return Response(serializer.data)
    
    def _editable(self, request, pk):
        """The memorial if the user may edit it (owner or manager). Only the
        owner decides who can see it."""
        person = get_managed_person(request.user, pk)
        privacy = request.data.get('privacy')
        if (privacy and privacy != person.privacy
                and person.user_id != request.user.id and not request.user.is_staff):
            raise PermissionDenied('Only the owner can change who can see this memorial.')
        return person

    def put(self, request, pk):
        """Update a person (full update)"""
        person = self._editable(request, pk)
        serializer = PersonSerializer(person, data=request.data, context={'request': request})
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    def patch(self, request, pk):
        """Update a person (partial update)"""
        person = self._editable(request, pk)
        serializer = PersonSerializer(person, data=request.data, partial=True, context={'request': request})
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    def delete(self, request, pk):
        """Delete a person"""
        person = self.get_object(pk)
        person.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

class PersonMemoryListView(APIView):
    """
    Handle GET /persons/{person_id}/memories/ and POST /persons/{person_id}/memories/
    """
    permission_classes = [IsAuthenticated]
    
    def get(self, request, person_id):
        """List the memories everyone shared on a memorial the user can see
        (not those of users blocked either way)."""
        person = get_visible_person(request.user, person_id)
        memories = (
            Memory.objects.filter(person=person)
            .exclude(user__in=blocked_user_ids(request.user))
            .select_related('user')
            .order_by('date_of_memory', 'id')  # a timeline, oldest first
        )
        serializer = MemorySerializer(memories, many=True, context={'request': request})
        return Response(serializer.data)
    
    def post(self, request, person_id):
        """Create a new memory for a specific person"""
        person = get_visible_person(request.user, person_id)
        serializer = MemorySerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            # Create the memory first
            memory = serializer.save(user=request.user, person=person)
            
            # Generate and save QR code
            try:
                qr_file = generate_memory_qr_code(memory, request)
                memory.qr_code.save(qr_file.name, qr_file, save=True)
            except Exception as e:
                # Log the error but don't fail the memory creation
                logger.warning("Failed to generate QR code for memory %s: %s", memory.id, e)
            
            # Return the updated memory with QR code
            response_serializer = MemorySerializer(memory, context={'request': request})
            return Response(response_serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

class MemoryListView(APIView):
    """
    Handle GET /memories/ and POST /memories/
    """
    permission_classes = [IsAuthenticated]
    
    def get(self, request):
        """List all memories for the current user"""
        memories = Memory.objects.filter(user=request.user)
        serializer = MemorySerializer(memories, many=True, context={'request': request})
        return Response(serializer.data)
    
    # def post(self, request):
    #     """Create a new memory - Deprecated: Use /persons/{person_id}/memories/ instead"""
    #     return Response(
    #         {'error': 'Use /persons/{person_id}/memories/ endpoint to create memories.'}, 
    #         status=status.HTTP_400_BAD_REQUEST
    #     )

class MemoryDetailView(APIView):
    """
    Handle GET /memories/{id}/, PUT /memories/{id}/, PATCH /memories/{id}/, DELETE /memories/{id}/
    """
    permission_classes = [IsAuthenticated]
    
    def get_object(self, pk, user):
        """Get memory object, ensuring user owns it"""
        memory = get_object_or_404(Memory, pk=pk, user=user)
        return memory
    
    def get(self, request, pk):
        """Retrieve a specific memory"""
        memory = self.get_object(pk, request.user)
        serializer = MemorySerializer(memory, context={'request': request})
        return Response(serializer.data)
    
    def put(self, request, pk):
        """Update a memory (full update)"""
        memory = self.get_object(pk, request.user)
        serializer = MemorySerializer(memory, data=request.data, context={'request': request})
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    def patch(self, request, pk):
        """Update a memory (partial update)"""
        memory = self.get_object(pk, request.user)
        serializer = MemorySerializer(memory, data=request.data, partial=True, context={'request': request})
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    def delete(self, request, pk):
        """Delete a memory: its author, or the memorial's owner or a manager
        (moderation of what visitors shared on the memorial). 200, not 204:
        empty 204s broke through the dev tunnel."""
        memory = get_object_or_404(
            Memory.objects.filter(
                Q(user=request.user) | Q(person__in=managed_persons(request.user))
            ).distinct(),
            pk=pk,
        )
        memory.delete()
        return Response({'message': 'Memory deleted'}, status=status.HTTP_200_OK)

class MemoryPublicView(APIView):
    """
    Handle GET /memories/public/{id}/ - Public access to memories via QR code
    """
    permission_classes = []  # No authentication required
    
    def get(self, request, pk):
        """Retrieve a specific memory publicly (for QR code access)"""
        try:
            memory = get_object_or_404(Memory, pk=pk)
            
            # Only memorials shared with anyone who has the link; friends-only
            # ones must not open for strangers guessing ids.
            if memory.person.privacy != 'public':
                return Response(
                    {'error': 'This memory is private and cannot be accessed publicly.'}, 
                    status=status.HTTP_403_FORBIDDEN
                )
            
            serializer = MemorySerializer(memory, context={'request': request})
            return Response(serializer.data)
        except Memory.DoesNotExist:
            return Response({'error': 'Memory not found.'}, status=status.HTTP_404_NOT_FOUND)

class MemoryWebView(APIView):
    """
    Handle GET /memories/web/{id}/ - Web-friendly view for memories (for QR code access)
    """
    permission_classes = []  # No authentication required
    
    def get(self, request, pk):
        """Display memory in web-friendly format"""
        try:
            memory = get_object_or_404(Memory, pk=pk)
            
            # Only memorials shared with anyone who has the link.
            if memory.person.privacy != 'public':
                return TemplateResponse(request, 'memory/private.html', {
                    'message': 'This memory is private and cannot be accessed publicly.'
                })
            
            context = {
                'memory': memory,
                'person': memory.person,
                'images': memory.images.all(),
                'api_base_url': request.build_absolute_uri('/api/')
            }
            
            return TemplateResponse(request, 'memory/detail.html', context)
        except Memory.DoesNotExist:
            return TemplateResponse(request, 'memory/not_found.html', {
                'message': 'Memory not found.'
            })

class MemoryImageDeleteView(APIView):
    """
    Handle DELETE /memories/{pk}/images/{image_pk}/
    """
    permission_classes = [IsAuthenticated]
    
    def delete(self, request, pk, image_pk):
        """Delete a specific image from a memory"""
        try:
            img = MemoryImage.objects.get(pk=image_pk, memory__pk=pk, memory__user=request.user)
        except MemoryImage.DoesNotExist:
            return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)
        
        img.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

class MemoryImageListView(APIView):
    """
    Handle GET /memory-images/
    """
    permission_classes = [IsAuthenticated]
    
    def get(self, request):
        """List all memory images for the current user's memories"""
        images = MemoryImage.objects.filter(memory__user=request.user)
        serializer = MemoryImageSerializer(images, many=True, context={'request': request})
        return Response(serializer.data)

class MemoryImageDetailView(APIView):
    """
    Handle DELETE /memory-images/{pk}/
    """
    permission_classes = [IsAuthenticated]
    
    def get_object(self, pk, user):
        """Get memory image object, ensuring user owns the parent memory"""
        image = get_object_or_404(MemoryImage, pk=pk, memory__user=user)
        return image
    
    def delete(self, request, pk):
        """Delete a memory image"""
        image = self.get_object(pk, request.user)
        image.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

class PersonSharedView(APIView):
    """
    GET /persons/shared/{token}/ - the memorial behind a scanned QR code.
    Allowed when it is shared with anyone who has the code, or when the user
    may see it anyway (owner, friends).
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, token):
        from users.access import is_blocked_between
        from .access import viewable_persons
        person = Person.objects.filter(share_token=token).first()
        if person is None or (person.user and is_blocked_between(request.user, person.user)):
            return Response({'error': 'Memorial not found.'}, status=status.HTTP_404_NOT_FOUND)
        if not viewable_persons(request.user).filter(pk=person.pk).exists():
            return Response(
                {'error': 'This memorial is private.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = PersonSerializer(person, context={'request': request})
        return Response(serializer.data)


class PersonWebView(APIView):
    """
    GET /m/{token}/ - public web page of a memorial (what a QR code opens in
    a phone's browser). Only for memorials shared with anyone who has the code.
    """
    permission_classes = []
    authentication_classes = []

    def get(self, request, token):
        person = Person.objects.filter(share_token=token).first()
        if person is None:
            return TemplateResponse(
                request, 'memory/not_found.html',
                {'message': 'This memorial could not be found.'}, status=404,
            )
        if person.privacy != 'public':
            return TemplateResponse(
                request, 'memory/private.html',
                {'message': 'This memorial is private.'}, status=403,
            )
        picture = (
            request.build_absolute_uri(person.display_picture.url)
            if person.display_picture else None
        )
        return TemplateResponse(request, 'memory/memorial.html', {
            'person': person,
            'picture': picture,
        })


def _manager_json(request, user):
    photo = user.profile_photo
    return {
        'user_id': user.id,
        'name': user.name or user.username or '',
        'username': user.username or '',
        'profile_photo': request.build_absolute_uri(photo.url) if photo else None,
    }


class PersonManagersView(APIView):
    """
    GET  /persons/{id}/managers/ -> {managers: [...], can_add: [...]}
         (can_add: the owner's friends who aren't managers; owner only)
    POST /persons/{id}/managers/ {user_id} -> add a manager (owner only;
         must be a friend of the owner)
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        person = get_managed_person(request.user, pk)
        managers = [m.user for m in person.managers.select_related('user')]
        data = {'managers': [_manager_json(request, u) for u in managers], 'can_add': []}
        if person.user_id == request.user.id:
            from users.models import User
            from users.access import friend_ids
            friends = (
                User.objects.filter(id__in=friend_ids(request.user), is_active=True)
                .exclude(id__in=[u.id for u in managers])
                .order_by('name', 'username')
            )
            data['can_add'] = [_manager_json(request, u) for u in friends]
        return Response(data)

    def post(self, request, pk):
        from users.models import User
        from users.access import are_friends, is_blocked_between
        from .models import MemorialManager
        person = get_owned_person(request.user, pk)
        try:
            user = User.objects.get(pk=request.data.get('user_id'), is_active=True)
        except (User.DoesNotExist, ValueError, TypeError):
            return Response({'error': 'User not found.'}, status=status.HTTP_404_NOT_FOUND)
        if user.id == person.user_id:
            return Response({'error': 'You already manage this memorial.'}, status=status.HTTP_400_BAD_REQUEST)
        owner = person.user or request.user
        if not are_friends(owner, user) or is_blocked_between(owner, user):
            return Response({'error': 'Only your friends can manage your memorials.'}, status=status.HTTP_400_BAD_REQUEST)
        _, created = MemorialManager.objects.get_or_create(
            person=person, user=user, defaults={'added_by': request.user},
        )
        if not created:
            return Response({'error': 'They already manage this memorial.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            from notifications.notification_utils import notify_system_message
            notify_system_message(
                user,
                'You can now manage a memorial',
                f'{request.user.name or request.user.username} asked you to help look after '
                f'the memorial of {person.full_name}.',
                extra_data={'action': 'memorial_manager_added', 'person_id': person.id},
            )
        except Exception:
            logger.warning('Manager notification failed for person %s', person.id)
        return Response(_manager_json(request, user), status=status.HTTP_201_CREATED)


class PersonManagerDetailView(APIView):
    """DELETE /persons/{id}/managers/{user_id}/ - the owner removes a manager,
    or a manager steps down."""
    permission_classes = [IsAuthenticated]

    def delete(self, request, pk, user_id):
        from .models import MemorialManager
        person = get_managed_person(request.user, pk)
        if person.user_id != request.user.id and user_id != request.user.id and not request.user.is_staff:
            return Response({'error': 'Only the owner can remove other managers.'}, status=status.HTTP_403_FORBIDDEN)
        deleted, _ = MemorialManager.objects.filter(person=person, user_id=user_id).delete()
        if not deleted:
            return Response({'error': 'Not a manager of this memorial.'}, status=status.HTTP_404_NOT_FOUND)
        return Response({'message': 'Manager removed'}, status=status.HTTP_200_OK)
