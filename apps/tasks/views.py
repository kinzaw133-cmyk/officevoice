from rest_framework import generics

from .models import Task
from .serializers import TaskSerializer


class TaskListCreateView(generics.ListCreateAPIView):
    serializer_class = TaskSerializer

    def get_queryset(self):
        qs = Task.objects.filter(user=self.request.user)
        status = self.request.query_params.get("status")
        if status in Task.Status.values:
            qs = qs.filter(status=status)
        q = self.request.query_params.get("q", "").strip()[:100]
        return qs.filter(title__icontains=q) if q else qs

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)


class TaskDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = TaskSerializer
    http_method_names = ["get", "patch", "delete", "head", "options"]

    def get_queryset(self):  # other users' tasks -> 404
        return Task.objects.filter(user=self.request.user)
