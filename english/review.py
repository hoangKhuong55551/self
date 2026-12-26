"""
Ôn chung mọi từ: thuật ngữ chuyên ngành (TermProgress), từ vựng TOEIC (WordProgress) và từ tự thêm (CustomWord).

Ba loại từ dùng cùng một lịch Leitner (toeic.services.BOX_DAYS). Mã từ trong bài ôn cho biết nó thuộc loại nào:
"it-03:barcode" là thuật ngữ, "topics-01:photocopier" là từ TOEIC, "my:12" là từ tự thêm. Khi chấm, mỗi mã được
gửi về đúng phân hệ của nó, nên tiến độ ở trang ôn riêng của từng phần vẫn khớp.
"""
import random
from datetime import timedelta

from django.utils import timezone

from automation.events import english_studied
from toeic import content as toeic_content
from toeic import services as toeic_services
from toeic.content import make_cloze
from toeic.models import PracticeAttempt, WordProgress

from . import content, services
from .models import CustomWord, TermProgress

CUSTOM_PREFIX = 'my:'
SCOPES = {
    'due': 'Mọi từ đến hạn ôn',
    'hard': 'Mọi từ dễ quên',
    'starred': 'Mọi từ đã gắn sao',
    'mine': 'Từ của tôi',
}
QUIZ_KEYS = ('id', 'w', 'pos', 'ipa', 'vi', 'ex', 'ex_vi', 'cloze', 'clip')


def custom_item(word):
    """Một từ tự thêm ở dạng giống thuật ngữ có sẵn, để dùng chung giao diện ôn tập."""
    return {
        'id': f'{CUSTOM_PREFIX}{word.pk}', 'w': word.w, 'pos': word.pos, 'ipa': word.ipa, 'vi': word.vi,
        'ex': word.ex, 'ex_vi': word.ex_vi, 'cloze': make_cloze(word.w, word.ex) if word.ex else None, 'clip': '',
    }


def _filters(scope, today):
    if scope == 'due':
        return {'due__lte': today}
    if scope == 'hard':
        return {'hard': True}
    if scope == 'starred':
        return {'starred': True}
    return {}


def _rows(user, scope, today):
    """[(ngày ôn, hộp, từ)] của mọi loại từ khớp phạm vi; bỏ qua từ đã bị gỡ khỏi bộ nội dung."""
    rows = []
    mine = CustomWord.objects.filter(user=user, **_filters(scope, today))
    rows += [(w.due, w.box, custom_item(w)) for w in mine]
    if scope == 'mine':
        return rows
    for model, index in ((TermProgress, content.word_index()), (WordProgress, toeic_content.word_index())):
        for word_id, due, box in model.objects.filter(user=user, **_filters(scope, today)).values_list(
                'word_id', 'due', 'box'):
            word = index.get(word_id)
            if word is not None:
                rows.append((due, box, word))
    return rows


def build_quiz(user, scope='due', size=toeic_services.QUIZ_SIZE, today=None):
    """Các từ cần ôn, ưu tiên từ quá hạn lâu nhất và đang ở hộp thấp; trộn ba loại với nhau."""
    today = today or timezone.localdate()
    rows = sorted(_rows(user, scope, today), key=lambda r: (r[0], r[1]))[:size]
    words = [r[2] for r in rows]
    random.shuffle(words)
    return [{k: word.get(k) or ('' if k != 'cloze' else None) for k in QUIZ_KEYS} for word in words]


def due_counts(user, today=None):
    """Số từ đến hạn ôn của từng loại và tổng cộng (chỉ tính từ còn trong bộ nội dung)."""
    today = today or timezone.localdate()
    esp_index, toeic_index = content.word_index(), toeic_content.word_index()
    esp = sum(1 for i in TermProgress.objects.filter(user=user, due__lte=today).values_list('word_id', flat=True)
              if i in esp_index)
    toeic = sum(1 for i in WordProgress.objects.filter(user=user, due__lte=today).values_list('word_id', flat=True)
                if i in toeic_index)
    mine = CustomWord.objects.filter(user=user, due__lte=today).count()
    return {'esp': esp, 'toeic': toeic, 'mine': mine, 'total': esp + toeic + mine}


