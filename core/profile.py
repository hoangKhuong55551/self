"""Số liệu cho trang Cá nhân: các con số nổi bật, lưới hoạt động và huy hiệu mới nhất."""
import calendar
from datetime import date, timedelta

from django.db.models import Count, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from . import achievements as counters
from .models import UserAchievement, XPEvent

ACTIVITY_WEEKS = 26
STREAK_MILESTONES = (3, 7, 14, 30, 60, 100, 200, 365)
WEEKDAYS = ('T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN')


def headline_stats(user):
    """Các con số cộng dồn từ trước tới nay, mỗi con số dẫn về phân hệ của nó."""
    from finance.models import WorkoutLog
    from library.models import MediaItem

    return [
        {'label': 'Task đã xong', 'value': counters._tasks_done(user), 'icon': 'bi-check2-all',
         'url_name': 'productivity:dashboard'},
        {'label': 'Lượt check-in thói quen', 'value': counters._checkins(user), 'icon': 'bi-calendar2-check',
         'url_name': 'productivity:habit_tracker'},
        {'label': 'Giờ tập trung', 'value': counters._focus_hours(user), 'icon': 'bi-stopwatch',
         'url_name': 'productivity:dashboard'},
        {'label': 'Ghi chú', 'value': counters._notes(user), 'icon': 'bi-journal-text',
         'url_name': 'academic:dashboard'},
        {'label': 'Sách, phim, game đã xong', 'value': MediaItem.objects.filter(user=user, status='done').count(),
         'icon': 'bi-collection-play', 'url_name': 'library:shelf'},
        {'label': 'Buổi vận động', 'value': WorkoutLog.objects.filter(user=user).count(), 'icon': 'bi-activity',
         'url_name': 'finance:workout_list'},
    ]


def build_grid(values, today, weeks, level):
    """
    Lưới kiểu GitHub dùng chung: `values` = {ngày: số}, `level(số)` → 0..4 (độ đậm của ô).
    Trả về (các cột tuần, nhãn tháng phía trên); ô của ngày chưa tới là None.
    """
    start = today - timedelta(days=today.weekday() + 7 * (weeks - 1))
    columns, month_labels, last_month = [], [], None
    for w in range(weeks):
        week_start = start + timedelta(weeks=w)
        cells = []
        for d in range(7):
            day = week_start + timedelta(days=d)
            if day > today:
                cells.append(None)
                continue
            value = values.get(day, 0)
            cells.append({'date': day, 'value': value, 'xp': value, 'level': level(value)})
        columns.append(cells)
        month_labels.append(f'T{week_start.month}' if week_start.month != last_month else '')
        last_month = week_start.month
    if any(month_labels[1:3]):
        month_labels[0] = ''
    return columns, month_labels


def activity_grid(user, today, weeks=ACTIVITY_WEEKS):
    """Lưới kiểu GitHub: mỗi ô một ngày, đậm dần theo XP kiếm được trong ngày."""
    start = today - timedelta(days=today.weekday() + 7 * (weeks - 1))
    tz = timezone.get_current_timezone()
    rows = (XPEvent.objects.filter(user=user, amount__gt=0, created_at__date__gte=start - timedelta(days=1))
            .annotate(day=TruncDate('created_at', tzinfo=tz)).values('day')
            .annotate(xp=Sum('amount'), n=Count('id')).order_by())
    by_day = {r['day']: r['xp'] for r in rows if r['day'] and r['day'] >= start}
    columns, month_labels = build_grid(
        by_day, today, weeks, lambda xp: 0 if not xp else 1 if xp < 15 else 2 if xp < 40 else 3 if xp < 80 else 4)

    current = 0
    day = today if by_day.get(today) else today - timedelta(days=1)
    while by_day.get(day):
        current += 1
        day -= timedelta(days=1)
    return {
        'columns': columns, 'month_labels': month_labels, 'active_days': len(by_day),
        'total_xp': sum(by_day.values()), 'current_streak': current, 'weeks': weeks,
    }


def streak_summary(user, today):
    """
    Chuỗi ngày hoạt động: ngày nào kiếm được XP (việc thật, ghi trong XPEvent) mới tính.
    Hôm nay chưa làm gì thì chuỗi tới hôm qua vẫn còn, tới hết ngày mới đứt.
    """
    days = set(XPEvent.objects.filter(user=user, amount__gt=0)
               .annotate(day=TruncDate('created_at', tzinfo=timezone.get_current_timezone()))
               .order_by().values_list('day', flat=True).distinct())
    active_today = today in days
    current, day = 0, today if active_today else today - timedelta(days=1)
    while day in days:
        current += 1
        day -= timedelta(days=1)
    best = run = 0
    previous = None
    for day in sorted(days):
        run = run + 1 if previous and day - previous == timedelta(days=1) else 1
        best = max(best, run)
        previous = day
    monday = today - timedelta(days=today.weekday())
    week = [{'label': label, 'active': (d := monday + timedelta(days=i)) in days, 'is_today': d == today,
             'is_future': d > today} for i, label in enumerate(WEEKDAYS)]
    target = next((m for m in STREAK_MILESTONES if m > current), None)
    return {
        'days': days, 'current': current, 'best': best, 'active_today': active_today, 'week': week,
        'next': target, 'left': target - current if target else 0,
        'percent': round(current / target * 100) if target else 100,
        'milestone': current if active_today and current in STREAK_MILESTONES else 0,
    }


def streak_month(days, today, month=''):
    """Lịch một tháng ('YYYY-MM'; sai hoặc ở tương lai thì lấy tháng này) để hiện các ngày có hoạt động."""
    try:
        first = date.fromisoformat(f'{month}-01')
    except ValueError:
        first = today.replace(day=1)
    first = min(first, today.replace(day=1))
    weeks = [[{'date': d, 'active': d in days, 'is_today': d == today, 'is_future': d > today}
              if d.month == first.month else None for d in week]
             for week in calendar.Calendar().monthdatescalendar(first.year, first.month)]
    following = (first + timedelta(days=31)).replace(day=1)
    return {
        'first': first, 'weeks': weeks, 'labels': WEEKDAYS,
        'count': sum(1 for d in days if (d.year, d.month) == (first.year, first.month)),
        'prev': first - timedelta(days=1) if first > date(2000, 1, 1) else None,
        'next': following if following <= today else None,
    }


def recent_badges(user, limit=4):
    out = []
    for row in UserAchievement.objects.filter(user=user).order_by('-unlocked_at')[:limit]:
        ach = counters.ACHIEVEMENTS_BY_CODE.get(row.code)
        if ach:
            out.append({'achievement': ach, 'unlocked_at': row.unlocked_at})
    return out
