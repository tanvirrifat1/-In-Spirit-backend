from django.urls import path

from . import views

urlpatterns = [
    path('overview/', views.OverviewView.as_view()),
    path('me/', views.MeView.as_view()),
    path('me/password/', views.MyPasswordView.as_view()),
    path('users/', views.UserListView.as_view()),
    path('users/<int:pk>/', views.UserDetailView.as_view()),
    path('users/<int:pk>/<slug:action>/', views.UserActionView.as_view()),
    path('reports/', views.ReportListView.as_view()),
    path('reports/posts/<int:pk>/', views.PostReportActionView.as_view()),
    path('reports/users/<int:pk>/', views.UserReportActionView.as_view()),
    path('reviews/<int:pk>/', views.ReviewActionView.as_view()),
    path('payments/', views.PaymentsView.as_view()),
    path('orders/<int:pk>/', views.OrderActionView.as_view()),
    path('withdraws/<int:pk>/', views.WithdrawActionView.as_view()),
    path('content/', views.ContentView.as_view()),
    path('plans/<int:pk>/', views.PlanDetailView.as_view()),
    path('flowers/', views.FlowerListView.as_view()),
    path('flowers/<int:pk>/', views.FlowerDetailView.as_view()),
    path('pages/<slug:slug>/', views.PageDetailView.as_view()),
    path('feedback/<int:pk>/', views.FeedbackDetailView.as_view()),
    path('broadcast/', views.BroadcastView.as_view()),
    path('team/', views.TeamView.as_view()),
    path('team/<int:pk>/', views.TeamMemberView.as_view()),
]
