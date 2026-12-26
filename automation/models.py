from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from core.templatetags.core_tags import currency_vn


class Dismissal(models.Model):
    """Gợi ý tự động mà người dùng đã bấm "bỏ qua" (theo khoá), để không hiện lại."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='dismissals')
    key = models.CharField(max_length=150)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'key'], name='unique_dismissal')]

    def __str__(self):
        return f'{self.user} ✕ {self.key}'


class DailyQuest(models.Model):
    """Một nhiệm vụ hằng ngày, sinh tự động từ dữ liệu của người dùng (automation/quests.py)."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='daily_quests')
    date = models.DateField()
    code = models.CharField(max_length=30)
    title = models.CharField(max_length=200)
    icon = models.CharField(max_length=40, default='bi-star')
    url = models.CharField(max_length=200, blank=True, default='')
    target = models.PositiveIntegerField(default=1)
    params = models.JSONField(default=dict, blank=True)
    reward = models.PositiveSmallIntegerField(default=15)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['date', 'pk']
        constraints = [models.UniqueConstraint(fields=['user', 'date', 'code'], name='unique_daily_quest')]

    def __str__(self):
        return f'{self.date} · {self.title}'


class AutomationRule(models.Model):
    """Luật "Nếu… thì…" do người dùng tự đặt. Chạy trong automation/engine.py."""

    class Trigger(models.TextChoices):
        INCOME = 'income_received', 'Nhận một khoản thu'
        EXPENSE = 'expense_over', 'Chi một khoản lớn'
        TASK_DONE = 'task_done', 'Hoàn thành một task'
        MEDIA_DONE = 'media_done', 'Đọc / xem / chơi xong một mục trong Thư viện'
        POMODORO = 'pomodoro_done', 'Xong một phiên Pomodoro'
        WORKOUT = 'workout_logged', 'Ghi một buổi vận động'
        STREAK = 'habit_streak', 'Một thói quen đạt chuỗi ngày'
        ENGLISH = 'english_study', 'Học tiếng Anh trong ngày (lần đầu mỗi ngày)'

    class Action(models.TextChoices):
        SAVE = 'save_percent', 'Trích % vào quỹ tiết kiệm'
        TASK = 'create_task', 'Tạo một task'
        NOTE = 'create_note', 'Tạo một ghi chú'
        XP = 'award_xp', 'Thưởng XP'
        NOTIFY = 'notify', 'Gửi thông báo đẩy'

    MONEY_TRIGGERS = (Trigger.INCOME, Trigger.EXPENSE)
    MAX_XP = 30

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='automation_rules')
    name = models.CharField(max_length=120, blank=True, default='')
    trigger = models.CharField(max_length=20, choices=Trigger.choices)
    # Ngưỡng của điều kiện: số tiền tối thiểu (thu/chi) hoặc số ngày chuỗi (thói quen)
    threshold = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True,
                                    validators=[MinValueValidator(Decimal('0'))])
    media_type = models.CharField(max_length=10, blank=True, default='')

    action = models.CharField(max_length=20, choices=Action.choices)
    percent = models.PositiveSmallIntegerField(default=0, validators=[MaxValueValidator(100)])
    saving_goal = models.ForeignKey('finance.SavingGoal', on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='automation_rules')
    # Tên task / tiêu đề ghi chú / nội dung thông báo. "{ten}" = tên của thứ vừa kích hoạt luật.
    text = models.CharField(max_length=200, blank=True, default='')
    days = models.PositiveSmallIntegerField(default=0, help_text='Hạn của task: sau bao nhiêu ngày')
    xp = models.PositiveSmallIntegerField(default=10, validators=[MaxValueValidator(MAX_XP)])

    is_active = models.BooleanField(default=True)
    run_count = models.PositiveIntegerField(default=0)
    last_run_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-is_active', '-created_at']

    def __str__(self):
        return self.name or self.sentence

    @property
    def when_text(self):
        t = self.Trigger
        if self.trigger == t.INCOME:
            return 'nhận khoản thu' + (f' từ {currency_vn(self.threshold)} đ' if self.threshold else '')
        if self.trigger == t.EXPENSE:
            return f'chi một khoản từ {currency_vn(self.threshold or 0)} đ'
        if self.trigger == t.MEDIA_DONE:
            from library.models import MediaItem
            label = dict(MediaItem.MediaType.choices).get(self.media_type)
            return f'xong một mục {label}' if label else 'đọc / xem / chơi xong một mục Thư viện'
        if self.trigger == t.STREAK:
            return f'một thói quen đạt chuỗi {int(self.threshold or 0)} ngày'
        return {
            t.TASK_DONE: 'hoàn thành một task', t.POMODORO: 'xong một phiên Pomodoro',
            t.WORKOUT: 'ghi một buổi vận động', t.ENGLISH: 'học tiếng Anh lần đầu trong ngày',
        }.get(self.trigger, self.get_trigger_display())

    @property
    def then_text(self):
        a = self.Action
        if self.action == a.SAVE:
            goal = self.saving_goal.name if self.saving_goal_id and self.saving_goal else '(quỹ đã xoá)'
            return f'trích {self.percent}% vào quỹ "{goal}"'
        if self.action == a.TASK:
            due = 'hạn hôm đó' if not self.days else f'hạn sau {self.days} ngày'
            return f'tạo task "{self.text}" ({due})'
        if self.action == a.NOTE:
            return f'tạo ghi chú "{self.text}"'
        if self.action == a.XP:
            return f'thưởng {self.xp} XP'
        return f'gửi thông báo "{self.text}"'

    @property
    def sentence(self):
        return f'Khi {self.when_text} → {self.then_text}'


class RuleRun(models.Model):
    """Nhật ký: luật nào đã chạy cho sự kiện nào. Khoá duy nhất để một sự kiện không kích hoạt hai lần."""
    rule = models.ForeignKey(AutomationRule, on_delete=models.CASCADE, related_name='runs')
    key = models.CharField(max_length=80)
    message = models.CharField(max_length=300, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [models.UniqueConstraint(fields=['rule', 'key'], name='unique_rule_run')]

    def __str__(self):
        return f'{self.rule_id} · {self.key}'
