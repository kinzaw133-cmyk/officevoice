from django.db.models import Q
from rest_framework import generics

from .models import Note
from .serializers import NoteSerializer


class NoteListCreateView(generics.ListCreateAPIView):
    serializer_class = NoteSerializer

    def get_queryset(self):
        qs = Note.objects.filter(user=self.request.user)
        q = self.request.query_params.get("q", "").strip()[:100]
        return qs.filter(Q(title__icontains=q) | Q(content__icontains=q)) if q else qs

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)
