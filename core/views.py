from django.conf import settings
from django.shortcuts import render, redirect
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import JsonResponse, HttpResponse, Http404
from django.urls import reverse
from django.views.decorators.http import require_POST
from django.utils import timezone
from datetime import date, timedelta
from . import ai
from .services import global_search, get_week_review, week_facts
from .achievements import evaluate_achievements, group_progress
from .exports import CSV_EXPORTS, export_csv, export_json
from .models import XPEvent, WeeklyAISummary, WeeklyReflection, UserProfile
from .forms import RegisterForm, WeeklyReflectionForm, ProfileForm, NotificationForm, StyledPasswordChangeForm

@login_required
def dashboard(request):
    """Trang chủ "Hôm nay": mọi thứ cần để ý trong ngày, gom tự động từ cả 5 phân hệ."""
    from automation.today import build_today

    from .friends import hero_friend
    from .gifts import gift_state
    from .profile import streak_summary

    context, quests_done = build_today(request.user)
    for quest in quests_done:
        messages.success(request, f"🎯 Xong nhiệm vụ ngày: {quest.title}! +{quest.reward} XP")
    _announce_new_achievements(request)
    # Tính sau cùng: nhiệm vụ và huy hiệu vừa chốt ở trên cũng là hoạt động của hôm nay
    context['streak'] = streak_summary(request.user, timezone.localdate())
    context['hero_friend'] = hero_friend(context['greeting'], timezone.localdate())
    context['gift'] = gift_state(request.user, context['streak'])
    return render(request, 'core/dashboard.html', context)


@login_required
@require_POST
def gift_open(request):
    """Mở hộp quà hôm nay (xem core/gifts.py)."""
    from django.templatetags.static import static

    from .gifts import open_gift
    from .room import GIFT_STICKERS

    gift = open_gift(request.user)
    if not gift:
        messages.info(request, "Hộp quà hôm nay đã mở, hoặc bạn chưa làm việc nào hôm nay.")
        return redirect('core:dashboard')
    sticker = GIFT_STICKERS.get(gift.sticker)
    extra = f' và nhãn dán "{sticker["name"]}" cho căn phòng' if sticker else ''
    # Nhãn "gift <ảnh>": app.js hiện thành thẻ mở quà
    messages.success(request, f"🎁 Quà hôm nay: +{gift.xp} XP{extra}!",
                     extra_tags=f"gift {static(sticker['art']) if sticker else ''}".strip())
    return redirect('core:dashboard')


@login_required
@require_POST
def undo_delete(request):
    """Nút "Hoàn tác" trên thông báo vừa xoá (core/undo.py)."""
    from django.utils.http import url_has_allowed_host_and_scheme

    from .undo import restore_last

    if restore_last(request):
        messages.success(request, 'Đã khôi phục.')
    else:
        messages.error(request, 'Không khôi phục được: đã quá lâu, hoặc ví/mục tiêu chứa nó không còn.')
    target = request.POST.get('next', '')
    return redirect(target if url_has_allowed_host_and_scheme(target, {request.get_host()}) else 'core:dashboard')


@login_required
@require_POST
def theme_save(request):
    """Lưu bộ màu và chế độ sáng/tối theo tài khoản; chỉ đổi trường nào được gửi lên."""
    from .themes import BY_CODE

    changes = {}
    if 'theme' in request.POST:
        if request.POST['theme'] not in BY_CODE:
            return JsonResponse({'error': 'Không có bộ màu này.'}, status=400)
        changes['theme'] = request.POST['theme']
    if 'dark' in request.POST:
        changes['dark_mode'] = request.POST['dark'] == '1'
    if changes:
        UserProfile.objects.filter(user=request.user).update(**changes)
    return JsonResponse({'ok': True})


MAX_BADGE_TOASTS = 3


