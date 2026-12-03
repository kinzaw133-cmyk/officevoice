from rest_framework import serializers

from .models import Meeting


class MeetingSerializer(serializers.ModelSerializer):
    class Meta:
        model = Meeting
        fields = ["id", "title", "description", "meeting_datetime", "location", "notes", "summary", "action_items", "created_at"]
        read_only_fields = ["id", "created_at"]
