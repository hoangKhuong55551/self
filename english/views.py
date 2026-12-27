import json
from collections import Counter
from datetime import datetime, time, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from toeic import content as toeic_content
from toeic import services as toeic_services
from toeic.models import LessonProgress, PracticeAttempt, ToeicProfile, WordProgress

from core.editing import edit_page, is_response
from core.profile import build_grid

from . import content, review as review_all_service, services
from .forms import CustomWordForm
from .models import CustomWord, TermProgress, UnitActivity


def _payload(request):
    try:
        data = json.loads(request.body or b'{}')
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _or_404(value):
    if value is None:
        raise Http404
    return value


def _unit(unit_id):
    unit = _or_404(content.unit(unit_id))
    return unit, content.course(unit['course'])


def _neighbours(course, unit):
    units = course['units']
    index = units.index(unit)
    return (units[index - 1] if index else None), (units[index + 1] if index + 1 < len(units) else None)


# ── Trang chủ "Học tiếng Anh" và danh sách chuyên ngành ───

def _toeic_summary(user, today):
    """Vài con số của phần TOEIC cho thẻ ở trang chủ Học tiếng Anh."""
    vocab = toeic_services.vocab_stats(user, today)['overall']
    lessons = len(toeic_content.grammar_lessons())
    done = LessonProgress.objects.filter(user=user, completed_at__isnull=False).count()
    profile = ToeicProfile.objects.filter(user=user).first()
    tests = [a for a in PracticeAttempt.objects.filter(user=user, kind='test', score__isnull=False)
             if a.detail.get('section', 'full') == 'full']
    return {
        'vocab': vocab, 'lessons': lessons, 'lessons_done': min(done, lessons),
        'target': profile.target_score if profile else None,
        'days_left': (profile.exam_date - today).days if profile and profile.exam_date else None,
        'best': max((a.score for a in tests), default=None),
        'started': bool(vocab['learned'] or done or PracticeAttempt.objects.filter(user=user).exists()),
    }


def _esp_summary(overviews):
    words = sum(o['words'] for o in overviews)
    learned = sum(o['learned'] for o in overviews)
    units = sum(o['unit_count'] for o in overviews)
    return {
        'courses': len(overviews), 'units': units, 'units_done': sum(o['done'] for o in overviews),
        'words': words, 'learned': learned, 'due': sum(o['due'] for o in overviews),
        'percent': round(sum(o['percent'] * o['unit_count'] for o in overviews) / units) if units else 0,
        'started': any(o['started'] for o in overviews),
    }


HEATMAP_WEEKS = 53                  # bản đồ nhiệt: khoảng một năm
STREAK_WINDOW = HEATMAP_WEEKS * 7   # số ngày nhìn lại khi tính chuỗi ngày học và vẽ bản đồ nhiệt
WEEKDAYS = ('T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN')


def _heat_level(count):
    return 0 if not count else 1 if count < 5 else 2 if count < 15 else 3 if count < 30 else 4


