from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from core.models import Answer, Question, SiteWordSnapshot
from core.word_statistics import excluded_word_set, rebuild_word_snapshot, word_tokens


class WordNormalizationTests(SimpleTestCase):
    def test_turkish_case_and_decomposed_letters_share_tokens(self):
        self.assertEqual(word_tokens('İNSAN insan IŞIK ışık I\u0307nsan'),
                         ['insan', 'insan', 'ışık', 'ışık', 'insan'])
        self.assertEqual(excluded_word_set(' İNSAN , ,  IŞIK  , insan'), {'insan', 'ışık'})


class WordStatisticsTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.author = User.objects.create_user(username='word-stat-reader')
        self.question = Question.objects.create(user=self.author, question_text='Okuma')
        self.entry = Answer.objects.create(user=self.author, question=self.question,
                                          answer_text='İNSAN insan ve kitap kitap kitap IŞIK ışık')
        Answer.objects.create(user=self.author, question=self.question, answer_text='kitap ve insan')
        self.client.force_login(self.author)
        self.site = reverse('site_statistics')
        self.profile = reverse('user_profile', args=[self.author.username])

    def test_site_exclusions_only_filter_frequency_list_not_search_or_totals(self):
        before = self.client.get(self.site).context
        response = self.client.get(self.site, {'exclude_words': ' insan , ve ', 'search_word': 'İNSAN'})
        self.assertEqual(response.context['search_word_count'], 3)
        top = dict(response.context['top_words'])
        self.assertNotIn('insan', top)
        self.assertNotIn('ve', top)
        self.assertEqual(top['kitap'], 4)
        for key in ['total_questions', 'total_answers', 'total_words', 'total_characters',
                    'avg_words_per_entry', 'avg_chars_per_entry']:
            self.assertEqual(response.context[key], before[key], key)
        self.entry.refresh_from_db()
        self.assertIn('İNSAN insan ve kitap', self.entry.answer_text)

    def test_site_search_handles_turkish_case_and_exact_words(self):
        for word, expected in [('İNSAN', 3), ('insan', 3), ('IŞIK', 2), ('kitap', 4), ('kita', 0)]:
            response = self.client.get(self.site, {'search_word': word, 'exclude_words': word})
            self.assertEqual(response.context['search_word_count'], expected)

    def test_profile_exclusions_preserve_search_other_words_and_entry_totals(self):
        before = self.client.get(self.profile, {'tab': 'kelimeler'}).context
        response = self.client.get(self.profile, {
            'tab': 'kelimeler', 'exclude_words': 'İNSAN, ve', 'search_word': 'insan',
        })
        self.assertEqual(response.context['search_word_count'], 3)
        self.assertNotIn('insan', dict(response.context['top_words']))
        self.assertEqual(dict(response.context['top_words'])['kitap'], 4)
        for key in ['total_entries', 'total_words', 'total_chars', 'avg_words_per_entry']:
            self.assertEqual(response.context[key], before[key], key)
        later = self.client.get(self.profile, {'tab': 'kelimeler', 'search_word': 'İNSAN'})
        self.assertEqual(later.context['search_word_count'], 3)
        self.assertNotIn('insan', dict(later.context['top_words']))
        restored = self.client.get(self.profile, {'tab': 'kelimeler', 'include_word': 'İNSAN'})
        self.assertEqual(dict(restored.context['top_words'])['insan'], 3)

    def test_visitor_exclusions_do_not_change_authors_preferences(self):
        other = User.objects.create_user(username='word-stat-visitor')
        self.client.force_login(other)
        self.client.get(self.profile, {'tab': 'kelimeler', 'exclude_word': 'kitap'})
        self.author.userprofile.refresh_from_db()
        self.assertEqual(self.author.userprofile.excluded_words, '')

    def test_prewarmed_summary_never_loads_vocabulary_or_rescans_entries(self):
        call_command('rebuild_word_statistics', stdout=StringIO())
        with patch('core.word_statistics.word_tokens', side_effect=AssertionError):
            with CaptureQueriesContext(connection) as queries:
                before = self.client.get(self.site).context
                general = self.client.get(self.site, {'tab': 'general'}).context
            self.assertEqual(before['total_words'], general['total_words'])
            sql = ' '.join(q['sql'].lower() for q in queries)
            self.assertNotIn('vocabulary', sql)
            self.assertNotIn('answer_text', sql)
            filtered = self.client.get(self.site, {'search_word': 'insan', 'exclude_words': 'kitap'})
            self.assertEqual(filtered.context['search_word_count'], 3)
            self.assertNotIn('kitap', dict(filtered.context['top_words']))
            self.assertEqual(dict(self.client.get(self.site).context['top_words'])['kitap'], 4)

    def test_snapshot_tracks_saves_bulk_edits_deletes_and_rollback(self):
        def count():
            return self.client.get(self.site, {'search_word': 'yeni'}).context['search_word_count']

        self.assertEqual(count(), 0)
        self.entry.answer_text = 'yeni'
        self.entry.save(update_fields=['answer_text'])
        self.assertEqual(count(), 1)
        Question.objects.filter(pk=self.question.pk).update(question_text='Yeni yeni')
        self.assertEqual(count(), 3)
        with transaction.atomic():
            self.entry.delete()
            self.assertEqual(count(), 2)
            transaction.set_rollback(True)
        self.assertEqual(count(), 3)
        Answer.objects.bulk_create([Answer(user=self.author, question=self.question, answer_text='Yeni')])
        self.assertEqual(count(), 4)
        self.question.delete()
        self.assertEqual(count(), 0)

    def test_old_generation_cannot_overwrite_concurrent_edit(self):
        self.client.get(self.site)
        snapshot = SiteWordSnapshot.objects.get(pk=1)
        self.entry.save(update_fields=['upvotes'])
        self.assertEqual(SiteWordSnapshot.objects.get(pk=1).generation, snapshot.generation)
        Answer.objects.filter(pk=self.entry.pk).update(answer_text='son değişiklik')
        self.assertFalse(rebuild_word_snapshot(snapshot))
        self.assertFalse(SiteWordSnapshot.objects.get(pk=1).summary)

    def test_only_appended_rows_are_tokenized_and_full_rebuild_agrees(self):
        self.client.get(self.site)
        extra = Question.objects.create(user=self.author, question_text='Yeni konu')
        Answer.objects.create(user=self.author, question=extra, answer_text='Yeni insan')
        with patch('core.word_statistics.word_tokens', wraps=word_tokens) as tokens:
            summary = self.client.get(self.site).context
            self.assertEqual([args[0][0] for args in tokens.call_args_list], ['Yeni konu', 'Yeni insan'])
        self.assertEqual(dict(summary['top_words'])['insan'], 4)
        self.assertEqual(self.client.get(self.site, {'search_word': 'yeni'}).context['search_word_count'], 2)
        call_command('rebuild_word_statistics', stdout=StringIO())
        rebuilt = self.client.get(self.site).context
        for key in ['total_words', 'total_characters', 'total_questions', 'total_answers']:
            self.assertEqual(summary[key], rebuilt[key])
        self.assertEqual(dict(summary['top_words']), dict(rebuilt['top_words']))

    def test_insert_behind_cursor_does_not_lose_text(self):
        Question.objects.create(pk=self.question.pk + 10, user=self.author, question_text='Yüksek sıra')
        self.client.get(self.site)
        Question.objects.create(pk=self.question.pk + 5, user=self.author, question_text='Geciken')
        self.assertEqual(self.client.get(self.site, {'search_word': 'geciken'}).context['search_word_count'], 1)

    def test_appending_a_title_keeps_tied_words_in_full_scan_order(self):
        self.client.get(self.site)
        Question.objects.create(user=self.author, question_text='Yeni yeni başlık')

        def ranking(**filters):
            return self.client.get(self.site, filters).context['top_words']

        incremental = ranking()
        filtered = ranking(exclude_words='insan, kitap')
        self.assertLess(incremental.index(('yeni', 2)), incremental.index(('ve', 2)))
        call_command('rebuild_word_statistics', stdout=StringIO())
        self.assertEqual(incremental, ranking())
        self.assertEqual(filtered, ranking(exclude_words='insan, kitap'))

    def test_concurrent_change_retries_before_returning_statistics(self):
        def edit_during_scan(text):
            if text == self.entry.answer_text:
                Answer.objects.filter(pk=self.entry.pk).update(answer_text='sonuç')
            return word_tokens(text)

        with patch('core.word_statistics.word_tokens', side_effect=edit_during_scan):
            result = self.client.get(self.site, {'search_word': 'sonuç'})
        self.assertEqual(result.context['search_word_count'], 1)
