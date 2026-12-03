from django.urls import path

from . import views

urlpatterns = [
    path("voice/", views.VoiceCommandView.as_view(), name="api-voice"),
    path("enhance/", views.VoiceEnhanceView.as_view(), name="api-enhance"),
    path("summary/", views.SummaryView.as_view(), name="api-summary"),
    path("documents/", views.DocumentListCreateView.as_view(), name="api-documents"),
]