def _rhythm(user, today):
    """
    Nhịp học gộp cả chuyên ngành lẫn TOEIC: số từ mới từng ngày trong 7 ngày gần nhất và chuỗi ngày có học.
    "Có học" là ngày có từ mới, có lượt ôn gần nhất của một từ, có lần làm bài hoặc có phần bài được cập nhật.
    """
    tz = timezone.get_current_timezone()
    since = timezone.make_aware(datetime.combine(today - timedelta(days=STREAK_WINDOW), time.min), tz)

    def day(stamp):
        return timezone.localtime(stamp, tz).date()

    # activity: số việc mỗi ngày (từ mới + từ ôn lần gần nhất + lần làm bài) cho bản đồ nhiệt cả năm
    new_words, active, activity = Counter(), set(), Counter()
    for model in (TermProgress, WordProgress, CustomWord):
        rows = model.objects.filter(Q(learned_at__gte=since) | Q(last_seen__gte=since), user=user)
        for learned_at, last_seen in rows.values_list('learned_at', 'last_seen'):
            if learned_at >= since:
                new_words[day(learned_at)] += 1
                activity[day(learned_at)] += 1
            if last_seen and last_seen >= since:
                activity[day(last_seen)] += 1
    for stamp in PracticeAttempt.objects.filter(user=user, created_at__gte=since).values_list('created_at', flat=True):
        activity[day(stamp)] += 1
    for stamp in UnitActivity.objects.filter(user=user, updated_at__gte=since).values_list('updated_at', flat=True):
        activity[day(stamp)] += 1
    active.update(activity)

    # Chuỗi vẫn còn nếu hôm nay chưa học nhưng hôm qua có học
    cursor = today if today in active else today - timedelta(days=1)
    streak = 0
    while cursor in active:
        streak += 1
        cursor -= timedelta(days=1)

    week = [today - timedelta(days=offset) for offset in range(6, -1, -1)]
    peak = max(new_words[d] for d in week) or 1
    goal = review_all_service.daily_goal(user)
    columns, month_labels = build_grid(activity, today, HEATMAP_WEEKS, _heat_level)
    return {
        'goal': goal, 'goal_percent': min(round(new_words[today] / goal * 100), 100) if goal else 0,
        'goal_days': sum(1 for d in week if new_words[d] >= goal),
        'heatmap': {'columns': columns, 'month_labels': month_labels},
        'active_days_year': sum(1 for d in active if (today - d).days < HEATMAP_WEEKS * 7),
        'streak': streak, 'studied_today': today in active,
        'today': new_words[today], 'yesterday': new_words[today - timedelta(days=1)],
        'week_total': sum(new_words[d] for d in week),
        'days': [{
            'date': d, 'label': WEEKDAYS[d.weekday()], 'count': new_words[d], 'active': d in active,
            'is_today': d == today,
            # Cột thấp nhất vẫn nhìn thấy được khi có từ mới
            'height': max(round(new_words[d] / peak * 100), 8) if new_words[d] else 0,
        } for d in week],
    }


def _focus(esp, toeic, due_counts, rhythm):
    """Việc nên làm tiếp, theo thứ tự: ôn từ đến hạn → bắt đầu → học tiếp."""
    due = due_counts['total']
    if due:
        url = reverse('english:review_all') + '?scope=due'
        return {
            'icon': 'bi-arrow-repeat', 'title': f'{due} từ đang chờ ôn lại', 'label': 'Ôn ngay', 'url': url,
            'text': 'Ôn đúng lúc đến hạn thì từ mới vào trí nhớ dài hạn. Để càng lâu càng phải học lại từ đầu.',
        }
    if not (esp['started'] or toeic['started'] or due_counts['mine']):
        return {
            'icon': 'bi-rocket-takeoff', 'title': 'Bắt đầu với bài đầu tiên', 'label': 'Bắt đầu học',
            'url': reverse('english:esp'),
            'text': 'Mỗi bài chuyên ngành có thuật ngữ, trọng tâm ngôn ngữ và một bài đọc. Học xong, từ sẽ tự quay lại để ôn.',
        }
    url = reverse('toeic:home') if toeic['started'] else reverse('english:esp')
    if rhythm['today']:
        return {
            'icon': 'bi-check2-circle', 'title': f"Hôm nay đã học {rhythm['today']} từ mới", 'label': 'Học thêm',
            'url': url, 'text': 'Không còn từ nào đến hạn ôn. Còn sức thì học tiếp, không thì mai quay lại giữ chuỗi.',
        }
    return {
        'icon': 'bi-play-circle', 'title': 'Hôm nay chưa học từ mới', 'label': 'Học tiếp', 'url': url,
        'text': 'Không còn từ nào đến hạn ôn. Vài từ mới mỗi ngày là đủ để giữ nhịp.',
    }


PATH_COLUMNS = 5   # số trạm mỗi hàng của đường bay trên màn hình rộng


def _flight_path(user, overviews):
    """
    Lộ trình bài học của ngành đang học, xếp thành đường bay lượn qua lại từng hàng.
    `link` là hướng của đoạn nối từ trạm trước; `near` là các trạm quanh bài hiện tại (điện thoại chỉ hiện nhóm này).
    """
    if not overviews:
        return None
    o = services.current_overview(user, overviews) or overviews[0]
    upcoming = o['next']
    here = o['units'].index(upcoming) if upcoming else len(o['units']) - 1
    stops = []
    for i, item in enumerate(o['units']):
        row, at = divmod(i, PATH_COLUMNS)
        back = row % 2
        link = ('start' if not i else 'turn-left' if back == 0 else 'turn-right') if at == 0 else 'left' if back else 'right'
        stops.append({'item': item, 'row': row + 1, 'col': PATH_COLUMNS - at if back else at + 1, 'link': link,
                      'current': item is upcoming, 'reached': i <= here, 'near': here - 1 <= i <= here + 3})
    path = {'o': o, 'stops': stops}
    if upcoming:
        step, order = services.next_step(upcoming), upcoming['unit']['order']
        name, label = {'words': ('english:learn', 'Học thuật ngữ'), 'focus': ('english:focus', 'Học trọng tâm'),
                       'reading': ('english:reading', 'Làm bài đọc')}[step]
        path.update(next_url=reverse(name, args=[upcoming['unit']['id']]), next_label=f'{label} bài {order}')
    return path


