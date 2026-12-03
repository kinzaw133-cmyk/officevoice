from django.contrib import admin

from .models import AssistantPreference, Document, EmailDraft, UserMemory, VoiceCommand, VoiceWorkflow

admin.site.register(VoiceCommand)
admin.site.register(Document)
admin.site.register(UserMemory)
admin.site.register(EmailDraft)
admin.site.register(VoiceWorkflow)
admin.site.register(AssistantPreference)
