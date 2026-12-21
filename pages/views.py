from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import AppPage


class AppPageSerializer(serializers.ModelSerializer):
    class Meta:
        model = AppPage
        fields = ('slug', 'title', 'body', 'updated_at')


class AppPageView(APIView):
    """
    Handle GET /api/pages/{slug}/ (slug: about | privacy | terms)
    - the text of an app page; public, so it can be read before signing in.
    """
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, slug):
        page = get_object_or_404(AppPage, slug=slug)
        return Response(AppPageSerializer(page).data)