def _announce_new_achievements(request):
    """Mở khoá huy hiệu mới đạt và báo cho người dùng. Trả về tiến độ mọi huy hiệu."""
    progress, newly_unlocked = evaluate_achievements(request.user)
    if len(newly_unlocked) > MAX_BADGE_TOASTS:
        # Mở nhiều huy hiệu một lúc (tài khoản cũ gặp huy hiệu mới): gom lại một dòng cho đỡ ngợp
        names = ', '.join(a.title for a in newly_unlocked[:MAX_BADGE_TOASTS])
        xp = sum(a.xp for a in newly_unlocked)
        bonus = f" +{xp} XP" if xp else ""
        messages.success(
            request, f"🏅 Mở khoá {len(newly_unlocked)} huy hiệu: {names} và "
                     f"{len(newly_unlocked) - MAX_BADGE_TOASTS} huy hiệu khác!{bonus}",
            extra_tags='badge gold bi-award-fill')
    else:
        for ach in newly_unlocked:
            bonus = f" +{ach.xp} XP" if ach.xp else ""
            # Nhãn "badge <hạng> <icon>": app.js hiện thành thẻ mở khoá thay cho toast
            messages.success(request, f"🏅 Mở khoá huy hiệu: {ach.title}!{bonus}",
                             extra_tags=f'badge {ach.tier} {ach.icon}')
    return progress


@login_required
def achievements_view(request):
    """Trang huy hiệu thành tích + lịch sử XP."""
    progress = _announce_new_achievements(request)

    unlocked_count = sum(1 for p in progress if p['unlocked_at'])
    return render(request, 'core/achievements.html', {
        'progress': progress,
        'groups': group_progress(progress),
        'unlocked_count': unlocked_count,
        'total_count': len(progress),
        'xp_events': XPEvent.objects.filter(user=request.user).exclude(amount=0)[:30],
    })

@login_required
def search_api(request):
    """API JSON cho thanh tìm kiếm nhanh Ctrl+K."""
    return JsonResponse({'results': global_search(request.user, request.GET.get('q', ''))})

@login_required
def weekly_review(request):
    """Tổng kết tuần: số liệu cả hệ thống + ô suy ngẫm cuối tuần."""
    today = timezone.localdate()
    this_monday = today - timedelta(days=today.weekday())
    try:
        picked = date.fromisoformat(request.GET.get('week', ''))
        week_start = picked - timedelta(days=picked.weekday())
    except ValueError:
        week_start = this_monday
    week_start = min(week_start, this_monday)

    reflection = WeeklyReflection.objects.filter(user=request.user, week_start=week_start).first()
    if request.method == 'POST' and 'ai_summary' in request.POST:
        # Nút "Viết nhận xét bằng AI": gửi số liệu tổng hợp của tuần cho Claude, lưu lại kết quả
        try:
            text = ai.write_week_summary(request.user, week_facts(request.user, week_start))
        except ai.AIError as error:
            messages.error(request, str(error))
        else:
            WeeklyAISummary.objects.update_or_create(user=request.user, week_start=week_start, defaults={'text': text})
        return redirect(f"{request.path}?week={week_start.isoformat()}#ai-summary")
    if request.method == 'POST':
        form = WeeklyReflectionForm(request.POST, instance=reflection)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.user = request.user
            obj.week_start = week_start
            obj.save()
            messages.success(request, "Đã lưu suy ngẫm tuần này ✍️")
            return redirect(f"{request.path}?week={week_start.isoformat()}")
    else:
        form = WeeklyReflectionForm(instance=reflection)

    from automation.insights import week_insights

    context = get_week_review(request.user, week_start)
    context.update({
        'insights': week_insights(request.user, week_start),
        'ai_enabled': ai.is_enabled(),
        'ai_summary': WeeklyAISummary.objects.filter(user=request.user, week_start=week_start).first(),
        'form': form,
        'prev_week': week_start - timedelta(days=7),
        'next_week': week_start + timedelta(days=7) if week_start < this_monday else None,
        'is_current_week': week_start == this_monday,
    })
    return render(request, 'core/weekly_review.html', context)

