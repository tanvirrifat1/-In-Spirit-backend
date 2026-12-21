# post/views.py
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, permissions
from rest_framework.permissions import IsAuthenticated, IsAdminUser, IsAuthenticatedOrReadOnly
from django.shortcuts import get_object_or_404
from django.db import IntegrityError
from django.db.models import F, Q
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger

from users.models import Friendlist, User
from .models import Post, Report, PostReaction, Comment, CommentReaction
from .access import published_q
from users.access import blocked_user_ids, is_blocked_between

from .serializers import (
    PostSerializer,
    ScheduledPostSerializer,
    ReportSerializer,
    CommentSerializer,
)

class IsOwner(permissions.BasePermission):
    def has_object_permission(self, request, view, obj):
        return getattr(obj, 'user', None) == request.user

class PostListView(APIView):
    """
    Handle GET /posts/ and POST /posts/
    """
    permission_classes = [IsAuthenticated, IsOwner]
    
    def get(self, request):
        """List the current user's published posts (scheduled ones that are
        not due yet are listed under /scheduled-posts/)."""
        posts = Post.objects.filter(user=request.user).filter(published_q())
        serializer = PostSerializer(posts, many=True, context={'request': request})
        return Response(serializer.data)
    
    def post(self, request):
        """Create a new post"""
        serializer = PostSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            serializer.save(user=request.user)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

class UserPostListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        """List the published posts of a specific user"""
        if pk != request.user.id and is_blocked_between(request.user, pk):
            return Response({'error': 'User not found'}, status=status.HTTP_404_NOT_FOUND)
        posts_queryset = Post.objects.filter(user_id=pk).select_related('user', 'memorial').order_by('-created_at')
        if pk != request.user.id:
            posts_queryset = posts_queryset.filter(published_q())
        
        # Pagination
        page_size = request.GET.get('page_size', 10)
        page_number = request.GET.get('page', 1)
        
        try:
            page_size = int(page_size)
            page_number = int(page_number)
        except ValueError:
            page_size = 10
            page_number = 1
        
        # Limit page size to prevent abuse
        if page_size > 100:
            page_size = 100
        page_size = max(page_size, 1)  # 0 or negative would crash Paginator
        
        paginator = Paginator(posts_queryset, page_size)
        
        try:
            posts_page = paginator.page(page_number)
        except (EmptyPage, PageNotAnInteger):
            posts_page = paginator.page(1)
        
        serializer = PostSerializer(posts_page.object_list, many=True, context={'request': request})
        
        return Response({
            'posts': serializer.data,
            'pagination': {
                'current_page': posts_page.number,
                'total_pages': paginator.num_pages,
                'total_posts': paginator.count,
                'has_next': posts_page.has_next(),
                'has_previous': posts_page.has_previous(),
                'page_size': page_size
            }
        })

class PostDetailView(APIView):
    """
    Handle GET /posts/{id}/, PUT /posts/{id}/, PATCH /posts/{id}/, DELETE /posts/{id}/
    """
    permission_classes = [IsAuthenticated, IsOwner]
    
    def get_object(self, pk, user):
        """Get post object, ensuring user owns it"""
        post = get_object_or_404(Post, pk=pk, user=user)
        return post
    
    def get(self, request, pk):
        """Retrieve a specific post"""
        post = self.get_object(pk, request.user)
        serializer = PostSerializer(post, context={'request': request})
        return Response(serializer.data)
    
    def put(self, request, pk):
        """Update a post (full update)"""
        post = self.get_object(pk, request.user)
        serializer = PostSerializer(post, data=request.data, context={'request': request})
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    def patch(self, request, pk):
        """Update a post (partial update)"""
        post = self.get_object(pk, request.user)
        serializer = PostSerializer(post, data=request.data, partial=True, context={'request': request})
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    def delete(self, request, pk):
        """Delete a post"""
        post = self.get_object(pk, request.user)
        post.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

class PostLikeView(APIView):
    """
    Handle POST /posts/{pk}/like/
    """
    permission_classes = [IsAuthenticated]
    
    def post(self, request, pk):
        """Like a post"""
        post = get_object_or_404(Post, pk=pk)
        if is_blocked_between(request.user, post.user_id):
            return Response({'error': 'Post not found'}, status=status.HTTP_404_NOT_FOUND)
        reaction, created = PostReaction.objects.get_or_create(post=post, user=request.user)
        if created:
            # Signal handles incrementing react_count
            return Response({'status': 'liked'}, status=200)
        return Response({'status': 'already liked'}, status=200)

