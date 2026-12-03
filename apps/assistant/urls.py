from django.urls import path

from . import views

urlpatterns = [
    path("voice/", views.VoiceCommandView.as_view(), name="api-voice"),
    path("enhance/", views.VoiceEnhanceView.as_view(), name="api-enhance"),
    path("summary/", views.SummaryView.as_view(), name="api-summary"),
    path("documents/", views.DocumentListCreateView.as_view(), name="api-documents"),
    path("memory/", views.MemoryListCreateView.as_view(), name="api-memory"),
    path("memory/<int:pk>/", views.MemoryDetailView.as_view(), name="api-memory-detail"),
    path("drafts/", views.EmailDraftListCreateView.as_view(), name="api-drafts"),
    path("drafts/<int:pk>/", views.EmailDraftDetailView.as_view(), name="api-draft-detail"),
    path("workflows/", views.WorkflowListCreateView.as_view(), name="api-workflows"),
    path("workflows/<int:pk>/", views.WorkflowDetailView.as_view(), name="api-workflow-detail"),
    path("workflows/<int:pk>/run/", views.WorkflowRunView.as_view(), name="api-workflow-run"),
    path("preferences/", views.PreferenceView.as_view(), name="api-preferences"),
    path("insights/", views.InsightsView.as_view(), name="api-insights"),
    path("undo/", views.UndoCommandView.as_view(), name="api-undo"),
]
