"""Builds spoken sentences from real database data (pure Python)."""


def _t(dt):
    return dt.strftime("%I:%M %p").lstrip("0").replace(":00", "")


def friendly_date(d, today):
    delta = (d - today).days
    if delta == 0:
        return "today"
    if delta == 1:
        return "tomorrow"
    if delta == -1:
        return "yesterday"
    if 2 <= delta <= 6:
        return d.strftime("%A")
    return f"{d.strftime('%B')} {d.day}" + (f", {d.year}" if d.year != today.year else "")


def friendly_datetime(dt, now):
    dt = dt.astimezone(now.tzinfo)
    return f"{friendly_date(dt.date(), now.date())} at {_t(dt)}"


def join(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def tasks_readout(tasks, total, scope, today):
    names = {"pending": "pending task", "today": "task due today", "completed": "completed task", "all": "task"}
    noun = names.get(scope, "task")
    if total == 0:
        return f"You have no {noun}s."
    parts = []
    for t in tasks:
        s = t.title
        if t.due_date:
            late = t.due_date < today and t.status != "completed"
            s += f", {'overdue since' if late else 'due'} {friendly_date(t.due_date, today)}"
        parts.append(s)
    more = f" And {total - len(parts)} more." if total > len(parts) else ""
    return f"You have {total} {noun}{'' if total == 1 else 's'}: " + "; ".join(parts) + "." + more


def meetings_readout(meetings, now, label):
    if not meetings:
        return f"You have no meetings {label}."
    parts = [f"{m.title} {friendly_datetime(m.meeting_datetime, now)}" + (f" in {m.location}" if m.location else "")
             for m in meetings]
    return f"You have {len(parts)} meeting{'' if len(parts) == 1 else 's'} {label}: " + "; ".join(parts) + "."


def reminders_readout(reminders, now):
    if not reminders:
        return "You have no upcoming reminders."
    parts = [f"{r.title} {friendly_datetime(r.reminder_datetime, now)}" for r in reminders]
    return f"You have {len(parts)} reminder{'' if len(parts) == 1 else 's'}: " + "; ".join(parts) + "."


def briefing(name, due_today, pending, overdue, meetings, reminders, now):
    out = [f"Good {'morning' if now.hour < 12 else 'afternoon' if now.hour < 18 else 'evening'}, {name}."]
    out.append(f"You have {len(due_today)} task{'' if len(due_today) == 1 else 's'} due today"
               + (": " + join(t.title for t in due_today) if due_today else "") + ".")
    out.append(f"{pending} task{'' if pending == 1 else 's'} pending in total" +
               (f", {overdue} overdue." if overdue else "."))
    out.append("Meetings today: " + join(f"{m.title} at {_t(m.meeting_datetime.astimezone(now.tzinfo))}"
                                          for m in meetings) + "." if meetings else "No meetings today.")
    out.append("Upcoming reminders: " + join(f"{r.title} {friendly_datetime(r.reminder_datetime, now)}"
                                              for r in reminders) + "." if reminders else "No upcoming reminders.")
    return " ".join(out)
