"""
Chạy luật "Nếu… thì…" (AutomationRule) khi có sự kiện khớp điều kiện.

Mỗi lần chạy ghi một dòng RuleRun với khoá (luật, sự kiện) duy nhất: sự kiện lặp lại
(lưu lại bản ghi, bỏ tick rồi tick lại...) không làm luật chạy lần hai.
"""
from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from core.templatetags.core_tags import currency_vn

from .events import muted
from .models import AutomationRule, RuleRun


def _matches(rule, amount, media_type, streak):
    t = AutomationRule.Trigger
    if rule.trigger == t.INCOME:
        return not rule.threshold or (amount or 0) >= rule.threshold
    if rule.trigger == t.EXPENSE:
        return bool(rule.threshold) and (amount or 0) >= rule.threshold
    if rule.trigger == t.MEDIA_DONE:
        return not rule.media_type or rule.media_type == media_type
    if rule.trigger == t.STREAK:
        return bool(rule.threshold) and streak == int(rule.threshold)
    return True


def _fill(text, name, amount):
    """Điền chỗ trống trong câu người dùng viết: {ten} và {sotien}."""
    return (text.replace('{ten}', name or '').replace('{sotien}', currency_vn(amount) + ' đ' if amount else '')
            .strip()) or name or 'Việc tự động'


def _run(rule, user, name, amount):
    """Thực hiện hành động của luật. Trả về câu mô tả việc đã làm, hoặc None nếu không làm được gì."""
    a = AutomationRule.Action
    if rule.action == a.SAVE:
        from finance.models import SavingGoal
        from finance.services import deposit_to_goal

        goal = SavingGoal.objects.filter(pk=rule.saving_goal_id, user=user).first()
        share = (Decimal(amount or 0) * rule.percent / 100).quantize(Decimal('1'))
        if not goal or share <= 0:
            return None
        deposit_to_goal(goal, share)
        return f'Đã trích {currency_vn(share)} đ vào quỹ "{goal.name}"'

    if rule.action == a.TASK:
        from core.quick_add import INBOX_GOAL
        from productivity.models import Goal, Task

        goal, _ = Goal.objects.get_or_create(
            user=user, title=INBOX_GOAL,
            defaults={'description': 'Task không gắn mục tiêu nào.', 'status': Goal.Status.IN_PROGRESS},
        )
        title = _fill(rule.text, name, amount)[:300]
        Task.objects.create(goal=goal, title=title, due_date=timezone.localdate() + timedelta(days=rule.days))
        goal.recalculate_progress()
        return f'Đã tạo task "{title}"'

    if rule.action == a.NOTE:
        from academic.models import Note

        title = _fill(rule.text, name, amount)[:300]
        Note.objects.create(user=user, title=title, content=f'_Ghi chú tạo tự động khi {rule.when_text}._\n\n')
        return f'Đã tạo ghi chú "{title}"'

    if rule.action == a.XP:
        return f'Thưởng {rule.xp} XP'  # cộng ở fire() sau khi đã có khoá RuleRun

    if rule.action == a.NOTIFY:
        from core.push import send_push

        body = _fill(rule.text, name, amount)
        send_push(user, '⚡ Life OS', body, '/', tag=f'rule:{rule.pk}')
        return f'Đã gửi thông báo "{body}"'
    return None


def fire(user, trigger, key, *, name='', amount=None, media_type='', streak=0):
    """Chạy mọi luật đang bật của `user` khớp `trigger`. Trả về danh sách câu mô tả việc đã làm."""
    done = []
    for rule in AutomationRule.objects.filter(user=user, trigger=trigger, is_active=True).select_related('saving_goal'):
        if not _matches(rule, amount, media_type, streak):
            continue
        try:
            with transaction.atomic(), muted():
                # "Giành" khoá trước khi làm: trùng khoá nghĩa là luật đã chạy cho sự kiện này
                run = RuleRun.objects.create(rule=rule, key=key[:80])
                message = _run(rule, user, name, amount)
                if message is None:
                    raise _Skip
                if rule.action == AutomationRule.Action.XP and hasattr(user, 'profile'):
                    user.profile.award_xp_once(f'rule:{rule.pk}:{key}'[:100], rule.xp, f'Luật: {rule}'[:200])
                RuleRun.objects.filter(pk=run.pk).update(message=message[:300])
                AutomationRule.objects.filter(pk=rule.pk).update(
                    run_count=F('run_count') + 1, last_run_at=timezone.now())
        except (IntegrityError, _Skip):
            continue
        done.append(message)
    return done


class _Skip(Exception):
    """Luật không làm được gì (vd quỹ đã bị xoá): huỷ dòng RuleRun vừa tạo."""
