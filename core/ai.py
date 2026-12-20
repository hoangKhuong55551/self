"""
Trợ lý AI (Claude): đọc ảnh hoá đơn thành giao dịch và viết nhận xét cho trang Tổng kết tuần.

Chỉ chạy khi có ANTHROPIC_API_KEY và chỉ khi người dùng tự bấm nút: không có gì được gửi đi ngầm.
Thứ rời khỏi máy chủ là đúng tấm ảnh hoá đơn vừa chọn (đã bỏ EXIF) hoặc các con số tổng hợp của một tuần,
không kèm tên, email hay mã tài khoản. Mỗi người có hạn mức số lần gọi mỗi ngày (AI_DAILY_LIMIT).

Mọi lỗi (hết hạn mức, mất mạng, Claude từ chối...) đều đổi thành AIError với câu tiếng Việt hiện được cho người dùng.
"""
import base64
import json
import logging
from datetime import date

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

logger = logging.getLogger(__name__)

# Các model có "fallbacks": khi bộ lọc an toàn từ chối nhầm, API tự chạy lại yêu cầu bằng model khác
FALLBACK_BETA = 'server-side-fallback-2026-07-01'
FALLBACK_MODELS = ('claude-opus-5-5', 'claude-opus-5', 'claude-sonnet-5-5', 'claude-fable-5-1', 'claude-fable-5-2')
# gunicorn cắt request sau 60 giây: 25 giây × (1 lần thử lại + 1) vẫn kịp trả lời người dùng
TIMEOUT_SECONDS = 25
MAX_RETRIES = 1


class AIError(Exception):
    """Lỗi đã có sẵn câu giải thích cho người dùng."""


def is_enabled():
    return bool(settings.AI_ENABLED)


def _client():
    import anthropic
    return anthropic.Anthropic(api_key=settings.AI_API_KEY, timeout=TIMEOUT_SECONDS, max_retries=MAX_RETRIES)


def _spend(user):
    """Trừ một lượt trong hạn mức hôm nay; hết thì báo lỗi trước khi tốn tiền gọi API."""
    key = f'ai-calls:{user.pk}:{timezone.localdate().isoformat()}'
    cache.add(key, 0, 60 * 60 * 26)
    try:
        used = cache.incr(key)
    except ValueError:   # khoá vừa hết hạn giữa hai lệnh
        cache.set(key, 1, 60 * 60 * 26)
        used = 1
    if used > settings.AI_DAILY_LIMIT:
        raise AIError(f'Bạn đã dùng hết {settings.AI_DAILY_LIMIT} lượt AI của hôm nay. Mai thử lại nhé.')


def _call(user, **params):
    """Gọi Claude một lần, trả về response. Dùng chung phần hạn mức, fallback và đổi lỗi."""
    import anthropic

    if not is_enabled():
        raise AIError('Tính năng AI chưa được bật trên máy chủ này.')
    _spend(user)
    params.setdefault('model', settings.AI_MODEL)
    params.setdefault('output_config', {'effort': 'low'})   # hai việc ở đây đều đơn giản, không cần suy luận sâu
    if params['model'] in FALLBACK_MODELS:
        params.update(betas=[FALLBACK_BETA], fallbacks='default')
    messages = _client().beta.messages
    try:
        response = messages.parse(**params) if 'output_format' in params else messages.create(**params)
    except anthropic.RateLimitError:
        raise AIError('Dịch vụ AI đang quá tải. Thử lại sau ít phút.')
    except anthropic.AuthenticationError:
        logger.error('ANTHROPIC_API_KEY không hợp lệ')
        raise AIError('Tính năng AI đang cấu hình sai, hãy báo quản trị viên.')
    except anthropic.APIStatusError as error:
        logger.warning('Claude API lỗi %s (%s)', error.status_code, getattr(error, 'request_id', ''))
        raise AIError('Dịch vụ AI đang gặp lỗi. Thử lại sau.')
    except anthropic.APIConnectionError:
        raise AIError('Không kết nối được tới dịch vụ AI. Thử lại sau.')
    if response.stop_reason == 'refusal':
        raise AIError('AI từ chối xử lý nội dung này.')
    if response.stop_reason == 'max_tokens':
        raise AIError('AI trả lời chưa xong. Thử lại nhé.')
    return response


# ── Đọc hoá đơn ─────────────────────────────────────────────────────────────────────────────────────────