@login_required
def home(request):
    today = timezone.localdate()
    overviews = [services.course_overview(request.user, c, today) for c in content.courses()]
    esp, toeic = _esp_summary(overviews), _toeic_summary(request.user, today)
    rhythm = _rhythm(request.user, today)
    due = review_all_service.due_counts(request.user, today)
    return render(request, 'english/home.html', {
        'path': _flight_path(request.user, overviews), 'toeic': toeic,
        'rhythm': rhythm, 'focus': _focus(esp, toeic, due, rhythm), 'due': due,
        'learned_total': esp['learned'] + toeic['vocab']['learned'] + CustomWord.objects.filter(user=request.user).count(),
        'my_words': CustomWord.objects.filter(user=request.user).count(),
    })


@login_required
def esp(request):
    today = timezone.localdate()
    overviews = [services.course_overview(request.user, c, today) for c in content.courses()]
    return render(request, 'english/esp.html', {'overviews': overviews})


@login_required
def course_home(request, course_id):
    course = _or_404(content.course(course_id))
    overview = services.course_overview(request.user, course)
    upcoming = overview['next']
    return render(request, 'english/course.html', {
        'course': course, 'o': overview, 'next': upcoming,
        'next_step': services.next_step(upcoming) if upcoming else None,
    })


# ── Một bài ───────────────────────────────────────────────

@login_required
def unit(request, unit_id):
    unit, course = _unit(unit_id)
    progress = {p.word_id: p for p in TermProgress.objects.filter(user=request.user, unit_id=unit_id)}
    overview = services.course_overview(request.user, course)
    item = next(u for u in overview['units'] if u['unit'] is unit)
    prev, following = _neighbours(course, unit)
    return render(request, 'english/unit.html', {
        'course': course, 'unit': unit, 'item': item, 'next_step': services.next_step(item),
        'words': [{'word': w, 'progress': progress.get(w['id'])} for w in unit['words']],
        'prev': prev, 'next': following,
    })


@login_required
def learn(request, unit_id):
    unit, course = _unit(unit_id)
    if request.method == 'POST':
        ids = _payload(request).get('ids')
        if not isinstance(ids, list):
            return JsonResponse({'ok': False}, status=400)
        valid = {w['id'] for w in unit['words']}
        added = services.mark_learned(request.user, [str(i) for i in ids if str(i) in valid])
        return JsonResponse({'ok': True, 'added': added})
    known = set(TermProgress.objects.filter(user=request.user, unit_id=unit_id).values_list('word_id', flat=True))
    only_new = request.GET.get('all') != '1' and len(known) < len(unit['words'])
    words = [w for w in unit['words'] if not only_new or w['id'] not in known]
    return render(request, 'english/learn.html', {
        'course': course, 'unit': unit,
        'cards': [{k: w[k] for k in ('id', 'w', 'pos', 'ipa', 'vi', 'ex', 'ex_vi', 'clip', 'ex_clip')} for w in words],
        'review_url': reverse('english:review', args=[course['id']]) + f'?scope=unit&unit={unit_id}',
    })


@login_required
def speak(request, unit_id):
    """Luyện phát âm thuật ngữ của bài (chấm bằng nhận diện giọng nói của trình duyệt)."""
    from toeic import services as toeic_services
    from toeic.views import speak_response

    unit, course = _unit(unit_id)
    if request.method == 'POST':
        return speak_response(request, ref=f'esp-{unit_id}', title=unit['title'], words=unit['words'])
    mode = 'sentence' if request.GET.get('mode') == 'sentence' else 'word'
    return render(request, 'english/speak.html', {
        'course': course, 'unit': unit, 'mode': mode,
        'items': toeic_services.speak_items(unit['words'], mode), 'pass_score': toeic_services.SPEAK_PASS,
    })


