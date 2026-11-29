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
        self.height_cm, self.sex, self.activity = Decimal(str(height)), sex, activity
        self.birth_date = date(birth_year, 1, 1)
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


class AgeTests(SimpleTestCase):
    def test_age_counts_birthday(self):
        born = date(2005, 6, 16)
        self.assertEqual(body.age_on(born, date(2026, 6, 15)), 20)  # chưa tới sinh nhật
        self.assertEqual(body.age_on(born, date(2026, 6, 16)), 21)
        self.assertEqual(body.age_on(None, date(2026, 6, 16)), 0)


class PageTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('an', password='password123')
        self.client.force_login(self.user)
        self.today = timezone.localdate()
        self.url = reverse('finance:body')

    def measure(self, weight='68', day=None, url=None, **over):
        data = {'date': (day or self.today).isoformat(), 'weight_kg': weight, 'height_cm': '170', 'waist_cm': '',
                'sex': 'male', 'birth_date': '2000-05-20', 'activity': 'light', 'target_weight': '', 'note': ''}
        data.update(over)
        return self.client.post(url or self.url, data)

    def test_one_form_saves_everything_and_shows_report(self):
        r = self.client.get(self.url)
        self.assertContains(r, 'Máy tính chỉ số cơ thể')
        self.assertContains(r, 'Đo chỉ số')
        self.assertIsNone(r.context['report'])
        for name in ('date', 'weight_kg', 'height_cm', 'waist_cm', 'sex', 'birth_date'):
            self.assertContains(r, f'name="{name}"')

        self.assertRedirects(self.measure(waist_cm='86'), self.url)
        profile = BodyProfile.objects.get(user=self.user)
        self.assertEqual((profile.height_cm, profile.sex, profile.birth_date), (Decimal('170'), 'male', date(2000, 5, 20)))
        row = BodyMeasurement.objects.get(user=self.user)
        self.assertEqual((row.weight_kg, row.waist_cm), (Decimal('68'), Decimal('86')))

        r = self.client.get(self.url)
        report = r.context['report']
        self.assertEqual((report.bmi, report.bmi_label), (23.5, 'Thừa cân'))
        self.assertContains(r, 'Đánh giá &amp; cảnh báo')
        self.assertContains(r, 'thừa cân nhẹ')
        self.assertContains(r, 'weightChart')
        # Lần sau form điền sẵn chiều cao, giới tính, ngày sinh
        form = r.context['form']
        self.assertEqual((form['height_cm'].value(), form['sex'].value(), form['birth_date'].value()),
                         (Decimal('170'), 'male', date(2000, 5, 20)))

    def test_same_day_overwrites_and_xp_awarded_once(self):
        self.measure('60')
        self.user.profile.refresh_from_db()
        xp = self.user.profile.xp
        self.measure('60.4')
        self.assertEqual(BodyMeasurement.objects.get(user=self.user).weight_kg, Decimal('60.4'))
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.xp, xp)

    def test_validation(self):
        self.measure('5')                                          # quá nhẹ
        self.measure(day=self.today + timedelta(days=1))           # ngày đo ở tương lai
        self.measure(height_cm='17')
        self.measure(birth_date=(self.today + timedelta(days=1)).isoformat())
        self.measure(sex='')
        self.assertFalse(BodyMeasurement.objects.exists())
        self.assertFalse(BodyProfile.objects.exists())

    def test_edit_measurement(self):
        self.measure('60', day=self.today - timedelta(days=3))
        self.measure('61')
        old = BodyMeasurement.objects.get(user=self.user, date=self.today - timedelta(days=3))
        edit_url = reverse('finance:body_measurement_edit', args=[old.pk])
        r = self.client.get(edit_url)
        self.assertContains(r, 'Sửa lần đo')
        self.assertEqual(r.context['form']['weight_kg'].value(), Decimal('60.0'))

        # Dời sang ngày đã có lần đo khác: báo lỗi, không ghi đè
        r = self.measure('59', url=edit_url)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.context['form'].errors['date'])
        self.assertEqual(BodyMeasurement.objects.filter(user=self.user).count(), 2)

        day = self.today - timedelta(days=4)
        self.assertRedirects(self.measure('59.5', day=day, url=edit_url, waist_cm='80', height_cm='171'), self.url)
        old.refresh_from_db()
        self.assertEqual((old.date, old.weight_kg, old.waist_cm), (day, Decimal('59.5'), Decimal('80')))
        self.assertEqual(BodyProfile.objects.get(user=self.user).height_cm, Decimal('171'))
        self.assertEqual(BodyMeasurement.objects.filter(user=self.user).count(), 2)

    def test_delete_and_privacy(self):
        self.measure('60')
        other = User.objects.create_user('binh', password='password123')
        theirs = BodyMeasurement.objects.create(user=other, weight_kg=Decimal('99.9'))
        r = self.client.get(self.url)
        self.assertNotContains(r, '99,9')
        self.assertEqual(len(r.context['measurements']), 1)
        self.assertEqual(self.client.get(reverse('finance:body_measurement_edit', args=[theirs.pk])).status_code, 404)

        mine = BodyMeasurement.objects.get(user=self.user)
        self.assertContains(r, reverse('finance:body_measurement_edit', args=[mine.pk]))
        self.client.post(reverse('finance:body_measurement_delete', args=[mine.pk]))
        self.assertFalse(BodyMeasurement.objects.filter(user=self.user).exists())
        self.assertTrue(BodyMeasurement.objects.filter(user=other).exists())
        self.assertEqual(self.client.get(self.url).status_code, 200)  # hết lần đo: trang vẫn mở, chưa có báo cáo

    def test_backup_round_trip(self):
        import json

        from core.exports import export_json
        from core.models import Event
        from core.restore import restore

        self.measure('60')
        Event.objects.create(user=self.user, title='Họp', date=self.today)
        restore(self.user, json.loads(export_json(self.user)), 'replace')
        profile = BodyProfile.objects.get(user=self.user)
        self.assertEqual((profile.height_cm, profile.birth_date), (Decimal('170'), date(2000, 5, 20)))
        self.assertEqual(BodyMeasurement.objects.filter(user=self.user).count(), 1)
        self.assertEqual(Event.objects.filter(user=self.user).count(), 1)


class MigrationTests(TestCase):
    def test_birth_year_becomes_january_first(self):
        from importlib import import_module

        from django.apps import apps as real_apps

        module = import_module('finance.migrations.0010_remove_bodyprofile_birth_year_bodyprofile_birth_date')

        class FakeProfile:
            def __init__(self, year):
                self.birth_year, self.birth_date, self.saved = year, None, None

            def save(self, update_fields):
                self.saved = update_fields

        rows = [FakeProfile(2005), FakeProfile(1700)]

        class FakeApps:
            def get_model(self, app, name):
                return type('M', (), {'objects': type('O', (), {'all': staticmethod(lambda: rows)})})

        module.year_to_date(FakeApps(), None)
        self.assertEqual([r.birth_date for r in rows], [date(2005, 1, 1), date(1900, 1, 1)])
        self.assertTrue(real_apps.get_model('finance', 'BodyProfile')._meta.get_field('birth_date').null)
