from django.urls import path

from .views import MeetingListCreateView

urlpatterns = [path("", MeetingListCreateView.as_view(), name="api-meetings")]