@login_required
def export_page(request):
    """Trang sao lưu: tải JSON đầy đủ hoặc CSV từng phân hệ."""
    return render(request, 'core/export.html', {
        'csv_exports': [(key, label, icon) for key, (label, icon, _) in CSV_EXPORTS.items()],
        'reports': [(key, label, icon, text) for key, (label, icon, _, text) in _report_kinds().items()],
    })


def _report_kinds():
    from .reports import REPORTS

    return REPORTS


@login_required
def export_download(request, kind):
    stamp = timezone.localdate().strftime('%Y%m%d')
    if kind == 'json':
        response = HttpResponse(export_json(request.user), content_type='application/json; charset=utf-8')
        response['Content-Disposition'] = f'attachment; filename="lifeos-backup-{stamp}.json"'
        return response
    if kind not in CSV_EXPORTS:
        raise Http404
    if request.GET.get('format') == 'xlsx':
        from . import reports

        label, _, rows = CSV_EXPORTS[kind]
        response = HttpResponse(reports.table_xlsx(label, *rows(request.user)), content_type=reports.FORMATS['xlsx'][0])
        response['Content-Disposition'] = f'attachment; filename="lifeos-{kind}-{stamp}.xlsx"'
        return response
    response = HttpResponse(export_csv(request.user, kind), content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="lifeos-{kind}-{stamp}.csv"'
    return response


@login_required
def report_download(request, kind, fmt):
    """Báo cáo PDF / Excel (core/reports.py). Tham số lọc (năm, tháng, tuần) lấy từ query string."""
    from . import reports

    if kind not in reports.REPORTS or fmt not in reports.FORMATS:
        raise Http404
    filename, content_type, content = reports.build(request.user, kind, fmt, request.GET)
    response = HttpResponse(content, content_type=content_type)
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


def service_worker(request):
    """Service worker phải được phục vụ ở gốc site để có scope '/'."""
    response = render(request, 'sw.js', content_type='application/javascript')
    response['Cache-Control'] = 'no-cache'
    return response


def offline_page(request):
    return render(request, 'offline.html')


def register_view(request):
    """Đăng ký tài khoản người dùng mới."""
    if not settings.ALLOW_REGISTRATION:
        raise Http404('Đăng ký đã bị tắt')
    if request.user.is_authenticated:
        return redirect('core:dashboard')

    if request.method == 'POST':
        form = RegisterForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user, backend='django.contrib.auth.backends.ModelBackend')
            messages.success(request, f"Chào mừng {user.username} đến với Life OS! Hành trình của bạn bắt đầu từ hôm nay.")
            return redirect('core:dashboard')
    else:
        form = RegisterForm()

    return render(request, 'registration/register.html', {'form': form})


@login_required
def quick_add(request):
    """Thêm nhanh từ Ctrl+K. GET ?q= : xem trước (không ghi). POST q= : lưu."""
    from . import quick_add as qa

    text = (request.POST.get('q') if request.method == 'POST' else request.GET.get('q')) or ''
    parsed = qa.parse(request.user, text[:300])
    if parsed is None:
        return JsonResponse({'match': False})
    if request.method != 'POST' or not parsed['ok']:
        return JsonResponse({
            'match': True, 'ok': parsed['ok'], 'kind': parsed['kind'],
            'title': parsed.get('title') or parsed.get('error'),
            'subtitle': parsed.get('subtitle', ''),
        }, status=200 if parsed['ok'] or request.method != 'POST' else 400)
    message, url = qa.commit(request.user, parsed)
    return JsonResponse({'match': True, 'ok': True, 'message': message, 'url': url})


CALENDAR_VIEWS = ('month', 'week', 'day')
WEEKDAY_NAMES = ['T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN']


