"""Smart planning, task prioritization, meeting intelligence, email drafting, document Q&A, proactive AI, and insights."""
import re
from datetime import timedelta

from django.db.models import Count
from django.utils import timezone

from apps.assistant.models import Document, UserMemory, VoiceCommand
from apps.meetings.models import Meeting
from apps.reminders.models import Reminder
from apps.tasks.models import Task

from . import ai_service
from . import response_generator as rg
from .date_utils import day_bounds

_HIGH_RE = re.compile(r"\b(urgent|asap|critical|important|high\s+priority|immediately|priority|blocker)\b", re.I)
_LOW_RE = re.compile(r"\b(low\s+priority|whenever|eventually|someday|minor|optional)\b", re.I)
_ACTION_VERBS = re.compile(
    r"\b(?:need to|needs to|must|should|will|action\s*item|todo|to-do|follow\s*up|send|review|prepare|"
    r"schedule|finalize|update|share|confirm|create|complete|call|check)\b",
    re.I,
)
_PRIORITY_WEIGHT = {Task.Priority.HIGH: 300, Task.Priority.MEDIUM: 200, Task.Priority.LOW: 100}


def infer_priority(title, description="", due_date=None, today=None, explicit=None):
    """Determine task priority from explicit choice, urgency words, and due date."""
    if explicit in Task.Priority.values:
        return explicit
    text = f"{title} {description}".strip()
    if _LOW_RE.search(text):
        return Task.Priority.LOW
    if _HIGH_RE.search(text):
        return Task.Priority.HIGH
    if due_date and today and due_date <= today:
        return Task.Priority.HIGH
    return Task.Priority.MEDIUM


def task_sort_key(task, today):
    """Sort open tasks first, then by priority + deadline urgency."""
    is_done = 1 if task.status == Task.Status.COMPLETED else 0
    prio = _PRIORITY_WEIGHT.get(task.priority, 200)
    if task.due_date is None:
        urgency = 0
    elif task.due_date < today:
        urgency = 90
    elif task.due_date == today:
        urgency = 70
    elif task.due_date <= today + timedelta(days=2):
        urgency = 40
    else:
        urgency = 15
    return (is_done, -(prio + urgency), task.due_date or today + timedelta(days=3650), -task.created_at.timestamp())


def prioritize_tasks(user, now=None, include_completed=False):
    now = now or timezone.localtime()
    qs = Task.objects.filter(user=user)
    if not include_completed:
        qs = qs.exclude(status=Task.Status.COMPLETED)
    tasks = list(qs[:200])
    tasks.sort(key=lambda t: task_sort_key(t, now.date()))
    return tasks


def get_memory_context(user, limit=8):
    return list(UserMemory.objects.filter(user=user, approved=True)[:limit])


def memory_prompt_block(user):
    items = get_memory_context(user)
    if not items:
        return ""
    return "User-approved preferences & routines:\n" + "\n".join(f"- {m.key}: {m.value}" for m in items)


def build_daily_plan(user, now=None):
    now = now or timezone.localtime()
    start, end = day_bounds(now)
    open_tasks = prioritize_tasks(user, now)
    high_or_due = [t for t in open_tasks if t.priority == Task.Priority.HIGH or (t.due_date and t.due_date <= now.date())]
    meetings_today = list(Meeting.objects.filter(user=user, meeting_datetime__gte=now, meeting_datetime__lt=end)[:6])
    reminders_today = list(Reminder.objects.filter(user=user, is_completed=False, reminder_datetime__lt=end)[:6])
    memories = get_memory_context(user, 4)

    parts = [f"Here is your smart plan for today, {user.first_name or user.username}."]
    if high_or_due:
        top = high_or_due[:3]
        parts.append("Top priority tasks: " + rg.join(f"{t.title} ({t.priority})" for t in top) + ".")
    elif open_tasks:
        parts.append(f"You have {len(open_tasks)} open task{'' if len(open_tasks) == 1 else 's'}, starting with {open_tasks[0].title}.")
    else:
        parts.append("Your task list is clear.")
    if meetings_today:
        parts.append("Meetings ahead today: " + rg.join(f"{m.title} at {rg._t(m.meeting_datetime.astimezone(now.tzinfo))}" for m in meetings_today) + ".")
    else:
        parts.append("No remaining meetings today — great window for focused work.")
    if reminders_today:
        parts.append("Upcoming reminders: " + rg.join(f"{r.title} ({rg.friendly_datetime(r.reminder_datetime, now)})" for r in reminders_today[:3]) + ".")
    if memories:
        parts.append(f"Keeping your saved routine in mind: {memories[0].value}.")

    return {
        "focus_tasks": [{"id": t.pk, "title": t.title, "priority": t.priority, "due_date": t.due_date.isoformat() if t.due_date else None} for t in open_tasks[:5]],
        "meetings_today": [{"id": m.pk, "title": m.title, "when": rg.friendly_datetime(m.meeting_datetime, now), "location": m.location} for m in meetings_today],
        "reminders_today": [{"id": r.pk, "title": r.title, "when": rg.friendly_datetime(r.reminder_datetime, now)} for r in reminders_today],
        "speech": " ".join(parts),
    }


