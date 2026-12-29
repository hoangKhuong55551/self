"""Hoàn tác khi xoá (core/undo.py), ba bước cho người mới và dời task sang mai."""
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from academic.models import Course, Semester
from core.models import XPEvent
from finance.models import Transaction, Wallet
from finance.services import record_transaction
from productivity.models import Goal, Habit, PomodoroSession, Task

User = get_user_model()


class Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='undo', password='pw-12345678')
        self.client.force_login(self.user)
        self.today = timezone.localdate()

    def undo(self, **data):
        return self.client.post(reverse('core:undo'), data)


class UndoTransactionTests(Base):
    def setUp(self):
        super().setUp()
        self.wallet = Wallet.objects.create(user=self.user, name='Ví', balance=0)
        self.txn = record_transaction(self.user, wallet=self.wallet, transaction_type='expense',
                                      amount=Decimal('50000'), note='Ăn trưa', date=self.today)
        self.created = timezone.now().replace(microsecond=0) - timedelta(days=3)
        Transaction.objects.filter(pk=self.txn.pk).update(created_at=self.created)

    def delete(self):
        return self.client.post(reverse('finance:transaction_delete', args=[self.txn.pk]), follow=True)

    def balance(self):
        self.wallet.refresh_from_db()
        return self.wallet.balance

    def test_restores_row_balance_and_dates_without_side_effects(self):
        before, events = self.balance(), XPEvent.objects.count()
        page = self.delete()
        self.assertContains(page, reverse('core:undo'))
        self.assertEqual(self.balance(), before + 50000)
        url = reverse('finance:transaction_list')
        self.assertRedirects(self.undo(next=url), url)
        txn = Transaction.objects.get()
        self.assertEqual((txn.pk, txn.note, txn.created_at), (self.txn.pk, 'Ăn trưa', self.created))
        self.assertEqual(self.balance(), before)
        self.assertEqual(XPEvent.objects.count(), events)
        self.undo()  # bấm lần hai: không nhân đôi
        self.assertEqual(Transaction.objects.count(), 1)

    def test_not_restorable_when_expired_or_wallet_gone(self):
        self.delete()
        with mock.patch('core.undo.time.time', return_value=timezone.now().timestamp() + 3600):
            self.undo()
        self.assertFalse(Transaction.objects.exists())

        self.txn = record_transaction(self.user, wallet=self.wallet, transaction_type='expense', amount=Decimal('1'))
        self.delete()
        self.wallet.delete()
        self.undo()
        self.assertFalse(Transaction.objects.exists())

    def test_other_user_cannot_use_it_and_redirect_stays_internal(self):
        self.delete()
        self.client.force_login(User.objects.create_user(username='khac', password='pw-12345678'))
        self.assertRedirects(self.undo(next='https://evil.example/'), reverse('core:dashboard'))
        self.assertFalse(Transaction.objects.exists())


class TaskTests(Base):
    def setUp(self):
        super().setUp()
        self.goal = Goal.objects.create(user=self.user, title='Mục tiêu')
        self.task = Task.objects.create(goal=self.goal, title='Viết báo cáo', due_date=self.today)
        PomodoroSession.objects.create(task=self.task, start_time=timezone.now(), completed=True)

    def status(self, value):
        return self.client.post(reverse('productivity:update_task_status', args=[self.task.pk]),
                                {'status': value}, content_type='application/json').json()

    def test_undo_keeps_sessions_progress_and_does_not_pay_xp_twice(self):
        self.status('done')
        paid = XPEvent.objects.filter(key=f'task:{self.task.pk}').count()
        for url, data in ((reverse('productivity:task_delete', args=[self.task.pk]), {}),
                          (reverse('automation:task_triage', args=[self.task.pk]), {'action': 'drop'})):
            self.client.post(url, data)
            self.goal.refresh_from_db()
            self.assertEqual((Task.objects.count(), self.goal.progress), (0, 0))
            self.undo()
            self.goal.refresh_from_db()
            self.assertEqual(self.goal.progress, 100)
            self.assertEqual(Task.objects.get().pomodoro_sessions.count(), 1)
        self.assertEqual(XPEvent.objects.filter(key=f'task:{self.task.pk}').count(), paid)

    def test_status_returns_card_for_new_column(self):
        self.assertIn("'done'", self.status('in_progress')['card'])
        done = self.status('done')
        self.assertIn('Hoàn tác', done['card'])
        profile = self.user.profile
        profile.refresh_from_db()
        self.assertEqual((done['user_xp'], done['user_level']), (profile.xp, profile.level))

    def test_move_to_tomorrow(self):
        self.client.post(reverse('automation:task_triage', args=[self.task.pk]), {'action': 'tomorrow'})
        self.task.refresh_from_db()
        self.assertEqual(self.task.due_date, self.today + timedelta(days=1))


class StartGuideTests(Base):
    def steps(self):
        return self.client.get(reverse('core:dashboard')).context['start_steps']

    def test_steps_tick_off_then_disappear(self):
        self.assertEqual([s['done'] for s in self.steps()], [False] * 3)
        Wallet.objects.create(user=self.user, name='Ví')
        Habit.objects.create(user=self.user, name='Đọc sách')
        self.assertEqual([s['done'] for s in self.steps()], [True, True, False])
        semester = Semester.objects.create(user=self.user, name='HK1', year=2026,
                                           term=Semester._meta.get_field('term').choices[0][0])
        Course.objects.create(semester=semester, name='Toán', credits=3)
        self.assertEqual(self.steps(), [])

    def test_hidden_when_dismissed_or_old_account_in_use(self):
        Habit.objects.create(user=self.user, name='Đọc sách')
        User.objects.filter(pk=self.user.pk).update(date_joined=timezone.now() - timedelta(days=60))
        self.assertEqual(self.steps(), [])
        User.objects.filter(pk=self.user.pk).update(date_joined=timezone.now())
        self.assertTrue(self.steps())
        self.client.post(reverse('automation:suggestion_dismiss'), {'key': 'start-guide'})
        self.assertEqual(self.steps(), [])
