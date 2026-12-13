from datetime import datetime, timedelta, timezone as tz
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser, User
from django.core.cache import cache
from django.db import OperationalError
from django.http import HttpResponse, JsonResponse
from django.test import Client, RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from .middleware import LastSeenMiddleware
from .models import DailyVisitor, VisitSession
from .visitor_statistics import visitor_report
from .visits import COOKIE, record_visit


HEADERS = {"HTTP_USER_AGENT": "Mozilla/5.0 Chrome/130", "HTTP_ACCEPT": "text/html"}
NOW = datetime(2026, 12, 10, 21, 2, tzinfo=tz.utc)  # 11 Dec, 00:02 in Istanbul


class VisitTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = User.objects.create_user("reader")
        self.url = reverse("about")
        self.confirm = reverse("confirm_visit")

    def guest(self):
        browser = Client(**HEADERS)
        page = browser.get(self.url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, self.confirm)
        self.assertTrue(page.cookies[COOKIE]["httponly"])
        self.assertEqual(browser.post(self.confirm).status_code, 204)
        return browser

    def test_no_anonymous_count_before_browser_confirmation_or_second_page(self):
        c = Client(enforce_csrf_checks=True, **HEADERS)
        c.get(self.url)
        self.assertEqual(c.post(self.confirm).status_code, 403)
        self.assertFalse(VisitSession.objects.exists())
        self.assertEqual(c.post(self.confirm, HTTP_X_CSRFTOKEN=c.cookies["csrftoken"].value).status_code, 204)
        self.assertEqual(VisitSession.objects.count(), 1)
        other = Client(**HEADERS)
        other.get(self.url)
        other.get(self.url)
        self.assertEqual(VisitSession.objects.count(), 2)

    def test_separate_browsers_same_ip_and_agent_then_different_network(self):
        client = self.guest()
        self.guest()
        client.get(self.url, REMOTE_ADDR="203.0.113.84", HTTP_CF_CONNECTING_IP="203.0.113.55")
        self.assertEqual(VisitSession.objects.count(), 2)
        self.assertEqual(visitor_report({})["today_visitors"]["guests"], 2)
        self.assertFalse(DailyVisitor.objects.exists())

    def test_account_login_promotes_guest_and_counts_multiple_devices_once(self):
        first = self.guest()
        for c in (first, Client(**HEADERS)):
            c.force_login(self.user)
            c.get(self.url)
        result = visitor_report({})["today_visitors"]
        self.assertEqual(result, {"members": 1, "guests": 0, "unique": 1})
        self.assertEqual(VisitSession.objects.count(), 2)

    def test_logout_and_account_switch_even_within_cache_window(self):
        c = self.guest()
        c.force_login(self.user)
        c.get(self.url)
        c.cookies.pop("sessionid")
        c.get(self.url)
        c.force_login(self.user)
        c.get(self.url)
        c.force_login(User.objects.create_user("second"))
        c.get(self.url)
        result = visitor_report({})["today_visitors"]
        self.assertEqual(result, {"members": 2, "guests": 0, "unique": 2})

    def test_expired_signed_cookie_requires_new_confirmation(self):
        c = self.guest()
        old = c.cookies[COOKIE].value
        with patch("django.core.signing.time.time", return_value=timezone.now().timestamp() + 31 * 86400):
            page = c.get(self.url)
        self.assertNotEqual(page.cookies[COOKIE].value, old)
        self.assertContains(page, self.confirm)
        self.assertEqual(VisitSession.objects.count(), 1)

    def test_invalid_cookie_is_not_a_visit(self):
        c = Client(**HEADERS)
        c.cookies[COOKIE] = "not-valid"
        c.post(self.confirm)
        self.assertFalse(VisitSession.objects.exists())
        c.get(self.url)
        self.assertNotEqual(c.cookies[COOKIE].value, "not-valid")
        self.assertFalse(VisitSession.objects.exists())

    def test_ignore_bots_prefetch_privacy_signals_and_excluded_routes(self):
        for changes in ({"HTTP_DNT": "1"}, {"HTTP_SEC_GPC": "1"}, {"HTTP_SEC_PURPOSE": "prefetch"},
                        {"HTTP_SEC_FETCH_DEST": "image"}, {"HTTP_USER_AGENT": "Googlebot/1"},
                        {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}):
            c = Client(**{**HEADERS, **changes})
            self.assertNotIn(COOKIE, c.get(self.url).cookies)
        c = Client(**HEADERS)
        c.force_login(self.user)
        self.assertNotIn(COOKIE, c.get(reverse("admin:login")).cookies)
        for changes in ({"HTTP_DNT": "1"}, {"HTTP_SEC_GPC": "1"}, {"HTTP_SEC_PURPOSE": "prefetch"},
                        {"HTTP_SEC_FETCH_DEST": "empty"}, {"HTTP_USER_AGENT": "Googlebot/1"}):
            response = c.get(reverse("site_statistics"), {"tab": "visitor-trend"}, **changes)
            self.assertNotIn(COOKIE, response.cookies)
            self.assertEqual(response.context["today_visitors"]["unique"], 0)
        self.assertFalse(VisitSession.objects.exists())

    def test_status_and_content_type_checked_before_tracking(self):
        for response in (HttpResponse(status=404), HttpResponse(status=302), HttpResponse(status=500),
                         JsonResponse({}), HttpResponse(headers={"Content-Disposition": "attachment"})):
            request = RequestFactory().get("/", **HEADERS)
            request.user = self.user
            result = LastSeenMiddleware(lambda req: response)(request)
            self.assertNotIn(COOKIE, result.cookies)
        self.assertFalse(VisitSession.objects.exists())

    def test_repeated_visit_skips_database_and_timeout_opens_new_session(self):
        request = RequestFactory().get("/", **HEADERS)
        request.user = AnonymousUser()
        with patch("django.utils.timezone.now", return_value=NOW):
            record_visit(request, "browser")
            with self.assertNumQueries(0):
                record_visit(request, "browser")
        cache.clear()
        with patch("django.utils.timezone.now", return_value=NOW + timedelta(minutes=30)):
            record_visit(request, "browser")
            self.assertEqual(VisitSession.objects.count(), 2)
            self.assertEqual(visitor_report({})["today_visitors"]["unique"], 1)

    def test_database_failure_does_not_break_page(self):
        c = self.guest()
        cache.clear()
        with self.assertLogs("core.visits", level="WARNING") as logs:
            with patch("core.visits.VisitSession.objects.filter", side_effect=OperationalError("private")):
                self.assertEqual(c.get(self.url).status_code, 200)
        self.assertEqual(logs.records[0].getMessage(), "Visitor measurement write failed (OperationalError)")

    def test_viewing_and_filtering_statistics_does_not_count_the_reader(self):
        self.client.force_login(self.user)
        url = reverse("site_statistics")
        for params in ({"tab": "visitor-trend"}, {"tab": "visitor-trend", "visitor_group": "week"}):
            page = self.client.get(url, params, **HEADERS)
            self.assertEqual(page.context["today_visitors"], {"members": 0, "guests": 0, "unique": 0})
            self.assertEqual(page.context["visitor_series"], [])
            self.assertNotIn(COOKIE, page.cookies)
            self.assertNotContains(page, self.confirm)
        self.assertFalse(VisitSession.objects.exists())

    def test_statistics_login_redirect_does_not_count_a_guest(self):
        response = self.client.get(reverse("site_statistics"), {"tab": "visitor-trend"}, follow=True, **HEADERS)
        self.assertEqual(response.resolver_match.url_name, "login")
        self.assertNotIn(COOKIE, self.client.cookies)
        self.assertNotContains(response, self.confirm)
        self.assertFalse(VisitSession.objects.exists())

    def test_homepage_counts_one_member_and_one_confirmed_guest(self):
        home = reverse("user_homepage")
        reader = Client(**HEADERS)
        reader.force_login(self.user)
        self.assertEqual(reader.get(home).status_code, 200)
        guest = Client(enforce_csrf_checks=True, **HEADERS)
        page = guest.get(home)
        self.assertContains(page, self.confirm)
        self.assertEqual(guest.post(self.confirm, HTTP_X_CSRFTOKEN=guest.cookies["csrftoken"].value).status_code, 204)
        for client in (reader, guest):
            client.get(home)
        viewer = Client(**HEADERS)
        viewer.force_login(User.objects.create_user("viewer"))
        page = viewer.get(reverse("site_statistics"), {"tab": "visitor-trend"})
        self.assertEqual(page.context["today_visitors"], {"members": 1, "guests": 1, "unique": 2})
        self.assertEqual([row["unique"] for row in page.context["visitor_series"]], [2])
        self.assertContains(page, "visitorTrendChart")
        self.assertEqual(VisitSession.objects.count(), 2)

    def test_first_page_then_statistics_counts_member_once_with_old_cookie(self):
        self.client.force_login(self.user)
        self.client.cookies[COOKIE] = "4d49b119-73b1-44c7-9617-14bf29467ee5"
        self.assertEqual(self.client.get(self.url, **HEADERS).status_code, 200)
        self.assertEqual(VisitSession.objects.count(), 1)
        page = self.client.get(reverse("site_statistics"), {"tab": "visitor-trend"}, **HEADERS)
        self.assertEqual(page.context["today_visitors"], {"members": 1, "guests": 0, "unique": 1})
        self.assertEqual(VisitSession.objects.count(), 1)

    def test_statistics_does_not_reclassify_guest_until_a_site_page_is_opened(self):
        c = self.guest()
        c.force_login(self.user)
        page = c.get(reverse("site_statistics"), {"tab": "visitor-trend"}, **HEADERS)
        self.assertEqual(page.context["today_visitors"], {"members": 0, "guests": 1, "unique": 1})
        c.get(reverse("user_homepage"))
        page = c.get(reverse("site_statistics"), {"tab": "visitor-trend"})
        self.assertEqual(page.context["today_visitors"], {"members": 1, "guests": 0, "unique": 1})
        self.assertEqual(VisitSession.objects.count(), 1)

    def test_statistics_show_only_three_audience_metrics(self):
        url = reverse("site_statistics")
        self.assertEqual(self.client.get(url).status_code, 302)
        self.guest()
        self.client.force_login(self.user)
        page = self.client.get(url, {"tab": "visitor-trend"}, **HEADERS)
        self.assertEqual(page.context["today_visitors"], {"members": 0, "guests": 1, "unique": 1})
        self.assertContains(page, "data-metric=", count=3)
        self.assertNotContains(page, "Nasıl sayılıyor")
        self.assertNotContains(page, "Önceki yöntemle")
        self.assertNotContains(page, "Seçtiğin dönemde tekrar")
        self.assertNotContains(page, "Şu an aktif")
        self.assertNotContains(page, "Toplam ziyaret")
        self.assertNotContains(page, "sessions")
        self.assertNotContains(page, "statistics/now/")


