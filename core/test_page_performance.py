from unittest.mock import patch

from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .content_link_preload import preload_content_links
from .models import Answer, Question, QuestionRelationship, Reference, SavedItem, StartingQuestion
from .templatetags.custom_tags import extract_bibliography, ref_link, reference_link, tanim_link
from .views.site_views import _attach_homepage_answer_content


class ContentPagePerformanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username='page-reader')
        cls.other = User.objects.create_user(username='other-reader')
        cls.topic = Question.objects.create(user=cls.user, question_text='Test topic')
        cls.ref = Reference.objects.create(
            author_surname='Yazar', author_name='Ad', year=2026,
            metin_ismi='Deneme kitabı', rest='Yayınevi', created_by=cls.user,
        )
        cls.marker = f'(kaynak:{cls.ref.pk}, sayfa:4) (ref:Test topic)'
        cls.entry = Answer.objects.create(user=cls.user, question=cls.topic, answer_text=cls.marker)
        cls.profile = reverse('user_profile', args=[cls.user.username])

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.client.force_login(self.user)

    def test_cached_long_card_skips_truncation(self):
        self.entry.answer_text = 'uzun ' * 300
        _attach_homepage_answer_content([self.entry])
        first = self.entry.card_rendered_html
        with patch('core.views.site_views.truncate_math_safe') as truncate:
            _attach_homepage_answer_content([self.entry])
        truncate.assert_not_called()
        self.assertEqual(first, self.entry.card_rendered_html)

    def test_followed_entries_do_not_duplicate_topics_or_expose_other_map_counts(self):
        self.user.userprofile.following.add(self.other.userprofile)
        child = Question.objects.create(user=self.user, question_text='Child')
        StartingQuestion.objects.create(user=self.user, question=self.topic)
        StartingQuestion.objects.create(user=self.user, question=child)
        for author in (self.user, self.other):
            QuestionRelationship.objects.create(user=author, parent=self.topic, child=child)
            Answer.objects.create(user=self.other, question=self.topic, answer_text=author.username)
        response = self.client.get('/', {'followed': '1'})
        self.assertEqual(list(response.context['all_questions_page']), [self.topic])
        roots = list(response.context['starting_questions'])
        self.assertEqual([(root.question_id, root.total_subquestions) for root in roots], [(self.topic.pk, 1)])

    def test_repeated_citations_have_one_reference_select_per_page(self):
        for _ in range(6):
            Answer.objects.create(user=self.user, question=self.topic, answer_text=self.marker)
        for path in (reverse('question_detail', args=[self.topic.slug]),
                     reverse('single_answer', args=[self.topic.slug, self.entry.pk]), self.profile):
            with self.subTest(path=path), CaptureQueriesContext(connection) as queries:
                response = self.client.get(path)
                self.assertContains(response, 'Deneme kitabı')
                ref_table = connection.ops.quote_name(Reference._meta.db_table)
                self.assertEqual(sum(f'FROM {ref_table} ' in q['sql'] for q in queries), 1)

    def test_oversized_numeric_markers_are_left_as_text(self):
        raw = ' '.join(
            f'(k:{digits}) (t:Test:{digits})' for digits in ('1' * 5000, str(2 ** 63))
        )
        with preload_content_links([raw]):
            self.assertEqual(reference_link(raw), raw)
            self.assertEqual(tanim_link(raw), raw)
            self.assertEqual(extract_bibliography(raw), [])

    def test_large_marker_sets_and_nested_lookups_keep_their_scope(self):
        labels = [f'(r:topic {i})' for i in range(1050)]
        with preload_content_links(labels + [self.marker]):
            with preload_content_links([]):
                self.assertIsNone(extract_bibliography(self.marker)[0]['reference'])
            with self.assertNumQueries(0):
                self.assertIn(self.topic.slug, ref_link(self.marker))
                self.assertEqual(extract_bibliography(self.marker)[0]['reference'], self.ref)

    def test_saved_page_excludes_orphans_and_hydrates_only_visible_entries(self):
        ct = ContentType.objects.get_for_model(Answer)
        for i in range(12):
            answer = Answer.objects.create(user=self.other, question=self.topic, answer_text=f'Saved {i}')
            SavedItem.objects.create(user=self.user, content_type=ct, object_id=answer.pk)
        SavedItem.objects.create(user=self.user, content_object=self.topic)
        SavedItem.objects.create(user=self.user, content_type=ct, object_id=999999)
        SavedItem.objects.create(user=self.user, content_object=self.ref)
        SavedItem.objects.update(saved_at=SavedItem.objects.first().saved_at)
        with patch.object(Answer, 'from_db', wraps=Answer.from_db) as hydrate:
            page = self.client.get(self.profile, {'tab': 'kaydedilenler'}).context['saved_items_page']
        self.assertEqual(page.paginator.count, 13)
        self.assertEqual(page[0], {'type': 'question', 'object': self.topic})
        self.assertEqual(hydrate.call_count, 4)
        self.assertEqual(page[1]['object'].answer_text, 'Saved 11')
        last = self.client.get(self.profile, {'tab': 'kaydedilenler', 's_page': 3})
        self.assertEqual(len(last.context['saved_items_page']), 3)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.profile, {'tab': 'kaydedilenler'}).status_code, 403)
