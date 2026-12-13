from __future__ import annotations

import time
from datetime import timedelta

from django.core.cache import cache
from django.db import DatabaseError, connection
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone

from .models import UserProfile
from .visits import browser_id, finish_navigation, is_navigation


class ServerTimingMiddleware:
    """Expose aggregate application and database timing without SQL details."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        query_count = 0
        database_seconds = 0.0

        def measure_query(execute, sql, params, many, context):
            nonlocal query_count, database_seconds
            started_at = time.perf_counter()
            try:
                return execute(sql, params, many, context)
            finally:
                query_count += 1
                database_seconds += time.perf_counter() - started_at

        started_at = time.perf_counter()
        with connection.execute_wrapper(measure_query):
            response = self.get_response(request)

        total_ms = (time.perf_counter() - started_at) * 1000
        database_ms = database_seconds * 1000
        application_ms = max(0.0, total_ms - database_ms)
        view_timing = response.get('Server-Timing')
        response['Server-Timing'] = (
            f'app;dur={total_ms:.1f}, '
            f'db;dur={database_ms:.1f};desc="{query_count} queries", '
            f'python;dur={application_ms:.1f}'
            + (f', {view_timing}' if view_timing else '')
        )
        return response


class CustomErrorPagesMiddleware:
    """
    Forces custom 404 pages on hosted environments even if DEBUG=True.

    This avoids Django's technical 404 pages leaking into production if DEBUG
    is accidentally enabled on the server.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if self._should_use_custom_errors(request) and getattr(response, "status_code", None) == 404:
            return render(request, "404.html", status=404)
        return response

    def process_exception(self, request, exception):
        if self._should_use_custom_errors(request) and isinstance(exception, Http404):
            return render(request, "404.html", status=404)
        return None

    @staticmethod
    def _should_use_custom_errors(request):
        try:
            host = (request.get_host() or "").split(":", 1)[0].lower()
        except Exception:
            host = ""
        return host not in {"127.0.0.1", "localhost"}


class LastSeenMiddleware:
    """
    Tracks authenticated users' "last active" time.

    Notes:
    - This is not "last_login". It updates while the user is browsing the site.
    - Updates are throttled to avoid a DB write on every request.
    """

    THROTTLE_DELTA = timedelta(minutes=1)

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        eligible = is_navigation(request)
        browser = browser_id(request) if eligible else None
        if eligible and not browser and not request.user.is_authenticated:
            request.confirm_guest_visit = True
        response = self.get_response(request)
        if not request.resolver_match or request.resolver_match.url_name != "confirm_visit":
            self._update_last_seen(request)
        if eligible:
            finish_navigation(request, response, browser)
        return response

    def _update_last_seen(self, request):
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            return

        throttle_seconds = int(self.THROTTLE_DELTA.total_seconds())
        if not cache.add(f"last-seen:{user.id}", True, throttle_seconds):
            return

        now = timezone.now()
        try:
            updated = UserProfile.objects.filter(user_id=user.id).update(last_seen=now)
            if updated == 0:
                UserProfile.objects.get_or_create(user_id=user.id, defaults={"last_seen": now})
        except DatabaseError:
            return
