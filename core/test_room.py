"""Căn phòng nhỏ: mở khoá theo dữ liệu thật, lưu bày trí theo tài khoản, sao lưu và khôi phục."""
import json
import re
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import TestCase
from django.urls import reverse

from core import room
from core.exports import export_json
from core.models import RoomLayout, UserAchievement, UserProfile
from core.restore import restore

User = get_user_model()


class CatalogTest(TestCase):
    def test_codes_are_unique_and_every_art_exists(self):
        self.assertEqual(len(room.BY_CODE), len(room.ITEMS))
        art = Path(settings.BASE_DIR, 'core/templates/core/partials/room_art.html').read_text(encoding='utf-8')
        symbols = set(re.findall(r'id="ra-([\w-]+)"', art))
        for item in room.ITEMS:
            with self.subTest(item=item.code):
                if item.slot in ('friend', 'guest'):
                    self.assertTrue(finders.find(item.art))
                else:
                    self.assertIn(item.art, symbols)


class RoomTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('an', password='password123')
        self.client.force_login(self.user)

    def equip(self, slot, item):
        return self.client.post(reverse('core:room_equip'), {'slot': slot, 'item': item})

    def current(self, slot):
        user = User.objects.get(pk=self.user.pk)  # profile không dùng bản cũ trong bộ nhớ
        found = next(s for s in room.build_room(user)['slots'] if s['code'] == slot)['current']
        return found.code if found else None

    def test_equip_is_saved_and_other_slots_are_kept(self):
        self.assertEqual(self.equip('wall', 'wall-cream').status_code, 200)
        self.assertEqual(self.equip('guest', 'guest-good').status_code, 200)
        self.assertEqual(self.equip('rug', 'none').status_code, 200)
        self.assertEqual((self.current('wall'), self.current('guest'), self.current('rug'), self.current('bed')),
                         ('wall-cream', 'guest-good', None, 'bed-sky'))
        self.assertContains(self.client.get(reverse('core:room')), 'data-item="wall-cream"')

    def test_locked_or_invalid_items_are_rejected(self):
        for slot, item in (('bed', 'bed-pink'), ('bed', 'none'), ('bed', 'wall-sky'), ('bed', 'x'), ('', '')):
            with self.subTest(slot=slot, item=item):
                self.assertEqual(self.equip(slot, item).status_code, 400)
        self.assertFalse(RoomLayout.objects.exists())
        self.assertEqual(self.client.get(reverse('core:room_equip')).status_code, 405)

    def test_level_and_badges_unlock_items(self):
        UserProfile.objects.filter(user=self.user).update(level=3)
        UserAchievement.objects.bulk_create(UserAchievement(user=self.user, code=f'c{i}') for i in range(3))
        self.assertEqual(self.equip('bed', 'bed-pink').status_code, 200)
        self.assertEqual(self.equip('shelf', 'shelf-mint').status_code, 200)
        self.assertEqual(self.equip('desk', 'desk-white').status_code, 400)

    def test_tampered_layout_falls_back_to_defaults(self):
        for items in ({'bed': 'bed-cloud', 'wall': ['x'], 'desk': 'none'}, ['x'], 'x'):
            RoomLayout.objects.update_or_create(user=self.user, defaults={'items': items})
            self.assertEqual((self.current('bed'), self.current('wall'), self.current('desk')),
                             ('bed-sky', 'wall-sky', 'desk-oak'))

    def test_backup_round_trip_and_merge_keeps_current_room(self):
        self.equip('wall', 'wall-cream')
        data = json.loads(export_json(self.user))
        self.equip('wall', 'wall-sky')
        restore(self.user, data, 'merge')
        self.assertEqual(self.current('wall'), 'wall-sky')
        restore(self.user, data, 'replace')
        self.assertEqual(self.current('wall'), 'wall-cream')
