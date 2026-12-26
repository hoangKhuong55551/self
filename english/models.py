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


class CustomWord(models.Model):
    """
    Từ người học tự thêm (gặp trong tài liệu, bài giảng...). Ôn theo cùng lịch Leitner với thuật ngữ có sẵn;
    trong bài ôn tập mã của từ là "my:<pk>".
    """
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='english_custom_words')
    w = models.CharField('Từ / cụm từ', max_length=80)
    pos = models.CharField('Từ loại', max_length=10, blank=True, default='')
    ipa = models.CharField('Phiên âm', max_length=80, blank=True, default='')
    vi = models.CharField('Nghĩa tiếng Việt', max_length=200)
    ex = models.CharField('Câu ví dụ', max_length=300, blank=True, default='',
                          help_text='Nên chứa chính từ này: bài ôn sẽ đục lỗ từ đó ra để bạn điền.')
    ex_vi = models.CharField('Nghĩa câu ví dụ', max_length=300, blank=True, default='')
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
        ordering = ['-learned_at']
        constraints = [models.UniqueConstraint(fields=['user', 'w'], name='english_custom_word_once')]
        indexes = [models.Index(fields=['user', 'due'])]
        verbose_name = 'Từ của tôi'
        verbose_name_plural = 'Từ của tôi'

    def __str__(self):
        return f'{self.user} · {self.w}'

    @property
    def quiz_id(self):
        return f'my:{self.pk}'