RECEIPT_SYSTEM = """Bạn đọc ảnh hoá đơn, biên lai, ảnh chụp màn hình chuyển khoản hoặc đơn hàng để ghi thành một khoản \
trong sổ thu chi cá nhân của một sinh viên ở Việt Nam. Người dùng sẽ xem lại kết quả trước khi lưu, nên trường nào \
không đọc được chắc chắn thì để null thay vì đoán.

- total: tổng số tiền thực trả, tính bằng đồng, là số nguyên (ví dụ "125.000đ" hoặc "125,000 VND" là 125000). \
Lấy dòng tổng cuối cùng sau giảm giá và thuế, không phải giá từng món hay tiền khách đưa.
- date: ngày trên hoá đơn theo dạng YYYY-MM-DD. Hoá đơn Việt Nam ghi ngày trước tháng (05/03 là ngày 5 tháng 3). \
Không thấy ngày thì null.
- kind: "income" khi ảnh cho thấy người dùng nhận tiền (được chuyển khoản tới, hoàn tiền), còn lại là "expense".
- note: một dòng ghi chú ngắn bằng tiếng Việt, dưới 60 ký tự, gồm tên nơi bán và thứ đã mua, ví dụ \
"Highlands: 2 cà phê sữa". Không chép số thẻ, số tài khoản hay số điện thoại.
- category_id: id của danh mục hợp nhất trong danh sách người dùng đưa, đúng với kind. Không mục nào hợp thì null.
- is_receipt: false khi ảnh không phải chứng từ thanh toán nào; khi đó các trường khác để null và note để trống."""


def read_receipt(user, jpeg, categories, today=None):
    """
    jpeg: bytes ảnh đã qua finance.forms.process_receipt. categories: [(id, tên, 'income'|'expense')].
    Trả về {'amount', 'date', 'note', 'category', 'transaction_type'}; giá trị không đọc được là None.
    """
    from typing import Literal

    from pydantic import BaseModel

    class Receipt(BaseModel):
        is_receipt: bool
        total: int | None
        date: str | None
        kind: Literal['expense', 'income']
        note: str
        category_id: int | None

    today = today or timezone.localdate()
    listing = '\n'.join(f'- id {pk}: {name} ({"thu" if kind == "income" else "chi"})' for pk, name, kind in categories)
    response = _call(
        user,
        max_tokens=4000,
        system=RECEIPT_SYSTEM,
        output_format=Receipt,
        messages=[{'role': 'user', 'content': [
            {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg',
                                         'data': base64.standard_b64encode(jpeg).decode('ascii')}},
            {'type': 'text', 'text': f'Hôm nay là {today.isoformat()}.\n\nDanh mục của tôi:\n{listing or "(chưa có)"}'},
        ]}],
    )
    receipt = response.parsed_output
    if receipt is None:
        raise AIError('AI không đọc được ảnh này.')
    if not receipt.is_receipt:
        raise AIError('Ảnh này không giống hoá đơn hay biên lai chuyển khoản.')

    # Kết quả của model là dữ liệu chưa tin được: kiểm lại từng trường trước khi đưa vào form
    by_id = {pk: kind for pk, _name, kind in categories}
    category = receipt.category_id if by_id.get(receipt.category_id) == receipt.kind else None
    try:
        when = date.fromisoformat(receipt.date or '')
    except ValueError:
        when = None
    if when and when > today:   # hoá đơn không thể ở tương lai: nhiều khả năng đọc nhầm ngày / tháng
        when = None
    return {
        'amount': receipt.total if receipt.total and 0 < receipt.total < 10 ** 12 else None,
        'date': when.isoformat() if when else None,
        'note': ' '.join(receipt.note.split())[:120],
        'category': category,
        'transaction_type': receipt.kind,
    }


# ── Nhận xét tuần ───────────────────────────────────────────────────────────────────────────────────────

WEEK_SYSTEM = """Bạn viết phần nhận xét cuối tuần trong một ứng dụng quản lý cuộc sống cá nhân của sinh viên Việt Nam \
(tiền bạc, công việc, thói quen, việc học). Người đọc là chính chủ dữ liệu, đọc trên điện thoại vào tối Chủ nhật.

Bạn nhận số liệu của tuần đang xem, của tuần liền trước để so sánh, và các nhận xét do luật cố định sinh ra.

Viết như một người bạn tinh ý nói chuyện thẳng: xưng "bạn", giọng ấm nhưng không tâng bốc. Mở bằng điều đáng nói \
nhất của tuần, rồi nối các mảng với nhau khi số liệu cho phép (ví dụ giờ tập trung giảm cùng lúc thói quen bị bỏ). \
Kết bằng tối đa hai việc cụ thể, làm được trong tuần tới.

Chỉ dùng con số có trong dữ liệu; không có số thì không suy diễn nguyên nhân. Mảng nào toàn số 0 nghĩa là người \
dùng không dùng mảng đó: bỏ qua, đừng trách. Tiền là đồng Việt Nam, viết gọn kiểu "1,2 triệu" hay "350 nghìn".

Trả về văn bản thuần tiếng Việt, 90 đến 140 từ, hai hoặc ba đoạn ngắn cách nhau bằng một dòng trống. Không tiêu đề, \
không gạch đầu dòng, không Markdown, không emoji."""


def write_week_summary(user, facts):
    """facts: dict số liệu tổng hợp (core.services.week_facts). Trả về đoạn văn thuần."""
    response = _call(
        user,
        max_tokens=4000,
        system=WEEK_SYSTEM,
        messages=[{'role': 'user', 'content': json.dumps(facts, ensure_ascii=False, sort_keys=True, default=str)}],
    )
    text = '\n\n'.join(block.text.strip() for block in response.content if block.type == 'text').strip()
    if not text:
        raise AIError('AI không viết được nhận xét. Thử lại nhé.')
    return text
