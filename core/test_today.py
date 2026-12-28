"""Trang Hôm nay bố cục ba cột: dòng thời gian, vòng thói quen, giờ tập trung, chi tiêu tháng, cân nặng."""
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from automation.today import build_timeline, month_money, ring_dash, week_focus
from core.models import Event
from finance.models import BodyMeasurement, BodyProfile, Budget, Category, Transaction, Wallet
from productivity.models import Goal, Habit, HabitLog, PomodoroSession, Task

User = get_user_model()


class Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('an', password='password123', first_name='An')
        self.client.force_login(self.user)
        self.today = timezone.localdate()
        self.goal = Goal.objects.create(user=self.user, title='Đồ án', deadline=self.today + timedelta(days=3))
        self.url = reverse('core:dashboard')

    def at(self, hour, minute=0, day=None):
        return timezone.make_aware(datetime.combine(day or self.today, time(hour, minute)),
                                   timezone.get_current_timezone())


class CompanionTests(Base):
    def test_all_done_marker_only_when_every_quest_is_done(self):
        from automation.models import DailyQuest
        quests = [DailyQuest.objects.create(user=self.user, date=self.today, code=c, title=c) for c in ('x1', 'x2', 'x3')]
        r = self.client.get(self.url)
        self.assertContains(r, 'id="buddy"')
        self.assertContains(r, 'hero-friend')
        self.assertNotContains(r, 'data-quests-all-done')
        DailyQuest.objects.filter(pk__in=[q.pk for q in quests]).update(completed_at=timezone.now())
        self.assertContains(self.client.get(self.url), 'data-quests-all-done')

    def test_guest_has_no_companion(self):
        self.client.logout()
        self.assertNotContains(self.client.get(reverse('login')), 'id="buddy"')


class TimelineTests(Base):
    def test_merges_events_and_timed_tasks_in_order(self):
        Event.objects.create(user=self.user, title='Cả ngày', date=self.today)
        Event.objects.create(user=self.user, title='Họp nhóm', date=self.today, start_time=time(14), end_time=time(15))
        Event.objects.create(user=self.user, title='Nộp hồ sơ', kind='deadline', date=self.today, start_time=time(8))
        timed = Task.objects.create(goal=self.goal, title='Viết báo cáo', due_date=self.today, due_time=time(10))
        Task.objects.create(goal=self.goal, title='Việc không giờ', due_date=self.today)
        Task.objects.create(goal=self.goal, title='Việc mai', due_date=self.today + timedelta(days=1), due_time=time(9))

        r = self.client.get(self.url)
        self.assertEqual([i['title'] for i in r.context['timeline']], ['Cả ngày', 'Nộp hồ sơ', 'Viết báo cáo', 'Họp nhóm'])
        self.assertEqual([i['tone'] for i in r.context['timeline']], ['primary', 'danger', 'warning', 'primary'])
        # Task có giờ chỉ nằm trên dòng thời gian, không lặp lại ở danh sách việc
        self.assertEqual([t.title for t in r.context['list_tasks']], ['Việc không giờ'])
        self.assertContains(r, 'Lịch hôm nay')
        self.assertContains(r, reverse('automation:task_done', args=[timed.pk]))

    def test_past_and_next_markers(self):
        events = [Event.objects.create(user=self.user, title=t, date=self.today, start_time=time(h), end_time=time(h + 1))
                  for t, h in (('Sáng', 8), ('Trưa', 12), ('Chiều', 16))]
        items = build_timeline([], events, [], self.at(12, 30))
        self.assertEqual([(i['title'], i['past'], i.get('next', False)) for i in items],
                         [('Sáng', True, False), ('Trưa', False, True), ('Chiều', False, False)])

    def test_empty_day(self):
        Task.objects.create(goal=self.goal, title='Việc không giờ', due_date=self.today)
        r = self.client.get(self.url)
        self.assertEqual(r.context['timeline'], [])
        self.assertContains(r, 'Hôm nay chưa có lịch nào theo giờ')


