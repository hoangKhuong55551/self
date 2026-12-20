"""Trợ lý AI: đọc hoá đơn và nhận xét tuần. Claude luôn được thay bằng bản giả, test không gọi ra ngoài."""
import io
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from core import ai
from core.models import WeeklyAISummary
from finance.models import Category, Transaction, Wallet

User = get_user_model()
AI_ON = dict(AI_ENABLED=True, AI_API_KEY='test-key', AI_MODEL='claude-opus-5-5', AI_DAILY_LIMIT=30)
LOCMEM = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'ai-tests'}}


def jpeg():
    out = io.BytesIO()
    Image.new('RGB', (40, 60), 'white').save(out, 'JPEG')
    return out.getvalue()


def receipt(**over):
    fields = dict(is_receipt=True, total=125000, date='2026-03-05', kind='expense', note='Highlands:  2 cà phê sữa',
                  category_id=None)
    fields.update(over)
    return SimpleNamespace(stop_reason='end_turn', parsed_output=SimpleNamespace(**fields), content=[])


def prose(text='Tuần này bạn chi ít hơn.\n\nTuần tới thử giữ thói quen đọc sách.'):
    return SimpleNamespace(stop_reason='end_turn', content=[SimpleNamespace(type='thinking', thinking=''),
                                                            SimpleNamespace(type='text', text=text)])


class FakeClaude:
    """Đứng thay anthropic.Anthropic(): ghi lại tham số, trả về câu trả lời soạn sẵn (hoặc ném lỗi)."""

    def __init__(self, reply):
        self.reply, self.calls = reply, []
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self._run, create=self._run))

    def _run(self, **params):
        self.calls.append(params)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


@override_settings(**AI_ON)
class Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='ai-user', password='pw-12345678', email='secret@example.com')
        self.client.force_login(self.user)
        self.today = timezone.localdate()
        self.food = Category.objects.get(user=self.user, name='Ăn uống')
        self.salary = Category.objects.get(user=self.user, name='Lương')
        self.categories = list(Category.objects.filter(user=self.user).values_list('pk', 'name', 'type'))

    def claude(self, reply):
        fake = FakeClaude(reply)
        patcher = mock.patch('core.ai._client', return_value=fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        return fake


class ReadReceiptTests(Base):
    def read(self, reply, today=date(2026, 3, 10)):
        fake = self.claude(reply)
        return ai.read_receipt(self.user, b'JPEGBYTES', self.categories, today=today), fake

    def test_returns_form_fields_and_sends_only_image_and_categories(self):
        fields, fake = self.read(receipt(category_id=self.food.pk))
        self.assertEqual(fields, {'amount': 125000, 'date': '2026-03-05', 'note': 'Highlands: 2 cà phê sữa',
                                  'category': self.food.pk, 'transaction_type': 'expense'})
        call = fake.calls[0]
        self.assertEqual(call['model'], 'claude-opus-5-5')
        self.assertEqual((call['betas'], call['fallbacks']), (['server-side-fallback-2026-07-01'], 'default'))
        image, text = call['messages'][0]['content']
        self.assertEqual(image['source'], {'type': 'base64', 'media_type': 'image/jpeg', 'data': 'SlBFR0JZVEVT'})
        self.assertIn(f'id {self.food.pk}: Ăn uống (chi)', text['text'])
        sent = str(call)
        self.assertNotIn('ai-user', sent)
        self.assertNotIn('secret@example.com', sent)

    def test_model_output_is_checked_before_it_reaches_the_form(self):
        other = User.objects.create_user(username='other', password='pw-12345678')
        foreign = Category.objects.filter(user=other).first()
        for reply, expected in [
            (receipt(category_id=foreign.pk), {'category': None}),            # danh mục của người khác
            (receipt(category_id=self.salary.pk), {'category': None}),        # danh mục thu cho khoản chi
            (receipt(date='2026-05-03'), {'date': None}),                     # ngày ở tương lai
            (receipt(date='05/03/2026'), {'date': None}),
            (receipt(total=-5), {'amount': None}),
            (receipt(total=None, date=None), {'amount': None, 'date': None}),
            (receipt(kind='income', category_id=self.salary.pk),
             {'transaction_type': 'income', 'category': self.salary.pk}),
        ]:
            fields, _ = self.read(reply)
            for key, value in expected.items():
                self.assertEqual(fields[key], value, (reply.parsed_output, key))

    def test_failures_become_readable_errors(self):
        import anthropic
        import httpx2

        request = httpx2.Request('POST', 'https://api.anthropic.com/v1/messages')
        overloaded = anthropic.RateLimitError('slow down', response=httpx2.Response(429, request=request), body=None)
        for reply, phrase in [
            (receipt(is_receipt=False), 'không giống hoá đơn'),
            (SimpleNamespace(stop_reason='refusal', parsed_output=None, content=[]), 'từ chối'),
            (SimpleNamespace(stop_reason='end_turn', parsed_output=None, content=[]), 'không đọc được'),
            (overloaded, 'quá tải'),
            (anthropic.APIConnectionError(request=request), 'Không kết nối'),
        ]:
            with self.assertRaises(ai.AIError, msg=phrase) as caught:
                self.read(reply)
            self.assertIn(phrase, str(caught.exception))

    @override_settings(AI_DAILY_LIMIT=2, CACHES=LOCMEM)
    def test_daily_limit_stops_calls_before_they_cost_money(self):
        from django.core.cache import cache
        cache.clear()
        fake = self.claude(receipt())
        for _ in range(2):
            ai.read_receipt(self.user, b'x', self.categories)
        with self.assertRaises(ai.AIError) as caught:
            ai.read_receipt(self.user, b'x', self.categories)
        self.assertIn('hết 2 lượt', str(caught.exception))
        self.assertEqual(len(fake.calls), 2)
        other = User.objects.create_user(username='other', password='pw-12345678')
        ai.read_receipt(other, b'x', [])   # hạn mức tính riêng từng người
        self.assertEqual(len(fake.calls), 3)

    @override_settings(AI_MODEL='claude-haiku-5-5')
    def test_models_without_fallback_do_not_get_the_parameter(self):
        _, fake = self.read(receipt())
        self.assertNotIn('fallbacks', fake.calls[0])

    @override_settings(AI_ENABLED=False)
    def test_disabled_without_api_key(self):
        fake = self.claude(receipt())
        with self.assertRaises(ai.AIError):
            ai.read_receipt(self.user, b'x', [])
        self.assertEqual(fake.calls, [])


class ReceiptScanViewTests(Base):
    url = reverse('finance:receipt_scan')

    def upload(self, content=None, name='bill.jpg'):
        return SimpleUploadedFile(name, jpeg() if content is None else content, content_type='image/jpeg')

    def test_scan_returns_fields_without_saving_anything(self):
        fake = self.claude(receipt(category_id=self.food.pk, date=self.today.isoformat()))
        resp = self.client.post(self.url, {'receipt': self.upload()})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['fields']['amount'], 125000)
        self.assertEqual(resp.json()['fields']['category'], self.food.pk)
        self.assertEqual(Transaction.objects.count(), 0)
        # Ảnh gửi đi là bản đã chuẩn hoá (JPEG mới, không EXIF), không phải file gốc
        sent = fake.calls[0]['messages'][0]['content'][0]['source']['data']
        self.assertTrue(sent.startswith('/9j/'))

    def test_bad_input_and_ai_errors(self):
        self.claude(receipt(is_receipt=False))
        self.assertEqual(self.client.post(self.url).status_code, 400)
        self.assertEqual(self.client.post(self.url, {'receipt': self.upload(b'not an image')}).status_code, 400)
        resp = self.client.post(self.url, {'receipt': self.upload()})
        self.assertEqual(resp.status_code, 422)
        self.assertIn('không giống hoá đơn', resp.json()['error'])
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.client.logout()
        self.assertEqual(self.client.post(self.url, {'receipt': self.upload()}).status_code, 302)

    def test_button_only_shows_when_ai_is_on(self):
        page = reverse('finance:transaction_list')
        self.assertContains(self.client.get(page), 'id="receiptScan"')
        with override_settings(AI_ENABLED=False):
            self.assertNotContains(self.client.get(page), 'receiptScan')
            self.assertEqual(self.client.post(self.url, {'receipt': self.upload()}).status_code, 404)


