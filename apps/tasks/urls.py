from django.urls import path

from . import views

urlpatterns = [
    path("", views.TaskListCreateView.as_view(), name="api-tasks"),
    path("<int:pk>/", views.TaskDetailView.as_view(), name="api-task-detail"),
]
