from django.urls import path

from .views import AppPageView

urlpatterns = [
    path('pages/<slug:slug>/', AppPageView.as_view(), name='app-page'),
]
