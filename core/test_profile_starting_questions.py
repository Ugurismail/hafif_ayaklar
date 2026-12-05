from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import Kenarda, Question, QuestionRelationship, StartingQuestion


class ProfileStartingQuestionsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.author = User.objects.create_user(username='root-author')
        cls.visitor = User.objects.create_user(username='root-visitor')
        cls.root = Question.objects.create(user=cls.author, question_text='Author root')
        cls.shared = Question.objects.create(user=cls.visitor, question_text='Shared chosen root')
        cls.child = Question.objects.create(user=cls.author, question_text='Child is not a root')
        cls.other = Question.objects.create(user=cls.visitor, question_text='Visitor root')
        for question in (cls.root, cls.shared, cls.child, cls.root):
            StartingQuestion.objects.create(user=cls.author, question=question)
        StartingQuestion.objects.create(user=cls.visitor, question=cls.other)
        QuestionRelationship.objects.create(user=cls.author, parent=cls.root, child=cls.child)
        Kenarda.objects.create(user=cls.author, question=cls.root, content='PRIVATE DRAFT CONTENT')
        cls.url = reverse('user_profile', args=[cls.author.username])

    def test_guests_members_and_owner_see_the_profile_owners_unique_roots(self):
        for viewer in (None, self.visitor, self.author):
            with self.subTest(viewer=viewer):
                self.client.logout()
                if viewer:
                    self.client.force_login(viewer)
                response = self.client.get(self.url, {'tab': 'baslangic_sorulari'})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(list(response.context['profile_starting_questions']), [self.root, self.shared])
                self.assertContains(response, reverse('question_detail', args=[self.root.slug]))
                self.assertContains(response, reverse('question_detail', args=[self.shared.slug]))
                self.assertNotContains(response, 'PRIVATE DRAFT CONTENT')

    def test_new_tab_does_not_open_private_tabs_or_allow_profile_mutation(self):
        for viewer in (None, self.visitor):
            self.client.logout()
            if viewer:
                self.client.force_login(viewer)
            for tab in ('kaydedilenler', 'davetler', 'davet_aagac'):
                self.assertEqual(self.client.get(self.url, {'tab': tab}).status_code, 403)
            self.assertEqual(self.client.post(self.url + '?tab=baslangic_sorulari', {}).status_code, 403)

    def test_pagination_keeps_the_selected_tab_and_handles_invalid_pages(self):
        for n in range(21):
            question = Question.objects.create(user=self.author, question_text=f'Extra root {n:02}')
            StartingQuestion.objects.create(user=self.author, question=question)
        first = self.client.get(self.url, {'tab': 'baslangic_sorulari'})
        second = self.client.get(self.url, {'tab': 'baslangic_sorulari', 'root_page': 2})
        self.assertEqual(len(first.context['profile_starting_questions']), 20)
        self.assertEqual(len(second.context['profile_starting_questions']), 3)
        self.assertContains(first, 'href="?tab=baslangic_sorulari&root_page=2"')
        for page in ('invalid', '9999'):
            response = self.client.get(self.url, {'tab': 'baslangic_sorulari', 'root_page': page})
            self.assertEqual(response.status_code, 200)

    def test_empty_profile_shows_an_explicit_empty_state(self):
        user = User.objects.create_user(username='no-roots')
        response = self.client.get(reverse('user_profile', args=[user.username]), {'tab': 'baslangic_sorulari'})
        self.assertContains(response, 'Bu kullanıcının başlangıç sorusu bulunmuyor.')
        self.assertContains(self.client.get(self.url), 'href="?tab=baslangic_sorulari"')
