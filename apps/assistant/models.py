from django.conf import settings
from django.db import models


class VoiceCommand(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="voice_commands")
    recognized_command = models.CharField(max_length=500)
    original_command = models.CharField(max_length=500, blank=True)
    detected_intent = models.CharField(max_length=40)
    language = models.CharField(max_length=20, default="en-US")
    assistant_response = models.TextField()
    action_undo = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.detected_intent}: {self.recognized_command[:40]}"


def document_path(instance, filename):
    return f"documents/user_{instance.user_id}/{filename}"


class Document(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="documents")
    title = models.CharField(max_length=200)
    file = models.FileField(upload_to=document_path)
    text_content = models.TextField(blank=True)
    summary = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title


class UserMemory(models.Model):
    class Category(models.TextChoices):
        PREFERENCE = "preference", "Preference"
        ROUTINE = "routine", "Routine"
        FACT = "fact", "Fact"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ai_memories")
    key = models.CharField(max_length=80)
    value = models.TextField()
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.PREFERENCE)
    approved = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        unique_together = ("user", "key")

    def __str__(self):
        return f"{self.key}: {self.value[:40]}"


class EmailDraft(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="email_drafts")
    recipient = models.CharField(max_length=200, blank=True)
    subject = models.CharField(max_length=200)
    body = models.TextField()
    tone = models.CharField(max_length=40, default="professional")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.subject


class VoiceWorkflow(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="voice_workflows")
    name = models.CharField(max_length=160)
    trigger_phrase = models.CharField(max_length=200)
    steps = models.JSONField(default=list)
    is_active = models.BooleanField(default=True)
    run_count = models.PositiveIntegerField(default=0)
    last_run_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.name


class AssistantPreference(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="voice_preferences")
    wake_word = models.CharField(max_length=60, default="hey office")
    wake_enabled = models.BooleanField(default=False)
    auto_language = models.BooleanField(default=True)
    preferred_language = models.CharField(max_length=20, default="en-US")
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user.username} prefs ({self.wake_word})"