def _calendar_url(view, day):
    return f"{reverse('core:calendar')}?view={view}&d={day.isoformat()}"


@login_required
def calendar_view(request):
    """Lịch tổng hợp, xem theo tháng / tuần / ngày (?view=&d=). Giữ tương thích link cũ ?m=YYYY-MM."""
    from .calendar import build_days, build_month
    from .forms import EventForm

    today = timezone.localdate()
    view = request.GET.get('view', 'month')
    if view not in CALENDAR_VIEWS:
        view = 'month'
    try:
        anchor = date.fromisoformat(request.GET.get('d', ''))
    except ValueError:
        anchor = today
    if 'm' in request.GET and 'd' not in request.GET:
        try:
            year, month = (int(x) for x in request.GET.get('m', '').split('-'))
            anchor = date(year, month, 1)
        except (ValueError, TypeError):
            anchor = today
    if not 1900 <= anchor.year <= 2200:  # tránh tràn ngày khi tính lưới tuần / tháng trước-sau
        anchor = today

    context = {'view': view, 'today': today, 'anchor': anchor, 'weekday_names': WEEKDAY_NAMES}
    if view == 'month':
        data = build_month(request.user, anchor.year, anchor.month, today)
        prev_day = (data['first'] - timedelta(days=1)).replace(day=1)
        next_day = data['last'] + timedelta(days=1)
        context.update(data, heading=f"Tháng {data['first']:%m/%Y}")
    elif view == 'week':
        start = anchor - timedelta(days=anchor.weekday())
        days = build_days(request.user, start, 7, today)
        prev_day, next_day = start - timedelta(days=7), start + timedelta(days=7)
        context.update(days=days, total=sum(d['count'] for d in days),
                       heading=f"Tuần {start:%d/%m} – {start + timedelta(days=6):%d/%m/%Y}")
    else:
        days = build_days(request.user, anchor, 1, today)
        prev_day, next_day = anchor - timedelta(days=1), anchor + timedelta(days=1)
        context.update(days=days, day=days[0], total=days[0]['count'],
                       heading=f"{WEEKDAY_NAMES[anchor.weekday()]}, {anchor:%d/%m/%Y}")

    token = getattr(getattr(request.user, 'profile', None), 'calendar_token', '')
    feed_url = request.build_absolute_uri(reverse('core:calendar_feed', args=[token])) if token else ''
    context.update({
        'feed_url': feed_url,
        'webcal_url': feed_url.replace('https://', 'webcal://').replace('http://', 'webcal://'),
        'prev_url': _calendar_url(view, prev_day), 'next_url': _calendar_url(view, next_day),
        'today_url': _calendar_url(view, today),
        'view_urls': [(v, label, _calendar_url(v, anchor)) for v, label in
                      (('month', 'Tháng'), ('week', 'Tuần'), ('day', 'Ngày'))],
        'event_form': EventForm(initial={'date': anchor if view == 'day' else today}),
        'back': request.get_full_path(),
    })
    return render(request, 'core/calendar.html', context)


def _calendar_back(request):
    from django.utils.http import url_has_allowed_host_and_scheme

    target = request.POST.get('next', '')
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
        return redirect(target)
    return redirect('core:calendar')


@login_required
def event_create(request):
    from .forms import EventForm

    if request.method != 'POST':
        return redirect('core:calendar')
    form = EventForm(request.POST)
    if form.is_valid():
        event = form.save(commit=False)
        event.user = request.user
        event.save()
        messages.success(request, f"Đã thêm {event.get_kind_display().lower()}: {event.title} ({event.date:%d/%m}).")
    else:
        errors = '; '.join(e for field_errors in form.errors.values() for e in field_errors)
        messages.error(request, f"Chưa thêm được: {errors}")
    return _calendar_back(request)