class PostUnlikeView(APIView):
    """
    Handle POST /posts/{pk}/unlike/
    """
    permission_classes = [IsAuthenticated]
    
    def post(self, request, pk):
        """Unlike a post"""
        post = get_object_or_404(Post, pk=pk)
        deleted, _ = PostReaction.objects.filter(post=post, user=request.user).delete()
        if deleted:
            # Signal handles decrementing react_count
            return Response({'status': 'unliked'}, status=200)
        return Response({'status': 'not liked'}, status=200)

class ScheduledPostListView(APIView):
    """
    Handle GET /scheduled-posts/ and POST /scheduled-posts/
    """
    permission_classes = [IsAuthenticated, IsOwner]
    
    def get(self, request):
        """List all scheduled posts for the current user"""
        posts = Post.objects.filter(
            user=request.user,
            scheduled_date__isnull=False,
            scheduled_time__isnull=False
        ).exclude(published_q()).order_by('scheduled_date', 'scheduled_time')
        serializer = ScheduledPostSerializer(posts, many=True, context={'request': request})
        return Response(serializer.data)
    
    def post(self, request):
        """Create a new scheduled post"""
        serializer = ScheduledPostSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            serializer.save(user=request.user)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

class ScheduledPostDetailView(APIView):
    """
    Handle GET /scheduled-posts/{id}/, PUT /scheduled-posts/{id}/, PATCH /scheduled-posts/{id}/, DELETE /scheduled-posts/{id}/
    """
    permission_classes = [IsAuthenticated, IsOwner]
    
    def get_object(self, pk, user):
        """Get scheduled post object, ensuring user owns it"""
        post = get_object_or_404(
            Post, 
            pk=pk, 
            user=user, 
            scheduled_date__isnull=False,
            scheduled_time__isnull=False
        )
        return post
    
    def get(self, request, pk):
        """Retrieve a specific scheduled post"""
        post = self.get_object(pk, request.user)
        serializer = ScheduledPostSerializer(post, context={'request': request})
        return Response(serializer.data)
    
    def put(self, request, pk):
        """Update a scheduled post (full update)"""
        post = self.get_object(pk, request.user)
        serializer = ScheduledPostSerializer(post, data=request.data, context={'request': request})
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    def patch(self, request, pk):
        """Update a scheduled post (partial update)"""
        post = self.get_object(pk, request.user)
        serializer = ScheduledPostSerializer(post, data=request.data, partial=True, context={'request': request})
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    def delete(self, request, pk):
        """Delete a scheduled post"""
        post = self.get_object(pk, request.user)
        post.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

class CommentListView(APIView):
    """
    Handle GET /comments/ and POST /comments/
    """
    permission_classes = [IsAuthenticated, IsOwner]
    
    def get(self, request, pk):
        """List all comments for a specific post"""
        # Same visibility as commenting: not a post that isn't published
        # yet or whose author is blocked either way.
        post = Post.objects.filter(pk=pk).first()
        if post is None or (post.user_id != request.user.id and (
            is_blocked_between(request.user, post.user_id)
            or not Post.objects.filter(pk=post.pk).filter(published_q()).exists()
        )):
            return Response({'error': 'Post not found'}, status=status.HTTP_404_NOT_FOUND)
        comments_queryset = Comment.objects.filter(post_id=pk).exclude(
            user__in=blocked_user_ids(request.user)
        ).select_related('user').order_by('-created_at')
        
        # Pagination
        page_size = request.GET.get('page_size', 10)
        page_number = request.GET.get('page', 1)
        
        try:
            page_size = int(page_size)
            page_number = int(page_number)
        except ValueError:
            page_size = 10
            page_number = 1
        
        # Limit page size to prevent abuse
        if page_size > 100:
            page_size = 100
        page_size = max(page_size, 1)  # 0 or negative would crash Paginator
        
        paginator = Paginator(comments_queryset, page_size)
        
        try:
            comments_page = paginator.page(page_number)
        except (EmptyPage, PageNotAnInteger):
            comments_page = paginator.page(1)
        
        serializer = CommentSerializer(comments_page.object_list, many=True, context={'request': request})
        
        return Response({
            'comments': serializer.data,
            'pagination': {
                'current_page': comments_page.number,
                'total_pages': paginator.num_pages,
                'total_comments': paginator.count,
                'has_next': comments_page.has_next(),
                'has_previous': comments_page.has_previous(),
                'page_size': page_size
            }
        })
    
    def post(self, request, pk):
        """Create a new comment"""
        try:
            post = Post.objects.get(pk=pk)
        except Post.DoesNotExist:
            return Response({'error': 'Post not found'}, status=status.HTTP_404_NOT_FOUND)
        if post.user_id != request.user.id and (
            is_blocked_between(request.user, post.user_id)
            or not Post.objects.filter(pk=post.pk).filter(published_q()).exists()
        ):
            return Response({'error': 'Post not found'}, status=status.HTTP_404_NOT_FOUND)

        serializer = CommentSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            serializer.save(user=request.user, post=post)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

