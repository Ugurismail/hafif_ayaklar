from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .models import Answer, Question, Reference, VisitSession, Vote
from .views.site_views import STATISTICS_TABS


class StatisticsTabTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.viewer = User.objects.create_user("viewer")
        self.author = User.objects.create_user("author")
        self.client.force_login(self.viewer)
        self.url = reverse("site_statistics")
        self.question = Question.objects.create(user=self.author, question_text="İlk başlık")
        self.answer = Answer.objects.create(user=self.author, question=self.question, answer_text="Işık kitap")

    def test_tabs_request_only_the_selected_panel_and_do_not_record_visits(self):
        for tab in STATISTICS_TABS:
            with self.subTest(tab=tab):
                response = self.client.get(self.url, {"tab": tab}, HTTP_USER_AGENT="Mozilla/5.0")
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'role="region" aria-labelledby="' + tab + '-tab"')
                self.assertContains(response, 'aria-current="page"', count=1)
                self.assertContains(response, 'class="tab-pane show active"', count=1)
                self.assertContains(response, 'href="?tab=visitor-trend"')
        self.assertFalse(VisitSession.objects.exists())

    def test_invalid_tab_falls_back_to_word_analysis_and_keeps_search(self):
        response = self.client.get(self.url, {"tab": "unknown", "search_word": "IŞIK"})
        self.assertEqual(response.context["active_tab"], "word-analysis")
        self.assertEqual(response.context["search_word_count"], 1)
        self.assertContains(response, "search_word=I%C5%9EIK")
        self.assertNotContains(response, "visitor_statistics.js")

    def test_visitor_filters_skip_text_and_reference_scans(self):
        with patch("core.views.site_views.word_tokens", side_effect=AssertionError), \
                patch("core.views.site_views.build_reference_usage_counts", side_effect=AssertionError), \
                CaptureQueriesContext(connection) as queries:
            response = self.client.get(self.url, {"tab": "visitor-trend", "visitor_range": "7d"})
        self.assertEqual(response.context["selected_visitor_range"], "7d")
        self.assertNotContains(response, "referenceSearch")
        sql = " ".join(query["sql"].lower() for query in queries)
        self.assertNotIn("answer_text", sql)
        self.assertNotIn("core_reference", sql)

    def test_general_counts_authors_once_and_preserves_word_and_vote_totals(self):
        second = User.objects.create_user("second")
        Question.objects.create(user=self.author, question_text="Başlık")
        Answer.objects.create(user=second, question=self.question, answer_text="Başka bir yanıt")
        Vote.objects.create(user=self.viewer, content_object=self.answer, value=1)
        Vote.objects.create(user=self.viewer, content_object=self.question, value=-1)
        with patch("core.views.site_views.visitor_report", side_effect=AssertionError):
            data = self.client.get(self.url, {"tab": "general"}).context
        self.assertEqual(data["user_count"], 2)
        self.assertEqual(data["avg_entries_per_user"], 2)
        self.assertEqual((data["total_questions"], data["total_answers"]), (2, 2))
        self.assertEqual((data["total_likes"], data["total_dislikes"]), (1, 1))
        self.assertEqual(data["total_words"], 8)
        self.assertEqual(data["today_visitors"]["unique"], 0)

    def test_more_liked_answers_do_not_add_author_or_question_queries(self):
        url = self.url + "?tab=questions-answers"
        self.client.get(url)
        with CaptureQueriesContext(connection) as one:
            self.client.get(url)
        for num in range(4):
            question = Question.objects.create(user=self.author, question_text=f"Konu {num}")
            Answer.objects.create(user=self.author, question=question, answer_text=f"Yanıt {num}")
        with CaptureQueriesContext(connection) as five:
            response = self.client.get(url)
        self.assertContains(response, "Yanıt 3")
        self.assertLessEqual(len(five), len(one))

    def test_references_preserve_usage_and_tie_break_on_second_page(self):
        refs = [Reference.objects.create(author_surname=f"Test{i}", author_name="Örnek", year=2020,
                                         rest="Kitap", created_by=self.author) for i in range(22)]
        self.answer.answer_text = f"(kaynak:{refs[0].pk}) (kaynak:{refs[0].pk})"
        self.answer.save()
        first = self.client.get(self.url, {"tab": "references"}).context["top_references"]
        self.assertEqual((first[0].pk, first[0].usage_count), (refs[0].pk, 2))
        self.assertEqual(first[1].pk, refs[-1].pk)
        second = self.client.get(self.url, {"tab": "references", "reference_page": "2"}).context["top_references"]
        self.assertEqual([ref.pk for ref in second], [refs[2].pk, refs[1].pk])
