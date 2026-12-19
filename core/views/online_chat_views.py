"""
Online chat views
- online_chat_messages
"""

from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Q
from django.http import JsonResponse
from django.templatetags.static import static
from django.utils import timezone
from django.views.decorators.cache import never_cache

from ..models import OnlineChatMessage, UserProfile

ONLINE_WINDOW = timedelta(minutes=5)
CHAT_RATE_LIMIT_WINDOW = timedelta(minutes=1)
CHAT_RATE_LIMIT_COUNT = 12
RECENT_MESSAGES_LIMIT = 60
MAX_CHAT_MESSAGE_LENGTH = 500
CHAT_RETENTION_WINDOW = timedelta(days=7)
CHAT_CLEANUP_INTERVAL = timedelta(hours=1)
CHAT_CLEANUP_CACHE_KEY = 'online_chat_last_cleanup'


def cleanup_old_online_chat_messages(now):
    if not cache.add(CHAT_CLEANUP_CACHE_KEY, True, int(CHAT_CLEANUP_INTERVAL.total_seconds())):
        return
    try:
        OnlineChatMessage.objects.filter(created_at__lt=now - CHAT_RETENTION_WINDOW).delete()
    except Exception:
        cache.delete(CHAT_CLEANUP_CACHE_KEY)
        raise


def _advance_read_time(profile, timestamp):
    # An older in-flight poll must not undo a newer read in another tab.
    if profile.online_chat_last_read_at and profile.online_chat_last_read_at >= timestamp:
        return
    updated = UserProfile.objects.filter(pk=profile.pk).filter(
        Q(online_chat_last_read_at__isnull=True) | Q(online_chat_last_read_at__lt=timestamp)
    ).update(online_chat_last_read_at=timestamp)
    if updated:
        profile.online_chat_last_read_at = timestamp
        cache.delete(f'navbar-status:{profile.user_id}')


def online_chat_unread_count_for_user(profile, user, now):
    last_read_at = profile.online_chat_last_read_at
    if not last_read_at:
        _advance_read_time(profile, now)
        return 0
    return OnlineChatMessage.objects.filter(
        created_at__gt=last_read_at,
    ).exclude(user=user).count()


@login_required
def online_chat_unread_count(request):
    now = timezone.now()
    profile, _ = UserProfile.objects.only(
        'user_id', 'online_chat_last_read_at',
    ).get_or_create(user=request.user)
    return JsonResponse({
        'unread_count': online_chat_unread_count_for_user(profile, request.user, now),
    })


@login_required
@never_cache
def online_chat_messages(request):
    now = timezone.now()
    cleanup_old_online_chat_messages(now)
    profile, _ = UserProfile.objects.only(
        'user_id', 'online_chat_last_read_at',
    ).get_or_create(user=request.user)

    def serialize_message(message):
        profile = getattr(message.user, 'userprofile', None)
        avatar_url = profile.photo.url if profile and profile.photo else static('imgs/default_profile.jpg')
        return {
            'id': message.id,
            'body': message.body,
            'username': message.user.username,
            'avatar_url': avatar_url,
            'created_at': timezone.localtime(message.created_at).strftime('%H:%M'),
            'is_own': message.user_id == request.user.id,
        }

    def serialize_online_user(profile):
        return {
            'username': profile.user.username,
            'avatar_url': profile.photo.url if profile.photo else static('imgs/default_profile.jpg'),
            'profile_url': f'/profile/{profile.user.username}/',
            'last_seen': timezone.localtime(profile.last_seen).strftime('%H:%M') if profile.last_seen else '',
            'is_self': profile.user_id == request.user.id,
        }

    if request.method == 'POST':
        body = request.POST.get('body', '').strip()
        if not body:
            return JsonResponse({'error': 'Mesaj boş olamaz.'}, status=400)
        if len(body) > MAX_CHAT_MESSAGE_LENGTH:
            return JsonResponse({'error': f'Mesaj çok uzun (max {MAX_CHAT_MESSAGE_LENGTH} karakter).'}, status=400)

        recent_messages_count = OnlineChatMessage.objects.filter(
            user=request.user,
            created_at__gte=now - CHAT_RATE_LIMIT_WINDOW,
        ).count()
        if recent_messages_count >= CHAT_RATE_LIMIT_COUNT:
            return JsonResponse({'error': 'Çok hızlı yazıyorsun. Lütfen biraz bekle.'}, status=429)

        message = OnlineChatMessage.objects.create(
            user=request.user,
            body=body,
        )
        _advance_read_time(profile, message.created_at)
        return JsonResponse({'message': serialize_message(message), 'unread_count': 0}, status=201)

    after = request.GET.get('after')
    history = OnlineChatMessage.objects.select_related('user', 'user__userprofile').only(
        'body', 'created_at', 'user__username', 'user__userprofile__photo'
    )
    if after and after.isascii() and after.isdigit() and len(after) <= 19:
        messages = list(history.filter(id__gt=int(after)).order_by('id'))
    else:
        messages = list(history.order_by('-id')[:RECENT_MESSAGES_LIMIT])
        messages.reverse()

    mark_read = request.GET.get('mark_read') == '1'
    unread_count = 0 if mark_read else online_chat_unread_count_for_user(profile, request.user, now)
    if mark_read and messages:
        _advance_read_time(profile, max(message.created_at for message in messages))
    elif mark_read and not profile.online_chat_last_read_at:
        _advance_read_time(profile, now)

    payload = {
        'messages': [serialize_message(message) for message in messages],
        'unread_count': unread_count,
    }
    # Older clients expect the roster on every GET. New clients opt out between refreshes.
    if request.GET.get('roster') != '0':
        online_profiles = (
            UserProfile.objects.filter(last_seen__gte=now - ONLINE_WINDOW)
            .select_related('user').only('last_seen', 'photo', 'user__username')
            .order_by('-last_seen', 'user__username')
        )
        payload['online_users'] = [serialize_online_user(profile) for profile in online_profiles]
        payload['online_count'] = len(payload['online_users'])
    return JsonResponse(payload)
