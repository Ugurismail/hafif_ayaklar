from __future__ import annotations

import logging
import time
from datetime import timedelta

from django.core.cache import cache
from django.db import DatabaseError, connection
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone

from .models import UserProfile
from .visits import browser_id, finish_navigation, is_navigation


logger = logging.getLogger(__name__)
SLOW_VIEW_MS = 750
SLOW_LOGIN_MS = SLOW_VIEW_MS
SLOW_VIEWS = frozenset({
    'login', 'profile', 'user_profile', 'site_statistics', 'user_homepage', 'question_detail', 'single_answer',
    'message_list', 'message_detail', 'online_chat_messages', 'navbar_status',
    'search', 'search_suggestions', 'load_more_search_results', 'load_more_questions',
    'saved_collections_home', 'habit_tracker', 'habit_tracker_data', 'money_tracker_data',
})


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

        cpu_start = time.thread_time()
        started_at = time.perf_counter()
        with connection.execute_wrapper(measure_query):
            response = self.get_response(request)

        end = time.perf_counter()
        total_ms = (end - started_at) * 1000
        database_ms = database_seconds * 1000
        application_ms = max(0.0, total_ms - database_ms)
        view = getattr(getattr(request, 'resolver_match', None), 'view_name', None)
        if (total_ms >= SLOW_VIEW_MS and view in SLOW_VIEWS
                and not hasattr(request, 'login_phases')):
            # Never log form data, query strings, account IDs or header values.
            if view == 'user_homepage' and 'X-Home-Cards' in request.headers:
                view = 'home_cards'
            logger.info(
                'Slow view %s %s total=%.0fms cpu=%.0fms db=%.0fms queries=%d',
                view, request.method if request.method in ('GET', 'POST', 'HEAD') else 'OTHER',
                total_ms, (time.thread_time() - cpu_start) * 1000,
                database_ms, query_count,
            )
        view_timing = response.get('Server-Timing')
        response['Server-Timing'] = (
            f'app;dur={total_ms:.1f}, '
            f'db;dur={database_ms:.1f};desc="{query_count} queries", '
            f'python;dur={application_ms:.1f}'
            + (f', {view_timing}' if view_timing else '')
        )
        render_start = getattr(request, 'page_render_start', None)
        if render_start is not None:
            # Wall-clock phases include their SQL. Thread CPU overlaps both.
            response['Server-Timing'] += (
                f', page-data;dur={(render_start - started_at) * 1000:.1f}'
                f', page-render;dur={(end - render_start) * 1000:.1f}'
                f', page-cpu;dur={(time.thread_time() - cpu_start) * 1000:.1f}'
            )
        if response.status_code == 302 and hasattr(request, 'login_phases'):
            # These five elapsed intervals partition app time. CPU and SQL overlap them.
            auth_start, auth_end, session_end, auth_cpu, password_times = request.login_phases
            limit = getattr(request, 'login_limit_seconds', 0)
            phases = {
                'pre': max(0, auth_start - started_at - limit),
                'limit': limit,
                'auth': auth_end - auth_start,
                'session': session_end - auth_end,
                'post': end - session_end,
                'cpu': time.thread_time() - cpu_start,
                'auth-cpu': auth_cpu,
            }
            detail = ', '.join(f'login-{name};dur={seconds * 1000:.1f}' for name, seconds in phases.items())
            response['Server-Timing'] += ', ' + detail
            if total_ms >= SLOW_LOGIN_MS:
                # Keep password work (including one-time upgrades) out of client headers.
                work = ', '.join(f'login-{name};dur={seconds * 1000:.1f}'
                                 for name, seconds in password_times.items())
                logger.info('Slow login app=%.1fms db=%.1fms queries=%d %s', total_ms, database_ms,
                            query_count, ', '.join(filter(None, (detail, work))))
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