def summarize_meeting_discussion(meeting, notes_text=""):
    """Generate concise summary + extracted action items from meeting notes/description."""
    source = (notes_text or meeting.notes or meeting.description or "").strip()
    if not source:
        source = f"Meeting titled {meeting.title}" + (f" at {meeting.location}" if meeting.location else "") + "."

    if ai_service.is_configured():
        try:
            data = ai_service.complete_json(
                "Summarize the meeting notes in under 80 plain words and extract up to 5 concrete action items. "
                'Reply with ONE JSON object: {"summary": "...", "action_items": ["..."]}',
                [{"role": "user", "content": f"Meeting: {meeting.title}\nNotes:\n{source[:8000]}"}],
            )
            summary = (data.get("summary") or "").strip() if isinstance(data, dict) else ""
            raw_items = data.get("action_items") if isinstance(data, dict) else []
            items = [str(x).strip()[:200] for x in (raw_items or []) if str(x).strip()][:5]
            if summary:
                return summary, items
        except ai_service.AIServiceError:
            pass

    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", source) if s.strip()]
    action_items = []
    for sent in sentences:
        cleaned = re.sub(r"^(?:[-*•]\s*|action(?:\s+item)?\s*:\s*)", "", sent, flags=re.I).strip(" .")
        if cleaned and (_ACTION_VERBS.search(cleaned) or sent.lstrip().startswith(("-", "*", "•"))):
            if cleaned not in action_items:
                action_items.append(cleaned[:200])
        if len(action_items) >= 5:
            break

    summary = " ".join(sentences[:3])[:420]
    if action_items and len(summary) < 260:
        summary += f" Key actions: {rg.join(action_items[:3])}."
    return summary, action_items


def generate_email_draft(user, recipient="", topic="", tone="professional", existing=None, instruction=""):
    """Draft or refine an email using user memory and AI (with clean offline template fallback)."""
    recipient = (recipient or (existing.recipient if existing else "") or "Team").strip()[:200]
    topic = (topic or (existing.subject if existing else "") or "Project Update").strip()[:200]
    tone = (tone or (existing.tone if existing else "") or "professional").strip()[:40]
    sender = user.first_name or user.username
    mem = memory_prompt_block(user)

    if ai_service.is_configured():
        try:
            sys_p = (
                "You are OfficeVoice Email Draft Assistant. Write a clear, concise email. "
                'Reply with ONE JSON object only: {"subject": "...", "body": "..."}.'
            )
            if mem:
                sys_p += "\n" + mem
            prompt = (
                f"Refine this existing email draft ({instruction}):\nSubject: {existing.subject}\nBody:\n{existing.body}"
                if existing and instruction
                else f"Recipient: {recipient}\nTopic: {topic}\nTone: {tone}\nSender name: {sender}"
            )
            data = ai_service.complete_json(sys_p, [{"role": "user", "content": prompt}])
            subj = (data.get("subject") or "").strip()[:200] if isinstance(data, dict) else ""
            body = (data.get("body") or "").strip()[:4000] if isinstance(data, dict) else ""
            if subj and body:
                return {"recipient": recipient, "subject": subj, "body": body, "tone": tone}
        except ai_service.AIServiceError:
            pass

    if existing and instruction:
        low = instruction.lower()
        subj = existing.subject
        body = existing.body
        if "short" in low or "brief" in low or "concise" in low:
            lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
            body = "\n\n".join(lines[:3])
        elif "formal" in low:
            tone = "formal"
            body = body.replace("Hi ", "Dear ").replace("Thanks,", "Sincerely,")
        elif "friendly" in low or "casual" in low:
            tone = "friendly"
            body = body.replace("Dear ", "Hi ").replace("Sincerely,", "Best,")
        else:
            body = f"{body.rstrip()}\n\nAdditional note: {instruction.strip()}"
        return {"recipient": recipient, "subject": subj, "body": body, "tone": tone}

    greeting = f"Dear {recipient}," if tone == "formal" else f"Hi {recipient},"
    signoff = "Sincerely," if tone == "formal" else "Best regards,"
    clean_subj = topic[:1].upper() + topic[1:]
    body = (
        f"{greeting}\n\n"
        f"I wanted to reach out regarding {topic.rstrip('.')}. "
        f"Please let me know your thoughts or if you need any additional details from my side.\n\n"
        f"{signoff}\n{sender}"
    )
    return {"recipient": recipient, "subject": clean_subj, "body": body, "tone": tone}


def extractive_document_summary(text):
    """Build a concise offline summary when no AI API key is configured."""
    lines = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text or "") if len(s.strip()) > 15]
    if not lines:
        return (text or "").strip()[:300]
    out, total = [], 0
    for ln in lines[:6]:
        words = ln.split()
        if total + len(words) > 105 and out:
            break
        out.append(ln)
        total += len(words)
    return " ".join(out)


