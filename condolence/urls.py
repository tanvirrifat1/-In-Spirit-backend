# urls.py
from django.urls import path
from .views import CondolenceListView, CondolenceDetailView, CondolencePersonView

urlpatterns = [
    path('condolences/', CondolenceListView.as_view(), name='condolence-list'),
    path('condolences/<int:pk>/', CondolenceDetailView.as_view(), name='condolence-detail'),
    path('person/<int:person_id>/condolences/', CondolencePersonView.as_view(), name='condolence-person'),
]