class CommentDetailView(APIView):
    """
    Handle GET /comments/{id}/, PUT /comments/{id}/, PATCH /comments/{id}/, DELETE /comments/{id}/
    """
    permission_classes = [IsAuthenticated, IsOwner]
    
    def get_object(self, pk, user):
        """Get comment object, ensuring user owns it"""
        comment = get_object_or_404(Comment, pk=pk, user=user)
        return comment
    
    def get(self, request, pk):
        """Retrieve a specific comment"""
        comment = self.get_object(pk, request.user)
        serializer = CommentSerializer(comment, context={'request': request})
        return Response(serializer.data)
    
    def put(self, request, pk):
        """Update a comment (full update)"""
        comment = self.get_object(pk, request.user)
        serializer = CommentSerializer(comment, data=request.data, context={'request': request})
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    def patch(self, request, pk):
        """Update a comment (partial update)"""
        comment = self.get_object(pk, request.user)
        serializer = CommentSerializer(comment, data=request.data, partial=True, context={'request': request})
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    def delete(self, request, pk):
        """Delete a comment: its author, or the owner of the post it is on
        (moderation of their own post)."""
        comment = get_object_or_404(
            Comment, Q(user=request.user) | Q(post__user=request.user), pk=pk,
        )
        comment.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

class CommentLikeView(APIView):
    """
    Handle POST /comments/{pk}/like/
    """
    permission_classes = [IsAuthenticated]
    
    def post(self, request, pk):
        """Like a comment"""
        comment = get_object_or_404(Comment, pk=pk)
        if is_blocked_between(request.user, comment.user_id):
            return Response({'error': 'Comment not found'}, status=status.HTTP_404_NOT_FOUND)
        reaction, created = CommentReaction.objects.get_or_create(comment=comment, user=request.user)
        if created:
            # Signal handles incrementing react_count
            return Response({'status': 'liked'}, status=200)
        return Response({'status': 'already liked'}, status=200)

class CommentUnlikeView(APIView):
    """
    Handle POST /comments/{pk}/unlike/
    """
    permission_classes = [IsAuthenticated]
    
    def post(self, request, pk):
        """Unlike a comment"""
        comment = get_object_or_404(Comment, pk=pk)
        deleted, _ = CommentReaction.objects.filter(comment=comment, user=request.user).delete()
        if deleted:
            # Signal handles decrementing react_count
            return Response({'status': 'unliked'}, status=200)
        return Response({'status': 'not liked'}, status=200)

