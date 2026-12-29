from datetime import datetime, timezone
from unittest.mock import patch

from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .content_link_preload import preload_content_links
from .models import Answer, PinnedEntry, Question, QuestionRelationship, Reference, SavedItem, StartingQuestion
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

    def test_entry_dates_use_istanbul_day_first_across_year_boundary(self):
        Answer.objects.filter(pk=self.entry.pk).update(
            created_at=datetime(2025, 12, 31, 20, 45, tzinfo=timezone.utc),
            updated_at=datetime(2025, 12, 31, 21, 15, tzinfo=timezone.utc),
        )
        for url in ['/', reverse('question_detail', args=[self.topic.slug]),
                    reverse('single_answer', args=[self.topic.slug, self.entry.pk]), self.profile]:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertContains(response, '31.12.2025 23:45')
                if url != self.profile:
                    self.assertContains(response, '01.01.2026 00:15')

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

    def test_profile_renders_only_visible_previews_including_pin(self):
        from .answer_git import render_answer_content_html
        from .templatetags.custom_tags import truncate_math_safe

        text = '**İlk satır** ' + ('içerik ' * 220) + 'SON-BÖLÜM ' + self.marker
        self.entry.answer_text = text
        self.entry.save()
        PinnedEntry.objects.create(user=self.user, answer=self.entry)
        with patch('core.views.user_views.render_answer_content_html', wraps=render_answer_content_html) as render, \
                CaptureQueriesContext(connection) as queries:
            response = self.client.get(self.profile)
        self.assertEqual([call.args[0] for call in render.call_args_list],
                         [truncate_math_safe(text, 1000), truncate_math_safe(text, 500)])
        ref_table = connection.ops.quote_name(Reference._meta.db_table)
        self.assertFalse(any(f'FROM {ref_table} ' in query['sql'] for query in queries))
        self.assertContains(response, '<strong>İlk satır</strong>', count=2)
        self.assertNotContains(response, 'SON-BÖLÜM')
        for name in ('profile-links', 'profile-cards', 'profile-template'):
            self.assertIn(name + ';dur=', response['Server-Timing'])
        url = reverse('expanded_answer_content', args=[self.entry.pk]) + '?profile=1'
        self.assertContains(response, f'data-content-url="{url}"', count=2)
        full = self.client.get(url).json()['html']
        self.assertIn('SON-BÖLÜM', full)
        self.assertIn('Deneme kitabı', full)
        self.ref.metin_ismi = 'Yeni baskı'
        self.ref.save()
        self.assertIn('Yeni baskı', self.client.get(url).json()['html'])
        self.entry.delete()
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_profile_search_matches_the_tail_but_does_not_render_it_or_the_pin(self):
        from .answer_git import render_answer_content_html
        PinnedEntry.objects.create(user=self.user, answer=self.entry)
        long_entry = Answer.objects.create(user=self.user, question=self.topic,
                                           answer_text=('giriş ' * 225) + 'tail-match')
        self.client.logout()
        with patch('core.views.user_views.render_answer_content_html', wraps=render_answer_content_html) as render:
            response = self.client.get(self.profile, {'entry_q': 'tail-match', 'entries_only': '1'})
        self.assertEqual(render.call_count, 1)
        self.assertContains(response, reverse('single_answer', args=[self.topic.slug, long_entry.pk]))
        self.assertNotContains(response, 'tail-match')
        self.assertNotContains(response, 'delete-answer-btn')
        self.assertNotContains(response, 'Deneme kitabı')

    def test_short_profile_entries_match_previous_filters(self):
        from django.template import Context, Template
        sample = '**Evet** — (bkz:öne) @page-reader (ref:Test topic) $x$ -g- yazı -g-'
        self.entry.answer_text = sample
        self.entry.save()
        previous = Template(
            '{% load custom_tags %}{{ text|published_markdown:"default"|spoiler_link|bkz_link|'
            'tanim_link|reference_link|ref_link|mention_link|collapsible_images }}'
        )
        with preload_content_links([sample]):
            expected = previous.render(Context({'text': sample}))
        response = self.client.get(self.profile)
        self.assertContains(response, expected)
        self.assertNotContains(response, 'data-content-url=')