class ReportTests(TestCase):
    def setUp(self):
        self.day = timezone.localdate(NOW)
        self.user = User.objects.create_user("reader")

    def add(self, days, browser, member=None, minutes=0):
        at = NOW - timedelta(days=days, minutes=minutes)
        with patch("django.utils.timezone.now", return_value=at):
            return VisitSession.objects.create(date=timezone.localdate(at), visitor_hash="v2:" + browser, user=member)

    def report(self, group="day", span="7d"):
        with patch("django.utils.timezone.now", return_value=NOW):
            return visitor_report({"visitor_group": group, "visitor_range": span})

    def test_local_day_excludes_visits_before_midnight(self):
        self.add(0, "a", minutes=3)
        self.add(0, "b", minutes=6)
        self.add(0, "c", self.user)
        self.assertEqual(self.report()["today_visitors"], {"members": 1, "guests": 0, "unique": 1})

    def test_deduplicate_per_period_not_sum_of_daily_values(self):
        for i in (0, 1, 6):
            self.add(i, "one")
            self.add(i, "two", self.user)
        self.add(1, "three", self.user)
        self.add(7, "outside")
        self.add(-1, "future")
        daily = self.report()
        self.assertEqual(daily["visitor_summary"], {"guests": 1, "members": 1, "unique": 2})
        self.assertEqual([r["unique"] for r in daily["visitor_series"]], [2, 0, 0, 0, 0, 2, 2])
        self.assertEqual([r["unique"] for r in self.report("week")["visitor_series"]], [2, 2])
        self.assertEqual([r["unique"] for r in self.report("month")["visitor_series"]], [2])
        self.assertEqual(self.report("month", "all")["visitor_summary"]["unique"], 3)

    def test_guest_not_double_counted_if_signed_in_during_period(self):
        self.add(1, "one")
        self.add(0, "one", self.user)
        self.assertEqual(self.report()["visitor_summary"]["unique"], 1)
        self.assertEqual(self.report()["visitor_series"][0]["guests"], 1)

    def test_old_data_preserved_and_separate(self):
        DailyVisitor.objects.create(date=self.day, visitor_hash="a" * 64)
        VisitSession.objects.create(date=self.day, visitor_hash="a" * 64)
        empty = self.report("invalid", "invalid")
        self.assertEqual(empty["selected_visitor_range"], "30d")
        self.assertEqual(empty["selected_visitor_group"], "day")
        self.assertEqual(empty["visitor_series"], [])
        self.assertNotIn("legacy_days", empty)
        self.assertEqual(empty["visitor_summary"]["unique"], 0)
        self.client.force_login(self.user)
        resp = self.client.get(reverse("site_statistics"), {"tab": "visitor-trend"})
        self.assertNotContains(resp, "Önceki yöntemle")
        self.assertNotContains(resp, "Nasıl sayılıyor")
        self.assertNotContains(resp, "yeni yöntemle")
        self.assertEqual(DailyVisitor.objects.count(), 1)
        self.assertNotContains(resp, "a" * 64)
