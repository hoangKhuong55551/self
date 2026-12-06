"""Tiến độ học tiếng Anh chuyên ngành của từng người. Nội dung bài học nằm trong english/content (file JSON)."""
from django.conf import settings
from django.db import models
from django.utils import timezone


class TermProgress(models.Model):
    """Một thuật ngữ đã học: số lần đúng/sai, hộp ôn tập (Leitner) và ngày ôn kế tiếp."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='english_terms')
    course = models.CharField(max_length=20, db_index=True)
    unit_id = models.CharField(max_length=20, db_index=True)
    word_id = models.CharField(max_length=120)
    box = models.PositiveSmallIntegerField(default=1)
    due = models.DateField(default=timezone.localdate)
    correct = models.PositiveIntegerField(default=0)
    wrong = models.PositiveIntegerField(default=0)
    streak = models.PositiveSmallIntegerField(default=0)
    hard = models.BooleanField('Dễ quên', default=False)
    starred = models.BooleanField(default=False)
    learned_at = models.DateTimeField(default=timezone.now)
    last_seen = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'word_id'], name='english_term_once')]
        indexes = [models.Index(fields=['user', 'course', 'due'])]
        verbose_name = 'Tiến độ thuật ngữ'
        verbose_name_plural = 'Tiến độ thuật ngữ'

    def __str__(self):
        return f'{self.user} · {self.word_id}'


class UnitActivity(models.Model):
    """Kết quả một phần của bài: bài tập trọng tâm ngôn ngữ (focus) hoặc bài đọc (reading)."""
    KINDS = [('focus', 'Trọng tâm ngôn ngữ'), ('reading', 'Bài đọc')]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='english_activities')
    course = models.CharField(max_length=20, db_index=True)
    unit_id = models.CharField(max_length=20)
    kind = models.CharField(max_length=10, choices=KINDS)
    attempts = models.PositiveSmallIntegerField(default=0)
    best_correct = models.PositiveSmallIntegerField(default=0)
    last_correct = models.PositiveSmallIntegerField(default=0)
    total = models.PositiveSmallIntegerField(default=0)
    completed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'unit_id', 'kind'], name='english_activity_once')]
        verbose_name = 'Kết quả phần học'
        verbose_name_plural = 'Kết quả phần học'

    def __str__(self):
        return f'{self.user} · {self.unit_id} · {self.kind}'

    @property
    def best_percent(self):
        return round(self.best_correct / self.total * 100) if self.total else 0
