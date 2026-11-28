"""Cân nặng & máy tính chỉ số cơ thể."""
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from finance import body
from finance.models import BodyMeasurement, BodyProfile

User = get_user_model()


class FormulaTests(SimpleTestCase):
    def test_bmi_and_asian_bands(self):
        self.assertEqual(body.bmi(60, 170), 20.8)
        cases = [(15.9, 'Thiếu cân nặng'), (18.4, 'Thiếu cân'), (18.5, 'Bình thường'), (22.9, 'Bình thường'),
                 (23.0, 'Thừa cân'), (24.9, 'Thừa cân'), (25.0, 'Béo phì độ I'), (30.0, 'Béo phì độ II')]
        for value, label in cases:
            self.assertEqual(body.classify_bmi(value)[0], label, value)

    def test_healthy_range_bmr_and_fat(self):
        self.assertEqual(body.healthy_weight_range(170), (53.5, 66.2))
        # Mifflin–St Jeor: 10*70 + 6.25*175 - 5*25 + 5
        self.assertEqual(body.bmr(70, 175, 25, 'male'), 1674)
        self.assertEqual(body.bmr(55, 160, 25, 'female'), 1264)
        # Deurenberg: 1.2*22 + 0.23*30 - 10.8 - 5.4
        self.assertEqual(body.body_fat_percent(22.0, 30, 'male'), 17.1)
        self.assertEqual(body.body_fat_percent(22.0, 30, 'female'), 27.9)


class Row:
    """Bản ghi đo giả để thử build_report không cần database."""
    def __init__(self, day, weight, waist=None):
        self.date, self.weight_kg, self.waist_cm = day, Decimal(str(weight)), Decimal(str(waist)) if waist else None


class Profile:
    def __init__(self, height=170, sex='male', birth_year=2000, activity='light', target=None):
        self.height_cm, self.sex, self.birth_year, self.activity = Decimal(str(height)), sex, birth_year, activity
        self.target_weight = Decimal(str(target)) if target else None


class ReportTests(SimpleTestCase):
    today = date(2026, 6, 15)

    def report(self, profile, *rows):
        return body.build_report(profile, list(rows), self.today)

    def texts(self, report):
        return ' | '.join(w['text'] for w in report.warnings)

    def test_no_measurement_means_no_report(self):
        self.assertIsNone(self.report(Profile()))

    def test_normal_weight_has_no_bmi_warning(self):
        r = self.report(Profile(), Row(self.today, 62))
        self.assertEqual((r.bmi, r.bmi_label, r.bmi_tone), (21.5, 'Bình thường', 'success'))
        self.assertEqual(r.warnings, [])
        self.assertEqual(r.tdee, round(body.bmr(62, 170, 26, 'male') * 1.375))
        labels = [m.label for m in r.metrics]
        self.assertIn('Mỡ cơ thể (ước tính)', labels)
        self.assertNotIn('Vòng eo / chiều cao', labels)  # chưa đo vòng eo

    def test_underweight_overweight_obese_warnings(self):
        self.assertIn('thiếu cân: cần thêm khoảng 3,5 kg', self.texts(self.report(Profile(), Row(self.today, 50))))
        self.assertIn('thừa cân nhẹ', self.texts(self.report(Profile(), Row(self.today, 68))))
        obese = self.report(Profile(), Row(self.today, 90))
        self.assertEqual(obese.bmi_tone, 'danger')
        self.assertIn('béo phì độ II', self.texts(obese))
        self.assertIn('gặp bác sĩ', self.texts(self.report(Profile(), Row(self.today, 44))))

    def test_waist_warnings_use_sex_specific_limit(self):
        r = self.report(Profile(sex='female', height=160), Row(self.today, 55, waist=82))
        self.assertIn('vượt ngưỡng béo bụng (80 cm)', self.texts(r))
        r = self.report(Profile(sex='male', height=170), Row(self.today, 62, waist=86))
        self.assertIn('quá một nửa chiều cao', self.texts(r))
        self.assertNotIn('béo bụng', self.texts(r))
        r = self.report(Profile(sex='male', height=170), Row(self.today, 62, waist=78))
        self.assertEqual(r.warnings, [])

    def test_rapid_loss_and_gain(self):
        fast_loss = self.report(Profile(), Row(self.today - timedelta(days=7), 64), Row(self.today, 62.5))
        self.assertEqual(fast_loss.change_7, -1.5)
        self.assertIn('nhanh hơn mức an toàn', self.texts(fast_loss))
        slow_loss = self.report(Profile(), Row(self.today - timedelta(days=7), 62.4), Row(self.today, 62))
        self.assertEqual(slow_loss.warnings, [])
        gain = self.report(Profile(), Row(self.today - timedelta(days=7), 60), Row(self.today, 61))
        self.assertIn('tăng khoảng 1,0 kg/tuần', self.texts(gain))

    def test_change_ignores_measurements_that_are_too_old(self):
        r = self.report(Profile(), Row(self.today - timedelta(days=200), 80), Row(self.today, 62))
        self.assertIsNone(r.change_7)
        self.assertIsNone(r.change_30)

    def test_target_weight_advice(self):
        lose = self.report(Profile(target=62), Row(self.today, 68))
        self.assertEqual(lose.target_calories, lose.tdee - 500)
        self.assertIn('Còn 6,0 kg tới mục tiêu', self.texts(lose))
        gain = self.report(Profile(target=60), Row(self.today, 55))
        self.assertEqual(gain.target_calories, gain.tdee + 300)
        unsafe = self.report(Profile(target=45), Row(self.today, 62))
        self.assertIn('dưới mức khoẻ mạnh', self.texts(unsafe))
        reached = self.report(Profile(target=62), Row(self.today, 62.2))
        self.assertIn('đúng cân nặng mục tiêu', self.texts(reached))

    def test_calorie_floor_for_small_bodies(self):
        r = self.report(Profile(sex='female', height=150, birth_year=1970, activity='sedentary', target=40),
                        Row(self.today, 44))
        self.assertEqual(r.target_calories, 1200)

    def test_minor_and_stale_notes(self):
        r = self.report(Profile(birth_year=2012), Row(self.today - timedelta(days=30), 50))
        self.assertIn('từ 18 tuổi', self.texts(r))
        self.assertIn('cách đây 30 ngày', self.texts(r))


class PageTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('an', password='password123')
        self.client.force_login(self.user)
        self.today = timezone.localdate()
        self.url = reverse('finance:body')

    def save_profile(self, **over):
        data = {'form': 'profile', 'profile-height_cm': '170', 'profile-sex': 'male', 'profile-birth_year': '2000',
                'profile-activity': 'light', 'profile-target_weight': ''}
        data.update(over)
        return self.client.post(self.url, data)

    def weigh(self, weight, day=None, **over):
        data = {'form': 'measure', 'measure-date': (day or self.today).isoformat(), 'measure-weight_kg': str(weight)}
        data.update(over)
        return self.client.post(self.url, data)

    def test_empty_page_then_full_report(self):
        r = self.client.get(self.url)
        self.assertContains(r, 'Máy tính chỉ số cơ thể')
        self.assertIsNone(r.context['report'])

        self.assertRedirects(self.save_profile(), self.url)
        self.assertRedirects(self.weigh('68', **{'measure-waist_cm': '86'}), self.url)
        r = self.client.get(self.url)
        report = r.context['report']
        self.assertEqual((report.bmi, report.bmi_label), (23.5, 'Thừa cân'))
        self.assertContains(r, 'Đánh giá &amp; cảnh báo')
        self.assertContains(r, 'thừa cân nhẹ')
        self.assertContains(r, 'weightChart')

    def test_same_day_overwrites_and_xp_awarded_once(self):
        self.weigh('60')
        self.user.profile.refresh_from_db()
        xp = self.user.profile.xp
        self.weigh('60.4')
        row = BodyMeasurement.objects.get(user=self.user)
        self.assertEqual(row.weight_kg, Decimal('60.4'))
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.xp, xp)

    def test_validation(self):
        self.weigh('5')                                           # quá nhẹ
        self.weigh('60', day=self.today + timedelta(days=1))      # ngày tương lai
        self.assertFalse(BodyMeasurement.objects.exists())
        self.save_profile(**{'profile-height_cm': '17'})
        self.save_profile(**{'profile-birth_year': str(self.today.year + 1)})
        self.assertFalse(BodyProfile.objects.exists())

    def test_delete_and_privacy(self):
        self.save_profile()
        self.weigh('60')
        other = User.objects.create_user('binh', password='password123')
        BodyMeasurement.objects.create(user=other, weight_kg=Decimal('99.9'))
        r = self.client.get(self.url)
        self.assertNotContains(r, '99,9')
        self.assertEqual(len(r.context['measurements']), 1)

        mine = BodyMeasurement.objects.get(user=self.user)
        self.client.post(reverse('finance:body_measurement_delete', args=[mine.pk]))
        self.assertFalse(BodyMeasurement.objects.filter(user=self.user).exists())
        self.assertTrue(BodyMeasurement.objects.filter(user=other).exists())

    def test_backup_round_trip(self):
        import json

        from core.exports import export_json
        from core.models import Event
        from core.restore import restore

        self.save_profile()
        self.weigh('60')
        Event.objects.create(user=self.user, title='Họp', date=self.today)
        restore(self.user, json.loads(export_json(self.user)), 'replace')
        self.assertEqual(BodyProfile.objects.get(user=self.user).height_cm, Decimal('170'))
        self.assertEqual(BodyMeasurement.objects.filter(user=self.user).count(), 1)
        self.assertEqual(Event.objects.filter(user=self.user).count(), 1)
