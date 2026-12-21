# urls.py
from django.urls import path
from .family_tree import (
    FamilyMemberDetailView,
    FamilyMemberListView,
    FamilyRelationDetailView,
    FamilyRelationListView,
    FamilyTreeView,
)
from .views import (
    PersonListView,
    PersonDetailView,
    PersonMemoryListView,
    MemoryListView, 
    MemoryDetailView,
    MemoryPublicView,
    MemoryWebView,
    MemoryImageDeleteView,
    MemoryImageListView, 
    MemoryImageDetailView,
    PersonSharedView,
    PersonManagersView,
    PersonManagerDetailView,
)

urlpatterns = [
    # Person endpoints
    path('persons/', PersonListView.as_view(), name='person-list'),
    path('persons/<int:pk>/', PersonDetailView.as_view(), name='person-detail'),
    path('persons/shared/<uuid:token>/', PersonSharedView.as_view(), name='person-shared'),
    path('persons/<int:pk>/managers/', PersonManagersView.as_view(), name='person-managers'),
    path('persons/<int:pk>/managers/<int:user_id>/', PersonManagerDetailView.as_view(), name='person-manager-detail'),
    
    # Person-specific memory endpoints
    path('persons/<int:person_id>/memories/', PersonMemoryListView.as_view(), name='person-memory-list'),
    
    # Memory endpoints (general)
    path('memories/', MemoryListView.as_view(), name='memory-list'),
    path('memories/<int:pk>/', MemoryDetailView.as_view(), name='memory-detail'),
    path('memories/public/<int:pk>/', MemoryPublicView.as_view(), name='memory-public'),
    path('memories/web/<int:pk>/', MemoryWebView.as_view(), name='memory-web'),
    path('memories/<int:pk>/images/<str:image_pk>/', MemoryImageDeleteView.as_view(), name='memory-image-delete'),
    
    # Memory Image endpoints
    path('memory-images/', MemoryImageListView.as_view(), name='memoryimage-list'),
    path('memory-images/<int:pk>/', MemoryImageDetailView.as_view(), name='memoryimage-detail'),

    # Family tree (people and parent/spouse links)
    path('family-tree/', FamilyTreeView.as_view(), name='family-tree'),
    path('family-tree/members/', FamilyMemberListView.as_view(), name='family-member-list'),
    path('family-tree/members/<int:pk>/', FamilyMemberDetailView.as_view(), name='family-member-detail'),
    path('family-tree/relations/', FamilyRelationListView.as_view(), name='family-relation-list'),
    path('family-tree/relations/<int:pk>/', FamilyRelationDetailView.as_view(), name='family-relation-detail'),
]
