from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from django.contrib.auth.models import User
from django.db import connections
from django.test import Client, TestCase, TransactionTestCase, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from .models import AttendanceDayState, Habit, HabitEntry, MoneyCategory, MoneyTransaction
from .views.attendance_views import ATTENDANCE_SLOTS, _get_sheet_config


class TrackerIntegrityTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='tracker')
        self.client.force_login(self.user)
        self.today = timezone.localdate()

    def post(self, name, payload, *args):
        return self.client.post(reverse(name, args=args), payload, content_type='application/json')

    def test_private_dashboards_are_not_stored(self):
        for name in ('habit_tracker', 'habit_tracker_data', 'money_tracker_data'):
            with self.subTest(name=name):
                response = self.client.get(reverse(name), {'date': '2026-02-31', 'month': '0001-01'})
                self.assertEqual(response.status_code, 200)
                self.assertIn('no-store', response['Cache-Control'])

    def test_invalid_amount_category_or_date_preserves_transaction(self):
        category = MoneyCategory.objects.create(user=self.user, kind='expense', name='Hobi')
        item = MoneyTransaction.objects.create(user=self.user, kind='expense', category=category, amount=7)
        data = {'kind': 'expense', 'categoryId': category.pk, 'amount': '10,25'}
        for change in ({'amount': 'NaN'}, {'amount': 'Infinity'}, {'date': '2025-02-29'},
                       {'date': 'bozuk'}, {'categoryId': 10**26}, {'categoryId': category.pk + 0.4}):
            with self.subTest(change=change):
                bad = {**data, **change}
                self.assertEqual(self.post('money_transaction_create', bad).status_code, 400)
                self.assertEqual(self.post('money_transaction_update', bad, item.pk).status_code, 400)
        self.assertEqual(self.post('money_transaction_delete', [], item.pk).status_code, 400)
        self.assertEqual(MoneyTransaction.objects.get().amount, 7)
        self.assertEqual(self.post('money_transaction_update', data, item.pk).status_code, 200)
        item.refresh_from_db()
        self.assertEqual(str(item.amount), '10.25')
        self.assertEqual(item.date, self.today)

    def test_category_from_inconsistent_old_row_is_not_disclosed(self):
        other = User.objects.create_user(username='other')
        category = MoneyCategory.objects.create(user=other, name='Özel', kind='expense')
        MoneyTransaction.objects.create(user=self.user, kind='expense', category=category, amount=20)
        data = self.client.get(reverse('money_tracker_data')).json()['data']
        self.assertIsNone(data['transactions'][0]['category'])
        self.assertEqual(data['summary']['expense'], '20.00')

    def test_invalid_habit_dates_never_toggle_today(self):
        habit = Habit.objects.create(user=self.user, name='Okuma')
        entry = HabitEntry.objects.create(habit=habit, date=self.today, value=2)
        for day in ('2026-02-30', 'yanlış', (self.today + timedelta(days=1)).isoformat()):
            with self.subTest(day=day):
                self.assertEqual(self.post('habit_log', {'date': day}, habit.pk).status_code, 400)
                self.assertEqual(self.post('habit_create', {'name': 'Spor', 'startDate': day}).status_code, 400)
        entry.refresh_from_db()
        self.assertEqual(entry.value, 2)
        self.assertEqual(Habit.objects.count(), 1)

    def test_malformed_request_does_not_delete_or_archive_a_habit(self):
        habit = Habit.objects.create(user=self.user, name='Okuma')
        for name in ('habit_archive', 'habit_delete'):
            self.assertEqual(self.post(name, [], habit.pk).status_code, 400)
        habit.refresh_from_db()
        self.assertFalse(habit.is_archived)

    def test_invalid_time_returns_form_error(self):
        result = self.post('habit_create', {'name': 'A', 'reminderEnabled': True, 'reminderTime': '25:61'})
        self.assertEqual(result.status_code, 400)
        self.assertFalse(Habit.objects.exists())

    def test_ordinary_account_cannot_access_or_change_attendance(self):
        for name in ('attendance_sheet_tool', 'attendance_sheet_day_state'):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403)
        for name in ('attendance_sheet_save', 'attendance_sheet_leave_range'):
            self.assertEqual(self.post(name, {}).status_code, 403)
        self.assertFalse(AttendanceDayState.objects.exists())

    def test_staff_can_save_and_reopen_a_marked_day(self):
        self.user.is_staff = True
        self.user.save(update_fields=['is_staff'])
        sheets = _get_sheet_config().sheets
        person = sheets[0]['sections'][0]['people'][0]
        marks = {person['id']: {ATTENDANCE_SLOTS[0]: 'İ'}}
        payload = {'date': self.today.isoformat(), 'sheets': sheets, 'marks': marks}
        self.assertEqual(self.post('attendance_sheet_save', payload).status_code, 200)
        response = self.client.get(reverse('attendance_sheet_day_state'))
        self.assertEqual(response.json()['marks'], marks)
        self.assertIn('no-store', response['Cache-Control'])

    def test_partial_attendance_data_cannot_clear_a_day_or_reset_the_roster(self):
        self.user.is_staff = True
        self.user.save(update_fields=['is_staff'])
        config = _get_sheet_config()
        original = config.sheets
        state = AttendanceDayState.objects.create(date=self.today, marks={'original': {'slot': 'İ'}})
        data = {'date': self.today.isoformat(), 'sheets': config.sheets, 'marks': {}}
        for bad in ([], {}, {**data, 'date': '2025-02-29'}, {**data, 'marks': None},
                    {**data, 'sheets': [{'sections': None}]}, {**data, 'sheets': []},
                    {**data, 'marks': {'unknown': {'slot': 'İ'}}}):
            self.assertEqual(self.post('attendance_sheet_save', bad).status_code, 400)
        self.assertEqual(self.post('attendance_sheet_leave_range', {'start_date': '2026-02-31'}).status_code, 400)
        state.refresh_from_db()
        config.refresh_from_db()
        self.assertEqual(state.marks, {'original': {'slot': 'İ'}})
        self.assertEqual(config.sheets, original)
        self.assertEqual(AttendanceDayState.objects.count(), 1)


class HabitConcurrencyTests(TransactionTestCase):
    @skipUnlessDBFeature('has_select_for_update')
    def test_first_parallel_increments_both_count(self):
        user = User.objects.create_user(username='same-user')
        habit = Habit.objects.create(user=user, name='Su', target=5)
        url = reverse('habit_log', args=[habit.pk])
        clients = [Client(), Client()]
        for client in clients:
            client.force_login(user)
        start = Barrier(2)

        def increment(client):
            try:
                start.wait(timeout=10)
                return client.post(url, {'action': 'increment'}, content_type='application/json').status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(increment, clients)), [200, 200])
        self.assertEqual(HabitEntry.objects.get(habit=habit).value, 2)
