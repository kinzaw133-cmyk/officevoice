from django.conf import settings
from django.db import models


class Reminder(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reminders")
    title = models.CharField(max_length=200)
    reminder_datetime = models.DateTimeField()
    is_completed = models.BooleanField(default=False)
    notified = models.BooleanField(default=False)  # spoken/notified in the browser already
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["reminder_datetime"]
        indexes = [models.Index(fields=["user", "is_completed", "reminder_datetime"])]

    def __str__(self):
        return self.title
