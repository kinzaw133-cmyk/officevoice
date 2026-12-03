from rest_framework import serializers

from .models import Meeting


class MeetingSerializer(serializers.ModelSerializer):
    class Meta:
        model = Meeting
        fields = ["id", "title", "description", "meeting_datetime", "location", "created_at"]
        read_only_fields = ["id", "created_at"]