@login_required
def review(request, course_id):
    course = _or_404(content.course(course_id))
    if request.method == 'POST':
        results = _payload(request).get('results')
        if not isinstance(results, list):
            return JsonResponse({'ok': False}, status=400)
        correct, total = services.save_quiz_result(request.user, [r for r in results if isinstance(r, dict)])
        return JsonResponse(toeic_services.review_response(request.user, correct, total))
    scope = request.GET.get('scope')
    if scope not in services.REVIEW_SCOPES:
        scope = 'due'
    units = [u for u in dict.fromkeys(request.GET.getlist('unit')) if (content.unit(u) or {}).get('course') == course_id]
    try:
        size = min(max(int(request.GET.get('size', toeic_services.QUIZ_SIZE)), 5), 60)
    except ValueError:
        size = toeic_services.QUIZ_SIZE
    title = services.REVIEW_SCOPES[scope]
    back_url, back_label = reverse('english:course', args=[course_id]), course['title_vi']
    if len(units) == 1:
        only = content.unit(units[0])
        title = f'Bài {only["order"]} · {only["title"]}' + (f' · {title.lower()}' if scope != 'unit' else '')
        back_url, back_label = reverse('english:unit', args=[only['id']]), f'Bài {only["order"]} · {only["title"]}'
    return render(request, 'english/review.html', {
        'course': course, 'title': title, 'scope': scope, 'back_url': back_url, 'back_label': back_label,
        'need_unit': scope == 'unit' and not units,
        'questions': services.build_quiz(request.user, course, scope, units, size),
    })


@login_required
def focus(request, unit_id):
    unit, course = _unit(unit_id)
    item = unit['focus']
    return render(request, 'english/focus.html', {
        'course': course, 'unit': unit, 'focus': item,
        'activity': request.user.english_activities.filter(unit_id=unit_id, kind='focus').first(),
        'counts': {k: sum(1 for e in item['exercises'] if e['type'] == k) for k in ('mcq', 'fill', 'error', 'order')},
    })


@login_required
def practice(request, unit_id, kind):
    """Làm bài tập trọng tâm ngôn ngữ (focus) hoặc trả lời câu hỏi bài đọc (reading)."""
    unit, course = _unit(unit_id)
    if request.method == 'POST':
        answers = _payload(request).get('answers')
        if not isinstance(answers, list):
            return JsonResponse({'ok': False, 'error': 'Thiếu câu trả lời.'}, status=400)
        activity, results = services.save_activity(request.user, unit, kind, answers)
        return JsonResponse({'ok': True, 'results': results, 'correct': sum(results), 'total': len(results),
                             'best': activity.best_correct, 'completed': activity.attempts == 1})
    _, following = _neighbours(course, unit)
    unit_url = reverse('english:unit', args=[unit_id])
    context = {
        'course': course, 'unit': unit, 'kind': kind, 'unit_url': unit_url,
        'exercises': services.exercises_of(unit, kind),
        'activity': request.user.english_activities.filter(unit_id=unit_id, kind=kind).first(),
    }
    if kind == 'focus':
        context.update(next_url=reverse('english:reading', args=[unit_id]), next_label='Sang bài đọc')
    elif following:
        context.update(next_url=reverse('english:unit', args=[following['id']]), next_label='Bài tiếp theo')
    else:
        context.update(next_url=reverse('english:course', args=[course['id']]), next_label='Về danh sách bài')
    return render(request, 'english/reading.html' if kind == 'reading' else 'english/practice.html', context)


# ── Tick "đã học", gắn sao ────────────────────────────────

@login_required
@require_POST
def word_learned(request):
    data = _payload(request)
    word = content.word_index().get(str(data.get('id', '')))
    if word is None:
        return JsonResponse({'ok': False}, status=404)
    if data.get('learned'):
        services.mark_learned(request.user, [word['id']])
    else:
        services.unmark_learned(request.user, word['id'])
    count = TermProgress.objects.filter(user=request.user, unit_id=word['unit_id']).count()
    return JsonResponse({'ok': True, 'learned': bool(data.get('learned')), 'topic_learned': count})


