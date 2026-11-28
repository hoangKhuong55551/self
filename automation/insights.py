"""
Nhận xét tự động cho trang Tổng kết tuần: so tuần đang xem với trung bình 4 tuần trước đó.

Mỗi nhận xét: {'icon', 'tone', 'text'}. Chỉ nêu điều đáng nói (chênh lệch đủ lớn, có đủ dữ liệu so sánh);
tuần không có gì nổi bật thì danh sách ngắn hoặc rỗng.
"""
from collections import Counter
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Sum
from django.utils import timezone

from core.templatetags.core_tags import currency_vn

BASELINE_WEEKS = 4
BIG_CHANGE = 30          # % chênh lệch được coi là đáng kể
MIN_MONEY_DIFF = 50000   # bỏ qua chênh lệch tiền quá nhỏ
WEEKDAYS = ['Thứ Hai', 'Thứ Ba', 'Thứ Tư', 'Thứ Năm', 'Thứ Sáu', 'Thứ Bảy', 'Chủ nhật']


def _note(icon, tone, text):
    return {'icon': icon, 'tone': tone, 'text': text}


def _num(value):
    """1.5 -> '1,5' (dấu thập phân kiểu Việt)."""
    return f'{value:.1f}'.replace('.', ',')


def _pct(now, before):
    return round((now - before) / before * 100) if before else None


