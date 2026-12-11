"""Trang môn học: điểm thành phần (trọng số, quy đổi, mục tiêu) và điểm danh."""
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from academic.models import Absence, Course, GradeItem, Semester
from academic.services_course import absence_summary, grade_summary, letter_for

User = get_user_model()


class CourseDetailTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('sv', password='password123')
        self.client.force_login(self.user)
        sem = Semester.objects.create(user=self.user, name='HK1', year=2026, term='spring', is_current=True)
        self.course = Course.objects.create(semester=sem, name='Công nghệ Web', credits=3, absence_limit=3)

    def _item(self, name, weight, score=None):
        return GradeItem.objects.create(course=self.course, name=name, weight=weight,
                                        score=None if score is None else Decimal(str(score)))

    def test_letter_scale_boundaries(self):
        self.assertEqual(letter_for(8.5), ('A', 4.0))
        self.assertEqual(letter_for(8.49), ('B+', 3.5))
        self.assertEqual(letter_for(4), ('D', 1.0))
        self.assertEqual(letter_for(3.99), ('F', 0.0))

    def test_summary_while_final_is_missing(self):
        self._item('Chuyên cần', 10, 10)
        self._item('Giữa kỳ', 30, 7)
        self._item('Cuối kỳ', 60)
        s = grade_summary(self.course.grade_items.all())
        self.assertEqual(s['earned'], Decimal('3.10'))       # 10*0.1 + 7*0.3
        self.assertEqual(s['current'], Decimal('7.75'))      # 3.1 / 0.4
        self.assertIsNone(s['final'])
        targets = {t['letter']: t for t in s['targets']}
        self.assertEqual(targets['A']['need'], Decimal('9.00'))   # (8.5 - 3.1) / 0.6
        self.assertEqual(targets['A']['state'], 'open')
        self.assertEqual(targets['D']['need'], Decimal('1.50'))

    def test_target_out_of_reach_and_already_reached(self):
        self._item('Quá trình', 50, 2)
        self._item('Cuối kỳ', 50)
        targets = {t['letter']: t['state'] for t in grade_summary(self.course.grade_items.all())['targets']}
        self.assertEqual(targets['A'], 'lost')      # cần 15 điểm ở phần còn lại
        self.assertEqual(targets['D'], 'open')
        GradeItem.objects.filter(name='Quá trình').update(score=Decimal('9'))
        targets = {t['letter']: t['state'] for t in grade_summary(self.course.grade_items.all())['targets']}
        self.assertEqual(targets['D'], 'reached')   # đã có 4.5 điểm chắc chắn

    def test_apply_final_grade_to_transcript(self):
        self._item('Giữa kỳ', 40, 8)
        self._item('Cuối kỳ', 60, 9)
        s = grade_summary(self.course.grade_items.all())
        self.assertEqual((s['final'], s['letter'], s['grade4']), (Decimal('8.60'), 'A', 4.0))
        self.client.post(reverse('academic:course_apply_grade', args=[self.course.pk]))
        self.course.refresh_from_db()
        self.assertEqual(self.course.grade, 4.0)
        self.assertTrue(self.course.is_completed)

    def test_apply_refused_until_every_column_is_graded(self):
        self._item('Giữa kỳ', 40, 8)
        self._item('Cuối kỳ', 60)
        self.client.post(reverse('academic:course_apply_grade', args=[self.course.pk]))
        self.course.refresh_from_db()
        self.assertIsNone(self.course.grade)
        self.assertFalse(self.course.is_completed)

    def test_weights_cannot_exceed_100(self):
        self._item('Giữa kỳ', 40)
        url = reverse('academic:course_grade_add', args=[self.course.pk])
        response = self.client.post(url, {'name': 'Cuối kỳ', 'weight': '70', 'score': ''})
        self.assertContains(response, 'vượt 100%')
        self.assertEqual(self.course.grade_items.count(), 1)
        self.client.post(url, {'name': 'Cuối kỳ', 'weight': '60', 'score': '11'})
        self.assertEqual(self.course.grade_items.count(), 1)   # điểm ngoài thang 10
        self.client.post(url, {'name': 'Cuối kỳ', 'weight': '60', 'score': '7.5'})
        self.assertEqual(self.course.grade_items.count(), 2)

    def test_edit_grade_item_keeps_its_own_weight_out_of_the_total(self):
        item = self._item('Giữa kỳ', 40)
        self._item('Cuối kỳ', 60)
        self.client.post(reverse('academic:grade_item_edit', args=[item.pk]), {'name': 'Giữa kỳ', 'weight': '40', 'score': '6'})
        item.refresh_from_db()
        self.assertEqual(item.score, Decimal('6'))

    def test_absences_count_against_limit_except_excused(self):
        url = reverse('academic:course_absence_add', args=[self.course.pk])
        self.client.post(url, {'date': '2026-03-02', 'note': 'Ốm', 'excused': 'on'})
        self.client.post(url, {'date': '2026-03-09'})
        self.client.post(url, {'date': '2026-03-16'})
        info = absence_summary(self.course)
        self.assertEqual((info['total'], info['unexcused'], info['left'], info['state']), (3, 2, 1, 'warn'))
        response = self.client.post(url, {'date': '2026-03-23'}, follow=True)
        self.assertContains(response, 'dùng hết số buổi được vắng')
        self.client.post(url, {'date': '2026-03-30'})
        self.assertEqual(absence_summary(self.course)['state'], 'over')

    def test_absence_delete_and_no_limit(self):
        absence = Absence.objects.create(course=self.course, date=date(2026, 3, 2))
        self.client.post(reverse('academic:absence_delete', args=[absence.pk]))
        self.assertFalse(Absence.objects.exists())
        self.course.absence_limit = None
        self.assertEqual(absence_summary(self.course)['state'], 'none')

    def test_pages_render(self):
        self._item('Giữa kỳ', 40, 8)
        Absence.objects.create(course=self.course, date=date(2026, 3, 2))
        response = self.client.get(reverse('academic:course_detail', args=[self.course.pk]))
        self.assertContains(response, 'Giữa kỳ')
        self.assertContains(response, 'Còn được vắng 2 buổi')
        response = self.client.get(reverse('academic:course_list'))
        self.assertContains(response, 'Công nghệ Web')
        self.assertContains(response, 'Vắng 1/3 buổi')

    def test_course_edit_returns_to_course_page_only_for_local_next(self):
        data = {'semester': self.course.semester_id, 'name': 'Web', 'credits': 3, 'absence_limit': 4}
        back = reverse('academic:course_detail', args=[self.course.pk])
        response = self.client.post(reverse('academic:course_edit', args=[self.course.pk]) + f'?next={back}', data)
        self.assertRedirects(response, back)
        response = self.client.post(reverse('academic:course_edit', args=[self.course.pk]) + '?next=https://evil.example/', data)
        self.assertRedirects(response, reverse('academic:gpa_tracker'))
