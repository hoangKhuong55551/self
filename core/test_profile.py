"""Trang Cá nhân: tổng quan, cây kỹ năng, cài đặt (hồ sơ, nhắc việc, mật khẩu)."""
import math
from datetime import date, datetime, time, timedelta
from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core import skills
from core.models import Event, SkillUnlock, XPEvent
from core.profile import activity_grid, streak_month, streak_summary
from core.reminders import due_reminders
from productivity.models import Goal, Habit, Task

User = get_user_model()


def png(size=(600, 400)):
    from PIL import Image

    out = BytesIO()
    Image.new('RGB', size, '#3366cc').save(out, 'PNG')
    return SimpleUploadedFile('me.png', out.getvalue(), content_type='image/png')


class Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('an', password='password123', first_name='Nguyễn', last_name='An')
        self.client.force_login(self.user)
        self.today = timezone.localdate()
        self.goal = Goal.objects.create(user=self.user, title='Học Django')

    def done_tasks(self, n):
        Task.objects.bulk_create([Task(goal=self.goal, title=f'Việc {i}', status='done') for i in range(n)])


class SkillTreeTests(Base):
    def branch(self, code):
        return next(b for b in skills.build_tree(self.user)['branches'] if b['code'] == code)

    def test_empty_account_has_one_open_node_per_branch(self):
        tree = skills.build_tree(self.user)
        self.assertEqual((tree['unlocked'], tree['total'], tree['percent']), (0, 56, 0))
        for b in tree['branches']:
            self.assertEqual([n['state'] for n in b['nodes']], ['next'] + ['locked'] * 6, b['code'])

    def test_path_is_sequential(self):
        # 30 task xong: nút 1 mở, nút 2 (chuỗi 7 ngày) chưa đạt nên nút 3 (25 task) vẫn khoá dù đã đủ số
        self.done_tasks(30)
        b = self.branch('discipline')
        self.assertEqual([n['state'] for n in b['nodes']], ['unlocked', 'next'] + ['locked'] * 5)
        self.assertEqual((b['unlocked'], b['next']['title'], b['nodes'][2]['percent']), (1, 'Một tuần bền bỉ', 100))

        self.user.profile.longest_streak = 8
        self.user.profile.save()
        b = self.branch('discipline')
        self.assertEqual([n['state'] for n in b['nodes']], ['unlocked'] * 3 + ['next'] + ['locked'] * 3)
        self.assertEqual((b['percent'], b['next']['title']), (43, 'Trăm lần như một'))

    def test_coordinates_stay_inside_the_square_and_use_dots(self):
        for b in skills.build_tree(self.user)['branches']:
            for value in [b['label_x'], b['label_y']] + [n[k] for n in b['nodes'] for k in ('x', 'y')]:
                self.assertRegex(value, r'^\d+\.\d\d$')
                self.assertTrue(0 < float(value) < 100, value)

    def test_nodes_do_not_overlap(self):
        # Nút rộng 4.8% khung: hai nút bất kỳ phải cách nhau hơn thế, và không đè lên avatar ở tâm
        points = [(float(n['x']), float(n['y']))
                  for b in skills.build_tree(self.user)['branches'] for n in b['nodes']]
        self.assertEqual(len(points), len(set(points)))
        for i, (x1, y1) in enumerate(points):
            self.assertGreater(math.hypot(x1 - 50, y1 - 50), 7 + 2.4 + 2)
            for x2, y2 in points[i + 1:]:
                self.assertGreater(math.hypot(x1 - x2, y1 - y2), 5.2)

    def test_every_branch_links_to_a_real_page(self):
        for b in skills.BRANCHES:
            self.assertTrue(reverse(b.url_name), b.code)
            self.assertEqual(len(b.nodes), 7, b.code)

    def test_only_my_data_counts(self):
        other = User.objects.create_user('binh', password='password123')
        goal = Goal.objects.create(user=other, title='Của Bình')
        Task.objects.create(goal=goal, title='Việc Bình', status='done')
        self.assertEqual(skills.build_tree(self.user)['unlocked'], 0)

    def test_page_shows_tree_and_active_goals(self):
        self.done_tasks(1)
        Goal.objects.create(user=self.user, title='Đã xong rồi', status='completed')
        r = self.client.get(reverse('core:skills'))
        self.assertContains(r, 'skill-node is-unlocked', count=1)
        self.assertContains(r, 'skill-node is-next', count=8)
        self.assertContains(r, 'Học Django')
        self.assertNotContains(r, 'Đã xong rồi')

    def test_unlock_is_recorded_once_and_only_fresh_the_first_time(self):
        self.done_tasks(1)
        tree = skills.build_tree(self.user)
        self.assertEqual(skills.record_unlocks(self.user, tree), 1)
        node = tree['branches'][2]['nodes'][0]
        self.assertEqual((node['code'], node['fresh']), ('discipline-1', True))
        self.assertIsNotNone(node['unlocked_at'])
        self.assertIsNone(tree['branches'][2]['nodes'][1]['unlocked_at'])

        again = skills.build_tree(self.user)
        self.assertEqual(skills.record_unlocks(self.user, again), 0)
        self.assertFalse(again['branches'][2]['nodes'][0]['fresh'])
        self.assertEqual(again['branches'][2]['nodes'][0]['unlocked_at'], node['unlocked_at'])
        self.assertEqual(SkillUnlock.objects.filter(user=self.user).count(), 1)

    def test_history_lists_unlocked_nodes_newest_first(self):
        self.done_tasks(1)
        skills.record_unlocks(self.user, skills.build_tree(self.user))
        SkillUnlock.objects.filter(user=self.user).update(unlocked_at=timezone.now() - timedelta(days=3))
        self.user.profile.longest_streak = 8
        self.user.profile.save()
        self.done_tasks(30)
        tree = skills.build_tree(self.user)
        skills.record_unlocks(self.user, tree)
        history = skills.unlock_history(tree)
        self.assertEqual([h['code'] for h in history], ['discipline-3', 'discipline-2', 'discipline-1'])
        self.assertEqual((history[0]['branch'], history[2]['fresh']), ('Kỷ luật', False))
        self.assertEqual(len(skills.unlock_history(tree, limit=2)), 2)

    def test_page_animates_a_new_unlock_only_once(self):
        self.done_tasks(1)
        r = self.client.get(reverse('core:skills'))
        self.assertContains(r, 'skill-node is-unlocked is-fresh', count=1)
        self.assertContains(r, 'skill-fresh-banner')
        self.assertContains(r, 'Lịch sử mở khoá')
        self.assertContains(r, 'data-requires="Khởi động"')
        r = self.client.get(reverse('core:skills'))
        self.assertNotContains(r, 'is-unlocked is-fresh')
        self.assertNotContains(r, 'skill-fresh-banner')
        self.assertContains(r, 'class="skill-chip', count=9)