class ReportListView(APIView):
    """
    Handle GET /reports/ and POST /reports/
    """
    def get_permissions(self):
        """Admin can list, authenticated users can create"""
        if self.request.method == 'GET':
            return [IsAdminUser()]
        return [IsAuthenticated()]
    
    def get(self, request):
        """List all reports (admin only)"""
        if request.user.is_staff:
            reports = Report.objects.all()
        else:
            reports = Report.objects.filter(user=request.user)
        serializer = ReportSerializer(reports, many=True, context={'request': request})
        return Response(serializer.data)
    
    def post(self, request):
        """Create a new report"""
        serializer = ReportSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            try:
                serializer.save()
            except IntegrityError:
                # Two identical reports sent at the same moment.
                return Response(
                    {'non_field_errors': ['You have already reported this post.']},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class PostFeedView(APIView):
    """
    Handle GET /posts/feed/ - Show user's and friends' posts
    """
    permission_classes = [IsAuthenticated]
    
    def get(self, request):
        """List posts from user and their friends"""
        
        # Get the current user's friends
        friends = Friendlist.objects.filter(user=request.user).values_list('friends', flat=True)
        
        # Get posts from the user and their friends
        posts_queryset = Post.objects.filter(
            Q(user=request.user) | Q(user__in=friends)
        ).filter(published_q()).exclude(
            user__in=blocked_user_ids(request.user)
        ).select_related('user', 'memorial').order_by('-created_at')  # Order by newest first
        
        # Pagination
        page_size = request.GET.get('page_size', 20)
        page_number = request.GET.get('page', 1)
        
        try:
            page_size = int(page_size)
            page_number = int(page_number)
        except ValueError:
            page_size = 20
            page_number = 1
        
        # Limit page size to prevent abuse
        if page_size > 100:
            page_size = 100
        page_size = max(page_size, 1)  # 0 or negative would crash Paginator
        
        paginator = Paginator(posts_queryset, page_size)
        
        try:
            posts_page = paginator.page(page_number)
        except (EmptyPage, PageNotAnInteger):
            posts_page = paginator.page(1)
        
        serializer = PostSerializer(posts_page.object_list, many=True, context={'request': request})
        
        return Response({
            'posts': serializer.data,
            'pagination': {
                'current_page': posts_page.number,
                'total_pages': paginator.num_pages,
                'total_posts': paginator.count,
                'has_next': posts_page.has_next(),
                'has_previous': posts_page.has_previous(),
                'page_size': page_size
            }
        })

class FriendsPostFeedView(APIView):
    """
    Handle GET /posts/friends/{friends_id}/ - Show posts from a specific friend
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, friends_id):
        """List all posts from a specific friend"""
        
        # Validate that the friend exists
        try:
            friend = User.objects.get(id=friends_id)
        except User.DoesNotExist:
            return Response(
                {'error': 'User not found'}, 
                status=status.HTTP_404_NOT_FOUND
            )
        
        # Check if the user is actually friends with this person
        is_friend = Friendlist.objects.filter(
            user=request.user, 
            friends=friend
        ).exists()
        
        if not is_friend:
            return Response(
                {'error': 'You are not friends with this user'}, 
                status=status.HTTP_403_FORBIDDEN
            )
        
        # Get all posts from this friend
        posts_queryset = Post.objects.filter(
            user=friend
        ).filter(published_q()).select_related('user', 'memorial').order_by('-created_at')
        
        # Pagination
        page_size = request.GET.get('page_size', 20)
        page_number = request.GET.get('page', 1)
        
        try:
            page_size = int(page_size)
            page_number = int(page_number)
        except ValueError:
            page_size = 20
            page_number = 1
        
        # Limit page size to prevent abuse
        if page_size > 100:
            page_size = 100
        page_size = max(page_size, 1)  # 0 or negative would crash Paginator
        
        paginator = Paginator(posts_queryset, page_size)
        
        try:
            posts_page = paginator.page(page_number)
        except (EmptyPage, PageNotAnInteger):
            posts_page = paginator.page(1)
        
        serializer = PostSerializer(posts_page.object_list, many=True, context={'request': request})
        
        return Response({
            'friend': {
                'id': friend.id,
                'username': friend.username,
                'name': friend.name,
                'profile_photo': request.build_absolute_uri(friend.profile_photo.url) if friend.profile_photo else None
            },
            'posts': serializer.data,
            'pagination': {
                'current_page': posts_page.number,
                'total_pages': paginator.num_pages,
                'total_posts': paginator.count,
                'has_next': posts_page.has_next(),
                'has_previous': posts_page.has_previous(),
                'page_size': page_size
            }
        })

    

class PostWebView(APIView):
    """GET /p/{token}/ - public page of a shared post (see post/sharing.py),
    with social-media preview tags. Unpublished or deleted posts: 404."""
    permission_classes = []
    authentication_classes = []

    def get(self, request, token):
        from django.template.response import TemplateResponse
        from subscriptions.access import is_video
        from .sharing import post_id_from_token
        post_id = post_id_from_token(token)
        post = (
            Post.objects.filter(pk=post_id).filter(published_q())
            .select_related('user', 'memorial').first()
            if post_id else None
        )
        if post is None:
            return TemplateResponse(
                request, 'memory/not_found.html',
                {'message': 'This post could not be found.'}, status=404,
            )
        media = [
            {'url': request.build_absolute_uri(m.file.url), 'is_video': is_video(m.file.name)}
            for m in post.media.all() if m.file
        ]
        image = next((m['url'] for m in media if not m['is_video']), None)
        memorial_url = None
        if post.memorial is not None and post.memorial.privacy == 'public':
            memorial_url = request.build_absolute_uri(f'/m/{post.memorial.share_token}/')
            if image is None and post.memorial.display_picture:
                image = request.build_absolute_uri(post.memorial.display_picture.url)
        return TemplateResponse(request, 'post/shared.html', {
            'post': post, 'media': media, 'image': image, 'memorial_url': memorial_url,
        })
