"""Aggregate the measured audience without exposing identifiers to the page."""
from datetime import timedelta

from django.db.models import Count, Min, Q
from django.db.models.functions import TruncMonth, TruncWeek
from django.utils import timezone

from .models import DailyVisitor, VisitSession
from .visits import PREFIX


RANGES = {"7d": "Son 7 gün", "30d": "Son 30 gün", "90d": "Son 90 gün",
          "365d": "Son 365 gün", "all": "Tüm zamanlar"}
GROUPS = {"day": "Günlük", "week": "Haftalık", "month": "Aylık"}
MONTHS = ("Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara")


def _visits():
    return VisitSession.objects.filter(visitor_hash__startswith=PREFIX).order_by()


def _counts():
    # An account can visit on several browsers. A browser that signed in
    # during this exact period must not also increase the guest estimate.
    return {
        "members": Count("user_id", distinct=True),
        "guests": Count("visitor_hash", distinct=True) - Count(
            "visitor_hash", distinct=True, filter=Q(user_id__isnull=False)),
    }


def _summary(visits):
    row = visits.aggregate(**_counts())
    return {**row, "unique": row["members"] + row["guests"]}


def _period(day, group):
    if group == "week":
        return day - timedelta(days=day.weekday())
    return day.replace(day=1) if group == "month" else day


def _next(start, group):
    if group == "month":
        return (start + timedelta(days=32)).replace(day=1)
    return start + timedelta(days=7 if group == "week" else 1)


def _label(start, end):
    def short(d):
        return f"{d.day} {MONTHS[d.month - 1]}"
    if start == end:
        return f"{short(start)} {start.year}"
    if start.year != end.year:
        return f"{short(start)} {start.year} – {short(end)} {end.year}"
    return f"{short(start)} – {short(end)} {end.year}"


def _series(visits, start, today, group):
    if not start:
        return []
    if group == "day":
        field = "date"
    else:
        field = "period"
        visits = visits.annotate(period=(TruncWeek if group == "week" else TruncMonth)("date"))
    grouped = visits.values(field).annotate(**_counts())
    by_period = {row[field]: row for row in grouped}
    cursor = _period(start, group)
    result = []
    while cursor <= today:
        following = _next(cursor, group)
        row = by_period.get(cursor, {})
        members, guests = row.get("members", 0), row.get("guests", 0)
        result.append({
            "label": _label(max(start, cursor), min(today, following - timedelta(days=1))),
            "unique": members + guests, "members": members, "guests": guests,
        })
        cursor = following
    return result


def visitor_report(params):
    now = timezone.now()
    today = timezone.localdate(now)
    span = params.get("visitor_range")
    group = params.get("visitor_group")
    span = span if span in RANGES else "30d"
    group = group if group in GROUPS else "day"
    visits = _visits().filter(date__lte=today)
    legacy = DailyVisitor.objects.filter(date__lte=today)
    # Never present days before the first measurement as observed zeroes.
    start = visits.aggregate(first=Min("date"))["first"]
    if span != "all":
        since = today - timedelta(days=int(span[:-1]) - 1)
        visits = visits.filter(date__gte=since)
        legacy = legacy.filter(date__gte=since)
        if start:
            start = max(since, start)
    return {
        "today_visitors": _summary(visits.filter(date=today)),
        "visitor_time": timezone.localtime(now),
        "visitor_range_options": RANGES.items(),
        "visitor_group_options": GROUPS.items(),
        "selected_visitor_range": span,
        "selected_visitor_group": group,
        "visitor_dates": _label(start, today) if start else "",
        "visitor_summary": _summary(visits),
        "visitor_series": _series(visits, start, today, group),
        "legacy_days": legacy.values("date").annotate(total=Count("pk")).order_by("-date"),
    }