class WeekSummaryTests(Base):
    def setUp(self):
        super().setUp()
        self.monday = self.today - timedelta(days=self.today.weekday())
        self.url = reverse('core:weekly_review') + f'?week={self.monday.isoformat()}'
        wallet = Wallet.objects.create(user=self.user, name='Tiền mặt', balance=Decimal('1000000'))
        Transaction.objects.create(user=self.user, wallet=wallet, category=self.food, transaction_type='expense',
                                   amount=Decimal('80000'), date=self.monday, note='Bún bò với Lan')

    def test_button_writes_and_stores_the_summary(self):
        fake = self.claude(prose())
        resp = self.client.post(self.url, {'ai_summary': '1'})
        self.assertEqual(resp.status_code, 302)
        saved = WeeklyAISummary.objects.get(user=self.user, week_start=self.monday)
        self.assertIn('chi ít hơn', saved.text)
        page = self.client.get(self.url)
        self.assertContains(page, 'Tuần này bạn chi ít hơn.')
        self.assertContains(page, 'Viết lại')
        # Chỉ số liệu tổng hợp được gửi đi: có danh mục và số tiền, không có ghi chú giao dịch hay danh tính
        sent = fake.calls[0]['messages'][0]['content']
        self.assertIn('"chi": 80000', sent)
        self.assertIn('Ăn uống', sent)
        for private in ('Bún bò', 'ai-user', 'secret@example.com'):
            self.assertNotIn(private, sent)
        # Viết lại: ghi đè, không tạo dòng thứ hai
        fake.reply = prose('Bản mới.')
        self.client.post(self.url, {'ai_summary': '1'})
        self.assertEqual(WeeklyAISummary.objects.get().text, 'Bản mới.')

    def test_error_keeps_the_old_summary_and_tells_the_user(self):
        WeeklyAISummary.objects.create(user=self.user, week_start=self.monday, text='Bản cũ.')
        self.claude(SimpleNamespace(stop_reason='refusal', content=[]))
        resp = self.client.post(self.url, {'ai_summary': '1'}, follow=True)
        self.assertContains(resp, 'AI từ chối')
        self.assertContains(resp, 'Bản cũ.')

    def test_summaries_are_private_and_hidden_when_ai_is_off(self):
        other = User.objects.create_user(username='other', password='pw-12345678')
        WeeklyAISummary.objects.create(user=other, week_start=self.monday, text='Của người khác.')
        self.assertNotContains(self.client.get(self.url), 'Của người khác.')
        with override_settings(AI_ENABLED=False):
            page = self.client.get(self.url)
            self.assertNotContains(page, 'name="ai_summary"')
            self.assertNotContains(page, 'Nhận xét của AI')
