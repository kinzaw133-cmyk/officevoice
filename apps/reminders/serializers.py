from django.utils import timezone
from rest_framework import serializers

from .models import Reminder


class ReminderSerializer(serializers.ModelSerializer):
    class Meta:
        model = Reminder
        fields = ["id", "title", "reminder_datetime", "is_completed", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate_reminder_datetime(self, value):
        if value <= timezone.now():
            raise serializers.ValidationError("Reminder time must be in the future.")
        return value
