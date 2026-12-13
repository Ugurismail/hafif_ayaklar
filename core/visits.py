"""First-party visit measurement. No IP addresses, URLs or user agents are stored."""
import logging
from datetime import timedelta
from uuid import UUID, uuid4

from django.conf import settings
from django.core.cache import cache
from django.db import DatabaseError
from django.http import HttpResponse
from django.utils import timezone
from django.utils.cache import patch_cache_control
from django.utils.crypto import salted_hmac
from django.views.decorators.http import require_POST

from .models import VisitSession


logger = logging.getLogger(__name__)

COOKIE = "_visit_token"
COOKIE_AGE = 30 * 24 * 60 * 60
SALT = "visits.browser.v2"
INACTIVITY = timedelta(minutes=30)
PREFIX = "v2:"
EXCLUDED = ("/admin/", "/statistics/visit/", "/static/", "/media/", "/.well-known/")
BOT_MARKERS = (
    "bot", "crawler", "spider", "slurp", "baiduspider", "yandex", "duckduckbot",
    "bingpreview", "facebookexternalhit", "twitterbot", "linkedinbot", "telegrambot",
    "discordbot", "whatsapp", "bytespider", "gptbot", "chatgpt-user", "claudebot",
    "claude-web", "anthropic-ai", "perplexitybot", "ccbot", "applebot",
    "google-extended", "headlesschrome", "phantomjs", "playwright", "python-requests",
    "httpx", "aiohttp", "curl", "wget", "go-http-client", "node-fetch", "scrapy",
    "meta-externalagent", "meta-externalfetcher", "lighthouse", "uptimerobot",
)


def accepts_measurement(request):
    agent = request.headers.get("User-Agent", "").strip().lower()
    return bool(agent and not any(marker in agent for marker in BOT_MARKERS)
                and request.headers.get("DNT") != "1" and request.headers.get("Sec-GPC") != "1")


def is_navigation(request):
    path = request.path_info.lower()
    if (request.method != "GET" or path.startswith(EXCLUDED)
            or path in ("/favicon.ico", "/robots.txt", "/sitemap.xml")
            or request.headers.get("X-Requested-With") == "XMLHttpRequest"
            or request.headers.get("Sec-Fetch-Dest", "document").lower() != "document"):
        return False
    for name in ("Purpose", "Sec-Purpose", "Sec-Fetch-Purpose", "X-Purpose"):
        value = request.headers.get(name, "").lower()
        if "prefetch" in value or "prerender" in value:
            return False
    accept = request.headers.get("Accept", "").lower()
    return (not accept or "text/html" in accept or "application/xhtml+xml" in accept) and accepts_measurement(request)


def browser_id(request):
    value = request.get_signed_cookie(COOKIE, default="", salt=SALT, max_age=COOKIE_AGE)
    try:
        return UUID(value).hex if value else None
    except ValueError:
        return None


def prepare_navigation(request):
    if not is_navigation(request):
        return
    existing = browser_id(request)
    request.visit_browser = existing or uuid4().hex
    request.issue_visit_cookie = not existing
    request.confirm_guest_visit = not existing and not request.user.is_authenticated


def record_navigation(request):
    # The statistics view needs the signed-in reader in its first result.
    # Other pages wait until the response is known to be a successful document.
    browser = getattr(request, "visit_browser", None)
    if browser and not getattr(request, "visit_recorded", False):
        record_visit(request, browser)
        request.visit_recorded = True


def finish_navigation(request, response):
    """Issue a signed cookie only on an actual, successful HTML page."""
    if not getattr(request, "visit_browser", None):
        return
    match = request.resolver_match
    if (response.status_code != 200 or response.streaming
            or response.get("Content-Type", "").partition(";")[0].lower() not in ("text/html", "application/xhtml+xml")
            or "attachment" in response.get("Content-Disposition", "").lower()
            or (match and "admin" in match.app_names)):
        return
    if request.issue_visit_cookie:
        response.set_signed_cookie(COOKIE, request.visit_browser, salt=SALT, max_age=COOKIE_AGE,
                                   secure=settings.SESSION_COOKIE_SECURE, httponly=True, samesite="Lax")
        patch_cache_control(response, private=True)
        if request.confirm_guest_visit:
            # A single anonymous GET can be a scanner. Wait for our visible
            # page's confirmation, or the next page with the signed cookie.
            return
    record_navigation(request)


@require_POST
def confirm_visit(request):
    # Standard CSRF middleware also applies to this endpoint.
    browser = browser_id(request)
    if browser and accepts_measurement(request):
        record_visit(request, browser)
    return HttpResponse(status=204)


def record_visit(request, browser):
    now = timezone.now()
    day = timezone.localdate(now)
    user_id = request.user.pk if request.user.is_authenticated else None
    key = PREFIX + salted_hmac(SALT, browser, algorithm="sha256").hexdigest()[:48]
    throttle = f"visit:{day}:{key}"
    if cache.get(throttle) == (user_id or 0):
        return
    try:
        # Use the existing (date, visitor_hash) index. A login converts the
        # current guest session. Logout or account switching starts a fresh one.
        last = VisitSession.objects.filter(date=day, visitor_hash=key).order_by("-pk").first()
        if (last and now - last.last_seen_at < INACTIVITY
                and last.user_id in (None, user_id)):
            VisitSession.objects.filter(pk=last.pk, user_id=last.user_id).update(
                last_seen_at=now, user_id=user_id,
            )
        else:
            # Concurrent tabs that observed the same previous session share
            # the next UUID via the unique constraint, also across workers.
            seed = f"{key}:{day}:{last.pk if last else 0}:{user_id or 0}"
            token = UUID(salted_hmac("visits.session.v2", seed, algorithm="sha256").hexdigest()[:32])
            VisitSession.objects.get_or_create(
                visit_token=token, defaults={"date": day, "visitor_hash": key, "user_id": user_id},
            )
    except DatabaseError as exc:
        # Report the failure without logging user, cookie or query details.
        logger.warning("Visitor measurement write failed (%s)", type(exc).__name__)
        return
    cache.set(throttle, user_id or 0, 30)
