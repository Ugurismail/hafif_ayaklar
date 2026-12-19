"""Lightweight status data used by the global navigation."""

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET
from django.views.decorators.cache import never_cache

from ..habit_reminders import materialize_due_habit_reminders
from ..models import Message, Notification, UserProfile
from .online_chat_views import online_chat_unread_count_for_user

NAVBAR_STATUS_CACHE_SECONDS = 10
HABIT_REMINDER_CHECK_SECONDS = 45


def _status_response(user, data):
    # Let older tabs detect a login change before forwarding counts.
    return JsonResponse(data, headers={'X-Status-User': str(user.pk)})


@login_required
@require_GET
@never_cache
def navbar_status(request):
    cache_key = f'navbar-status:{request.user.id}'
    # Only the chat count tolerates a short delay. Private messages and
    # notifications must remain current even when another worker wrote them.
    cached = cache.get(cache_key)
    if cached is None:
        now = timezone.now()
        reminder_check_key = f'habit-reminder-check:{request.user.id}'
        if cache.add(reminder_check_key, True, HABIT_REMINDER_CHECK_SECONDS):
            materialize_due_habit_reminders(request.user, now)
        profile, _ = UserProfile.objects.only(
            'user_id', 'online_chat_last_read_at',
        ).get_or_create(user=request.user)
        cached = {'online_chat_count': online_chat_unread_count_for_user(profile, request.user, now)}
        cache.set(cache_key, cached, NAVBAR_STATUS_CACHE_SECONDS)

    return _status_response(request.user, {
        'online_chat_count': cached['online_chat_count'],
        'notification_count': Notification.objects.filter(recipient=request.user, is_read=False).count(),
        'message_count': Message.objects.filter(recipient=request.user, is_read=False).count(),
    })
