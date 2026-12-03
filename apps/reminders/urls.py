from django.urls import path

from . import views

urlpatterns = [
    path("", views.ReminderListCreateView.as_view(), name="api-reminders"),
    path("due/", views.DueRemindersView.as_view(), name="api-reminders-due"),
]
