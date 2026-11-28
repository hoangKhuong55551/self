"""
Kỳ thi / hạn nộp bài  ->  chuỗi task chuẩn bị lùi dần, tự gắn vào môn học.

    Thi cuối kỳ ngày 20/12   ->   13/12 "Ôn … : lên kế hoạch & đọc lại đề cương"
                                  17/12 "Ôn … : luyện đề"
                                  19/12 "Ôn … : tổng ôn lần cuối"

Đổi ngày thi thì các task CHƯA làm được dời theo; xoá kỳ thi thì các task chưa làm bị xoá.
Task đã làm xong luôn được giữ.
"""
from datetime import timedelta

from django.utils import timezone

STUDY_GOAL = 'Ôn thi & deadline'

# (số ngày trước hạn, mẫu tên task, góc Eisenhower, số Pomodoro dự kiến)
PLANS = {
    'exam': [
        (7, 'Ôn {course}: lên kế hoạch & đọc lại đề cương ({title})', 'schedule', 2),
        (3, 'Ôn {course}: luyện đề ({title})', 'schedule', 3),
        (1, 'Ôn {course}: tổng ôn lần cuối ({title})', 'do', 2),
    ],
    'deadline': [
        (7, '{title} – {course}: bắt đầu làm', 'schedule', 3),
        (3, '{title} – {course}: hoàn thiện', 'schedule', 3),
        (1, '{title} – {course}: rà soát & nộp', 'do', 1),
    ],
}


def _goal(user):
    from productivity.models import Goal

    goal, _ = Goal.objects.get_or_create(
        user=user, title=STUDY_GOAL,
        defaults={'description': 'Task chuẩn bị do app tự tạo từ lịch thi và hạn nộp bài.',
                  'status': Goal.Status.IN_PROGRESS, 'color': '#f59e0b'},
    )
    return goal


def sync_exam_tasks(exam, today=None):
    """
    Tạo (hoặc dựng lại) chuỗi task chuẩn bị cho `exam`. Mốc đã qua thì bỏ; nếu mọi mốc đều đã qua
    mà ngày thi còn ở tương lai thì vẫn tạo một task cho hôm nay. Trả về số task đang chờ làm.
    """
    from productivity.models import Task

    today = today or timezone.localdate()
    user = exam.course.semester.user
    goal = _goal(user)
    exam.generated_tasks.exclude(status='done').delete()
    if exam.date < today:
        goal.recalculate_progress()
        return 0

    done_titles = set(exam.generated_tasks.values_list('title', flat=True))
    plan = [(exam.date - timedelta(days=days), template, quadrant, pomodoros)
            for days, template, quadrant, pomodoros in PLANS[exam.kind]]
    upcoming = [p for p in plan if p[0] >= today]
    if not upcoming:
        # Thêm kỳ thi sát ngày: gom lại một việc làm ngay hôm nay
        upcoming = [(today,) + plan[-1][1:]]

    created = 0
    for due, template, quadrant, pomodoros in upcoming:
        title = template.format(course=exam.course.name, title=exam.title)[:300]
        if title in done_titles:
            continue
        Task.objects.create(
            goal=goal, course=exam.course, source_exam=exam, title=title, due_date=due,
            quadrant=quadrant, estimated_pomodoros=pomodoros,
            description=f'Tự tạo từ lịch: {exam.title} ngày {exam.date:%d/%m/%Y}.',
        )
        created += 1
    goal.recalculate_progress()
    return created


def remove_exam(exam):
    """Xoá kỳ thi cùng các task chuẩn bị chưa làm (task đã xong giữ lại, chỉ mất liên kết)."""
    goal_ids = set(exam.generated_tasks.values_list('goal_id', flat=True))
    exam.generated_tasks.exclude(status='done').delete()
    exam.delete()
    from productivity.models import Goal
    for goal in Goal.objects.filter(pk__in=goal_ids):
        goal.recalculate_progress()


def upcoming_exams(user, today=None, days=14):
    from .models import Exam

    today = today or timezone.localdate()
    exams = list(Exam.objects.filter(
        course__semester__user=user, date__range=[today, today + timedelta(days=days)],
    ).select_related('course'))
    for e in exams:
        e.days_left = (e.date - today).days
    return exams
