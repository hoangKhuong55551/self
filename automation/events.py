"""
Trạm trung chuyển sự kiện: một hành động ở phân hệ này kéo theo việc tự động ở phân hệ khác.

    emit(user, 'workout', key='workout:12', day=log.date)
      -> tick các thói quen gắn "Khi tôi ghi một buổi vận động"
      -> chạy các luật "Nếu… thì…" có điều kiện tương ứng

Signal (automation/signals.py) gọi emit(); không nơi nào khác cần biết về thói quen hay luật.
Dữ liệu ghi bằng bulk_create (nhập CSV, khôi phục sao lưu) không gửi signal nên không kích hoạt gì.
"""
import logging
import threading
from contextlib import contextmanager

from django.utils import timezone

logger = logging.getLogger(__name__)
_state = threading.local()

# Sự kiện -> Habit.auto_source
HABIT_SOURCES = {
    'transaction': 'transaction', 'workout': 'workout', 'pomodoro': 'pomodoro',
    'media_progress': 'reading', 'task_done': 'task', 'note': 'note', 'english_study': 'english',
}
# Sự kiện -> AutomationRule.trigger
RULE_TRIGGERS = {
    'income': 'income_received', 'expense': 'expense_over', 'task_done': 'task_done',
    'media_done': 'media_done', 'pomodoro': 'pomodoro_done', 'workout': 'workout_logged',
    'habit_checkin': 'habit_streak', 'english_study': 'english_study',
}
MAX_DEPTH = 2  # tick thói quen tự động được phép kích hoạt tiếp luật "chuỗi ngày", không sâu hơn


@contextmanager
def muted():
    """Trong khối này mọi emit() bị bỏ qua (dùng khi luật đang tự tạo dữ liệu, tránh phản ứng dây chuyền)."""
    previous = getattr(_state, 'muted', False)
    _state.muted = True
    try:
        yield
    finally:
        _state.muted = previous


def emit(user, event, key, day=None, **context):
    """
    `key`: định danh duy nhất của sự kiện (vd 'txn:12'), để một luật không chạy hai lần cho cùng một thứ.
    `day`: ngày của hành động; thói quen chỉ được tick khi đó là hôm nay.
    """
    if user is None or getattr(_state, 'muted', False):
        return
    depth = getattr(_state, 'depth', 0)
    if depth >= MAX_DEPTH:
        return
    _state.depth = depth + 1
    try:
        today = timezone.localdate()
        source = HABIT_SOURCES.get(event)
        if source and (day is None or day == today):
            auto_tick_habits(user, source, today)
        trigger = RULE_TRIGGERS.get(event)
        if trigger:
            from .engine import fire
            fire(user, trigger, key, **context)
    except Exception:  # tự động hoá hỏng không được làm hỏng thao tác chính của người dùng
        logger.exception('Lỗi khi xử lý sự kiện tự động %s (%s)', event, key)
    finally:
        _state.depth = depth


def english_studied(user, day=None):
    """
    Một lượt học tiếng Anh: học từ mới, ôn từ, làm bài tập / bài đọc / đề TOEIC.
    Khoá theo ngày nên luật "Khi tôi học tiếng Anh" chạy tối đa một lần mỗi ngày (không cày XP được bằng cách
    ôn đi ôn lại), còn thói quen gắn với việc học tiếng Anh thì được tick ngay lượt đầu tiên.
    """
    day = day or timezone.localdate()
    emit(user, 'english_study', f'english:{day.isoformat()}', day=day, name='Học tiếng Anh')


def auto_tick_habits(user, source, today):
    """
    Tick hôm nay cho các thói quen gắn nguồn `source`. Đã có bản ghi hôm nay (kể cả người dùng
    vừa bỏ tick bằng tay) thì tôn trọng, không đụng vào. Trả về các thói quen vừa được tick.
    """
    from productivity.models import Habit, HabitLog

    ticked = []
    for habit in Habit.objects.filter(user=user, is_active=True, auto_source=source):
        _, created = HabitLog.objects.get_or_create(
            habit=habit, date=today, defaults={'count': habit.target_per_day, 'auto': True},
        )
        if created:
            ticked.append(habit)
    return ticked