@login_required
def event_edit(request, pk):
    from django.shortcuts import get_object_or_404

    from .editing import edit_page, is_response
    from .forms import EventForm
    from .models import Event

    event = get_object_or_404(Event, pk=pk, user=request.user)
    back = _calendar_url('day', event.date)
    result = edit_page(request, event, EventForm, title=f'Sửa: {event.title}', back_url=back,
                       delete_url=reverse('core:event_delete', args=[pk]))
    if is_response(result):
        return result
    messages.success(request, f"Đã cập nhật {result.title}.")
    return redirect(_calendar_url('day', result.date))


@login_required
def event_delete(request, pk):
    from django.shortcuts import get_object_or_404

    from .models import Event

    event = get_object_or_404(Event, pk=pk, user=request.user)
    if request.method != 'POST':
        return HttpResponse(status=405)
    event.delete()
    messages.success(request, f"Đã xoá {event.title}.")
    return redirect(_calendar_url('day', event.date))


@login_required
def event_toggle(request, pk):
    """Đánh dấu deadline / sự kiện đã xong (hoặc bỏ đánh dấu)."""
    from django.shortcuts import get_object_or_404

    from .models import Event

    event = get_object_or_404(Event, pk=pk, user=request.user)
    if request.method != 'POST':
        return HttpResponse(status=405)
    event.is_done = not event.is_done
    event.save(update_fields=['is_done'])
    return _calendar_back(request)


@login_required
def calendar_move(request):
    """Kéo thả trên lịch: dời task / sự kiện / deadline sang ngày khác. POST kind, id, date -> JSON."""
    from productivity.models import Task

    from .models import Event

    if request.method != 'POST':
        return JsonResponse({'ok': False}, status=405)
    try:
        target = date.fromisoformat(request.POST.get('date', ''))
        ref = int(request.POST.get('id', ''))
    except ValueError:
        return JsonResponse({'ok': False, 'error': 'Dữ liệu không hợp lệ'}, status=400)
    if not 1900 <= target.year <= 2200:
        return JsonResponse({'ok': False, 'error': 'Ngày không hợp lệ'}, status=400)
    kind = request.POST.get('kind')
    if kind == 'task':
        updated = Task.objects.filter(pk=ref, goal__user=request.user).first()
        if updated:
            updated.due_date = target
            updated.save(update_fields=['due_date'])  # save() để xoá cache chuông nhắc hạn
    elif kind in ('event', 'deadline'):
        updated = Event.objects.filter(pk=ref, user=request.user).first()
        if updated:
            updated.date = target
            updated.save(update_fields=['date'])
    else:
        return JsonResponse({'ok': False, 'error': 'Mục này không dời được'}, status=400)
    if not updated:
        return JsonResponse({'ok': False, 'error': 'Không tìm thấy'}, status=404)
    return JsonResponse({'ok': True, 'date': target.isoformat()})


def calendar_feed(request, token):
    """File .ics cho ứng dụng lịch (không đăng nhập được nên xác thực bằng token bí mật trong link)."""
    from .ics import build_ics
    from .models import UserProfile

    if len(token) < 20:
        raise Http404
    profile = UserProfile.objects.filter(calendar_token=token).select_related('user').first()
    if not profile or not profile.user.is_active:
        raise Http404
    body = build_ics(profile.user, request.build_absolute_uri('/').rstrip('/'))
    response = HttpResponse(body, content_type='text/calendar; charset=utf-8')
    response['Content-Disposition'] = 'inline; filename="lifeos.ics"'
    response['Cache-Control'] = 'private, max-age=900'
    return response


