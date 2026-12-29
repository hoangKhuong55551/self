"""
Dữ liệu cho trang "Hôm nay" (trang chủ): gom mọi thứ cần để ý trong ngày từ cả 5 phân hệ.
"""
import math
from datetime import timedelta
from decimal import Decimal

from django.db.models import F, Q, Sum
from django.urls import reverse
from django.utils import timezone

from .models import Dismissal, RuleRun
from .quests import BONUS_XP, daily_quests, spent_on
from .suggestions import recurring_suggestions, stale_tasks

MAX_TASKS = 12
BILL_DAYS = 3
START_GUIDE = 'start-guide'      # khoá Dismissal của thẻ hướng dẫn người mới
START_GUIDE_DAYS = 14
RING = 2 * math.pi * 20          # chu vi vòng tròn tiến độ (bán kính 20 trong viewBox 48)
WEEKDAY_SHORT = ('T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN')
TAGLINES = {
    'Chào buổi sáng': 'Một ngày mới, bắt đầu từ việc nhỏ nhất.',
    'Chào buổi trưa': 'Nghỉ một chút rồi làm tiếp nhé.',
    'Chào buổi chiều': 'Còn nửa ngày để chốt những việc quan trọng.',
    'Chào buổi tối': 'Nhìn lại hôm nay và chuẩn bị cho ngày mai.',
}


def ring_dash(percent):
    """stroke-dasharray cho vòng tiến độ SVG (luôn dùng dấu chấm thập phân)."""
    filled = RING * max(0, min(percent, 100)) / 100
    return f'{filled:.1f} {RING:.1f}'


def build_timeline(classes, events, tasks, now):
    """Buổi học, sự kiện và task có giờ của hôm nay, gộp thành một dòng thời gian theo giờ."""
    today, clock = now.date(), now.time()
    items = []
    for s in classes:
        items.append({'time': s.start_time, 'end': s.end_time, 'title': s.course.name, 'tone': 'info',
                      'sub': 'Buổi học' + (f' · {s.room}' if s.room else ''), 'url': reverse('academic:schedule')})
    for ev in events:
        sub = ev.get_kind_display() + (f' · {ev.location}' if ev.location else '')
        items.append({'time': ev.start_time, 'end': ev.end_time, 'title': ev.title, 'sub': sub,
                      'tone': 'danger' if ev.is_deadline else 'primary', 'done': ev.is_done,
                      'url': reverse('core:event_edit', args=[ev.pk]), 'icon': 'bi-flag-fill' if ev.is_deadline else 'bi-calendar2-heart'})
    for t in tasks:
        if t.due_date == today and t.due_time:
            items.append({'time': t.due_time, 'end': None, 'title': t.title, 'sub': t.goal.title, 'tone': 'warning',
                          'url': reverse('productivity:task_edit', args=[t.pk]), 'task': t})
    for item in items:
        last = item['end'] or item['time']
        item['past'] = bool(last and last < clock)
    # Việc cả ngày lên đầu, còn lại theo giờ
    items.sort(key=lambda i: (i['time'] is not None, i['time'] or clock, i['title']))
    upcoming = next((i for i in items if i['time'] and not i['past'] and not i.get('done')), None)
    if upcoming:
        upcoming['next'] = True
    return items


