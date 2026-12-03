"""Data for the dashboard cards, proactive AI suggestions, and user voice preferences."""
from django.db.models import Count, Q
from django.utils import timezone

from ai_engine import planner
from ai_engine.date_utils import day_bounds
from ai_engine.response_generator import friendly_datetime
from apps.meetings.models import Meeting
from apps.reminders.models import Reminder
from apps.tasks.models import Task

from .models import AssistantPreference, Document, VoiceCommand


def build_summary(user):
    now = timezone.localtime()
    start, end = day_bounds(now)
    open_q = ~Q(status="completed")
    counts = Task.objects.filter(user=user).aggregate(
        pending=Count("id", filter=open_q),
        completed=Count("id", filter=Q(status="completed")),
        due_today=Count("id", filter=open_q & Q(due_date=now.date())),
        overdue=Count("id", filter=open_q & Q(due_date__lt=now.date())),
    )
    meetings = Meeting.objects.filter(user=user, meeting_datetime__gte=now)
    counts["meetings_today"] = Meeting.objects.filter(
        user=user, meeting_datetime__gte=start, meeting_datetime__lt=end
    ).count()
    pref, _ = AssistantPreference.objects.get_or_create(user=user)
    return {
        "counts": counts,
        "meetings": [
            {"id": m.pk, "title": m.title, "when": friendly_datetime(m.meeting_datetime, now), "location": m.location}
            for m in meetings[:5]
        ],
        "reminders": [
            {"id": r.pk, "title": r.title, "when": friendly_datetime(r.reminder_datetime, now)}
            for r in Reminder.objects.filter(user=user, is_completed=False)[:5]
        ],
        "activity": [
            {
                "command": c.recognized_command,
                "intent": c.detected_intent.replace("_", " ").title(),
                "response": c.assistant_response[:140],
                "when": friendly_datetime(c.created_at, now),
            }
            for c in VoiceCommand.objects.filter(user=user)[:6]
        ],
        "documents": [
            {
                "id": d.pk,
                "title": d.title,
                "when": friendly_datetime(d.created_at, now),
                "summarized": bool(d.summary),
            }
            for d in Document.objects.filter(user=user)[:5]
        ],
        "suggestions": planner.build_proactive_suggestions(user, now),
        "preferences": {
            "wake_word": pref.wake_word,
            "wake_enabled": pref.wake_enabled,
            "auto_language": pref.auto_language,
            "preferred_language": pref.preferred_language,
        },
    }