def record_custom_answer(user, word_id, is_correct, today=None):
    try:
        pk = int(word_id[len(CUSTOM_PREFIX):])
    except ValueError:
        return None
    word = CustomWord.objects.filter(user=user, pk=pk).first()
    if word is None:
        return None
    return services.schedule(word, is_correct, today or timezone.localdate())


def save_results(user, results):
    """
    results: [{'id', 'ok'}] của một lượt ôn chung. Mỗi từ chỉ tính lần trả lời đầu; mã lạ hoặc từ của người khác bị
    bỏ qua. Phần từ TOEIC được ghi thêm một lần "Ôn từ vựng" để lịch sử luyện thi TOEIC vẫn đủ.
    Trả về (số đúng, số từ đã chấm).
    """
    esp_index, toeic_index = content.word_index(), toeic_content.word_index()
    seen, correct, toeic_correct, toeic_total = set(), 0, 0, 0
    for row in results:
        word_id, ok = str(row.get('id', '')), bool(row.get('ok'))
        if word_id in seen:
            continue
        if word_id.startswith(CUSTOM_PREFIX):
            done = record_custom_answer(user, word_id, ok)
        elif word_id in esp_index:
            done = services.record_answer(user, word_id, ok)
        elif word_id in toeic_index:
            done = toeic_services.record_answer(user, word_id, ok)
            if done is not None:
                toeic_total += 1
                toeic_correct += ok
        else:
            done = None
        if done is not None:
            seen.add(word_id)
            correct += ok
    if toeic_total:
        PracticeAttempt.objects.create(user=user, kind='vocab', title='Ôn chung từ vựng',
                                       correct=toeic_correct, total=toeic_total)
    if seen:
        english_studied(user)
    return correct, len(seen)


def add_custom_word(user, form):
    """Lưu từ mới từ CustomWordForm hợp lệ: vào hộp 1, hẹn ôn ngày mai như từ học từ thẻ."""
    word = form.save(commit=False)
    word.user = user
    word.due = timezone.localdate() + timedelta(days=1)
    word.save()
    english_studied(user)
    return word


def _models():
    return TermProgress, WordProgress, CustomWord


def words_on(user, day, field):
    """Số từ (mọi loại) có `field` rơi vào ngày `day`: 'learned_at' = học mới, 'last_seen' = vừa ôn."""
    return sum(m.objects.filter(user=user, **{f'{field}__date': day}).count() for m in _models())


def daily_goal(user):
    """Mục tiêu số từ mới mỗi ngày (chung cho chuyên ngành, TOEIC và từ tự thêm)."""
    from toeic.models import ToeicProfile
    profile = ToeicProfile.objects.filter(user=user).first()
    return profile.daily_new_words if profile else ToeicProfile._meta.get_field('daily_new_words').default


def has_started(user):
    from toeic.models import LessonProgress

    from .models import UnitActivity
    return any(m.objects.filter(user=user).exists()
               for m in (*_models(), LessonProgress, PracticeAttempt, UnitActivity))


def today_summary(user, today=None):
    """Việc tiếng Anh hôm nay cho trang Hôm nay. None khi người dùng chưa học lần nào."""
    if not has_started(user):
        return None
    from toeic.models import LessonProgress

    from .models import UnitActivity

    today = today or timezone.localdate()
    counts = due_counts(user, today)
    esp_next = None
    for course in content.courses():
        overview = services.course_overview(user, course, today)
        if overview['started'] and overview['next']:
            esp_next = {'unit': overview['next']['unit'], 'step': services.next_step(overview['next'])}
            break
    toeic_started = any(m.objects.filter(user=user).exists() for m in (WordProgress, LessonProgress, PracticeAttempt))
    toeic_lesson = toeic_services.next_lesson(user) if toeic_started else None
    goal = daily_goal(user)
    new_today = words_on(user, today, 'learned_at')
    return {
        'due': counts['total'], 'counts': counts,
        'hard': sum(m.objects.filter(user=user, hard=True).count() for m in _models()),
        'learned': sum(m.objects.filter(user=user).count() for m in _models()),
        'new_today': new_today, 'reviewed_today': words_on(user, today, 'last_seen'), 'goal': goal,
        'goal_percent': min(round(new_today / goal * 100), 100) if goal else 0,
        'esp_next': esp_next, 'lesson': toeic_lesson,
        'done_today': (PracticeAttempt.objects.filter(user=user, created_at__date=today).count()
                       + UnitActivity.objects.filter(user=user, updated_at__date=today).count()),
    }
