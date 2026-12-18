from datetime import datetime, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import XPEvent
from productivity import focus
from productivity.models import Goal, PomodoroSession, Task

User = get_user_model()


class FocusBase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='tomato', password='password123')
        self.client.login(username='tomato', password='password123')
        self.goal = Goal.objects.create(user=self.user, title='Đồ án')
        self.task = Task.objects.create(goal=self.goal, title='Viết báo cáo')
        self.url = reverse('productivity:save_pomodoro_session')

    def save(self, **data):
        return self.client.post(self.url, {'task_id': self.task.pk, **data})

    def session(self, minutes, ended_ago):
        """Một phiên `minutes` phút đã kết thúc cách đây `ended_ago`."""
        end = timezone.now() - ended_ago
        return PomodoroSession.objects.create(
            task=self.task, start_time=end - timedelta(minutes=minutes), end_time=end,
            duration_minutes=minutes, completed=True)


class SavePomodoroTest(FocusBase):
    def test_bad_minutes_are_rejected_without_crashing(self):
        for raw in ('abc', '', '-25', '0', '5', '121', '100000', '2.5'):
            response = self.save(duration_minutes=raw)
            self.assertEqual(response.status_code, 400, raw)
            self.assertFalse(response.json()['success'])
        self.assertEqual(PomodoroSession.objects.count(), 0)
        self.assertFalse(XPEvent.objects.filter(user=self.user).exists())

    def test_missing_or_bad_task_id(self):
        self.assertEqual(self.client.post(self.url, {'duration_minutes': 25}).status_code, 400)
        self.assertEqual(self.client.post(self.url, {'task_id': 'x', 'duration_minutes': 25}).status_code, 400)

    def test_someone_elses_task_is_404(self):
        other = User.objects.create_user(username='other', password='password123')
        theirs = Task.objects.create(goal=Goal.objects.create(user=other, title='G'), title='T')
        response = self.client.post(self.url, {'task_id': theirs.pk, 'duration_minutes': 25})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(PomodoroSession.objects.count(), 0)

    def test_session_times_and_note(self):
        response = self.save(duration_minutes=50, note='x' * 500)
        self.assertEqual(response.status_code, 200)
        session = PomodoroSession.objects.get()
        self.assertEqual(session.duration_minutes, 50)
        self.assertEqual(session.end_time - session.start_time, timedelta(minutes=50))
        self.assertEqual(len(session.note), 200)
        data = response.json()
        # Phiên tính vào ngày nó bắt đầu, nên lúc vừa qua nửa đêm "hôm nay" có thể vẫn là 0
        self.assertIn(data['today_sessions'], (0, 1))
        self.assertEqual(data['task_actual_pomodoros'], 1)

    def test_xp_follows_length(self):
        self.assertEqual([focus.xp_for(m) for m in (10, 15, 25, 50, 120)], [6, 9, 15, 30, 30])
        response = self.save(duration_minutes=15)
        self.assertEqual(response.json()['xp_awarded'], 9)
        self.assertEqual(XPEvent.objects.get(user=self.user).amount, 9)

    def test_repeat_posts_cannot_farm_minutes(self):
        """Gửi liên tiếp vào đường dẫn lưu: chỉ phiên đầu được ghi, các phiên sau chồng thời gian."""
        self.assertEqual(self.save(duration_minutes=25).status_code, 200)
        for _ in range(3):
            response = self.save(duration_minutes=120)
            self.assertEqual(response.status_code, 400)
            self.assertIn('trùng thời gian', response.json()['error'])
        self.assertEqual(PomodoroSession.objects.count(), 1)
        self.assertEqual(XPEvent.objects.filter(user=self.user).count(), 1)

    def test_overlap_is_checked_across_tasks(self):
        self.session(25, ended_ago=timedelta(minutes=5))
        other_task = Task.objects.create(goal=self.goal, title='Việc khác')
        response = self.client.post(self.url, {'task_id': other_task.pk, 'duration_minutes': 25})
        self.assertEqual(response.status_code, 400)

    def test_back_to_back_sessions_are_fine(self):
        self.session(25, ended_ago=timedelta(minutes=25))            # nối tiếp ngay, không nghỉ
        self.assertEqual(self.save(duration_minutes=25).status_code, 200)

    def test_session_after_a_break_is_fine(self):
        self.session(25, ended_ago=timedelta(minutes=30))
        self.assertEqual(self.save(duration_minutes=25).status_code, 200)
        self.assertEqual(PomodoroSession.objects.count(), 2)

    def test_other_users_sessions_do_not_block(self):
        other = User.objects.create_user(username='other', password='password123')
        theirs = Task.objects.create(goal=Goal.objects.create(user=other, title='G'), title='T')
        now = timezone.now()
        PomodoroSession.objects.create(task=theirs, start_time=now - timedelta(minutes=25), end_time=now,
                                       duration_minutes=25, completed=True)
        self.assertEqual(self.save(duration_minutes=25).status_code, 200)

    def test_old_session_without_end_time(self):
        """Dữ liệu cũ không có end_time: tính điểm kết thúc từ lúc bắt đầu và số phút."""
        PomodoroSession.objects.create(task=self.task, start_time=timezone.now() - timedelta(minutes=10),
                                       duration_minutes=25, completed=True)
        self.assertEqual(self.save(duration_minutes=25).status_code, 400)


