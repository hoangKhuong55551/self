import json

from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from toeic import content as toeic_content
from toeic import services as toeic_services
from toeic.models import LessonProgress, PracticeAttempt, ToeicProfile

from . import content, services
from .models import TermProgress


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


@login_required
def home(request):
    today = timezone.localdate()
    overviews = [services.course_overview(request.user, c, today) for c in content.courses()]
    return render(request, 'english/home.html', {
        'esp': _esp_summary(overviews), 'overviews': overviews, 'toeic': _toeic_summary(request.user, today),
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
        'cards': [{k: w[k] for k in ('id', 'w', 'pos', 'ipa', 'vi', 'ex', 'ex_vi')} for w in words],
        'review_url': reverse('english:review', args=[course['id']]) + f'?scope=unit&unit={unit_id}',
    })


@login_required
def review(request, course_id):
    course = _or_404(content.course(course_id))
    if request.method == 'POST':
        results = _payload(request).get('results')
        if not isinstance(results, list):
            return JsonResponse({'ok': False}, status=400)
        correct, total = services.save_quiz_result(request.user, [r for r in results if isinstance(r, dict)])
        return JsonResponse({'ok': True, 'correct': correct, 'total': total})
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