def week_focus(user, today):
    """Số phút tập trung (Pomodoro đã xong) từng ngày trong tuần này, thứ Hai tới Chủ nhật."""
    from productivity.models import PomodoroSession

    monday = today - timedelta(days=today.weekday())
    by_day = {}
    sessions = PomodoroSession.objects.filter(
        task__goal__user=user, completed=True,
        start_time__date__gte=monday, start_time__date__lte=monday + timedelta(days=6),
    ).values_list('start_time', 'duration_minutes')
    for start, minutes in sessions:
        day = timezone.localtime(start).date()
        by_day[day] = by_day.get(day, 0) + minutes
    top = max(by_day.values(), default=0)
    days = []
    for offset in range(7):
        day = monday + timedelta(days=offset)
        minutes = by_day.get(day, 0)
        days.append({'label': WEEKDAY_SHORT[offset], 'minutes': minutes, 'is_today': day == today,
                     'is_future': day > today, 'height': round(minutes / top * 100) if top else 0})
    total = sum(by_day.values())
    return {'days': days, 'total': total, 'hours': total // 60, 'minutes': total % 60}


def month_money(user, today, budgets):
    """Chi tiêu tháng này: tổng, phần trăm ngân sách đã dùng và các danh mục chi nhiều nhất."""
    from finance.models import Transaction

    expenses = Transaction.objects.filter(
        user=user, transaction_type='expense', date__year=today.year, date__month=today.month)
    spent = expenses.aggregate(t=Sum('amount'))['t'] or Decimal('0')
    budget_total = sum((b.amount for b in budgets), Decimal('0'))
    budget_spent = sum((b.spent for b in budgets), Decimal('0'))
    percent = round(budget_spent / budget_total * 100) if budget_total else None
    categories = list(expenses.values('category__name', 'category__color').annotate(total=Sum('amount'))
                      .order_by('-total')[:4])
    return {
        'spent': spent, 'budget_total': budget_total, 'budget_spent': budget_spent, 'percent': percent,
        'dash': ring_dash(percent or 0),
        'tone': 'danger' if (percent or 0) > 100 else 'warning' if (percent or 0) >= 80 else 'success',
        'categories': [{'name': c['category__name'] or 'Chưa phân loại', 'color': c['category__color'] or '#94a3b8',
                        'total': c['total']} for c in categories],
    }


def english_card(user, today):
    """Việc tiếng Anh hôm nay (chuyên ngành, TOEIC, từ tự thêm). None khi người dùng chưa học lần nào."""
    from english.review import today_summary
    return today_summary(user, today)


def body_card(user, today):
    """Cân nặng mới nhất kèm BMI (nếu đã có chiều cao). None khi chưa đo lần nào."""
    from finance import body
    from finance.models import BodyMeasurement, BodyProfile

    latest = BodyMeasurement.objects.filter(user=user).order_by('-date').first()
    if latest is None:
        return None
    profile = BodyProfile.objects.filter(user=user).first()
    card = {'weight': latest.weight_kg, 'date': latest.date, 'days_ago': (today - latest.date).days,
            'bmi': None, 'label': '', 'tone': 'secondary', 'target': profile.target_weight if profile else None}
    if profile and profile.height_cm:
        card['bmi'] = body.bmi(latest.weight_kg, profile.height_cm)
        card['label'], card['tone'] = body.classify_bmi(card['bmi'])
    return card


def start_steps(user, today, is_blank):
    """Ba bước đầu cho người mới. Rỗng khi đã làm đủ, đã bấm ẩn, hoặc tài khoản cũ đang có việc trong ngày."""
    from academic.models import Course
    from finance.models import Wallet
    from productivity.models import Habit

    is_new = today - timezone.localtime(user.date_joined).date() <= timedelta(days=START_GUIDE_DAYS)
    if not (is_new or is_blank) or Dismissal.objects.filter(user=user, key=START_GUIDE).exists():
        return []
    steps = [
        {'title': 'Tạo ví đầu tiên', 'text': 'Tiền mặt, ngân hàng hay MoMo', 'icon': 'bi-wallet2',
         'url': reverse('finance:wallet_list'), 'done': Wallet.objects.filter(user=user).exists()},
        {'title': 'Thêm một thói quen', 'text': 'Nhỏ thôi, check-in mỗi ngày', 'icon': 'bi-fire',
         'url': reverse('productivity:habit_tracker'), 'done': Habit.objects.filter(user=user).exists()},
        {'title': 'Thêm môn học', 'text': 'Để theo dõi điểm và lịch học', 'icon': 'bi-mortarboard',
         'url': reverse('academic:gpa_tracker'), 'done': Course.objects.filter(semester__user=user).exists()},
    ]
    return [] if all(s['done'] for s in steps) else steps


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
    from productivity.models import Goal, Habit, HabitLog, Task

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
        h.count_today = log.count if log else 0
        target = max(h.target_per_day, 1)
        h.ring = ring_dash(100 if h.done_today else h.count_today / target * 100)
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
    classes = sessions_on(user, today)
    events = list(Event.objects.filter(user=user, date=today).order_by('is_done', 'start_time'))
    timeline = build_timeline(classes, events, tasks, now)
    # Task có giờ hôm nay đã nằm trên dòng thời gian, danh sách việc chỉ còn phần còn lại
    timed_ids = {i['task'].pk for i in timeline if 'task' in i}
    list_tasks = [t for t in tasks if t.pk not in timed_ids]
    goals = list(Goal.objects.filter(user=user, status__in=['not_started', 'in_progress'])
                 .order_by(F('deadline').asc(nulls_last=True), '-progress')[:3])
    for g in goals:
        g.days_left = (g.deadline - today).days if g.deadline else None
    greeting = _greeting(now.hour)
    context = {
        'today': today,
        'greeting': greeting,
        'tagline': TAGLINES[greeting],
        'classes': classes,
        'exams': upcoming_exams(user, today),
        'events': events,
        'timeline': timeline,
        'tasks': tasks[:MAX_TASKS],
        'list_tasks': list_tasks[:MAX_TASKS],
        'tasks_more': max(len(list_tasks) - MAX_TASKS, 0),
        'goals': goals,
        'week_focus': week_focus(user, today),
        'month': month_money(user, today, budgets),
        'body': body_card(user, today),
        'english': english_card(user, today),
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
    context['start_steps'] = start_steps(user, today, context['is_blank'])
    context['start_done'] = sum(1 for s in context['start_steps'] if s['done'])
    return context, newly_done
