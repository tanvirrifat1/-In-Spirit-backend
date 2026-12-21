from django.urls import path
from .views import (
    PostListView,
    PostFeedView,
    FriendsPostFeedView,
    PostDetailView, 
    PostLikeView,
    PostUnlikeView,
    ScheduledPostListView,
    ScheduledPostDetailView,
    CommentListView,
    CommentDetailView,
    CommentLikeView,
    CommentUnlikeView,
    ReportListView,
    UserPostListView,
)

urlpatterns = [
    # Post endpoints
    path('posts/', PostListView.as_view(), name='post-list'),
    path('posts/<int:pk>/', PostDetailView.as_view(), name='post-detail'),
    path('posts/<int:pk>/like/', PostLikeView.as_view(), name='post-like'),
    path('posts/<int:pk>/unlike/', PostUnlikeView.as_view(), name='post-unlike'),
    path('posts/feed/', PostFeedView.as_view(), name='post-feed'),
    path('posts/friends/<int:friends_id>/', FriendsPostFeedView.as_view(), name='friends-post-feed'),
    path('posts/profile/<int:pk>/', UserPostListView.as_view(), name='a-users-posts'),

    # Scheduled Post endpoints
    path('scheduled-posts/', ScheduledPostListView.as_view(), name='scheduledpost-list'),
    path('scheduled-posts/<int:pk>/', ScheduledPostDetailView.as_view(), name='scheduledpost-detail'),
    
    # Comment endpoints
    path('comments_on_post/<int:pk>/', CommentListView.as_view(), name='comment-list'),
    path('comments/<int:pk>/', CommentDetailView.as_view(), name='comment-detail'),
    path('comments/<int:pk>/like/', CommentLikeView.as_view(), name='comment-like'),
    path('comments/<int:pk>/unlike/', CommentUnlikeView.as_view(), name='comment-unlike'),

    # Report endpoints
    path('reports/', ReportListView.as_view(), name='report-list'),
]
