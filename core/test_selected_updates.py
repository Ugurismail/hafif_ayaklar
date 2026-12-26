from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import Answer, Definition, Question


class DefinitionEditTests(TestCase):
    def setUp(self):
        self.author = User.objects.create_user('okur')
        self.client.force_login(self.author)
        self.topic = Question.objects.create(user=self.author, question_text='deneme')
        self.definition = Definition.objects.create(
            user=self.author, question=self.topic, definition_text='eski tanım',
        )
        self.url = reverse('edit_definition', args=[self.definition.pk])

    def test_independent_definition_does_not_create_an_entry(self):
        self.client.post(self.url, {'definition_text': 'yeni tanım'})
        self.definition.refresh_from_db()
        self.assertEqual(self.definition.definition_text, 'yeni tanım')
        self.assertFalse(Answer.objects.exists())

    def test_edit_preserves_surrounding_text(self):
        self.client.post(reverse('question_detail', args=[self.topic.slug]), {
            'answer_text': 'önce eski tanım sonra', 'inserted_definition': self.definition.pk,
        })
        self.client.post(self.url, {'definition_text': 'yeni tanım'})
        self.assertEqual(Answer.objects.get().answer_text, 'önce yeni tanım sonra')

    def test_another_author_cannot_edit(self):
        self.client.force_login(User.objects.create_user('other'))
        self.assertEqual(self.client.post(self.url, {'definition_text': 'x'}).status_code, 404)


class ProfileNavigationTests(TestCase):
    def test_legacy_profile_link_keeps_tab(self):
        self.client.force_login(User.objects.create_user('okur'))
        response = self.client.get(reverse('profile'), {'tab': 'kelimeler'})
        self.assertRedirects(response, reverse('user_profile', args=['okur']) + '?tab=kelimeler',
                             fetch_redirect_response=False)
