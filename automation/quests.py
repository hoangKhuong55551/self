"""
Nhiệm vụ hằng ngày: mỗi sáng 3 nhiệm vụ sinh từ dữ liệu thật của người dùng.

  ensure_quests(user)   tạo 3 nhiệm vụ cho hôm nay nếu chưa có (gọi nhiều lần vẫn chỉ tạo một bộ)
  evaluate(user, day)   đo tiến độ, đánh dấu xong và cộng XP (mỗi nhiệm vụ một lần);
                        xong cả bộ thì thưởng thêm BONUS_XP

Mỗi loại nhiệm vụ là một hàm đo trong MEASURES; chỉ loại nào "có nghĩa" với người dùng mới
được đưa vào danh sách ứng viên (không có ví thì không ra nhiệm vụ ghi chi tiêu...).
Nhiệm vụ kiểu "không vượt quá" (spend_under) chỉ được chốt khi ngày đã qua.
"""
import random
from datetime import timedelta
from decimal import Decimal

from django.db.models import Sum
from django.urls import reverse
from django.utils import timezone

from core.templatetags.core_tags import currency_vn

from .models import DailyQuest

QUESTS_PER_DAY = 3
QUEST_XP = 15
BONUS_XP = 30
END_OF_DAY = {'spend_under'}  # chỉ biết kết quả khi hết ngày


# --- Đo tiến độ: fn(user, quest, day) -> số đã đạt (so với quest.target) ---

def _tasks_done(user, quest, day):
    from productivity.models import Task
    qs = Task.objects.filter(goal__user=user, status='done', completed_at__date=day)
    if quest.params.get('course'):
        qs = qs.filter(course_id=quest.params['course'])
    if quest.params.get('overdue'):
        qs = qs.filter(due_date__lt=day)
    return qs.count()


def _habits(user, quest, day):
    from productivity.models import HabitLog
    return HabitLog.objects.filter(habit__user=user, date=day, completed=True).count()


def _pomodoros(user, quest, day):
    from productivity.models import PomodoroSession
    return PomodoroSession.objects.filter(task__goal__user=user, completed=True, start_time__date=day).count()


def _transactions(user, quest, day):
    from finance.models import Transaction
    return Transaction.objects.filter(user=user, source='manual', created_at__date=day).count()


def spent_on(user, day):
    from finance.models import Transaction
    return Transaction.objects.filter(
        user=user, transaction_type='expense', date=day,
    ).aggregate(t=Sum('amount'))['t'] or Decimal('0')


def _spend_under(user, quest, day):
    return 1 if spent_on(user, day) <= Decimal(str(quest.params.get('limit', 0))) else 0


def _reading(user, quest, day):
    from library.models import MediaItem
    item = MediaItem.objects.filter(pk=quest.params.get('item'), user=user).first()
    if not item:
        return 0
    return 1 if item.status == 'done' or item.progress_current > quest.params.get('from', 0) else 0


def _workout(user, quest, day):
    from finance.models import WorkoutLog
    return WorkoutLog.objects.filter(user=user, date=day).count()


def _notes(user, quest, day):
    from academic.models import Note
    return Note.objects.filter(user=user, created_at__date=day).count()


def _english_reviewed(user, quest, day):
    from english.review import words_on
    return words_on(user, day, 'last_seen')


def _english_new(user, quest, day):
    from english.review import words_on
    return words_on(user, day, 'learned_at')


MEASURES = {
    'tasks_done': _tasks_done, 'course_task': _tasks_done, 'clear_overdue': _tasks_done,
    'habits': _habits, 'pomodoro': _pomodoros, 'log_money': _transactions, 'spend_under': _spend_under,
    'reading': _reading, 'workout': _workout, 'note': _notes,
    'english_review': _english_reviewed, 'english_new': _english_new,
}