class OverviewTests(Base):
    def test_overview_renders_for_new_and_active_accounts(self):
        r = self.client.get(reverse('core:profile'))
        self.assertContains(r, 'Nguyễn An')
        self.assertContains(r, 'Chưa có huy hiệu nào')
        self.done_tasks(1)
        self.user.profile.award_xp_once('task:1', 20, 'Xong việc 1')
        r = self.client.get(reverse('core:profile'))
        self.assertContains(r, 'Khởi động')            # huy hiệu vừa mở
        self.assertContains(r, 'Xong việc 1')
        self.assertEqual(r.context['stats'][0]['value'], 1)
        self.assertEqual(r.context['unlocked_count'], 1)

    def _xp_on(self, *days_ago):
        for n in days_ago:
            event = XPEvent.objects.create(user=self.user, key=f'streak-test:{n}', amount=5)
            moment = timezone.make_aware(datetime.combine(self.today - timedelta(days=n), time(12)))
            XPEvent.objects.filter(pk=event.pk).update(created_at=moment)

    def test_streak_survives_until_the_day_ends(self):
        self._xp_on(1, 2, 5, 6, 7, 8)
        s = streak_summary(self.user, self.today)
        self.assertEqual((s['current'], s['best'], s['active_today'], s['next'], s['milestone']), (2, 4, False, 3, 0))
        self._xp_on(0)
        s = streak_summary(self.user, self.today)
        self.assertEqual((s['current'], s['next'], s['left'], s['milestone']), (3, 7, 4, 3))

    def test_streak_broken_after_a_missed_day(self):
        self._xp_on(2, 3)
        self.assertEqual(streak_summary(self.user, self.today)['current'], 0)

    def test_streak_month_bounds(self):
        day = date(2026, 3, 15)
        march = streak_month({date(2026, 3, 1), date(2026, 2, 28)}, day, '2026-03')
        self.assertEqual((march['count'], march['prev'], march['next']), (1, date(2026, 2, 28), None))
        self.assertEqual(streak_month(set(), day, '2026-02')['next'], date(2026, 3, 1))
        for bad in ('', 'abc', '2099-01', '2026-13'):
            self.assertEqual(streak_month(set(), day, bad)['first'], date(2026, 3, 1))

    def test_streak_calendar_and_unlock_card_are_rendered(self):
        self._xp_on(0)
        self.assertContains(self.client.get(reverse('core:profile') + '?month=0001-01'), 'id="streak"')
        Habit.objects.bulk_create(Habit(user=self.user, name=f'H{i}') for i in range(3))
        r = self.client.get(reverse('core:dashboard'))
        self.assertContains(r, 'data-extra="badge ')
        self.assertContains(r, 'streak-week')

    def test_activity_grid_groups_xp_by_local_day(self):
        XPEvent.objects.create(user=self.user, key='a', amount=10)
        XPEvent.objects.create(user=self.user, key='b', amount=35)
        old = XPEvent.objects.create(user=self.user, key='c', amount=5)
        XPEvent.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=2))
        XPEvent.objects.create(user=User.objects.create_user('binh'), key='a', amount=500)
        grid = activity_grid(self.user, self.today)
        cells = {c['date']: c for col in grid['columns'] for c in col if c}
        self.assertEqual((cells[self.today]['xp'], cells[self.today]['level']), (45, 3))
        self.assertEqual(cells[self.today - timedelta(days=2)]['xp'], 5)
        self.assertEqual((grid['active_days'], grid['total_xp'], grid['current_streak']), (2, 50, 1))
        self.assertEqual(len(grid['columns']), 26)

    def test_tabs_share_the_profile_header(self):
        for name in ('profile', 'skills', 'achievements', 'settings', 'export'):
            r = self.client.get(reverse(f'core:{name}'))
            self.assertEqual(r.status_code, 200, name)
            self.assertContains(r, 'profile-hero')
            self.assertContains(r, 'Cây kỹ năng')

    def test_pages_require_login(self):
        self.client.logout()
        for name in ('profile', 'skills', 'settings'):
            self.assertEqual(self.client.get(reverse(f'core:{name}')).status_code, 302, name)


