"""Populate realistic demo tasks, notes, reminders, meetings, voice history, and a sample document."""
from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.assistant.models import Document, EmailDraft, UserMemory, VoiceCommand, VoiceWorkflow
from apps.meetings.models import Meeting
from apps.notes.models import Note
from apps.reminders.models import Reminder
from apps.tasks.models import Task

SAMPLE_DOC_TITLE = "Q4_Office_Operations_Brief"
SAMPLE_DOC_TEXT = (
    "OfficeVoice Q4 Operations Brief\n"
    "1. Budget & Vendors: Finalize Q4 cloud infrastructure allocation and confirm annual renewal with Northstar.\n"
    "2. Product Milestones: API freeze by Thursday; QA verification and release notes ready Friday morning.\n"
    "3. Office Operations: Restock A4 printer paper (5 reams), black HP toner, and conference room markers.\n"
    "4. Client Onboarding: Kickoff call scheduled with Northstar; share SLA brief and onboarding checklist.\n"
)
SAMPLE_DOC_SUMMARY = (
    "The Q4 Operations Brief covers four priorities: finalizing the Q4 cloud budget and Northstar renewal, "
    "freezing API endpoints by Thursday ahead of Friday QA checks, restocking office printer supplies, "
    "and completing the Northstar client onboarding kickoff."
)


def _today_slot(now, hours_ahead, fallback_hour, fallback_minute=0):
    """Return an upcoming datetime today when possible, clamping cleanly before midnight."""
    candidate = (now + timedelta(hours=hours_ahead)).replace(second=0, microsecond=0)
    end_cap = now.replace(hour=23, minute=45, second=0, microsecond=0)
    if candidate.date() == now.date() and candidate <= end_cap:
        return candidate
    if now < end_cap:
        return end_cap
    return datetime.combine(now.date() + timedelta(days=1), time(fallback_hour, fallback_minute), tzinfo=now.tzinfo)


