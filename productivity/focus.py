"""
Phiên tập trung (Pomodoro): ghi nhận một phiên vừa xong và thống kê cho trang đồng hồ.

Đồng hồ chạy ở trình duyệt nên server không tin số phút gửi lên một cách mù quáng: số phút phải nằm trong
khoảng cho phép và phiên mới không được chồng lên phiên trước đó (không ai tập trung 25 phút khi phiên
trước vừa kết thúc cách đây 1 phút). Nhờ vậy tổng số phút được ghi không bao giờ vượt thời gian thật đã
trôi qua, và bảng thi đua "phút tập trung" không bị thổi phồng bằng cách gọi thẳng vào đường dẫn lưu.
"""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import PomodoroSession

MIN_MINUTES = 10
MAX_MINUTES = 120
# Đồng hồ trình duyệt và server lệch nhau đôi chút, phiên nối tiếp phiên vẫn phải lưu được
OVERLAP_GRACE = timedelta(seconds=90)
NOTE_MAX = PomodoroSession._meta.get_field('note').max_length
WEEKDAY_SHORT = ['T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN']


class FocusError(Exception):
    """Phiên không hợp lệ; nội dung là câu báo cho người dùng."""


def parse_minutes(raw):
    """Số phút của phiên từ dữ liệu gửi lên; ném FocusError nếu không phải số hoặc ngoài khoảng cho phép."""
    try:
        minutes = int(str(raw).strip())
    except (TypeError, ValueError):
        raise FocusError('Số phút không hợp lệ.') from None
    if not MIN_MINUTES <= minutes <= MAX_MINUTES:
        raise FocusError(f'Một phiên tập trung dài từ {MIN_MINUTES} đến {MAX_MINUTES} phút.')
    return minutes


def xp_for(minutes):
    """25 phút được 15 XP, phiên ngắn hay dài hơn tính theo tỉ lệ, tối đa 30 XP một phiên."""
    return max(1, min(30, round(minutes * 15 / 25)))


def _session_end(session):
    return session.end_time or session.start_time + timedelta(minutes=session.duration_minutes)


def record_session(user, task, minutes, note='', now=None):
    """
    Lưu một phiên vừa hoàn thành cho `task` (đã kiểm tra thuộc về `user`) và cộng XP.
    Trả về (session, xp). Ném FocusError nếu phiên chồng lên phiên trước của người này.
    """
    now = now or timezone.now()
    start = now - timedelta(minutes=minutes)
    with transaction.atomic():
        # Khoá hồ sơ của người dùng: hai yêu cầu gửi cùng lúc không cùng lọt qua bước kiểm tra chồng phiên
        type(user.profile).objects.select_for_update().filter(pk=user.profile.pk).first()
        last = (PomodoroSession.objects.filter(task__goal__user=user, completed=True)
                .order_by('-start_time').first())
        if last and _session_end(last) - OVERLAP_GRACE > start:
            raise FocusError('Phiên này trùng thời gian với phiên tập trung trước đó nên không được ghi.')
        session = PomodoroSession.objects.create(
            task=task, start_time=start, end_time=now, duration_minutes=minutes,
            completed=True, note=(note or '').strip()[:NOTE_MAX],
        )
    xp = xp_for(minutes)
    user.profile.award_xp_once(f'pomodoro:{session.pk}', xp, f'Pomodoro: {task.title}')
    return session, xp


def _minutes_by_day(user, first_day, last_day):
    by_day = {}
    rows = PomodoroSession.objects.filter(
        task__goal__user=user, completed=True,
        start_time__date__gte=first_day - timedelta(days=1), start_time__date__lte=last_day + timedelta(days=1),
    ).values_list('start_time', 'duration_minutes')
    for start, minutes in rows:
        day = timezone.localtime(start).date()
        if first_day <= day <= last_day:
            sessions, total = by_day.get(day, (0, 0))
            by_day[day] = (sessions + 1, total + minutes)
    return by_day


def focus_stats(user, today):
    """Số liệu cho trang đồng hồ: hôm nay, 7 ngày gần nhất (kèm dữ liệu biểu đồ) và chuỗi ngày liên tiếp."""
    window = 60   # đủ để đếm chuỗi ngày; chuỗi dài hơn hiện "60+"
    by_day = _minutes_by_day(user, today - timedelta(days=window - 1), today)

    days = []
    for offset in range(6, -1, -1):
        day = today - timedelta(days=offset)
        sessions, minutes = by_day.get(day, (0, 0))
        days.append({'label': 'Hôm nay' if day == today else WEEKDAY_SHORT[day.weekday()],
                     'date': day, 'sessions': sessions, 'minutes': minutes})

    # Chuỗi ngày: hôm nay chưa tập trung thì chuỗi vẫn sống nếu hôm qua có
    streak = 0
    day = today if today in by_day else today - timedelta(days=1)
    while day in by_day:
        streak += 1
        day -= timedelta(days=1)

    top = max((d['minutes'] for d in days), default=0)
    for d in days:
        d['height'] = max(round(d['minutes'] / top * 100), 4) if d['minutes'] else 0
        d['is_today'] = d['date'] == today

    today_sessions, today_minutes = by_day.get(today, (0, 0))
    week_minutes = sum(d['minutes'] for d in days)
    return {
        'today_sessions': today_sessions,
        'today_minutes': today_minutes,
        'week_minutes': week_minutes,
        'week_sessions': sum(d['sessions'] for d in days),
        'week_hours_label': f'{week_minutes // 60}g {week_minutes % 60:02d}p' if week_minutes >= 60
                            else f'{week_minutes} phút',
        'streak': streak,
        'streak_capped': streak >= window,
        'days': days,
    }
