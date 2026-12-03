from django.contrib import admin

from .models import Document, VoiceCommand

admin.site.register(VoiceCommand)
admin.site.register(Document)