class FocusStatsTest(FocusBase):
    def at(self, day, hour):
        return timezone.make_aware(datetime.combine(day, datetime.min.time()) + timedelta(hours=hour))

    def add(self, day, minutes=25, hour=9, completed=True):
        PomodoroSession.objects.create(task=self.task, start_time=self.at(day, hour),
                                       duration_minutes=minutes, completed=completed)

    def test_today_week_and_bars(self):
        today = timezone.localdate()
        self.add(today, 25, hour=8)
        self.add(today, 50, hour=10)
        self.add(today, 25, hour=12, completed=False)          # phiên bỏ dở không tính
        self.add(today - timedelta(days=2), 25)
        self.add(today - timedelta(days=7), 25)                # ngoài 7 ngày
        stats = focus.focus_stats(self.user, today)
        self.assertEqual((stats['today_sessions'], stats['today_minutes']), (2, 75))
        self.assertEqual((stats['week_sessions'], stats['week_minutes']), (3, 100))
        self.assertEqual(stats['week_hours_label'], '1g 40p')
        self.assertEqual(len(stats['days']), 7)
        self.assertEqual(stats['days'][-1]['height'], 100)
        self.assertTrue(stats['days'][-1]['is_today'])
        self.assertEqual(stats['days'][4]['minutes'], 25)
        self.assertEqual(stats['days'][0]['height'], 0)

    def test_streak_survives_until_end_of_today(self):
        today = timezone.localdate()
        for back in (1, 2, 3):
            self.add(today - timedelta(days=back))
        self.assertEqual(focus.focus_stats(self.user, today)['streak'], 3)
        self.add(today)
        self.assertEqual(focus.focus_stats(self.user, today)['streak'], 4)

    def test_streak_breaks_after_a_missed_day(self):
        today = timezone.localdate()
        self.add(today - timedelta(days=2))
        self.add(today - timedelta(days=3))
        self.assertEqual(focus.focus_stats(self.user, today)['streak'], 0)

    def test_stats_are_per_user(self):
        other = User.objects.create_user(username='other', password='password123')
        self.add(timezone.localdate())
        stats = focus.focus_stats(other, timezone.localdate())
        self.assertEqual((stats['today_minutes'], stats['streak']), (0, 0))


class PomodoroPageTest(FocusBase):
    def test_page_shows_stats_and_tasks(self):
        Task.objects.create(goal=self.goal, title='Đã xong rồi', status='done')
        self.session(25, ended_ago=timedelta(minutes=1))
        response = self.client.get(reverse('productivity:pomodoro_timer'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Viết báo cáo')
        self.assertContains(response, 'js/pomodoro.js')
        self.assertNotContains(response, '<option value="%d"' % Task.objects.get(title='Đã xong rồi').pk)
        self.assertEqual(response.context['tasks'][0].done_pomodoros, 1)

    def test_task_query_preselects_own_open_task(self):
        url = reverse('productivity:pomodoro_timer')
        self.assertEqual(self.client.get(url, {'task': self.task.pk}).context['selected_task'], self.task.pk)
        self.assertContains(self.client.get(url, {'task': self.task.pk}), f'<option value="{self.task.pk}" selected>')
        other = User.objects.create_user(username='other', password='password123')
        theirs = Task.objects.create(goal=Goal.objects.create(user=other, title='G'), title='T')
        for bad in (theirs.pk, 'abc', '999999', ''):
            self.assertIsNone(self.client.get(url, {'task': bad}).context['selected_task'])

    def test_kanban_card_links_to_timer(self):
        response = self.client.get(reverse('productivity:kanban_board'))
        self.assertContains(response, f"{reverse('productivity:pomodoro_timer')}?task={self.task.pk}")