@login_required
def calendar_token_reset(request):
    """Tạo link lịch mới (link cũ hết hiệu lực ngay), hoặc tắt hẳn."""
    from .ics import new_token
    from .models import UserProfile

    if request.method != 'POST':
        return redirect('core:calendar')
    profile, _ = UserProfile.objects.get_or_create(user=request.user)
    if request.POST.get('action') == 'disable':
        profile.calendar_token = ''
        messages.success(request, "Đã tắt link lịch. Ứng dụng lịch đang đăng ký sẽ không cập nhật nữa.")
    else:
        had = bool(profile.calendar_token)
        profile.calendar_token = new_token()
        messages.success(request, "Đã tạo link lịch mới." + (" Link cũ không còn dùng được." if had else ""))
    profile.save(update_fields=['calendar_token'])
    return redirect('core:calendar')


@login_required
def restore_backup(request):
    """Khôi phục từ file JSON sao lưu (POST multipart: file, mode, confirm)."""
    from .restore import RestoreError, load_backup, restore

    if request.method != 'POST':
        return redirect('core:export')
    upload = request.FILES.get('file')
    mode = request.POST.get('mode', 'merge')
    if not upload:
        messages.error(request, "Chọn file sao lưu (.json) trước.")
        return redirect('core:export')
    if mode == 'replace' and request.POST.get('confirm', '').strip().upper() != 'KHOI PHUC':
        messages.error(request, 'Chế độ thay thế sẽ xoá dữ liệu hiện tại: gõ "KHOI PHUC" để xác nhận.')
        return redirect('core:export')
    try:
        counts = restore(request.user, load_backup(upload), mode)
    except RestoreError as e:
        messages.error(request, str(e))
        return redirect('core:export')
    total = sum(counts.values())
    verb = 'Đã khôi phục' if mode == 'replace' else 'Đã thêm'
    messages.success(request, f"{verb} {total} bản ghi từ bản sao lưu. Số dư các ví đã được tính lại.")
    return redirect('core:export')


# --- THÔNG BÁO ĐẨY ---
@login_required
def push_subscribe(request):
    """Lưu đăng ký Web Push của trình duyệt (POST JSON: endpoint, keys.p256dh, keys.auth)."""
    import json

    from .models import PushSubscription

    if request.method != 'POST':
        return JsonResponse({'ok': False}, status=405)
    try:
        data = json.loads(request.body)
        endpoint, keys = data['endpoint'], data['keys']
        p256dh, auth = keys['p256dh'], keys['auth']
    except (ValueError, KeyError, TypeError):
        return JsonResponse({'ok': False, 'error': 'Dữ liệu đăng ký không hợp lệ'}, status=400)
    if not str(endpoint).startswith('https://') or len(endpoint) > 1000:
        return JsonResponse({'ok': False, 'error': 'Endpoint không hợp lệ'}, status=400)
    # Endpoint là duy nhất theo trình duyệt: đăng nhập tài khoản khác trên cùng máy thì chuyển chủ
    PushSubscription.objects.update_or_create(endpoint=endpoint, defaults={
        'user': request.user, 'p256dh': p256dh[:255], 'auth': auth[:255],
        'user_agent': request.META.get('HTTP_USER_AGENT', '')[:255],
    })
    return JsonResponse({'ok': True})


@login_required
def push_unsubscribe(request):
    import json

    from .models import PushSubscription

    if request.method != 'POST':
        return JsonResponse({'ok': False}, status=405)
    try:
        endpoint = json.loads(request.body).get('endpoint', '')
    except ValueError:
        endpoint = ''
    PushSubscription.objects.filter(user=request.user, endpoint=endpoint).delete()
    return JsonResponse({'ok': True})


@login_required
def push_test(request):
    from .push import is_configured, send_push

    if request.method != 'POST':
        return JsonResponse({'ok': False}, status=405)
    if not is_configured():
        return JsonResponse({'ok': False, 'error': 'Máy chủ chưa cấu hình khoá VAPID'}, status=503)
    n = send_push(request.user, '🔔 Life OS', 'Thông báo đã hoạt động trên thiết bị này!', '/', tag='test')
    return JsonResponse({'ok': n > 0, 'delivered': n})


# ─── Trang Cá nhân ───

