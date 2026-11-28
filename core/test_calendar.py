"""Lịch tháng/tuần/ngày, sự kiện & deadline, kéo thả dời ngày, nhắc nhở."""
from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import Event
from core.reminders import due_reminders
from productivity.models import Goal, Task

User = get_user_model()


class Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('an', password='password123')
        self.client.force_login(self.user)
        self.today = timezone.localdate()
        self.goal = Goal.objects.create(user=self.user, title='Mục tiêu')

    def at(self, day, hour, minute=0):
        return timezone.make_aware(datetime.combine(day, time(hour, minute)), timezone.get_current_timezone())


class ViewTests(Base):
    def test_month_week_day_render_with_events(self):
        Event.objects.create(user=self.user, title='Họp nhóm', date=self.today, start_time=time(14, 0), end_time=time(15, 0))
        Event.objects.create(user=self.user, title='Nộp hồ sơ', kind='deadline', date=self.today)
        Task.objects.create(goal=self.goal, title='Viết báo cáo', due_date=self.today, due_time=time(9, 0))
        for view in ('month', 'week', 'day'):
            r = self.client.get(reverse('core:calendar'), {'view': view, 'd': self.today.isoformat()})
            self.assertEqual(r.status_code, 200, view)
            for text in ('Họp nhóm', 'Nộp hồ sơ', 'Viết báo cáo'):
                self.assertContains(r, text)

    def test_week_starts_on_monday_and_splits_all_day_from_timed(self):
        Event.objects.create(user=self.user, title='Cả ngày', date=self.today)
        Event.objects.create(user=self.user, title='Chiều', date=self.today, start_time=time(15, 0))
        Event.objects.create(user=self.user, title='Sáng', date=self.today, start_time=time(8, 0))
        r = self.client.get(reverse('core:calendar'), {'view': 'week', 'd': self.today.isoformat()})
        days = r.context['days']
        self.assertEqual(len(days), 7)
        self.assertEqual(days[0]['date'].weekday(), 0)
        today = next(d for d in days if d['is_today'])
        self.assertEqual([e['title'] for e in today['all_day']], ['Cả ngày'])
        self.assertEqual([e['title'] for e in today['timed']], ['Sáng', 'Chiều'])

    def test_navigation_links_step_by_view(self):
        r = self.client.get(reverse('core:calendar'), {'view': 'day', 'd': '2026-03-01'})
        self.assertIn('d=2026-02-28', r.context['prev_url'])
        self.assertIn('d=2026-03-02', r.context['next_url'])
        r = self.client.get(reverse('core:calendar'), {'view': 'week', 'd': '2026-03-04'})  # thứ Tư
        self.assertIn('d=2026-02-23', r.context['prev_url'])
        self.assertIn('d=2026-03-09', r.context['next_url'])
        r = self.client.get(reverse('core:calendar'), {'view': 'month', 'd': '2026-01-31'})
        self.assertIn('d=2025-12-01', r.context['prev_url'])
        self.assertIn('d=2026-02-01', r.context['next_url'])

    def test_bad_parameters_fall_back(self):
        for params in ({'view': 'year'}, {'d': 'abc'}, {'view': 'day', 'd': '9999-12-31'}, {'view': 'week', 'd': '0001-01-01'}):
            self.assertEqual(self.client.get(reverse('core:calendar'), params).status_code, 200, params)

    def test_only_tasks_and_events_are_draggable(self):
        Event.objects.create(user=self.user, title='Họp', date=self.today)
        Goal.objects.create(user=self.user, title='Hạn mục tiêu', deadline=self.today)
        r = self.client.get(reverse('core:calendar'), {'view': 'day', 'd': self.today.isoformat()})
        movable = {e['title']: e['movable'] for e in r.context['day']['all_day']}
        self.assertEqual(movable, {'Họp': True, 'Hạn mục tiêu': False})


class EventCrudTests(Base):
    def test_create_edit_toggle_delete(self):
        back = reverse('core:calendar') + '?view=week'
        r = self.client.post(reverse('core:event_create'), {
            'title': 'Sinh nhật Mai', 'kind': 'event', 'date': self.today.isoformat(),
            'start_time': '18:00', 'end_time': '20:00', 'remind_minutes': '60', 'next': back,
        })
        self.assertRedirects(r, back)
        event = Event.objects.get()
        self.assertEqual((event.user, event.remind_minutes, event.start_time), (self.user, 60, time(18, 0)))

        self.client.post(reverse('core:event_edit', args=[event.pk]), {
            'title': 'Sinh nhật Mai (dời)', 'kind': 'event', 'date': (self.today + timedelta(days=1)).isoformat()})
        event.refresh_from_db()
        self.assertEqual((event.title, event.date, event.start_time), ('Sinh nhật Mai (dời)', self.today + timedelta(days=1), None))

        self.client.post(reverse('core:event_toggle', args=[event.pk]))
        event.refresh_from_db()
        self.assertTrue(event.is_done)
        self.assertEqual(self.client.get(reverse('core:event_delete', args=[event.pk])).status_code, 405)
        self.client.post(reverse('core:event_delete', args=[event.pk]))
        self.assertFalse(Event.objects.exists())

    def test_invalid_times_are_rejected(self):
        for extra in ({'start_time': '10:00', 'end_time': '09:00'}, {'end_time': '09:00'}):
            self.client.post(reverse('core:event_create'), {
                'title': 'Sai giờ', 'kind': 'event', 'date': self.today.isoformat(), **extra})
        self.assertFalse(Event.objects.exists())

    def test_next_must_be_local(self):
        r = self.client.post(reverse('core:event_create'), {
            'title': 'Họp', 'kind': 'event', 'date': self.today.isoformat(), 'next': 'https://evil.example/'})
        self.assertRedirects(r, reverse('core:calendar'))