def week_insights(user, week_start):
    from finance.models import Transaction
    from productivity.models import Habit, HabitLog, PomodoroSession, Task

    week_end = week_start + timedelta(days=6)
    base_start = week_start - timedelta(weeks=BASELINE_WEEKS)
    base_end = week_start - timedelta(days=1)
    today = timezone.localdate()
    out = []

    # --- Tiền: tổng chi và từng danh mục so với trung bình 4 tuần trước ---
    expenses = Transaction.objects.filter(user=user, transaction_type='expense')
    has_baseline = expenses.filter(date__range=[base_start, base_end]).exists()

    def by_category(first, last):
        rows = expenses.filter(date__range=[first, last]).values('category__name').annotate(t=Sum('amount'))
        return {r['category__name'] or 'Chưa phân loại': r['t'] for r in rows}

    now_cats = by_category(week_start, week_end)
    total_now = sum(now_cats.values(), Decimal('0'))
    if has_baseline:
        base_cats = {k: v / BASELINE_WEEKS for k, v in by_category(base_start, base_end).items()}
        total_base = sum(base_cats.values(), Decimal('0'))
        change = _pct(total_now, total_base)
        if change is not None and abs(total_now - total_base) >= MIN_MONEY_DIFF:
            if change >= BIG_CHANGE:
                out.append(_note('bi-graph-up-arrow', 'danger',
                                 f'Tổng chi {currency_vn(total_now)} đ, cao hơn {change}% so với trung bình 4 tuần trước '
                                 f'({currency_vn(total_base)} đ/tuần).'))
            elif change <= -BIG_CHANGE:
                out.append(_note('bi-graph-down-arrow', 'success',
                                 f'Tổng chi {currency_vn(total_now)} đ, thấp hơn {-change}% so với trung bình 4 tuần trước. Giữ nhịp này nhé.'))
        movers = []
        for name, amount in now_cats.items():
            before = base_cats.get(name, Decimal('0'))
            diff = amount - before
            if before and diff >= MIN_MONEY_DIFF and _pct(amount, before) >= BIG_CHANGE:
                movers.append((diff, name, amount, _pct(amount, before)))
            elif not before and amount >= MIN_MONEY_DIFF * 2:
                movers.append((diff, name, amount, None))
        for diff, name, amount, pct in sorted(movers, key=lambda m: m[0], reverse=True)[:2]:
            if pct is None:
                out.append(_note('bi-plus-circle', 'warning',
                                 f'{name}: {currency_vn(amount)} đ, trong khi 4 tuần trước không chi khoản nào cho mục này.'))
            else:
                out.append(_note('bi-arrow-up-right-circle', 'warning',
                                 f'{name} tăng {pct}%: {currency_vn(amount)} đ so với trung bình {currency_vn(base_cats[name])} đ/tuần.'))
    if total_now:
        top_name, top_amount = max(now_cats.items(), key=lambda kv: kv[1])
        share = round(top_amount / total_now * 100)
        if share >= 40 and len(now_cats) > 1:
            out.append(_note('bi-pie-chart', 'info', f'{share}% tiền chi tuần này nằm ở mục {top_name}.'))

    # --- Năng suất: ngày làm được nhiều nhất, so số task với các tuần trước ---
    done = Task.objects.filter(goal__user=user, status='done', completed_at__isnull=False)
    per_day = Counter()
    for stamp in done.filter(completed_at__date__range=[week_start, week_end]).values_list('completed_at', flat=True):
        per_day[timezone.localtime(stamp).weekday()] += 1
    sessions = PomodoroSession.objects.filter(task__goal__user=user, completed=True)
    for stamp in sessions.filter(start_time__date__range=[week_start, week_end]).values_list('start_time', flat=True):
        per_day[timezone.localtime(stamp).weekday()] += 1
    tasks_now = done.filter(completed_at__date__range=[week_start, week_end]).count()
    if sum(per_day.values()) >= 3:
        best_day, best_count = per_day.most_common(1)[0]
        out.append(_note('bi-lightning-charge', 'success',
                         f'{WEEKDAYS[best_day]} là ngày bạn làm được nhiều nhất ({best_count} task và phiên tập trung).'))
    tasks_base = done.filter(completed_at__date__range=[base_start, base_end]).count() / BASELINE_WEEKS
    change = _pct(tasks_now, tasks_base)
    if change is not None and tasks_base >= 1 and abs(change) >= BIG_CHANGE:
        if change > 0:
            out.append(_note('bi-check2-all', 'success',
                             f'Xong {tasks_now} task, nhiều hơn {change}% so với mức thường lệ ({_num(tasks_base)} task/tuần).'))
        else:
            out.append(_note('bi-dash-circle', 'warning',
                             f'Chỉ xong {tasks_now} task, ít hơn {-change}% so với mức thường lệ.'))

    focus_now = sessions.filter(start_time__date__range=[week_start, week_end]).aggregate(m=Sum('duration_minutes'))['m'] or 0
    focus_prev = sessions.filter(
        start_time__date__range=[week_start - timedelta(days=7), base_end]).aggregate(m=Sum('duration_minutes'))['m'] or 0
    if focus_prev >= 50 and abs(focus_now - focus_prev) >= 50:
        hours, diff = focus_now / 60, abs(focus_now - focus_prev) / 60
        more = focus_now > focus_prev
        out.append(_note('bi-stopwatch', 'success' if more else 'warning',
                         f'Tập trung {_num(hours)} giờ, {"nhiều" if more else "ít"} hơn tuần trước {_num(diff)} giờ.'))

    # --- Thói quen: cái giữ tốt nhất và cái bị bỏ quên ---
    last_day = min(week_end, today)
    elapsed = (last_day - week_start).days + 1
    habits = list(Habit.objects.filter(user=user, is_active=True, created_at__date__lte=week_start))
    if habits and elapsed >= 3:
        counts = dict(HabitLog.objects.filter(
            habit__in=habits, completed=True, date__range=[week_start, last_day],
        ).values_list('habit').annotate(n=Count('id')))
        ranked = sorted(habits, key=lambda h: counts.get(h.pk, 0))
        best, worst = ranked[-1], ranked[0]
        if counts.get(best.pk, 0) == elapsed:
            out.append(_note('bi-fire', 'success', f'"{best.name}" được giữ trọn {elapsed}/{elapsed} ngày.'))
        if counts.get(worst.pk, 0) <= elapsed // 3 and worst.pk != best.pk:
            out.append(_note('bi-moon', 'warning',
                             f'"{worst.name}" chỉ được check-in {counts.get(worst.pk, 0)}/{elapsed} ngày. Thử hạ mục tiêu hoặc gắn tự động tick.'))

    # --- Việc tồn ---
    overdue = Task.objects.filter(goal__user=user, due_date__lt=today).exclude(status='done').count()
    if overdue >= 3 and week_start <= today <= week_end:
        out.append(_note('bi-hourglass-bottom', 'danger', f'Đang có {overdue} việc quá hạn. Dọn bớt ở trang Hôm nay.'))

    return out
