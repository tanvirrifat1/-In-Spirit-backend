"""
URL configuration for inspirit project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static


from rest_framework import permissions
from drf_yasg.views import get_schema_view
from drf_yasg import openapi
import rest_framework_simplejwt

schema_view = get_schema_view(
    openapi.Info(
        title="Inspirit API",
        default_version='v1',
        description="API documentation for the Inspirit project",
        terms_of_service="https://www.example.com/terms/",
        contact=openapi.Contact(email="support@example.com"),
        license=openapi.License(name="MIT License"),
    ),
    public=True,
    permission_classes=(permissions.AllowAny,),
    authentication_classes=(rest_framework_simplejwt.authentication.JWTAuthentication,),
)



from memory.views import PersonWebView
from post.views import PostWebView

urlpatterns = [
    path('admin/', admin.site.urls),
    # Public memorial page opened from its QR code
    path('m/<uuid:token>/', PersonWebView.as_view(), name='memorial-web'),
    # Public page of a shared post
    path('p/<str:token>/', PostWebView.as_view(), name='post-web'),
    path('api/users/', include('users.urls')),
    path('api/', include('memory.urls')),
    path('api/', include('condolence.urls')),
    path('api/', include('event.urls')),
    path('api/', include('chat.urls')),
    path('api/', include('notifications.urls')),
    path('api/', include('post.urls')),
    path('api/', include('subscriptions.urls')),
    path('api/', include('tribute.urls')),
    path('api/', include('pages.urls')),
    path('api/admin/', include('adminpanel.urls')),

    # Swagger and Redoc endpoints
    path('swagger/', schema_view.with_ui('swagger', cache_timeout=0), name='schema-swagger-ui'),
    path('redoc/', schema_view.with_ui('redoc', cache_timeout=0), name='schema-redoc'),
    path('swagger.json', schema_view.without_ui(cache_timeout=0), name='schema-json'),
]

from django.views.static import serve
from django.urls import re_path

# Serve media files in development and provide fallback in production
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
else:
    urlpatterns += [
        re_path(r'^media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT}),
    ]