def _candidates(user, day):
    """Các nhiệm vụ có nghĩa với người dùng hôm nay: [(nhóm, dict trường của DailyQuest)]."""
    from academic.models import Note
    from finance.models import Transaction, Wallet, WorkoutLog
    from library.models import MediaItem
    from productivity.models import Habit, Task

    out = []
    kanban = reverse('productivity:kanban_board')
    open_tasks = list(Task.objects.filter(goal__user=user).exclude(status='done').select_related('course'))
    due = [t for t in open_tasks if t.due_date and t.due_date <= day]
    overdue = [t for t in due if t.due_date < day]

    if overdue:
        out.append(('task', dict(code='clear_overdue', icon='bi-hourglass-bottom', url=kanban, target=1,
                                 params={'overdue': True}, title='Xử lý xong 1 việc đang quá hạn')))
    with_course = [t for t in open_tasks if t.course_id]
    if with_course:
        t = min(with_course, key=lambda t: (t.due_date is None, t.due_date or day, t.pk))
        out.append(('task', dict(code='course_task', icon='bi-mortarboard', url=kanban, target=1,
                                 params={'course': t.course_id},
                                 title=f'Hoàn thành 1 task của môn {t.course.name}')))
    if open_tasks:
        n = min(max(len(due), 1), 3)
        out.append(('task', dict(code='tasks_done', icon='bi-check2-square', url=kanban, target=n,
                                 title=f'Hoàn thành {n} task hôm nay')))
        out.append(('focus', dict(code='pomodoro', icon='bi-stopwatch', target=2,
                                  url=reverse('productivity:pomodoro_timer'), title='Tập trung 2 phiên Pomodoro')))

    habit_count = Habit.objects.filter(user=user, is_active=True).count()
    if habit_count:
        out.append(('habit', dict(
            code='habits', icon='bi-fire', url=reverse('productivity:habit_tracker'), target=habit_count,
            title='Check-in thói quen hôm nay' if habit_count == 1 else f'Check-in đủ {habit_count} thói quen')))

    if Wallet.objects.filter(user=user, is_active=True).exists():
        since = day - timedelta(days=30)
        spending = Transaction.objects.filter(user=user, transaction_type='expense', date__range=[since, day - timedelta(days=1)])
        if spending.count() >= 5:
            daily = (spending.aggregate(t=Sum('amount'))['t'] or 0) / 30
            limit = max(int(daily * Decimal('0.8')) // 10000 * 10000, 20000)
            out.append(('money', dict(code='spend_under', icon='bi-shield-check', target=1,
                                      url=reverse('finance:transaction_list'), params={'limit': limit},
                                      title=f'Chi không quá {currency_vn(limit)} đ hôm nay')))
        out.append(('money', dict(code='log_money', icon='bi-receipt', target=1,
                                  url=reverse('finance:transaction_list'), title='Ghi lại ít nhất 1 giao dịch hôm nay')))

    item = MediaItem.objects.filter(user=user, status='in_progress').order_by('-updated_at').first()
    if item:
        verb = {'book': 'Đọc tiếp', 'game': 'Chơi tiếp'}.get(item.media_type, 'Xem tiếp')
        out.append(('life', dict(code='reading', icon=item.type_icon, target=1,
                                 url=reverse('library:item_detail', args=[item.pk]),
                                 params={'item': item.pk, 'from': item.progress_current},
                                 title=f'{verb} "{item.title[:60]}" và cập nhật tiến độ')))
    if WorkoutLog.objects.filter(user=user, date__gte=day - timedelta(days=30)).exists():
        out.append(('life', dict(code='workout', icon='bi-activity', target=1,
                                 url=reverse('finance:workout_list'), title='Vận động và ghi lại 1 buổi tập')))
    if Note.objects.filter(user=user).exists():
        out.append(('life', dict(code='note', icon='bi-journal-text', target=1,
                                 url=reverse('academic:note_list'), title='Viết 1 ghi chú mới')))

    # Tiếng Anh: còn từ đến hạn thì ôn trước, hết rồi mới giao học từ mới (chỉ khi đã từng học)
    from english.review import daily_goal, due_counts, has_started
    if has_started(user):
        due_words = due_counts(user, day)['total']
        if due_words:
            n = min(due_words, 20)
            out.append(('english', dict(code='english_review', icon='bi-arrow-repeat', target=n,
                                        url=reverse('english:review_all') + '?scope=due',
                                        title=f'Ôn {n} từ tiếng Anh đến hạn')))
        else:
            n = min(daily_goal(user), 10)
            out.append(('english', dict(code='english_new', icon='bi-translate', target=n,
                                        url=reverse('english:home'), title=f'Học {n} từ tiếng Anh mới')))
    return out


def ensure_quests(user, day=None):
    """Bộ nhiệm vụ của ngày `day` (tạo nếu chưa có). Người dùng mới chưa có dữ liệu thì có thể ít hơn 3."""
    day = day or timezone.localdate()
    existing = list(DailyQuest.objects.filter(user=user, date=day))
    if existing:
        return existing
    candidates = _candidates(user, day)
    rng = random.Random(f'{user.pk}:{day.isoformat()}')  # cùng người, cùng ngày: luôn ra cùng một bộ
    rng.shuffle(candidates)
    picked, groups = [], set()
    # Ưu tiên mỗi nhóm một nhiệm vụ để một ngày chạm nhiều mặt; thiếu thì mới lấy trùng nhóm
    for group, fields in candidates:
        if group not in groups and len(picked) < QUESTS_PER_DAY:
            picked.append(fields)
            groups.add(group)
    for group, fields in candidates:
        if fields not in picked and len(picked) < QUESTS_PER_DAY:
            picked.append(fields)
    DailyQuest.objects.bulk_create(
        [DailyQuest(user=user, date=day, reward=QUEST_XP, **fields) for fields in picked],
        ignore_conflicts=True,  # hai request cùng lúc: bộ thứ hai bị bỏ
    )
    return list(DailyQuest.objects.filter(user=user, date=day))


def evaluate(user, day=None, today=None):
    """
    Đo tiến độ nhiệm vụ của ngày `day`, chốt cái mới xong và cộng XP.
    Trả về (danh sách quest kèm .progress/.percent/.done/.pending, danh sách quest vừa xong lần này).
    """
    today = today or timezone.localdate()
    day = day or today
    quests = list(DailyQuest.objects.filter(user=user, date=day))
    newly = []
    profile = getattr(user, 'profile', None)
    for q in quests:
        value = MEASURES[q.code](user, q, day) if q.code in MEASURES else 0
        q.progress = min(value, q.target)
        q.percent = round(q.progress / q.target * 100) if q.target else 0
        q.pending = q.code in END_OF_DAY and day >= today  # đang giữ được, chờ hết ngày mới chốt
        reached = q.progress >= q.target and not q.pending
        if reached and not q.completed_at:
            # UPDATE có điều kiện: hai request cùng lúc chỉ một bên được thưởng
            if DailyQuest.objects.filter(pk=q.pk, completed_at__isnull=True).update(completed_at=timezone.now()):
                q.completed_at = timezone.now()
                newly.append(q)
                if profile:
                    profile.award_xp_once(f'quest:{q.pk}', q.reward, f'Nhiệm vụ ngày: {q.title}')
        q.done = bool(q.completed_at)
    if quests and len(quests) >= QUESTS_PER_DAY and all(q.done for q in quests) and profile:
        profile.award_xp_once(f'quest_bonus:{day.isoformat()}', BONUS_XP, 'Hoàn thành cả 3 nhiệm vụ ngày')
    return quests, newly


def daily_quests(user, today=None):
    """Dùng cho trang Hôm nay: chốt nhiệm vụ hôm qua còn treo, rồi trả về nhiệm vụ hôm nay."""
    today = today or timezone.localdate()
    yesterday = today - timedelta(days=1)
    settled = []
    if DailyQuest.objects.filter(user=user, date=yesterday, completed_at__isnull=True).exists():
        _, settled = evaluate(user, yesterday, today)
    ensure_quests(user, today)
    quests, newly = evaluate(user, today, today)
    return quests, settled + newly
