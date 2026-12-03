from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.assistant.models import VoiceCommand
from apps.assistant.services import build_summary
from apps.meetings.models import Meeting
from apps.notes.models import Note
from apps.reminders.models import Reminder
from apps.tasks.models import Task

from .forms import RegisterForm
from .serializers import UserSerializer


def register(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        login(request, form.save())
        return redirect("dashboard")
    return render(request, "register.html", {"form": form})


@login_required
@ensure_csrf_cookie
def dashboard(request):
    return render(request, "dashboard.html", {"summary": build_summary(request.user)})


SECTIONS = {
    "tasks": (Task, "Tasks", "Say “Create a task to finish the report tomorrow.”"),
    "notes": (Note, "Notes", "Say “Save a note saying buy printer paper.”"),
    "reminders": (Reminder, "Reminders", "Say “Remind me tomorrow at 10 AM to call the client.”"),
    "meetings": (Meeting, "Meetings", "Say “Schedule a meeting with Sara on Friday at 2 PM.”"),
}


@login_required
def section(request, name):
    model, title, hint = SECTIONS[name]
    return render(request, "section.html", {"section": name, "title": title, "hint": hint,
                                            "items": model.objects.filter(user=request.user)[:200]})


@login_required
def settings_page(request):
    return render(request, "settings.html", {
        "history": VoiceCommand.objects.filter(user=request.user)[:25]})


class MeView(APIView):
    def get(self, request):
        return Response(UserSerializer(request.user).data)