@login_required
def profile_view(request):
    """Tổng quan: con số nổi bật, lưới hoạt động, huy hiệu mới và tóm tắt cây kỹ năng."""
    from .profile import activity_grid, headline_stats, recent_badges, streak_month, streak_summary
    from .skills import build_tree

    progress = _announce_new_achievements(request)
    user, today = request.user, timezone.localdate()
    streak = streak_summary(user, today)
    return render(request, 'core/profile.html', {
        'streak': streak,
        'streak_month': streak_month(streak['days'], today, request.GET.get('month', '')),
        'stats': headline_stats(user),
        'activity': activity_grid(user, today),
        'recent_badges': recent_badges(user),
        'unlocked_count': sum(1 for p in progress if p['unlocked_at']),
        'total_count': len(progress),
        'tree': build_tree(user),
        'xp_events': XPEvent.objects.filter(user=user).exclude(amount=0)[:6],
    })


@login_required
def skills_view(request):
    """Cây kỹ năng: các nhánh tính từ dữ liệu thật, kèm các mục tiêu đang theo đuổi."""
    from productivity.models import Goal

    from .skills import build_tree, record_unlocks, unlock_history

    goals = Goal.objects.filter(user=request.user, status__in=['not_started', 'in_progress']).order_by('-progress')[:6]
    tree = build_tree(request.user)
    record_unlocks(request.user, tree)   # nút vừa mở: ghi thời điểm, trang sẽ chạy hiệu ứng mở khoá
    return render(request, 'core/skills.html', {'tree': tree, 'history': unlock_history(tree), 'goals': goals})


@login_required
def room_view(request):
    """Căn phòng nhỏ: bày trí bằng vật phẩm mở khoá theo cấp, huy hiệu và chuỗi ngày."""
    from .room import build_room

    hour = timezone.localtime().hour
    return render(request, 'core/room.html', {'room': build_room(request.user), 'is_night': hour >= 18 or hour < 5})


@login_required
@require_POST
def room_equip(request):
    from .room import RoomError, equip

    try:
        equip(request.user, request.POST.get('slot', ''), request.POST.get('item', ''))
    except RoomError as error:
        return JsonResponse({'error': str(error)}, status=400)
    return JsonResponse({'ok': True})


@login_required
def settings_view(request):
    """Hồ sơ, nhắc việc và mật khẩu. Mỗi khung là một form riêng, phân biệt bằng trường `form`."""
    from django.contrib.auth import update_session_auth_hash

    profile, _ = UserProfile.objects.get_or_create(user=request.user)
    which = request.POST.get('form') if request.method == 'POST' else None
    profile_form = ProfileForm(request.POST, request.FILES, instance=profile) if which == 'profile' \
        else ProfileForm(instance=profile)
    notify_form = NotificationForm(request.POST, instance=profile) if which == 'notify' \
        else NotificationForm(instance=profile)
    password_form = StyledPasswordChangeForm(request.user, request.POST) if which == 'password' \
        else StyledPasswordChangeForm(request.user)

    if which == 'profile' and profile_form.is_valid():
        profile_form.save()
        messages.success(request, "Đã lưu hồ sơ.")
        return redirect('core:settings')
    if which == 'notify' and notify_form.is_valid():
        notify_form.save()
        messages.success(request, "Đã lưu cài đặt nhắc việc.")
        return redirect(reverse('core:settings') + '#notify')
    if which == 'password' and password_form.is_valid():
        password_form.save()
        update_session_auth_hash(request, password_form.user)  # không bị đăng xuất sau khi đổi
        messages.success(request, "Đã đổi mật khẩu.")
        return redirect(reverse('core:settings') + '#password')

    return render(request, 'core/settings.html', {
        'profile_form': profile_form, 'notify_form': notify_form, 'password_form': password_form,
        'has_feed': bool(profile.calendar_token),
        'push_devices': request.user.push_subscriptions.count(),
    })
