from django.utils import timezone
from rest_framework import generics
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Reminder
from .serializers import ReminderSerializer


class ReminderListCreateView(generics.ListCreateAPIView):
    serializer_class = ReminderSerializer

    def get_queryset(self):
        return Reminder.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)


class DueRemindersView(APIView):
    """Reminders whose time has come and that were not delivered yet (polled by the dashboard)."""

    def get(self, request):
        due = list(Reminder.objects.filter(
            user=request.user, is_completed=False, notified=False,
            reminder_datetime__lte=timezone.now()))
        Reminder.objects.filter(pk__in=[r.pk for r in due]).update(notified=True)
        return Response([{"id": r.pk, "title": r.title} for r in due])
