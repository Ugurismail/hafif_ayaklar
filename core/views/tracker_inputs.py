"""Input shared by the personal trackers and attendance forms."""

import json

from django.utils.dateparse import parse_date


def request_payload(request):
    try:
        payload = json.loads(request.body.decode('utf-8'))
    except (ValueError, RecursionError):
        return None
    return payload if isinstance(payload, dict) else None


def tracker_date(value):
    """Return None for malformed or impossible dates, including out-of-range years."""
    try:
        day = parse_date(str(value))
    except (ValueError, OverflowError):
        return None
    return day if day and day.year >= 1000 else None
