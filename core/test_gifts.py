"""Hộp quà mỗi ngày và bộ màu lưu theo tài khoản."""
import json
from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core import friends, room
from core.exports import export_json
from core.models import DailyGift, UserProfile, XPEvent
from core.restore import restore
from core.themes import THEMES

User = get_user_model()


class GiftTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('an', password='password123')
        self.client.force_login(self.user)
        self.today = timezone.localdate()

    def _active(self, *days_ago):
        for n in days_ago:
            event = XPEvent.objects.create(user=self.user, key=f'gift-test:{n}', amount=5)
            moment = timezone.make_aware(datetime.combine(self.today - timedelta(days=n), time(12)))
            XPEvent.objects.filter(pk=event.pk).update(created_at=moment)

    def open(self):
        return self.client.post(reverse('core:gift_open'))

    def test_needs_real_activity_today(self):
        self._active(1)
        self.open()
        self.assertFalse(DailyGift.objects.exists())
        self.assertFalse(XPEvent.objects.filter(key__startswith='gift:').exists())
        self.assertEqual(self.client.get(reverse('core:gift_open')).status_code, 405)

    def test_opened_once_per_day(self):
        self._active(0)
        self.open()
        self.open()
        gift = DailyGift.objects.get()
        self.assertEqual(XPEvent.objects.get(key=f'gift:{self.today}').amount, gift.xp)
        self.assertEqual(gift.sticker, '')
        self.assertEqual(UserProfile.objects.get(user=self.user).xp, gift.xp)

    def test_third_day_gives_an_unowned_sticker_for_the_room(self):
        codes = list(room.GIFT_STICKERS)
        for i, code in enumerate(codes[1:], 10):
            DailyGift.objects.create(user=self.user, day=self.today - timedelta(days=i), xp=5, sticker=code)
        self._active(0, 1, 2)
        item = room.BY_CODE[f'guest-{codes[0]}']
        self.assertFalse(room.is_unlocked(item, room.progress(self.user)))
        page = self.client.post(reverse('core:gift_open'), follow=True)
        self.assertEqual(DailyGift.objects.get(day=self.today).sticker, codes[0])
        self.assertTrue(room.is_unlocked(item, room.progress(self.user)))
        self.assertContains(page, 'data-extra="gift /static/')

    def test_backup_restores_gifts_and_theme(self):
        self._active(0, 1, 2)
        self.open()
        UserProfile.objects.filter(user=self.user).update(theme='usagi', dark_mode=True)
        data = json.loads(export_json(self.user))
        UserProfile.objects.filter(user=self.user).update(theme='', dark_mode=None)
        restore(self.user, data, 'replace')
        restore(self.user, data, 'merge')
        self.assertEqual(DailyGift.objects.filter(user=self.user).count(), 1)
        profile = UserProfile.objects.get(user=self.user)
        self.assertEqual((profile.theme, profile.dark_mode), ('usagi', True))


class ThemeTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('an', password='password123')
        self.client.force_login(self.user)

    def test_saved_per_account_and_rendered(self):
        url = reverse('core:theme_save')
        self.assertEqual(self.client.post(url, {'theme': 'night', 'dark': '1'}).status_code, 200)
        self.assertEqual(self.client.post(url, {'dark': '0'}).status_code, 200)
        self.assertEqual(self.client.post(url, {'theme': 'x'}).status_code, 400)
        profile = UserProfile.objects.get(user=self.user)
        self.assertEqual((profile.theme, profile.dark_mode), ('night', False))
        self.assertContains(self.client.get(reverse('core:room')), 'data-user-theme="night" data-user-dark="0"')

    def test_every_sticker_file_exists(self):
        names = list(friends.EMPTY.values()) + [n for pool in friends.HERO.values() for n in pool]
        for name in names:
            self.assertTrue(finders.find(friends.path(name)), name)
        self.assertTrue(finders.find(friends.empty_friend('bi-khong-co')))

    def test_every_theme_has_its_sticker(self):
        for theme in THEMES:
            self.assertTrue(finders.find(theme['friend']), theme['code'])
