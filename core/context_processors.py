# core/context_processors.py

from django.conf import settings
from django.utils.functional import SimpleLazyObject


def navbar_unread_counts(request):
    if not request.user.is_authenticated:
        return {}
    from django.db.models import Count, Subquery
    from .models import Message, Notification
    from django.contrib.auth.models import User

    # Read both badges in a single round trip, only if the navbar is rendered.
    def count_for(model):
        return Subquery(model.objects.filter(recipient=request.user, is_read=False)
                        .order_by().values('recipient_id').annotate(n=Count('pk')).values('n'))

    counts = SimpleLazyObject(lambda: User.objects.filter(pk=request.user.pk)
        .values(notices=count_for(Notification), messages=count_for(Message)).get())
    return {
        'unread_notification_count': SimpleLazyObject(lambda: counts['notices'] or 0),
        'unread_message_count': SimpleLazyObject(lambda: counts['messages'] or 0),
    }


def static_asset_version(request):
    return {'STATIC_ASSET_VERSION': getattr(settings, 'STATIC_ASSET_VERSION', '1')}


def google_analytics(request):
    ga_id = (getattr(settings, 'GOOGLE_ANALYTICS_ID', '') or '').strip()
    try:
        host = (request.get_host() or '').split(':', 1)[0].lower()
    except Exception:
        host = ''

    enabled = bool(ga_id) and host not in {'127.0.0.1', 'localhost'}
    return {
        'GOOGLE_ANALYTICS_ID': ga_id if enabled else '',
        'GOOGLE_ANALYTICS_ENABLED': enabled,
    }