@login_required
@require_POST
def word_star(request):
    word_id = str(_payload(request).get('id', ''))
    if word_id not in content.word_index():
        return JsonResponse({'ok': False}, status=404)
    progress = TermProgress.objects.filter(user=request.user, word_id=word_id).first()
    if progress is None:
        return JsonResponse({'ok': False, 'error': 'Hãy học từ này trước khi gắn sao.'}, status=400)
    progress.starred = not progress.starred
    progress.save(update_fields=['starred'])
    return JsonResponse({'ok': True, 'starred': progress.starred})


# ── Ôn chung mọi từ và "Từ của tôi" ───────────────────────

@login_required
def review_all(request):
    """Một lượt ôn trộn thuật ngữ chuyên ngành, từ TOEIC và từ tự thêm."""
    if request.method == 'POST':
        results = _payload(request).get('results')
        if not isinstance(results, list):
            return JsonResponse({'ok': False}, status=400)
        correct, total = review_all_service.save_results(request.user, [r for r in results if isinstance(r, dict)])
        return JsonResponse(toeic_services.review_response(request.user, correct, total))
    scope = request.GET.get('scope')
    if scope not in review_all_service.SCOPES:
        scope = 'due'
    try:
        size = min(max(int(request.GET.get('size', toeic_services.QUIZ_SIZE)), 5), 60)
    except ValueError:
        size = toeic_services.QUIZ_SIZE
    return render(request, 'english/review_all.html', {
        'scope': scope, 'title': review_all_service.SCOPES[scope], 'scopes': review_all_service.SCOPES,
        'counts': review_all_service.due_counts(request.user),
        'questions': review_all_service.build_quiz(request.user, scope, size),
    })


@login_required
def my_words(request):
    form = CustomWordForm(request.POST or None, user=request.user)
    if request.method == 'POST' and form.is_valid():
        word = review_all_service.add_custom_word(request.user, form)
        messages.success(request, f'Đã thêm "{word.w}". Từ này sẽ quay lại để ôn từ ngày mai.')
        return redirect('english:my_words')
    words = CustomWord.objects.filter(user=request.user)
    query = request.GET.get('q', '').strip()
    if query:
        words = words.filter(Q(w__icontains=query) | Q(vi__icontains=query))
    today = timezone.localdate()
    return render(request, 'english/my_words.html', {
        'form': form, 'words': words, 'query': query, 'today': today,
        'total': CustomWord.objects.filter(user=request.user).count(),
        'due': CustomWord.objects.filter(user=request.user, due__lte=today).count(),
    })


@login_required
def my_word_edit(request, pk):
    word = get_object_or_404(CustomWord, pk=pk, user=request.user)
    result = edit_page(
        request, word, CustomWordForm, user=request.user, nav='english/partials/nav.html',
        title=f'Sửa từ: {word.w}', back_url=reverse('english:my_words'),
        delete_url=reverse('english:my_word_delete', args=[pk]),
        delete_warning='Xoá từ này sẽ xoá luôn lịch ôn và số lần đúng/sai của nó.',
    )
    if is_response(result):
        return result
    messages.success(request, f'Đã cập nhật "{result.w}".')
    return redirect('english:my_words')


@login_required
@require_POST
def my_word_delete(request, pk):
    word = get_object_or_404(CustomWord, pk=pk, user=request.user)
    word.delete()
    messages.success(request, f'Đã xoá "{word.w}".')
    return redirect('english:my_words')


@login_required
@require_POST
def my_word_star(request, pk):
    word = get_object_or_404(CustomWord, pk=pk, user=request.user)
    word.starred = not word.starred
    word.save(update_fields=['starred'])
    return redirect(reverse('english:my_words') + f'#word-{pk}')


@login_required
@require_POST
def set_goal(request):
    """Mục tiêu số từ mới mỗi ngày, dùng chung cho chuyên ngành, TOEIC và từ tự thêm (lưu trong ToeicProfile)."""
    try:
        goal = min(max(int(request.POST.get('daily_new_words', '')), 5), 60)
    except ValueError:
        messages.error(request, 'Mục tiêu phải là một số từ 5 đến 60.')
        return redirect('english:home')
    ToeicProfile.objects.update_or_create(user=request.user, defaults={'daily_new_words': goal})
    messages.success(request, f'Mục tiêu mới: {goal} từ mỗi ngày.')
    return redirect('english:home')