class WidgetTests(Base):
    def test_ring_dash_is_clamped_and_locale_safe(self):
        self.assertEqual(ring_dash(0), '0.0 125.7')
        self.assertEqual(ring_dash(50), '62.8 125.7')
        self.assertEqual(ring_dash(250), '125.7 125.7')

    def test_habit_rings(self):
        water = Habit.objects.create(user=self.user, name='Uống nước', target_per_day=4)
        read = Habit.objects.create(user=self.user, name='Đọc sách')
        HabitLog.objects.create(habit=water, date=self.today, count=2, completed=False)
        HabitLog.objects.create(habit=read, date=self.today, count=1, completed=True)
        r = self.client.get(self.url)
        rings = {h.name: (h.done_today, h.count_today, h.ring) for h in r.context['habits']}
        self.assertEqual(rings, {'Uống nước': (False, 2, ring_dash(50)), 'Đọc sách': (True, 1, ring_dash(100))})
        self.assertContains(r, 'habit-ring is-done', count=1)
        self.assertContains(r, '2/4')

    def test_week_focus_sums_completed_sessions_per_day(self):
        task = Task.objects.create(goal=self.goal, title='Học')
        monday = self.today - timedelta(days=self.today.weekday())
        PomodoroSession.objects.create(task=task, start_time=self.at(9, day=monday), duration_minutes=50, completed=True)
        PomodoroSession.objects.create(task=task, start_time=self.at(15, day=monday), duration_minutes=25, completed=True)
        PomodoroSession.objects.create(task=task, start_time=self.at(9, day=monday), duration_minutes=25, completed=False)
        PomodoroSession.objects.create(task=task, start_time=self.at(9, day=monday - timedelta(days=1)),
                                       duration_minutes=90, completed=True)
        focus = week_focus(self.user, self.today)
        self.assertEqual((focus['total'], focus['hours'], focus['minutes']), (75, 1, 15))
        self.assertEqual([d['minutes'] for d in focus['days']], [75, 0, 0, 0, 0, 0, 0])
        self.assertEqual((focus['days'][0]['height'], focus['days'][0]['label']), (100, 'T2'))
        self.assertEqual(sum(d['is_today'] for d in focus['days']), 1)

    def test_month_money_with_and_without_budget(self):
        wallet = Wallet.objects.create(user=self.user, name='Ví', initial_balance=Decimal('5000000'))
        food = Category.objects.create(user=self.user, name='Ăn uống', type='expense', color='#f59e0b')
        fun = Category.objects.create(user=self.user, name='Giải trí', type='expense')
        for category, amount in ((food, '300000'), (food, '100000'), (fun, '50000')):
            Transaction.objects.create(user=self.user, wallet=wallet, category=category, transaction_type='expense',
                                       amount=Decimal(amount), date=self.today)
        Transaction.objects.create(user=self.user, wallet=wallet, category=food, transaction_type='income',
                                   amount=Decimal('900000'), date=self.today)

        r = self.client.get(self.url)
        self.assertIsNone(r.context['month']['percent'])
        self.assertContains(r, 'Đặt ngân sách')

        Budget.objects.create(user=self.user, category=food, month=self.today.month, year=self.today.year,
                              amount=Decimal('500000'))
        month = month_money(self.user, self.today, list(Budget.objects.filter(user=self.user).with_spent()))
        self.assertEqual((month['spent'], month['budget_total'], month['budget_spent'], month['percent'], month['tone']),
                         (Decimal('450000'), Decimal('500000'), Decimal('400000'), 80, 'warning'))
        self.assertEqual([(c['name'], c['total']) for c in month['categories']],
                         [('Ăn uống', Decimal('400000')), ('Giải trí', Decimal('50000'))])
        self.assertContains(self.client.get(self.url), 'budget-ring')

    def test_goals_and_body_card(self):
        Goal.objects.create(user=self.user, title='Đã xong', status='completed')
        Goal.objects.create(user=self.user, title='Không hạn', status='in_progress')
        r = self.client.get(self.url)
        self.assertEqual([g.title for g in r.context['goals']], ['Đồ án', 'Không hạn'])
        self.assertEqual(r.context['goals'][0].days_left, 3)
        self.assertIsNone(r.context['body'])

        BodyProfile.objects.create(user=self.user, height_cm=Decimal('170'), sex='male')
        BodyMeasurement.objects.create(user=self.user, weight_kg=Decimal('68'), date=self.today - timedelta(days=20))
        r = self.client.get(self.url)
        body = r.context['body']
        self.assertEqual((body['bmi'], body['label'], body['days_ago']), (23.5, 'Thừa cân', 20))
        self.assertContains(r, 'Lần đo gần nhất đã hơn 2 tuần')

    def test_only_my_data(self):
        other = User.objects.create_user('binh', password='password123')
        Event.objects.create(user=other, title='Họp của Bình', date=self.today, start_time=time(9))
        BodyMeasurement.objects.create(user=other, weight_kg=Decimal('99'))
        Goal.objects.create(user=other, title='Mục tiêu của Bình')
        r = self.client.get(self.url)
        self.assertNotContains(r, 'Họp của Bình')
        self.assertNotContains(r, 'Mục tiêu của Bình')
        self.assertIsNone(r.context['body'])