class MoveTests(Base):
    def move(self, kind, pk, day):
        return self.client.post(reverse('core:calendar_move'), {'kind': kind, 'id': pk, 'date': day})

    def test_drag_task_and_event_to_another_day(self):
        task = Task.objects.create(goal=self.goal, title='Việc', due_date=self.today, due_time=time(9, 0))
        event = Event.objects.create(user=self.user, title='Họp', date=self.today, start_time=time(14, 0))
        target = self.today + timedelta(days=3)
        self.assertTrue(self.move('task', task.pk, target.isoformat()).json()['ok'])
        self.assertTrue(self.move('event', event.pk, target.isoformat()).json()['ok'])
        task.refresh_from_db()
        event.refresh_from_db()
        self.assertEqual((task.due_date, task.due_time), (target, time(9, 0)))  # giờ giữ nguyên
        self.assertEqual((event.date, event.start_time), (target, time(14, 0)))

    def test_rejects_bad_input_and_other_kinds(self):
        task = Task.objects.create(goal=self.goal, title='Việc', due_date=self.today)
        self.assertEqual(self.move('task', task.pk, 'hôm nay').status_code, 400)
        self.assertEqual(self.move('goal', task.pk, self.today.isoformat()).status_code, 400)
        self.assertEqual(self.move('task', 999999, self.today.isoformat()).status_code, 404)
        self.assertEqual(self.client.get(reverse('core:calendar_move')).status_code, 405)
        task.refresh_from_db()
        self.assertEqual(task.due_date, self.today)

    def test_cannot_move_another_users_items(self):
        other = User.objects.create_user('binh', password='password123')
        goal = Goal.objects.create(user=other, title='Của Bình')
        task = Task.objects.create(goal=goal, title='Việc Bình', due_date=self.today)
        event = Event.objects.create(user=other, title='Họp Bình', date=self.today)
        target = (self.today + timedelta(days=5)).isoformat()
        self.assertEqual(self.move('task', task.pk, target).status_code, 404)
        self.assertEqual(self.move('event', event.pk, target).status_code, 404)
        task.refresh_from_db()
        event.refresh_from_db()
        self.assertEqual((task.due_date, event.date), (self.today, self.today))
        r = self.client.get(reverse('core:calendar'), {'view': 'day', 'd': self.today.isoformat()})
        self.assertNotContains(r, 'Họp Bình')


class ReminderTests(Base):
    def keys(self, now):
        return [r for r in due_reminders(self.user, now) if r[0].startswith('event:')]

    def test_timed_event_reminds_before_start(self):
        Event.objects.create(user=self.user, title='Họp nhóm', date=self.today, start_time=time(14, 0),
                             remind_minutes=60, location='Phòng A1')
        self.assertEqual(self.keys(self.at(self.today, 12, 30)), [])
        found = self.keys(self.at(self.today, 13, 5))
        self.assertEqual(len(found), 1)
        self.assertIn('Họp nhóm', found[0][1])
        self.assertIn('14:00', found[0][2])
        self.assertIn('Phòng A1', found[0][2])
        self.assertEqual(self.keys(self.at(self.today, 17, 0)), [])  # quá 2 giờ thì thôi

    def test_day_before_reminder_and_no_reminder(self):
        tomorrow = self.today + timedelta(days=1)
        Event.objects.create(user=self.user, title='Nộp hồ sơ', kind='deadline', date=tomorrow,
                             start_time=time(10, 0), remind_minutes=1440)
        Event.objects.create(user=self.user, title='Không nhắc', date=self.today, start_time=time(10, 30))
        found = self.keys(self.at(self.today, 10, 30))
        self.assertEqual([r[1] for r in found], ['🚩 Nộp hồ sơ'])
        self.assertIn('ngày mai', found[0][2])

    def test_done_deadline_is_not_reminded(self):
        Event.objects.create(user=self.user, title='Xong rồi', kind='deadline', date=self.today,
                             start_time=time(14, 0), remind_minutes=0, is_done=True)
        self.assertEqual(self.keys(self.at(self.today, 14, 5)), [])

    def test_digest_and_bell_include_today_events(self):
        from core.notifications import build_notifications

        Event.objects.create(user=self.user, title='Họp nhóm', date=self.today, start_time=time(14, 0))
        Event.objects.create(user=self.user, title='Hạn cũ', kind='deadline', date=self.today - timedelta(days=2))
        digest = next(r for r in due_reminders(self.user, self.at(self.today, 7, 5)) if r[0].startswith('digest:'))
        self.assertIn('14:00 Họp nhóm', digest[2])
        bell = {n['title']: n for n in build_notifications(self.user, self.today)}
        self.assertEqual(bell['Họp nhóm']['subtitle'], 'Hôm nay lúc 14:00')
        self.assertEqual(bell['Hạn cũ']['subtitle'], 'Trễ 2 ngày')

    def test_today_page_and_ics_include_events(self):
        from core.ics import build_ics

        ev = Event.objects.create(user=self.user, title='Họp nhóm', date=self.today, start_time=time(14, 0), end_time=time(15, 30))
        r = self.client.get(reverse('core:dashboard'))
        self.assertContains(r, 'Lịch hôm nay')
        self.assertContains(r, 'Họp nhóm')
        ics = build_ics(self.user, 'https://example.test')
        self.assertIn(f'UID:event-{ev.pk}@example.test', ics)
        self.assertIn('SUMMARY:Họp nhóm', ics)
        start_utc = self.at(self.today, 14).astimezone(timezone.get_fixed_timezone(0))
        self.assertIn(f'DTSTART:{start_utc:%Y%m%dT%H%M%SZ}', ics)
