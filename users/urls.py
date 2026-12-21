from django.urls import include, path
from .views import (
    RegisterView, VerifyOTPView, ResendOTPView, LoginView,
    UpdateUserView, DeleteUserView, LogoutView,
    PasswordResetRequestView, PasswordResetView,
    FriendRequestListCreateView, FriendRequestDetailView, FriendRequestAcceptView, FriendRequestRejectView,
    FriendListView, BlockedUserListView, BlockedUserDetailView, PasswordResetConfirmView,
    UserProfileView, UserFriendDetailView, AllUserProfiles, FriendRemoveView,
    SafeTokenRefreshView, PublicUserProfileView, UserFriendsListView,
    ReportUserView, FeedbackView, ChangePasswordView, GoogleLoginView, AppleLoginView,
    AdminMeView,
)

urlpatterns = [
    # Authentication URLs
    path('register/', RegisterView.as_view(), name='register'),
    path('verify-otp/', VerifyOTPView.as_view(), name='verify-otp'),
    path('resend-otp/', ResendOTPView.as_view(), name='resend-otp'),
    path('login/', LoginView.as_view(), name='login'),
    path('update/', UpdateUserView.as_view(), name='update-user'),
    path('delete/', DeleteUserView.as_view(), name='delete-user'),
    path('logout/', LogoutView.as_view(), name='logout'),
    path('password/reset/request/', PasswordResetRequestView.as_view(), name='password-reset-request'),
    path('password/reset/confirm/', PasswordResetConfirmView.as_view(), name='password-reset-confirm'),
    path('password/reset/', PasswordResetView.as_view(), name='password-reset'),
    path('password/change/', ChangePasswordView.as_view(), name='password-change'),  
    path('token/refresh/', SafeTokenRefreshView.as_view(), name='token-refresh'),
    path('report/', ReportUserView.as_view(), name='report-user'),
    path('feedback/', FeedbackView.as_view(), name='feedback'),
    path('admin/me/', AdminMeView.as_view(), name='admin-me'),

    # User Profile URLs and friend's profile urls
    path('profile/', UserProfileView.as_view(), name='user-profile'),
    path('profile/friends/<int:pk>/', UserFriendDetailView.as_view(), name='user-friend-detail'),
    path('all-profiles/', AllUserProfiles.as_view(), name='all-profiles'),

    # Social Media Authentication URLs
    path('google/login/', GoogleLoginView.as_view(), name='google-login'),
    path('apple/login/', AppleLoginView.as_view(), name='apple-login'),

    # Friend Request URLs
    path('friend-requests/', FriendRequestListCreateView.as_view(), name='friend-request-list-create'),
    path('friend-requests/<int:pk>/', FriendRequestDetailView.as_view(), name='friend-request-detail'),
    path('friend-requests/<int:pk>/accept/', FriendRequestAcceptView.as_view(), name='friend-request-accept'),
    path('friend-requests/<int:pk>/reject/', FriendRequestRejectView.as_view(), name='friend-request-reject'),
    path('friends/<int:pk>/remove/', FriendRemoveView.as_view(), name='friend-remove'),

    # Friend List URLs
    path('friends/', FriendListView.as_view(), name='friend-list'),
    
    # Blocked User URLs
    path('blocks/', BlockedUserListView.as_view(), name='blocked-user-list'),
    path('blocks/<int:pk>/', BlockedUserDetailView.as_view(), name='blocked-user-detail'),

    # Another user's public profile and their friends
    path('<int:pk>/', PublicUserProfileView.as_view(), name='public-user-profile'),
    path('<int:pk>/friends/', UserFriendsListView.as_view(), name='user-friends'),
]
