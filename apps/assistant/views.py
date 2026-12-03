import logging

from django.conf import settings
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from ai_engine import planner
from ai_engine.command_processor import _execute_workflow, process_command, undo_command
from ai_engine.voice_enhancer import enhance_transcript

from .documents import validate_and_extract
from .models import AssistantPreference, Document, EmailDraft, UserMemory, VoiceCommand, VoiceWorkflow
from .serializers import (
    AssistantPreferenceSerializer,
    DocumentSerializer,
    EmailDraftSerializer,
    UserMemorySerializer,
    VoiceRequestSerializer,
    VoiceWorkflowSerializer,
)
from .services import build_summary

log = logging.getLogger(__name__)


class VoiceCommandView(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "voice"

    def post(self, request):
        ser = VoiceRequestSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        text = ser.validated_data["command"]
        lang = ser.validated_data["language"]
        enhance = ser.validated_data["enhance"]
        alternatives = ser.validated_data["alternatives"]
        try:
            result = process_command(
                request.user,
                text,
                request.session,
                lang,
                enhance=enhance,
                alternatives=alternatives,
            )
        except Exception:  # never leak internals into speech
            log.exception("Voice command failed")
            result = {
                "success": False, "intent": "ERROR", "speak": True, "refresh": False,
                "needs_confirmation": False, "awaiting_reply": False, "navigate_to": None,
                "original_command": text, "enhanced_command": text,
                "enhancement_applied": False, "enhancement_notes": [], "enhancer_mode": "off",
                "detected_language": lang, "response_language": lang,
                "response": "Sorry, something went wrong while handling that command.",
            }
        undo_data = result.pop("_undo", None) or {}
        stored_command = result.get("enhanced_command") or text
        VoiceCommand.objects.create(
            user=request.user,
            recognized_command=stored_command[:500],
            original_command=(result.get("original_command") or "")[:500],
            detected_intent=result["intent"],
            language=result.get("detected_language") or lang,
            assistant_response=result["response"],
            action_undo=undo_data,
        )
        return Response(result)


class VoiceEnhanceView(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "voice"

    def post(self, request):
        ser = VoiceRequestSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        return Response(enhance_transcript(
            ser.validated_data["command"],
            language=ser.validated_data["language"],
            alternatives=ser.validated_data["alternatives"],
            use_enhancer=ser.validated_data["enhance"],
        ))


class SummaryView(APIView):
    def get(self, request):
        return Response(build_summary(request.user))


class DocumentListCreateView(generics.ListCreateAPIView):
    serializer_class = DocumentSerializer
    parser_classes = [MultiPartParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "upload"

    def get_queryset(self):
        return Document.objects.filter(user=self.request.user)

    def create(self, request, *args, **kwargs):
        upload = request.FILES.get("file")
        if not upload:
            return Response({"file": ["Choose a file to upload."]}, status=status.HTTP_400_BAD_REQUEST)
        if self.get_queryset().count() >= settings.DOCUMENT_MAX_PER_USER:
            return Response({"detail": "Document limit reached."}, status=status.HTTP_400_BAD_REQUEST)
        text = validate_and_extract(upload)
        doc = Document(user=request.user, title=upload.name.rsplit(".", 1)[0][:200], text_content=text)
        doc.file = upload
        doc.save()
        return Response(DocumentSerializer(doc).data, status=status.HTTP_201_CREATED)


class MemoryListCreateView(generics.ListCreateAPIView):
    serializer_class = UserMemorySerializer

    def get_queryset(self):
        return UserMemory.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)


class MemoryDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = UserMemorySerializer
    http_method_names = ["get", "patch", "delete", "head", "options"]

    def get_queryset(self):
        return UserMemory.objects.filter(user=self.request.user)


class EmailDraftListCreateView(generics.ListCreateAPIView):
    serializer_class = EmailDraftSerializer

    def get_queryset(self):
        return EmailDraft.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)


class EmailDraftDetailView(generics.RetrieveDestroyAPIView):
    serializer_class = EmailDraftSerializer

    def get_queryset(self):
        return EmailDraft.objects.filter(user=self.request.user)


class WorkflowListCreateView(generics.ListCreateAPIView):
    serializer_class = VoiceWorkflowSerializer

    def get_queryset(self):
        return VoiceWorkflow.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)


class WorkflowDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = VoiceWorkflowSerializer
    http_method_names = ["get", "patch", "delete", "head", "options"]

    def get_queryset(self):
        return VoiceWorkflow.objects.filter(user=self.request.user)


class WorkflowRunView(APIView):
    def post(self, request, pk):
        wf = VoiceWorkflow.objects.filter(user=request.user, pk=pk).first()
        if not wf:
            return Response({"detail": "Workflow not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(_execute_workflow(request.user, wf, request.session, timezone.localtime(), "en-US"))


class PreferenceView(APIView):
    def get(self, request):
        pref, _ = AssistantPreference.objects.get_or_create(user=request.user)
        return Response(AssistantPreferenceSerializer(pref).data)

    def patch(self, request):
        pref, _ = AssistantPreference.objects.get_or_create(user=request.user)
        ser = AssistantPreferenceSerializer(pref, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
        return Response(ser.data)


class InsightsView(APIView):
    def get(self, request):
        now = timezone.localtime()
        return Response({
            "planner": planner.build_daily_plan(request.user, now),
            "suggestions": planner.build_proactive_suggestions(request.user, now),
            "productivity": planner.build_productivity_report(request.user, now),
        })


class UndoCommandView(APIView):
    def post(self, request):
        return Response(undo_command(request.user, {}, timezone.localtime(), request.session))
