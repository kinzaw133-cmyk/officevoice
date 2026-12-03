import io
import json
import os
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from ai_engine import ai_service
from apps.meetings.models import Meeting
from apps.notes.models import Note
from apps.reminders.models import Reminder
from apps.tasks.models import Task

from .models import AssistantPreference, Document, EmailDraft, UserMemory, VoiceCommand, VoiceWorkflow


@mock.patch("ai_engine.intent_detector.ai_service.is_configured", return_value=False)
class OfficeVoiceTests(TestCase):
    def setUp(self):
        cache.clear()
        self.alice = User.objects.create_user("alice", password="pw-12345-x", first_name="Alice")
        self.bob = User.objects.create_user("bob", password="pw-12345-x")
        self.c = APIClient()
        self.c.login(username="alice", password="pw-12345-x")

    def say(self, text):
        r = self.c.post(reverse("api-voice"), {"command": text}, format="json")
        self.assertEqual(r.status_code, 200)
        return r.json()

    def test_pages_require_login(self, _):
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 302)
        self.assertEqual(self.client.get(reverse("api-tasks")).status_code, 403)
        self.assertEqual(self.c.get(reverse("dashboard")).status_code, 200)

    def test_create_task_by_voice(self, _):
        d = self.say("Create a task to complete my Django assignment tomorrow")
        self.assertTrue(d["success"] and d["intent"] == "CREATE_TASK")
        t = Task.objects.get(user=self.alice)
        self.assertEqual(t.title, "Complete my Django assignment")
        self.assertEqual((t.due_date - timezone.localdate()).days, 1)

    def test_slot_filling(self, _):
        self.assertTrue(self.say("Create a new task")["awaiting_reply"])
        self.say("Buy printer paper")
        self.assertTrue(Task.objects.filter(user=self.alice, title="Buy printer paper").exists())

    def test_delete_needs_confirmation(self, _):
        Task.objects.create(user=self.alice, title="Buy milk")
        self.assertTrue(self.say("Delete the task buy milk")["needs_confirmation"])
        self.say("no")
        self.assertEqual(Task.objects.count(), 1)
        self.say("Delete the task buy milk")
        self.say("yes")
        self.assertEqual(Task.objects.count(), 0)

    def test_complete_and_read_tasks(self, _):
        Task.objects.create(user=self.alice, title="Finish assignment")
        self.say("Mark my assignment task as completed")
        self.assertEqual(Task.objects.get().status, "completed")
        self.assertIn("no pending", self.say("Read my pending tasks")["response"])

    def test_notes_and_reminders(self, _):
        self.say("Take a note saying buy printer paper")
        self.assertIn("printer", self.say("Find my printer notes")["response"])
        self.say("Remind me tomorrow at 10 AM to call John")
        self.assertEqual(Reminder.objects.get().reminder_datetime.astimezone(timezone.get_current_timezone()).hour, 10)
        self.assertEqual(Note.objects.count(), 1)

    def test_privacy(self, _):
        t = Task.objects.create(user=self.bob, title="Bob secret")
        self.assertEqual(self.c.get(reverse("api-tasks")).json(), [])
        self.assertEqual(self.c.get(reverse("api-task-detail", args=[t.pk])).status_code, 404)
        self.assertEqual(self.c.delete(reverse("api-task-detail", args=[t.pk])).status_code, 404)
        self.assertIn("no pending", self.say("Read my pending tasks")["response"])

    def test_due_reminders_endpoint(self, _):
        Reminder.objects.create(user=self.alice, title="Now", reminder_datetime=timezone.now() - timezone.timedelta(minutes=1))
        self.assertEqual(len(self.c.get(reverse("api-reminders-due")).json()), 1)
        self.assertEqual(self.c.get(reverse("api-reminders-due")).json(), [])

    def test_document_upload_validation(self, _):
        bad = SimpleUploadedFile("evil.exe", b"MZ...")
        self.assertEqual(self.c.post(reverse("api-documents"), {"file": bad}, format="multipart").status_code, 400)
        ok = SimpleUploadedFile("notes.txt", b"Quarterly results were strong.")
        self.assertEqual(self.c.post(reverse("api-documents"), {"file": ok}, format="multipart").status_code, 201)

    def test_voice_validation(self, _):
        self.assertEqual(self.c.post(reverse("api-voice"), {"command": ""}, format="json").status_code, 400)
        self.assertEqual(self.c.post(reverse("api-voice"), {"command": "x" * 501}, format="json").status_code, 400)

    def test_voice_enhancer_cleans_fillers_stutters_and_asr(self, _):
        d = self.say("Um, could you please create a a task to uh buy office coffee tomorrow")
        self.assertTrue(d["success"])
        self.assertEqual(d["intent"], "CREATE_TASK")
        self.assertTrue(d["enhancement_applied"])
        self.assertEqual(d["enhanced_command"], "Create a task to buy office coffee tomorrow")
        self.assertTrue(Task.objects.filter(user=self.alice, title="Buy office coffee").exists())

    def test_voice_enhance_endpoint_and_toggle_off(self, _):
        r = self.c.post(
            reverse("api-enhance"),
            {"command": "uh shedule a meating with Sara tomorrow at 2 p.m."},
            format="json",
        )
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["changed"])
        self.assertEqual(body["enhanced"], "Schedule a meeting with Sara tomorrow at 2 PM")

        raw = self.c.post(
            reverse("api-enhance"),
            {"command": "um create a a task", "enhance": False},
            format="json",
        )
        self.assertEqual(raw.status_code, 200)
        self.assertFalse(raw.json()["changed"])
        self.assertEqual(raw.json()["mode"], "off")

    def test_dashboard_renders_enhancer_controls(self, _):
        res = self.c.get(reverse("dashboard"))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "AI Voice Enhancer")
        self.assertContains(res, 'id="enh-master"')
        self.assertContains(res, 'id="voice-preset"')
        self.assertContains(res, 'id="test-voice"')

    def test_seed_demo_command_is_idempotent(self, _):
        call_command("seed_demo", username="alice")
        self.assertGreater(Task.objects.filter(user=self.alice).count(), 0)
        self.assertGreater(Note.objects.filter(user=self.alice).count(), 0)
        self.assertGreater(Reminder.objects.filter(user=self.alice).count(), 0)
        self.assertGreater(Meeting.objects.filter(user=self.alice).count(), 0)
        self.assertGreater(VoiceCommand.objects.filter(user=self.alice).count(), 0)
        self.assertEqual(Document.objects.filter(user=self.alice).count(), 1)
        count_before = Task.objects.filter(user=self.alice).count()
        call_command("seed_demo", username="alice")
        self.assertEqual(Task.objects.filter(user=self.alice).count(), count_before)
        for doc in Document.objects.filter(user=self.alice):
            if doc.file:
                doc.file.delete(save=False)

    def test_complete_all_pending_and_today_tasks(self, _):
        today = timezone.localdate()
        t_today = Task.objects.create(user=self.alice, title="Today report", due_date=today)
        t_future = Task.objects.create(user=self.alice, title="Future deck", due_date=today + timedelta(days=2))
        Task.objects.create(user=self.bob, title="Bob untouched")

        res_today = self.say("Complete all tasks due today")
        self.assertTrue(res_today["success"])
        self.assertEqual(res_today["intent"], "UPDATE_TASK")
        t_today.refresh_from_db()
        t_future.refresh_from_db()
        self.assertEqual(t_today.status, Task.Status.COMPLETED)
        self.assertEqual(t_future.status, Task.Status.PENDING)

        self.say("Read my pending tasks")
        res_all = self.say("Complete them all")
        self.assertTrue(res_all["success"])
        self.assertEqual(res_all["intent"], "UPDATE_TASK")
        t_future.refresh_from_db()
        self.assertEqual(t_future.status, Task.Status.COMPLETED)
        self.assertEqual(Task.objects.get(user=self.bob).status, Task.Status.PENDING)

    def test_complete_all_pending_tasks_direct_and_urdu_script(self, _):
        Task.objects.create(user=self.alice, title="Task A", status=Task.Status.PENDING)
        Task.objects.create(user=self.alice, title="Task B", status=Task.Status.IN_PROGRESS)

        show = self.say("Show my finished tasks")
        self.assertEqual(show["intent"], "SHOW_TASKS")
        self.assertEqual(Task.objects.filter(user=self.alice, status=Task.Status.COMPLETED).count(), 0)

        done = self.say("Complete all the pending tasks")
        self.assertTrue(done["success"])
        self.assertEqual(done["intent"], "UPDATE_TASK")
        self.assertEqual(Task.objects.filter(user=self.alice, status=Task.Status.COMPLETED).count(), 2)

        Task.objects.create(user=self.alice, title="Task C", status=Task.Status.PENDING)
        urdu_done = self.say("کمپلیٹ ال دا پینڈنگ ٹاسک")
        self.assertTrue(urdu_done["success"])
        self.assertEqual(urdu_done["intent"], "UPDATE_TASK")
        self.assertEqual(Task.objects.filter(user=self.alice, status=Task.Status.COMPLETED).count(), 3)

    def test_complete_all_reminders(self, _):
        dt = timezone.now() + timedelta(hours=2)
        Reminder.objects.create(user=self.alice, title="Call Alex", reminder_datetime=dt)
        Reminder.objects.create(user=self.alice, title="Send deck", reminder_datetime=dt)
        res = self.say("Complete all reminders")
        self.assertTrue(res["success"])
        self.assertEqual(res["intent"], "COMPLETE_REMINDER")
        self.assertEqual(Reminder.objects.filter(user=self.alice, is_completed=False).count(), 0)

    def test_gemini_provider_routing(self, _):
        fake_resp = mock.MagicMock()
        fake_resp.read.return_value = json.dumps({
            "candidates": [{"content": {"parts": [{"text": "Hello from Gemini"}]}}]
        }).encode()
        fake_resp.__enter__.return_value = fake_resp
        with mock.patch.dict(os.environ, {"AI_PROVIDER": "openai", "OPENAI_API_KEY": "", "GEMINI_API_KEY": "test-gem-key"}, clear=False):
            with mock.patch("ai_engine.ai_service.is_configured", return_value=True):
                with mock.patch("ai_engine.ai_service.urllib.request.urlopen", return_value=fake_resp) as m_open:
                    reply = ai_service.complete_text("System", "Hi")
                    self.assertEqual(reply, "Hello from Gemini")
                    req = m_open.call_args[0][0]
                    self.assertIn("generativelanguage.googleapis.com", req.full_url)
                    self.assertEqual(req.headers.get("X-goog-api-key"), "test-gem-key")

    def test_agent_auto_navigation_and_multipage_bar(self, _):
        self.assertEqual(self.say("Show me meetings")["navigate_to"], reverse("meetings_page"))
        self.assertEqual(self.say("Show me tasks")["navigate_to"], reverse("tasks_page"))
        self.assertEqual(self.say("Create a task to buy ink tomorrow")["navigate_to"], reverse("tasks_page"))
        self.assertEqual(self.say("Save a note saying check invoices")["navigate_to"], reverse("notes_page"))
        self.assertEqual(self.say("Open my check notes")["intent"], "SEARCH_NOTE")
        self.assertEqual(self.say("Remind me tomorrow at 10 AM to call Sam")["navigate_to"], reverse("reminders_page"))

        nav_settings = self.say("Go to settings")
        self.assertEqual(nav_settings["intent"], "NAVIGATE")
        self.assertEqual(nav_settings["navigate_to"], reverse("settings_page"))

        nav_home = self.say("Go back to dashboard")
        self.assertEqual(nav_home["intent"], "NAVIGATE")
        self.assertEqual(nav_home["navigate_to"], reverse("dashboard"))

        nav_meet = self.say("Turn to meeting page")
        self.assertEqual(nav_meet["intent"], "NAVIGATE")
        self.assertEqual(nav_meet["navigate_to"], reverse("meetings_page"))

        dash = self.c.get(reverse("dashboard"))
        self.assertContains(dash, 'data-on-dashboard="true"')
        self.assertContains(dash, 'id="lang-select"')
        self.assertContains(dash, 'id="theme-toggle"')
        self.assertContains(dash, 'Up next')
        self.assertNotContains(dash, 'Recent activity')

        settings_pg = self.c.get(reverse("settings_page"))
        self.assertContains(settings_pg, 'data-theme-pick="lavender"')
        self.assertContains(settings_pg, 'data-theme-pick="midnight"')

        tasks_pg = self.c.get(reverse("tasks_page"))
        self.assertContains(tasks_pg, 'data-on-dashboard="false"')
        self.assertContains(tasks_pg, 'id="agent-bar"')
        self.assertContains(tasks_pg, 'id="mini-orb"')

    def test_context_memory_undo_and_correction(self, _):
        self.say("Create a task to buy soda tomorrow")
        self.assertTrue(Task.objects.filter(user=self.alice, title="Buy soda").exists())

        # Context follow-up: mark it high priority then complete it
        self.say("Make it high priority")
        self.assertEqual(Task.objects.get(user=self.alice, title="Buy soda").priority, Task.Priority.HIGH)

        # Undo last update
        undo_res = self.say("Undo that")
        self.assertTrue(undo_res["success"])
        self.assertEqual(Task.objects.get(user=self.alice, title="Buy soda").priority, Task.Priority.MEDIUM)

        # Voice command correction
        self.say("Create a task to buy coffee")
        corr = self.say("No, I meant create a task to buy green tea")
        self.assertTrue(corr["success"])
        self.assertFalse(Task.objects.filter(user=self.alice, title="Buy coffee").exists())
        self.assertTrue(Task.objects.filter(user=self.alice, title="Buy green tea").exists())

        # Personal AI memory with approval
        ask_mem = self.say("Remember that I prefer morning meetings")
        self.assertTrue(ask_mem["needs_confirmation"])
        conf_mem = self.say("yes")
        self.assertTrue(conf_mem["success"])
        self.assertTrue(UserMemory.objects.filter(user=self.alice, approved=True).exists())
        self.assertIn("morning meetings", self.say("What do you remember about me")["response"].lower())

    def test_multicommand_bilingual_and_wake_word(self, _):
        # Title containing "and" stays a single task
        self.say("Create a task to buy paper and toner tomorrow")
        self.assertEqual(Task.objects.filter(user=self.alice).count(), 1)

        # Compound voice instruction runs multiple commands
        multi = self.say("Create a task to review slides tomorrow and remind me tomorrow at 10 AM to call Sara")
        self.assertTrue(multi["success"])
        self.assertEqual(Task.objects.filter(user=self.alice).count(), 2)
        self.assertEqual(Reminder.objects.filter(user=self.alice).count(), 1)

        # Roman Urdu auto-detected + bilingual command execution
        ru = self.say("saare pending tasks mukammal karo")
        self.assertTrue(ru["success"])
        self.assertEqual(ru["detected_language"], "ur-PK")
        self.assertEqual(Task.objects.filter(user=self.alice, status=Task.Status.PENDING).count(), 0)

        # Custom wake word
        wake_set = self.say("Change wake word to hey nova")
        self.assertTrue(wake_set["success"])
        pref = AssistantPreference.objects.get(user=self.alice)
        self.assertEqual(pref.wake_word, "hey nova")
        self.assertTrue(pref.wake_enabled)

        wake_only = self.say("hey nova")
        self.assertTrue(wake_only["awaiting_reply"])
        wake_cmd = self.say("hey nova show my tasks")
        self.assertTrue(wake_cmd["wake_triggered"])
        self.assertEqual(wake_cmd["intent"], "SHOW_TASKS")

    def test_meeting_intel_email_doc_qa_workflows_and_insights(self, _):
        dt = timezone.now() + timedelta(hours=2)
        m = Meeting.objects.create(user=self.alice, title="Sprint Sync", meeting_datetime=dt)

        # Meeting intelligence: notes -> summary & action items -> tasks
        mi = self.say("Add meeting notes for Sprint Sync: We need to finalize API docs and send test report.")
        self.assertTrue(mi["success"])
        m.refresh_from_db()
        self.assertTrue(bool(m.summary))
        self.assertGreaterEqual(len(m.action_items), 1)

        mi_tasks = self.say("Turn action items from Sprint Sync into tasks")
        self.assertTrue(mi_tasks["success"])
        self.assertGreaterEqual(Task.objects.filter(user=self.alice).count(), 1)

        # Email draft assistant + context refinement
        draft_res = self.say("Draft an email to Sara about Q4 budget approval")
        self.assertTrue(draft_res["success"])
        self.assertEqual(EmailDraft.objects.filter(user=self.alice).count(), 1)
        ref_res = self.say("Make it shorter")
        self.assertTrue(ref_res["success"])
        self.assertEqual(EmailDraft.objects.filter(user=self.alice).count(), 1)
        notes_pg = self.c.get(reverse("notes_page"))
        self.assertContains(notes_pg, "Email drafts")

        # Document intelligence offline summarize & Q&A
        ok = SimpleUploadedFile("brief.txt", b"Budget allocation prioritizes cloud security. Launch is set for Friday.")
        self.c.post(reverse("api-documents"), {"file": ok}, format="multipart")
        sum_doc = self.say("Summarize my uploaded document")
        self.assertTrue(sum_doc["success"])
        qa_doc = self.say("What does the document say about launch?")
        self.assertIn("Friday", qa_doc["response"])

        # Voice workflow builder + trigger run
        wf = self.say("Create a workflow called morning check to give my daily briefing and prioritize my tasks")
        self.assertTrue(wf["success"])
        self.assertEqual(VoiceWorkflow.objects.filter(user=self.alice).count(), 1)
        wf_run = self.say("morning check")
        self.assertTrue(wf_run["success"])
        self.assertEqual(wf_run["source"], "workflow")

        # Smart planner, proactive suggestions, productivity insights & APIs
        self.assertTrue(self.say("Plan my day")["success"])
        self.assertTrue(self.say("Any suggestions?")["success"])
        self.assertTrue(self.say("Weekly productivity report")["success"])
        ins = self.c.get(reverse("api-insights"))
        self.assertEqual(ins.status_code, 200)
        self.assertIn("productivity", ins.json())
        self.assertIn("planner", ins.json())
        for doc in Document.objects.filter(user=self.alice):
            if doc.file:
                doc.file.delete(save=False)

    def test_voice_only_mode_and_ui_voice_commands(self, _):
        dash = self.c.get(reverse("dashboard"))
        html = dash.content.decode("utf-8")
        self.assertIn('data-voice-only="true"', html)
        main_section = html.split('<main class="main" id="page-main">', 1)[1].split("</main>", 1)[0]
        self.assertNotIn("<button", main_section)
        self.assertNotIn("<input", main_section)
        self.assertNotIn("<select", main_section)
        self.assertNotIn("<a ", main_section)

        self.assertEqual(self.say("Switch to midnight theme")["ui_command"]["theme"], "midnight")
        self.assertEqual(self.say("Switch to lavender theme")["ui_command"]["theme"], "lavender")
        self.assertEqual(self.say("Set voice tone to warm")["ui_command"]["voice_preset"], "warm")
        self.assertEqual(self.say("Mute voice")["ui_command"]["action"], "mute")
        self.assertEqual(self.say("Unmute voice")["ui_command"]["action"], "unmute")
        self.assertEqual(self.say("Speak faster")["ui_command"]["action"], "faster")
        self.assertEqual(self.say("Scroll down")["ui_command"]["action"], "scroll_down")
        self.assertEqual(self.say("Turn off voice enhancer")["ui_command"]["action"], "enhancer_off")
        self.assertEqual(self.say("Turn on voice enhancer")["ui_command"]["action"], "enhancer_on")

        doc_res = self.say("Create a document called Q1 Notes saying Security audit passed")
        self.assertTrue(doc_res["success"])
        self.assertTrue(Document.objects.filter(user=self.alice, title="Q1 Notes").exists())

        self.say("Draft an email to Alex about Q1 Notes")
        copy_res = self.say("Copy email draft")
        self.assertTrue(copy_res["success"])
        self.assertIn("Q1 Notes", copy_res["ui_command"]["copy_text"])

        out_ask = self.say("Log me out")
        self.assertTrue(out_ask["needs_confirmation"])
        out_yes = self.say("yes")
        self.assertEqual(out_yes["ui_command"]["action"], "logout")

        for doc in Document.objects.filter(user=self.alice):
            if doc.file:
                doc.file.delete(save=False)
