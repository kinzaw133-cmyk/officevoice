from rest_framework import serializers

from .models import AssistantPreference, Document, EmailDraft, UserMemory, VoiceWorkflow


class VoiceRequestSerializer(serializers.Serializer):
    command = serializers.CharField(max_length=500, trim_whitespace=True)
    language = serializers.RegexField(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})?$", required=False, default="en-US")
    enhance = serializers.BooleanField(required=False, default=True)
    alternatives = serializers.ListField(
        child=serializers.CharField(max_length=500, trim_whitespace=True),
        max_length=5,
        required=False,
        default=list,
    )
    confidence = serializers.FloatField(required=False, min_value=0.0, max_value=1.0, default=1.0)


class DocumentSerializer(serializers.ModelSerializer):
    summarized = serializers.SerializerMethodField()

    class Meta:
        model = Document
        fields = ["id", "title", "created_at", "summarized"]

    def get_summarized(self, obj):
        return bool(obj.summary)


class UserMemorySerializer(serializers.ModelSerializer):
    class Meta:
        model = UserMemory
        fields = ["id", "key", "value", "category", "approved", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class EmailDraftSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmailDraft
        fields = ["id", "recipient", "subject", "body", "tone", "created_at"]
        read_only_fields = ["id", "created_at"]


class VoiceWorkflowSerializer(serializers.ModelSerializer):
    class Meta:
        model = VoiceWorkflow
        fields = ["id", "name", "trigger_phrase", "steps", "is_active", "run_count", "last_run_at", "created_at"]
        read_only_fields = ["id", "run_count", "last_run_at", "created_at"]


class AssistantPreferenceSerializer(serializers.ModelSerializer):
    class Meta:
        model = AssistantPreference
        fields = ["wake_word", "wake_enabled", "auto_language", "preferred_language", "updated_at"]
        read_only_fields = ["updated_at"]
