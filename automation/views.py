from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from core.editing import edit_page, is_response
from core.undo import delete_with_undo
from finance.models import CategoryRule
from productivity.models import Habit, Task

from .forms import RuleForm
from .models import AutomationRule, RuleRun
from .today import START_GUIDE
from .suggestions import accept_recurring, dismiss, recurring_suggestions


def _back(request, default='core:dashboard'):
    """Quay lại trang vừa bấm (trường ẩn `next`), chỉ nhận đường dẫn nội bộ."""
    target = request.POST.get('next', '')
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
        return redirect(target)
    return redirect(default)


@login_required
def home(request):
    """Trang Tự động hoá: luật Nếu–thì, gợi ý, những gì app đã học và nhật ký chạy."""
    if request.method == 'POST':
        form = RuleForm(request.POST, user=request.user)
        if form.is_valid():
            rule = form.save(commit=False)
            rule.user = request.user
            rule.save()
            messages.success(request, f'Đã bật luật: {rule.sentence}')
            return redirect('automation:home')
    else:
        form = RuleForm(user=request.user, initial={'percent': 10, 'xp': 10, 'days': 1})

    habits = Habit.objects.filter(user=request.user, is_active=True)
    return render(request, 'automation/home.html', {
        'form': form,
        'rules': AutomationRule.objects.filter(user=request.user).select_related('saving_goal'),
        'runs': RuleRun.objects.filter(rule__user=request.user).select_related('rule')[:12],
        'recurring': recurring_suggestions(request.user),
        'keywords': CategoryRule.objects.filter(user=request.user).select_related('category')[:40],
        'keyword_total': CategoryRule.objects.filter(user=request.user).count(),
        'auto_habits': [h for h in habits if h.auto_source],
        'manual_habits': [h for h in habits if not h.auto_source],
    })


@login_required
def rule_edit(request, pk):
    rule = get_object_or_404(AutomationRule, pk=pk, user=request.user)
    result = edit_page(
        request, rule, RuleForm, user=request.user,
        title='Sửa luật tự động', back_url=reverse('automation:home'),
        delete_url=reverse('automation:rule_delete', args=[pk]),
        delete_warning='Những việc luật đã làm trước đây (task, ghi chú, tiền trong quỹ) vẫn được giữ.',
    )
    if is_response(result):
        return result
    messages.success(request, f'Đã cập nhật luật: {result.sentence}')
    return redirect('automation:home')


@login_required
@require_POST
def rule_toggle(request, pk):
    rule = get_object_or_404(AutomationRule, pk=pk, user=request.user)
    rule.is_active = not rule.is_active
    rule.save(update_fields=['is_active'])
    messages.success(request, f'Đã {"bật" if rule.is_active else "tạm tắt"} luật.')
    return redirect('automation:home')


@login_required
@require_POST
def rule_delete(request, pk):
    get_object_or_404(AutomationRule, pk=pk, user=request.user).delete()
    messages.success(request, 'Đã xoá luật.')
    return redirect('automation:home')


@login_required
@require_POST
def keyword_delete(request, pk):
    rule = get_object_or_404(CategoryRule, pk=pk, user=request.user)
    rule.delete()
    messages.success(request, f'Đã quên từ khoá "{rule.keyword}".')
    return redirect('automation:home')


# --- Gợi ý ---
@login_required
@require_POST
def suggestion_accept(request):
    sub = accept_recurring(request.user, request.POST.get('key', ''))
    if sub:
        messages.success(
            request, f'Đã tạo khoản định kỳ "{sub.name}". Kỳ tới {sub.next_billing_date:%d/%m/%Y} app sẽ tự ghi giao dịch.')
    else:
        messages.error(request, 'Gợi ý này không còn hiệu lực.')
    return _back(request)


@login_required
@require_POST
def suggestion_dismiss(request):
    key = request.POST.get('key', '')
    if key.startswith('recurring:') or key == START_GUIDE:
        dismiss(request.user, key)
        messages.info(request, 'Đã ẩn gợi ý này.')
    return _back(request)


# --- Thao tác nhanh trên trang Hôm nay ---
@login_required
@require_POST
def task_done(request, pk):
    task = get_object_or_404(Task, pk=pk, goal__user=request.user)
    if task.status != Task.Status.DONE:
        task.status = Task.Status.DONE
        task.save()  # signal: tính tiến độ mục tiêu, cộng XP, sinh lần lặp kế tiếp
        spawned = getattr(task, '_spawned', None)
        extra = f' Lần kế tiếp: {spawned.due_date:%d/%m}.' if spawned else ''
        messages.success(request, f'✅ Xong: {task.title}.{extra}')
    return _back(request)


@login_required
@require_POST
def task_triage(request, pk):
    """Trả lời "còn làm không?" cho task trễ lâu: today (làm hôm nay) / tomorrow / keep (vẫn làm, đừng hỏi lại) / later / drop."""
    task = get_object_or_404(Task, pk=pk, goal__user=request.user)
    action = request.POST.get('action')
    if action == 'today':
        task.due_date = timezone.localdate()
        task.save(update_fields=['due_date'])
        messages.success(request, f'Đã dời "{task.title}" sang hôm nay.')
    elif action == 'tomorrow':
        task.due_date = timezone.localdate() + timedelta(days=1)
        task.save(update_fields=['due_date'])
        messages.success(request, f'Đã dời "{task.title}" sang ngày mai.')
    elif action == 'later':
        task.due_date = None
        task.due_time = None
        task.save(update_fields=['due_date', 'due_time'])
        messages.info(request, f'Đã bỏ hạn của "{task.title}". Task vẫn nằm trên bảng Kanban.')
    elif action == 'drop':
        delete_with_undo(request, task, f'Đã xoá "{task.title}".')
    elif action == 'keep':
        dismiss(request.user, f'stale:{task.pk}:{task.due_date}')
    return _back(request)
