"""Báo cáo PDF / Excel: dựng được, đúng số liệu, đủ dấu tiếng Việt và chỉ chứa dữ liệu của người đang đăng nhập."""
import io
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from academic.models import Course, Semester
from core import reports
from core.models import WeeklyReflection
from finance.models import Category, Transaction, Wallet

User = get_user_model()


def sheet_values(content, sheet):
    book = load_workbook(io.BytesIO(content))
    return [[c for c in row] for row in book[sheet].iter_rows(values_only=True)]


class ReportTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('sv', password='password123', first_name='Khương')
        self.client.force_login(self.user)
        self.today = timezone.localdate()
        wallet = Wallet.objects.create(user=self.user, name='Tiền mặt', balance=Decimal('0'))
        food = Category.objects.create(user=self.user, name='Ăn uống', type='expense')
        day = self.today.replace(day=1)
        Transaction.objects.create(user=self.user, wallet=wallet, transaction_type='income', amount=Decimal('5000000'), date=day)
        Transaction.objects.create(user=self.user, wallet=wallet, category=food, transaction_type='expense',
                                   amount=Decimal('1250000'), date=day, note='Cơm tấm sườn bì chả')
        sem = Semester.objects.create(user=self.user, name='HK1 2025-2026', year=2025, term='spring')
        Course.objects.create(semester=sem, name='Công nghệ Web', code='IT01', credits=3, grade=4.0, is_completed=True)
        Course.objects.create(semester=sem, name='Cơ sở dữ liệu', credits=3, grade=3.0, is_completed=True)
        Course.objects.create(semester=sem, name='Mạng máy tính', credits=2)

    def _get(self, kind, fmt, **params):
        return self.client.get(reverse('core:report_download', args=[kind, fmt]), params)

    def test_money_format(self):
        self.assertEqual(reports.money(Decimal('1234567.4')), '1.234.567 đ')
        self.assertEqual(reports.money(None), '0 đ')

    def test_every_report_downloads_in_both_formats(self):
        for kind in reports.REPORTS:
            for fmt, magic in (('pdf', b'%PDF'), ('xlsx', b'PK')):
                with self.subTest(kind=kind, fmt=fmt):
                    response = self._get(kind, fmt)
                    self.assertEqual(response.status_code, 200)
                    self.assertTrue(response.content.startswith(magic))
                    self.assertIn(f'.{fmt}"', response['Content-Disposition'])

    def test_finance_numbers(self):
        report = reports.finance_report(self.user, {'year': str(self.today.year), 'month': str(self.today.month)})
        facts = dict(report.sections[0].facts)
        self.assertEqual(facts['Tổng thu nhập'], '5.000.000 đ')
        self.assertEqual(facts['Tích luỹ'], '3.750.000 đ')
        self.assertEqual(facts['Tỉ lệ tiết kiệm'], '75%')
        self.assertEqual(len(report.sections[1].rows), self.today.month)   # không liệt kê tháng chưa tới
        self.assertEqual(report.sections[2].rows[0][:2], ['Ăn uống', Decimal('1250000')])

        rows = sheet_values(self._get('finance', 'xlsx').content, 'Theo danh mục')
        self.assertIn(['Ăn uống', 1250000, 0, 0, None], [r[:5] for r in rows])
        notes = [r[3] for r in sheet_values(self._get('finance', 'xlsx').content, 'Khoản chi lớn')]
        self.assertIn('Cơm tấm sườn bì chả', notes)

    def test_finance_bad_params_fall_back_to_today(self):
        report = reports.finance_report(self.user, {'year': 'abc', 'month': '99'})
        self.assertEqual(report.title, f'Báo cáo tài chính {self.today.year}')

    def test_transcript_gpa(self):
        report = reports.transcript_report(self.user, {})
        summary = dict(report.sections[0].facts)
        self.assertEqual(summary['GPA tích luỹ (thang 4)'], '3.50')
        self.assertEqual(summary['Tín chỉ tích luỹ'], 6)
        self.assertEqual(summary['Tín chỉ đang học'], 2)
        self.assertEqual(report.sections[1].rows[0], ['IT01', 'Công nghệ Web', 3, 'A', 4.0, 'Đã hoàn thành'])

    def test_week_report_includes_reflection_and_clamps_future_week(self):
        monday = self.today - timedelta(days=self.today.weekday())
        WeeklyReflection.objects.create(user=self.user, week_start=monday, went_well='Học đều mỗi tối')
        report = reports.week_report(self.user, {'week': (self.today + timedelta(days=60)).isoformat()})
        self.assertIn(f'{monday:%d/%m}', report.title)
        self.assertEqual(dict(report.sections[-1].facts)['Điều làm tốt'], 'Học đều mỗi tối')

    def test_pdf_embeds_vietnamese_font_and_keeps_text(self):
        content = reports.to_pdf(reports.transcript_report(self.user, {}))
        self.assertIn(b'BeVietnamPro', content)

    def test_other_users_data_is_not_included(self):
        other = User.objects.create_user('khac', password='password123')
        self.client.force_login(other)
        rows = sheet_values(self._get('finance', 'xlsx').content, 'Theo danh mục')
        self.assertNotIn('Ăn uống', [r[0] for r in rows])
        book = load_workbook(io.BytesIO(self._get('transcript', 'xlsx').content))
        self.assertEqual(book.sheetnames, ['Tổng kết'])

    def test_unknown_kind_or_format_is_404_and_login_required(self):
        self.assertEqual(self._get('finance', 'docx').status_code, 404)
        self.assertEqual(self._get('secret', 'pdf').status_code, 404)
        self.client.logout()
        self.assertEqual(self._get('finance', 'pdf').status_code, 302)

    def test_raw_tables_export_as_excel(self):
        response = self.client.get(reverse('core:export_download', args=['transactions']), {'format': 'xlsx'})
        self.assertTrue(response.content.startswith(b'PK'))
        rows = sheet_values(response.content, 'Giao dịch')
        self.assertIn('Cơm tấm sườn bì chả', [r[5] for r in rows if len(r) > 5])

    def test_sheet_titles_are_valid_and_unique(self):
        used = set()
        self.assertEqual(reports._sheet_title('HK1: 2025/2026', used), 'HK1  2025 2026')
        self.assertEqual(reports._sheet_title('HK1: 2025/2026', used), 'HK1  2025 2026 (2)')
        self.assertEqual(len(reports._sheet_title('x' * 50, used)), 31)

    def test_export_page_lists_reports(self):
        response = self.client.get(reverse('core:export'))
        self.assertContains(response, reverse('core:report_download', args=['transcript', 'pdf']))
