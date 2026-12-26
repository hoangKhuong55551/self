"""
Nối các phân hệ vào trạm sự kiện (automation/events.py).
Mỗi handler chỉ dịch "bản ghi vừa lưu" thành một sự kiện có tên; việc gì xảy ra tiếp theo do events quyết định.
"""
from datetime import timedelta

from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from django.utils import timezone

from academic.models import Note
from english.models import UnitActivity
from finance.models import Transaction, WorkoutLog
from library.models import MediaItem
from productivity.models import HabitLog, PomodoroSession, Task
from toeic.models import PracticeAttempt

from .events import emit, english_studied

# Giao dịch ghi lùi ngày quá xa (nhập bù sổ sách cũ) không kích hoạt luật
RULE_MAX_AGE_DAYS = 7


@receiver(post_save, sender=Transaction, dispatch_uid='automation-transaction')
def on_transaction(sender, instance, created, **kwargs):
    if not created:
        return
    today = timezone.localdate()
    if instance.source == Transaction.Source.MANUAL:
        emit(instance.user, 'transaction', f'txn:{instance.pk}', day=instance.date)
    if instance.date >= today - timedelta(days=RULE_MAX_AGE_DAYS):
        event = 'income' if instance.transaction_type == Transaction.TransactionType.INCOME else 'expense'
        emit(instance.user, event, f'txn:{instance.pk}',
             name=instance.note or 'Giao dịch', amount=instance.amount)


@receiver(post_save, sender=Task, dispatch_uid='automation-task')
def on_task(sender, instance, created, **kwargs):
    # _previous_status do productivity.signals gắn ở pre_save
    if instance.status == 'done' and getattr(instance, '_previous_status', None) != 'done':
        emit(instance.goal.user, 'task_done', f'task:{instance.pk}', name=instance.title)


@receiver(post_save, sender=PomodoroSession, dispatch_uid='automation-pomodoro')
def on_pomodoro(sender, instance, created, **kwargs):
    if created and instance.completed:
        emit(instance.task.goal.user, 'pomodoro', f'pomodoro:{instance.pk}', name=instance.task.title)


@receiver(post_save, sender=WorkoutLog, dispatch_uid='automation-workout')
def on_workout(sender, instance, created, **kwargs):
    if created:
        emit(instance.user, 'workout', f'workout:{instance.pk}', day=instance.date,
             name=instance.get_activity_type_display())


@receiver(pre_save, sender=MediaItem, dispatch_uid='automation-media-pre')
def remember_media_state(sender, instance, **kwargs):
    instance._auto_previous = (
        MediaItem.objects.filter(pk=instance.pk).values_list('status', 'progress_current').first()
        if instance.pk else None
    )


@receiver(post_save, sender=MediaItem, dispatch_uid='automation-media')
def on_media(sender, instance, created, **kwargs):
    previous = getattr(instance, '_auto_previous', None)
    old_status, old_progress = previous or (None, 0)
    became_done = instance.status == MediaItem.Status.DONE and old_status != MediaItem.Status.DONE
    if became_done or (previous and instance.progress_current > old_progress):
        emit(instance.user, 'media_progress', f'media:{instance.pk}')
    if became_done:
        emit(instance.user, 'media_done', f'media:{instance.pk}', name=instance.title,
             media_type=instance.media_type)


@receiver(post_save, sender=Note, dispatch_uid='automation-note')
def on_note(sender, instance, created, **kwargs):
    if created:
        emit(instance.user, 'note', f'note:{instance.pk}')


@receiver(post_save, sender=HabitLog, dispatch_uid='automation-habitlog')
def on_habit_log(sender, instance, created, **kwargs):
    if instance.completed:
        habit = instance.habit
        emit(habit.user, 'habit_checkin', f'habit:{habit.pk}:{instance.date}',
             name=habit.name, streak=habit.current_streak)


# Học tiếng Anh: mọi lần làm bài TOEIC (kể cả ôn từ) tạo một PracticeAttempt, bài tập và bài đọc chuyên ngành
# lưu vào UnitActivity. Học từ mới (bulk_create) gọi english_studied() thẳng trong services.
@receiver(post_save, sender=PracticeAttempt, dispatch_uid='automation-toeic-attempt')
def on_toeic_attempt(sender, instance, created, **kwargs):
    if created:
        english_studied(instance.user, timezone.localtime(instance.created_at).date())


@receiver(post_save, sender=UnitActivity, dispatch_uid='automation-english-activity')
def on_english_activity(sender, instance, **kwargs):
    english_studied(instance.user)