def answer_document_question(doc, question):
    """Answer a question about an uploaded document via AI or keyword sentence retrieval."""
    if ai_service.is_configured():
        try:
            ans = ai_service.complete_text(
                "Answer the user's question based strictly on the document below. "
                "Keep the answer under 3 plain sentences for spoken delivery, no markdown.",
                f"Document ({doc.title}):\n{doc.text_content[:12000]}\n\nQuestion: {question}",
            )
            if ans:
                return ans
        except ai_service.AIServiceError:
            pass

    q_words = {w for w in re.findall(r"[a-zA-Z0-9']+", question.lower()) if len(w) > 2} - {
        "what", "does", "the", "document", "say", "about", "uploaded", "file", "pdf", "tell", "read", "from"
    }
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", doc.text_content or "") if s.strip()]
    if not sentences:
        return f'"{doc.title}" has no readable text.'
    scored = []
    for sent in sentences:
        low = sent.lower()
        score = sum(1 for w in q_words if w in low)
        if score:
            scored.append((score, sent))
    scored.sort(key=lambda x: x[0], reverse=True)
    if scored:
        return " ".join(s for _, s in scored[:2])[:450]
    return doc.summary or extractive_document_summary(doc.text_content)


def build_proactive_suggestions(user, now=None):
    """Inspect user data and produce actionable proactive suggestions."""
    now = now or timezone.localtime()
    today = now.date()
    suggestions = []

    open_tasks = prioritize_tasks(user, now)
    urgent = [t for t in open_tasks if t.due_date and t.due_date <= today]
    active_rem_titles = " ".join(Reminder.objects.filter(user=user, is_completed=False).values_list("title", flat=True)).lower()
    for t in urgent:
        if t.title.lower()[:12] not in active_rem_titles:
            suggestions.append({
                "id": f"task-rem-{t.pk}",
                "message": f'"{t.title}" is {"overdue" if t.due_date < today else "due today"} with no reminder set.',
                "action_label": "Remind at 5 PM",
                "action_command": f"Remind me today at 5 PM to {t.title}",
            })
            break

    soon_meeting = Meeting.objects.filter(
        user=user, meeting_datetime__gte=now, meeting_datetime__lte=now + timedelta(hours=3), summary=""
    ).first()
    if soon_meeting:
        suggestions.append({
            "id": f"meet-prep-{soon_meeting.pk}",
            "message": f'"{soon_meeting.title}" starts {rg.friendly_datetime(soon_meeting.meeting_datetime, now)}.',
            "action_label": "Summarize meeting",
            "action_command": f"Summarize meeting {soon_meeting.title}",
        })

    unsummarized = Document.objects.filter(user=user, summary="").first()
    if unsummarized:
        suggestions.append({
            "id": f"doc-sum-{unsummarized.pk}",
            "message": f'Document "{unsummarized.title}" has not been summarized yet.',
            "action_label": "Summarize doc",
            "action_command": f"Summarize document {unsummarized.title}",
        })

    return suggestions[:3]


def build_productivity_report(user, now=None):
    """Generate a 7-day productivity summary from real user activity."""
    now = now or timezone.localtime()
    week_ago = now - timedelta(days=7)

    completed_week = Task.objects.filter(user=user, status=Task.Status.COMPLETED, completed_at__gte=week_ago).count()
    created_week = Task.objects.filter(user=user, created_at__gte=week_ago).count()
    open_tasks = Task.objects.filter(user=user).exclude(status=Task.Status.COMPLETED)
    open_count = open_tasks.count()
    overdue_count = open_tasks.filter(due_date__lt=now.date()).count()
    high_open = open_tasks.filter(priority=Task.Priority.HIGH).count()
    meetings_week = Meeting.objects.filter(user=user, meeting_datetime__gte=week_ago, meeting_datetime__lte=now + timedelta(days=1)).count()
    reminders_done = Reminder.objects.filter(user=user, is_completed=True, created_at__gte=week_ago).count()
    commands_week = VoiceCommand.objects.filter(user=user, created_at__gte=week_ago).count()

    total_scope = completed_week + open_count
    completion_rate = int(round((completed_week / total_scope) * 100)) if total_scope else 0
    top_row = (
        VoiceCommand.objects.filter(user=user, created_at__gte=week_ago)
        .values("detected_intent")
        .annotate(c=Count("id"))
        .order_by("-c")
        .first()
    )
    top_intent = top_row["detected_intent"].replace("_", " ").title() if top_row else "None yet"

    speech = (
        f"In the last 7 days, you completed {completed_week} task{'' if completed_week == 1 else 's'} "
        f"with a {completion_rate}% completion rate. You have {open_count} open task{'' if open_count == 1 else 's'}"
        + (f" including {high_open} high priority" if high_open else "")
        + (f" and {overdue_count} overdue" if overdue_count else "")
        + f", {meetings_week} meeting{'' if meetings_week == 1 else 's'} this week, "
        f"and {commands_week} voice interactions."
    )

    return {
        "completed_week": completed_week,
        "created_week": created_week,
        "open_tasks": open_count,
        "overdue_tasks": overdue_count,
        "high_priority_open": high_open,
        "completion_rate": completion_rate,
        "meetings_week": meetings_week,
        "reminders_done": reminders_done,
        "voice_commands_week": commands_week,
        "top_intent": top_intent,
        "speech": speech,
    }