def seed_user_demo(user, reset=False):
    """Seed sample data for `user`; skips categories that already have items unless `reset=True`."""
    if reset:
        Task.objects.filter(user=user).delete()
        Note.objects.filter(user=user).delete()
        Reminder.objects.filter(user=user).delete()
        Meeting.objects.filter(user=user).delete()
        VoiceCommand.objects.filter(user=user).delete()
        UserMemory.objects.filter(user=user).delete()
        EmailDraft.objects.filter(user=user).delete()
        VoiceWorkflow.objects.filter(user=user).delete()
        for doc in Document.objects.filter(user=user):
            if doc.file:
                doc.file.delete(save=False)
            doc.delete()

    now = timezone.localtime()
    today = now.date()
    tz = now.tzinfo
    created = {
        "tasks": 0, "notes": 0, "reminders": 0, "meetings": 0, "commands": 0,
        "documents": 0, "memories": 0, "drafts": 0, "workflows": 0,
    }

    if not Task.objects.filter(user=user).exists():
        tasks = [
            Task(
                user=user,
                title="Finalize Q4 budget proposal",
                description="Review department allocations and prepare summary slides for leadership.",
                due_date=today,
                status=Task.Status.PENDING,
                priority=Task.Priority.HIGH,
            ),
            Task(
                user=user,
                title="Review client onboarding deck",
                description="Update rollout milestones and SLA expectations for Northstar.",
                due_date=today,
                status=Task.Status.IN_PROGRESS,
                priority=Task.Priority.HIGH,
            ),
            Task(
                user=user,
                title="Order office printer paper and toner",
                description="5 reams of A4 paper and one black HP toner cartridge.",
                due_date=today + timedelta(days=1),
                status=Task.Status.PENDING,
            ),
            Task(
                user=user,
                title="Prepare sprint demo agenda",
                description="Collect talking points from backend and frontend leads.",
                due_date=today + timedelta(days=3),
                status=Task.Status.PENDING,
            ),
            Task(
                user=user,
                title="Submit weekly timesheet",
                description="Logged engineering and client sync hours.",
                due_date=today - timedelta(days=1),
                status=Task.Status.COMPLETED,
            ),
            Task(
                user=user,
                title="Send invoice follow-up to Acme Corp",
                description="Confirmed payment receipt with finance.",
                due_date=today - timedelta(days=2),
                status=Task.Status.COMPLETED,
            ),
        ]
        for task in tasks:
            task.save()
        created["tasks"] = len(tasks)

    if not Meeting.objects.filter(user=user).exists():
        meetings = [
            Meeting(
                user=user,
                title="Product Sync with Engineering",
                description="API freeze review and QA readiness check.",
                meeting_datetime=_today_slot(now, 1, 10, 0),
                location="Conference Room A",
                notes="Reviewed Q4 API freeze schedule. Engineering needs to finalize auth endpoints by Thursday and share test coverage metrics with QA.",
                summary="Reviewed the Q4 API freeze schedule and aligned on Thursday endpoint completion with QA handoff.",
                action_items=["Finalize auth endpoints by Thursday", "Share test coverage metrics with QA"],
            ),
            Meeting(
                user=user,
                title="Client Check-in: Northstar",
                description="Walk through onboarding checklist and milestone dates.",
                meeting_datetime=_today_slot(now, 3, 14, 30),
                location="Google Meet",
            ),
            Meeting(
                user=user,
                title="Q4 Planning Review",
                description="Budget sign-off and hiring roadmap.",
                meeting_datetime=datetime.combine(today + timedelta(days=1), time(11, 0), tzinfo=tz),
                location="Boardroom",
            ),
            Meeting(
                user=user,
                title="Design Critique with Sara",
                description="Review dashboard voice enhancer layout.",
                meeting_datetime=datetime.combine(today + timedelta(days=2), time(15, 0), tzinfo=tz),
                location="Studio 2",
            ),
        ]
        Meeting.objects.bulk_create(meetings)
        created["meetings"] = len(meetings)

    if not Reminder.objects.filter(user=user).exists():
        reminders = [
            Reminder(
                user=user,
                title="Call Sarah about contract renewal",
                reminder_datetime=_today_slot(now, 2, 11, 30),
                is_completed=False,
                notified=False,
            ),
            Reminder(
                user=user,
                title="Join weekly team standup",
                reminder_datetime=datetime.combine(today + timedelta(days=1), time(9, 30), tzinfo=tz),
                is_completed=False,
                notified=False,
            ),
            Reminder(
                user=user,
                title="Approve vendor reimbursement",
                reminder_datetime=datetime.combine(today + timedelta(days=2), time(14, 0), tzinfo=tz),
                is_completed=False,
                notified=False,
            ),
            Reminder(
                user=user,
                title="Send morning briefing email",
                reminder_datetime=datetime.combine(today - timedelta(days=1), time(9, 0), tzinfo=tz),
                is_completed=True,
                notified=True,
            ),
        ]
        Reminder.objects.bulk_create(reminders)
        created["reminders"] = len(reminders)

    if not Note.objects.filter(user=user).exists():
        notes = [
            Note(
                user=user,
                title="Q4 Budget Priorities",
                content="Focus on cloud cost optimization, AI tooling allocation, and Q1 hiring projections.",
            ),
            Note(
                user=user,
                title="Client Onboarding Checklist",
                content="Confirm kickoff call, share workspace invite, upload SLA brief, and assign project lead.",
            ),
            Note(
                user=user,
                title="Printer & Office Supplies",
                content="Order 5 reams of A4 printer paper, black HP toner cartridge, and whiteboard markers.",
            ),
            Note(
                user=user,
                title="Team Standup Takeaways",
                content="Backend API endpoints freeze Thursday; QA smoke tests scheduled Friday morning.",
            ),
        ]
        Note.objects.bulk_create(notes)
        created["notes"] = len(notes)

    if not VoiceCommand.objects.filter(user=user).exists():
        commands = [
            VoiceCommand(
                user=user,
                recognized_command="Create a task to finalize Q4 budget proposal today",
                detected_intent="CREATE_TASK",
                assistant_response='Your task "Finalize Q4 budget proposal" has been created for today.',
            ),
            VoiceCommand(
                user=user,
                recognized_command="Schedule a meeting Product Sync with Engineering in Conference Room A",
                detected_intent="CREATE_MEETING",
                assistant_response='Scheduled "Product Sync with Engineering" for today.',
            ),
            VoiceCommand(
                user=user,
                recognized_command="Save a note saying order 5 reams of A4 printer paper and toner",
                detected_intent="CREATE_NOTE",
                assistant_response='Your note "Printer & Office Supplies" has been saved.',
            ),
            VoiceCommand(
                user=user,
                recognized_command="Remind me tomorrow at 9:30 AM to join weekly team standup",
                detected_intent="CREATE_REMINDER",
                assistant_response='Reminder set: "Join weekly team standup", tomorrow at 9:30 AM.',
            ),
            VoiceCommand(
                user=user,
                recognized_command="Give me my daily briefing",
                detected_intent="DAILY_BRIEFING",
                assistant_response="You have 2 tasks due today, 4 pending in total, and 2 meetings scheduled today.",
            ),
        ]
        VoiceCommand.objects.bulk_create(commands)
        created["commands"] = len(commands)

    if not Document.objects.filter(user=user).exists():
        doc = Document(
            user=user,
            title=SAMPLE_DOC_TITLE,
            text_content=SAMPLE_DOC_TEXT,
            summary=SAMPLE_DOC_SUMMARY,
        )
        doc.file.save(f"{SAMPLE_DOC_TITLE}.txt", ContentFile(SAMPLE_DOC_TEXT.encode("utf-8")), save=False)
        doc.save()
        created["documents"] = 1

    if not UserMemory.objects.filter(user=user).exists():
        memories = [
            UserMemory(
                user=user,
                key="meeting_preference",
                value="Prefer scheduling important team meetings before 3 PM.",
                category=UserMemory.Category.PREFERENCE,
                approved=True,
            ),
            UserMemory(
                user=user,
                key="daily_routine",
                value="Start mornings with a daily briefing and high-priority task review.",
                category=UserMemory.Category.ROUTINE,
                approved=True,
            ),
        ]
        UserMemory.objects.bulk_create(memories)
        created["memories"] = len(memories)

    if not EmailDraft.objects.filter(user=user).exists():
        EmailDraft.objects.create(
            user=user,
            recipient="Sara",
            subject="Q4 Planning & Onboarding Milestones",
            body=(
                "Hi Sara,\n\n"
                "Sharing a quick update ahead of our Q4 review: the Northstar onboarding deck is in progress "
                "and engineering API endpoints are on track for Thursday.\n\n"
                "Best regards,\n"
                f"{user.first_name or user.username}"
            ),
            tone="professional",
        )
        created["drafts"] = 1

    if not VoiceWorkflow.objects.filter(user=user).exists():
        VoiceWorkflow.objects.create(
            user=user,
            name="Morning Routine",
            trigger_phrase="morning routine",
            steps=["Give me my daily briefing", "Prioritize my tasks"],
        )
        created["workflows"] = 1

    return created


class Command(BaseCommand):
    help = "Seed realistic dummy office data (tasks, notes, reminders, meetings, activity, and a sample document)."

    def add_arguments(self, parser):
        parser.add_argument("--username", help="Seed only the specified username (default: all existing users).")
        parser.add_argument("--reset", action="store_true", help="Clear existing items for the target user(s) first.")

    def handle(self, *args, **options):
        User = get_user_model()
        username = options.get("username")
        if username:
            users = list(User.objects.filter(username=username))
            if not users:
                raise CommandError(f"User '{username}' does not exist.")
        else:
            users = list(User.objects.all())
            if not users:
                raise CommandError("No users found. Register an account first.")

        for user in users:
            counts = seed_user_demo(user, reset=options["reset"])
            summary = ", ".join(f"{k}={v}" for k, v in counts.items())
            self.stdout.write(self.style.SUCCESS(f"Seeded {user.username}: {summary}"))
