from django import forms

from finance.models import SavingGoal
from library.models import MediaItem

from .models import AutomationRule

T = AutomationRule.Trigger
A = AutomationRule.Action


class RuleForm(forms.ModelForm):
    """Một form cho mọi loại luật: ô nào không dùng cho cặp điều kiện/hành động đang chọn thì bị bỏ qua."""

    media_type = forms.ChoiceField(
        label='Loại', required=False,
        choices=[('', 'Bất kỳ loại nào')] + list(MediaItem.MediaType.choices),
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    class Meta:
        model = AutomationRule
        fields = ['trigger', 'threshold', 'media_type', 'action', 'percent', 'saving_goal', 'text', 'days', 'xp',
                  'name']
        labels = {
            'trigger': 'Nếu', 'threshold': 'Ngưỡng', 'action': 'Thì', 'percent': 'Trích bao nhiêu %',
            'saving_goal': 'Vào quỹ', 'text': 'Nội dung', 'days': 'Hạn sau (ngày)', 'xp': 'Số XP',
            'name': 'Tên luật (tuỳ chọn)',
        }
        widgets = {
            'trigger': forms.Select(attrs={'class': 'form-select'}),
            'threshold': forms.NumberInput(attrs={'class': 'form-control', 'min': 0, 'step': 1, 'placeholder': 'VD: 500000'}),
            'action': forms.Select(attrs={'class': 'form-select'}),
            'percent': forms.NumberInput(attrs={'class': 'form-control', 'min': 1, 'max': 100}),
            'saving_goal': forms.Select(attrs={'class': 'form-select'}),
            'text': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'VD: Viết tóm tắt {ten}'}),
            'days': forms.NumberInput(attrs={'class': 'form-control', 'min': 0, 'max': 365}),
            'xp': forms.NumberInput(attrs={'class': 'form-control', 'min': 1, 'max': AutomationRule.MAX_XP}),
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Để trống: app tự đặt theo nội dung luật'}),
        }
        help_texts = {
            'threshold': 'Thu/chi: số tiền tối thiểu (đ). Chuỗi thói quen: số ngày liên tiếp.',
            'text': 'Tên task, tiêu đề ghi chú hoặc lời thông báo. Gõ {ten} để chèn tên của thứ vừa kích hoạt luật.',
        }

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)
        self.fields['saving_goal'].queryset = SavingGoal.objects.filter(user=self.user, is_completed=False)
        self.fields['saving_goal'].empty_label = '— Chọn quỹ —'
        for name in ('threshold', 'percent', 'saving_goal', 'text', 'days', 'xp', 'name'):
            self.fields[name].required = False

    def clean(self):
        cleaned = super().clean()
        trigger, action = cleaned.get('trigger'), cleaned.get('action')
        threshold = cleaned.get('threshold')

        if trigger == T.EXPENSE and not threshold:
            self.add_error('threshold', 'Nhập số tiền: khoản chi từ bao nhiêu thì luật chạy.')
        if trigger == T.STREAK:
            if not threshold or threshold < 2 or threshold != int(threshold):
                self.add_error('threshold', 'Nhập số ngày liên tiếp (số nguyên, từ 2 trở lên).')
        if trigger not in (T.INCOME, T.EXPENSE, T.STREAK):
            cleaned['threshold'] = None
        if trigger != T.MEDIA_DONE:
            cleaned['media_type'] = ''

        if action == A.SAVE:
            if trigger != T.INCOME:
                self.add_error('action', 'Trích % vào quỹ chỉ dùng được với điều kiện "Nhận một khoản thu".')
            if not cleaned.get('percent'):
                self.add_error('percent', 'Nhập số % muốn trích (1–100).')
            if not cleaned.get('saving_goal'):
                self.add_error('saving_goal', 'Chọn quỹ tiết kiệm nhận tiền.')
        else:
            cleaned['percent'], cleaned['saving_goal'] = 0, None
        if action in (A.TASK, A.NOTE, A.NOTIFY) and not (cleaned.get('text') or '').strip():
            self.add_error('text', 'Nhập nội dung cho hành động này.')
        if action == A.XP and not cleaned.get('xp'):
            self.add_error('xp', f'Nhập số XP (1–{AutomationRule.MAX_XP}).')
        cleaned['days'] = cleaned.get('days') or 0 if action == A.TASK else 0
        cleaned['xp'] = cleaned.get('xp') or 10
        cleaned['percent'] = cleaned.get('percent') or 0
        return cleaned
