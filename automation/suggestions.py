"""
Gợi ý tự động (chỉ đề xuất, người dùng bấm mới làm):

  - Khoản lặp lại: giao dịch nhập tay có cùng ghi chú, số tiền gần bằng nhau, lặp đều hằng tuần
    hoặc hằng tháng  ->  "Tạo khoản định kỳ?"
  - Task trễ lâu: quá hạn từ STALE_DAYS ngày  ->  "Còn làm không?"

Gợi ý đã bấm "bỏ qua" được nhớ bằng Dismissal nên không hiện lại.
"""
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal
from statistics import median

from django.utils import timezone

from finance.categorize import fold

from .models import Dismissal

LOOKBACK_DAYS = 150
MIN_OCCURRENCES = 3
AMOUNT_TOLERANCE = Decimal('0.15')   # số tiền lệch tối đa 15% so với trung vị
STALE_DAYS = 14
CYCLES = {
    # chu kỳ: (khoảng cách ngày tối thiểu, tối đa) giữa hai lần liên tiếp
    'weekly': (6, 8),
    'monthly': (26, 35),
}
CYCLE_LABELS = {'weekly': 'hằng tuần', 'monthly': 'hằng tháng'}


def _dismissed(user, prefix):
    return set(Dismissal.objects.filter(user=user, key__startswith=prefix).values_list('key', flat=True))


def dismiss(user, key):
    Dismissal.objects.get_or_create(user=user, key=key[:150])


def _cycle_of(dates):
    gaps = [(b - a).days for a, b in zip(dates, dates[1:])]
    for cycle, (low, high) in CYCLES.items():
        if gaps and all(low <= g <= high for g in gaps):
            return cycle
    return None


def recurring_suggestions(user, today=None):
    """
    [{'key', 'name', 'amount', 'cycle', 'cycle_label', 'count', 'is_income', 'next_date',
      'wallet', 'category', 'transaction_type'}], khoản đều đặn nhất đứng trước.
    """
    from finance.models import Subscription, Transaction

    today = today or timezone.localdate()
    txns = (Transaction.objects
            .filter(user=user, source=Transaction.Source.MANUAL, date__gte=today - timedelta(days=LOOKBACK_DAYS))
            .exclude(note='').select_related('wallet', 'category').order_by('date', 'pk'))
    groups = defaultdict(list)
    for t in txns:
        name = fold(t.note)
        if len(name) >= 2:
            groups[(t.transaction_type, name)].append(t)

    existing = [fold(n) for n in Subscription.objects.filter(user=user).values_list('name', flat=True)]
    dismissed = _dismissed(user, 'recurring:')
    out = []
    for (ttype, name), items in groups.items():
        key = f'recurring:{ttype}:{name}'[:150]
        if key in dismissed or any(name in e or e in name for e in existing if e):
            continue
        # Nhiều lần trong cùng một ngày tính là một lần (2 ly cafe một ngày không phải "hằng ngày")
        by_day = {}
        for t in items:
            by_day[t.date] = t
        dates = sorted(by_day)
        if len(dates) < MIN_OCCURRENCES:
            continue
        cycle = _cycle_of(dates)
        if not cycle:
            continue
        amounts = [by_day[d].amount for d in dates]
        mid = Decimal(median(amounts))
        if any(abs(a - mid) > mid * AMOUNT_TOLERANCE for a in amounts):
            continue
        last = by_day[dates[-1]]
        next_date = _next_after(dates[-1], cycle, today)
        # Khoản đã ngừng (quá 2 chu kỳ không thấy) thì thôi gợi ý
        if (today - dates[-1]).days > 2 * CYCLES[cycle][1]:
            continue
        category = Counter(t.category for t in items if t.category_id).most_common(1)
        out.append({
            'key': key, 'name': last.note.strip()[:200], 'amount': last.amount, 'cycle': cycle,
            'cycle_label': CYCLE_LABELS[cycle], 'count': len(dates), 'transaction_type': ttype,
            'is_income': ttype == Transaction.TransactionType.INCOME, 'next_date': next_date,
            'wallet': last.wallet, 'category': category[0][0] if category else None,
        })
    out.sort(key=lambda s: (-s['count'], s['name']))
    return out


def _next_after(last_date, cycle, today):
    """Kỳ kế tiếp sau lần ghi gần nhất, luôn ở tương lai (các kỳ đã qua người dùng tự ghi rồi)."""
    from dateutil.relativedelta import relativedelta

    step = relativedelta(weeks=1) if cycle == 'weekly' else relativedelta(months=1)
    n, nxt = 1, last_date + step
    while nxt <= today and n < 500:
        n += 1
        nxt = last_date + step * n  # cộng từ mốc gốc để ngày 31 không trôi dần về 28
    return nxt


def accept_recurring(user, key, today=None):
    """Biến một gợi ý thành Subscription. Trả về Subscription, hoặc None nếu gợi ý không còn."""
    from finance.models import Subscription

    found = next((s for s in recurring_suggestions(user, today) if s['key'] == key), None)
    if not found or not found['wallet'].is_active:
        return None
    return Subscription.objects.create(
        user=user, name=found['name'], transaction_type=found['transaction_type'], amount=found['amount'],
        wallet=found['wallet'], category=found['category'], billing_cycle=found['cycle'],
        start_date=found['next_date'], next_billing_date=found['next_date'],
        note='Tạo từ gợi ý tự động (phát hiện khoản lặp lại).',
    )


def stale_tasks(user, today=None, limit=5):
    """Task chưa xong, quá hạn từ STALE_DAYS ngày, chưa được trả lời "vẫn làm"."""
    from productivity.models import Task

    today = today or timezone.localdate()
    dismissed = _dismissed(user, 'stale:')
    tasks = (Task.objects.filter(goal__user=user, due_date__lte=today - timedelta(days=STALE_DAYS))
             .exclude(status='done').select_related('goal').order_by('due_date'))
    out = []
    for t in tasks:
        if f'stale:{t.pk}:{t.due_date}' in dismissed:
            continue
        t.days_late = (today - t.due_date).days
        out.append(t)
        if len(out) >= limit:
            break
    return out
