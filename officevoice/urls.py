"""Root URL configuration for OfficeVoice."""
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/assistant/", include("apps.assistant.urls")),
    path("api/tasks/", include("apps.tasks.urls")),
    path("api/notes/", include("apps.notes.urls")),
    path("api/reminders/", include("apps.reminders.urls")),
    path("api/meetings/", include("apps.meetings.urls")),
    path("", include("apps.accounts.urls")),
]