@override_settings(DEFAULT_FILE_STORAGE='django.core.files.storage.InMemoryStorage',
                   STORAGES={'default': {'BACKEND': 'django.core.files.storage.InMemoryStorage'},
                             'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class SettingsTests(Base):
    url = '/me/settings/'

    def save_profile(self, **over):
        data = {'form': 'profile', 'first_name': 'Trần', 'last_name': 'Bình', 'email': 'b@example.com', 'bio': 'Xin chào'}
        data.update(over)
        return self.client.post(self.url, data)

    def test_profile_form_saves_user_and_profile(self):
        self.assertRedirects(self.save_profile(), self.url)
        self.user.refresh_from_db()
        self.assertEqual((self.user.get_full_name(), self.user.email, self.user.profile.bio),
                         ('Trần Bình', 'b@example.com', 'Xin chào'))
        self.assertContains(self.client.get(reverse('core:profile')), 'Xin chào')

    def test_avatar_is_squared_shrunk_and_removable(self):
        from PIL import Image

        self.save_profile(avatar=png())
        profile = self.user.profile
        profile.refresh_from_db()
        self.assertTrue(profile.avatar.name.startswith('avatars/'))
        with profile.avatar.open() as f:
            self.assertEqual(Image.open(f).size, (320, 320))
        self.assertContains(self.client.get(self.url), profile.avatar.url)

        self.save_profile(remove_avatar='on')
        profile.refresh_from_db()
        self.assertFalse(profile.avatar)

    def test_bad_avatar_and_email_are_rejected(self):
        fake = SimpleUploadedFile('me.png', b'<script>alert(1)</script>', content_type='image/png')
        r = self.save_profile(avatar=fake)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.context['profile_form'].errors['avatar'])
        r = self.save_profile(email='khong-phai-email')
        self.assertTrue(r.context['profile_form'].errors['email'])
        self.user.refresh_from_db()
        self.assertEqual((self.user.first_name, self.user.profile.bio), ('Nguyễn', ''))

    def test_password_change_keeps_session(self):
        r = self.client.post(self.url, {'form': 'password', 'old_password': 'sai', 'new_password1': 'matkhau-moi-99',
                                        'new_password2': 'matkhau-moi-99'})
        self.assertTrue(r.context['password_form'].errors['old_password'])
        r = self.client.post(self.url, {'form': 'password', 'old_password': 'password123',
                                        'new_password1': 'matkhau-moi-99', 'new_password2': 'matkhau-moi-99'})
        self.assertRedirects(r, self.url + '#password', fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('matkhau-moi-99'))
        self.assertEqual(self.client.get(self.url).status_code, 200)  # vẫn đăng nhập

    def test_one_form_does_not_touch_the_others(self):
        r = self.client.get(self.url)
        self.assertEqual(r.context['notify_form']['digest_hour'].value(), 7)   # giờ mặc định của hệ thống
        self.assertNotContains(r, 'autofocus')
        self.client.post(self.url, {'form': 'notify', 'digest_hour': '9', 'notify_weekly': 'on'})
        self.user.refresh_from_db()
        profile = self.user.profile
        self.assertEqual((profile.notify_digest, profile.digest_hour, profile.notify_weekly), (False, 9, True))
        self.assertEqual(self.user.first_name, 'Nguyễn')
        self.assertTrue(self.user.check_password('password123'))
        r = self.client.post(self.url, {'form': 'notify', 'digest_hour': '3'})
        self.assertTrue(r.context['notify_form'].errors['digest_hour'])


class ReminderPreferenceTests(Base):
    def at(self, day, hour):
        return timezone.make_aware(datetime.combine(day, time(hour, 5)), timezone.get_current_timezone())

    def kinds(self, now):
        self.user.refresh_from_db()
        return {r[0].split(':')[0] for r in due_reminders(self.user, now)}

    def test_digest_follows_my_hour_and_switch(self):
        Event.objects.create(user=self.user, title='Họp', date=self.today)
        self.assertIn('digest', self.kinds(self.at(self.today, 7)))        # mặc định 7 giờ
        profile = self.user.profile
        profile.digest_hour = 9
        profile.save()
        self.assertNotIn('digest', self.kinds(self.at(self.today, 7)))
        self.assertIn('digest', self.kinds(self.at(self.today, 9)))
        profile.notify_digest = False
        profile.save()
        self.assertNotIn('digest', self.kinds(self.at(self.today, 9)))

    def test_weekly_review_switch(self):
        sunday = self.today + timedelta(days=(6 - self.today.weekday()) % 7)
        self.assertIn('weekreview', self.kinds(self.at(sunday, 21)))
        profile = self.user.profile
        profile.notify_weekly = False
        profile.save()
        self.assertNotIn('weekreview', self.kinds(self.at(sunday, 21)))

    def test_backup_keeps_bio_and_reminder_settings(self):
        import json

        from core.exports import export_json
        from core.restore import restore

        profile = self.user.profile
        profile.bio, profile.digest_hour, profile.notify_weekly = 'Sinh viên', 10, False
        profile.save()
        backup = json.loads(export_json(self.user))
        profile.bio, profile.digest_hour, profile.notify_weekly = '', None, True
        profile.save()
        restore(self.user, backup, 'replace')
        profile.refresh_from_db()
        self.assertEqual((profile.bio, profile.digest_hour, profile.notify_weekly), ('Sinh viên', 10, False))
