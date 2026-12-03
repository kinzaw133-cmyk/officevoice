import logging

from django.conf import settings
from rest_framework import generics, status
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from ai_engine.command_processor import process_command
from ai_engine.voice_enhancer import enhance_transcript

from .documents import validate_and_extract
from .models import Document, VoiceCommand
from .serializers import DocumentSerializer, VoiceRequestSerializer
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
            result = {"success": False, "intent": "ERROR", "speak": True, "refresh": False,
                      "needs_confirmation": False, "awaiting_reply": False,
                      "original_command": text, "enhanced_command": text,
                      "enhancement_applied": False, "enhancement_notes": [], "enhancer_mode": "off",
                      "response": "Sorry, something went wrong while handling that command."}
        stored_command = result.get("enhanced_command") or text
        VoiceCommand.objects.create(user=request.user, recognized_command=stored_command[:500],
                                    detected_intent=result["intent"], assistant_response=result["response"])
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
