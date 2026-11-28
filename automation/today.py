"""
Dữ liệu cho trang "Hôm nay" (trang chủ): gom mọi thứ cần để ý trong ngày từ cả 5 phân hệ.
"""
from datetime import timedelta
from decimal import Decimal

from django.db.models import Q, Sum
from django.utils import timezone

from .models import RuleRun
from .quests import BONUS_XP, daily_quests, spent_on
from .suggestions import recurring_suggestions, stale_tasks

MAX_TASKS = 12
BILL_DAYS = 3


def _greeting(hour):
    if hour < 11:
        return 'Chào buổi sáng'
    if hour < 14:
        return 'Chào buổi trưa'
    if hour < 18:
        return 'Chào buổi chiều'
    return 'Chào buổi tối'


def build_today(user):
    """Trả về (context, danh sách nhiệm vụ ngày vừa hoàn thành ở lần tải này)."""
    from academic.services_exam import upcoming_exams
    from academic.services_schedule import sessions_on
    from core.models import Event
    from finance.models import Budget, Debt, Subscription, Wallet
    from finance.services import attach_budget_forecast
    from library.models import MediaItem
    from productivity.models import Habit, HabitLog, Task

    now = timezone.localtime()
    today = now.date()

    # --- Việc cần làm: tới hạn hôm nay, quá hạn dồn sang (kèm số ngày trễ), và việc đang làm dở ---
    stale = stale_tasks(user, today)
    stale_ids = {t.pk for t in stale}
    tasks = list(
        Task.objects.filter(goal__user=user)
        .filter(Q(due_date__lte=today) | Q(status='in_progress', due_date__isnull=True))
        .exclude(status='done').exclude(pk__in=stale_ids)
        .select_related('goal', 'course')
    )
    for t in tasks:
        t.days_late = (today - t.due_date).days if t.due_date and t.due_date < today else 0
    # Đúng hạn hôm nay trước (theo giờ), rồi việc trễ ít ngày, cuối cùng là việc làm dở không hạn
    tasks.sort(key=lambda t: (t.due_date is None, t.days_late, t.due_time is None, t.due_time or now.time(), t.pk))
    overdue_count = sum(1 for t in tasks if t.days_late)
    done_today = Task.objects.filter(goal__user=user, status='done', completed_at__date=today).count()

    # --- Thói quen ---
    habits = list(Habit.objects.filter(user=user, is_active=True))
    logs = {log.habit_id: log for log in HabitLog.objects.filter(habit__in=habits, date=today)}
    for h in habits:
        log = logs.get(h.pk)
        h.done_today = bool(log and log.completed)
        h.auto_today = bool(log and log.completed and log.auto)
    habits.sort(key=lambda h: (h.done_today, h.name))
    habits_done = sum(1 for h in habits if h.done_today)

    # --- Tiền ---
    spent_today = spent_on(user, today)
    total_balance = Wallet.objects.filter(user=user, is_active=True).aggregate(t=Sum('balance'))['t'] or Decimal('0')
    bills = list(Subscription.objects.filter(
        user=user, is_active=True, next_billing_date__range=[today, today + timedelta(days=BILL_DAYS)],
    ).order_by('next_billing_date'))
    for b in bills:
        b.days_left = (b.next_billing_date - today).days
    budgets = attach_budget_forecast(
        Budget.objects.filter(user=user, month=today.month, year=today.year).select_related('category').with_spent(), today)
    budget_alerts = [b for b in budgets if b.is_over_budget or (b.projected_over and today.day >= 7)]
    debts_due = [d for d in Debt.objects.filter(user=user, due_date__lte=today) if not d.is_settled]

    quests, newly_done = daily_quests(user, today)
    quests_done = sum(1 for q in quests if q.done)

    profile = getattr(user, 'profile', None)
    context = {
        'today': today,
        'greeting': _greeting(now.hour),
        'classes': sessions_on(user, today),
        'exams': upcoming_exams(user, today),
        'events': list(Event.objects.filter(user=user, date=today).order_by('is_done', 'start_time')),
        'tasks': tasks[:MAX_TASKS],
        'tasks_more': max(len(tasks) - MAX_TASKS, 0),
        'tasks_open': len(tasks),
        'overdue_count': overdue_count,
        'done_today': done_today,
        'stale_tasks': stale,
        'habits': habits,
        'habits_done': habits_done,
        'spent_today': spent_today,
        'total_balance': total_balance,
        'bills': bills,
        'budget_alerts': budget_alerts,
        'debts_due': debts_due,
        'quests': quests,
        'quests_done': quests_done,
        'quest_bonus': BONUS_XP,
        'recurring': recurring_suggestions(user, today)[:2],
        'auto_log': RuleRun.objects.filter(
            rule__user=user, created_at__gte=timezone.now() - timedelta(hours=24)).select_related('rule')[:4],
        'reading': list(MediaItem.objects.filter(user=user, status=MediaItem.Status.IN_PROGRESS)[:3]),
        'level': profile.level if profile else 1,
        'hp': profile.hp if profile else 100,
    }
    # Một ngày trống trơn (người dùng mới): trang hiện hướng dẫn bắt đầu thay vì các ô rỗng
    context['is_blank'] = not (tasks or habits or quests or context['classes'] or bills or done_today or stale
                               or context['reading'] or context['exams'] or context['events'])
    return context, newly_done
