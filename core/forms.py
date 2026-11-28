from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm

from .models import Event, WeeklyReflection

User = get_user_model()


class HttpsURLField(forms.URLField):
    """URL nhập thiếu scheme sẽ được hiểu là https:// (mặc định của Django 6.0)."""

    def __init__(self, *, assume_scheme='https', **kwargs):
        super().__init__(assume_scheme=assume_scheme, **kwargs)


class RegisterForm(UserCreationForm):
    email = forms.EmailField(required=True, widget=forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'Email'}))
    first_name = forms.CharField(max_length=50, required=True, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Họ và tên đệm'}))
    last_name = forms.CharField(max_length=50, required=True, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Tên'}))

    class Meta:
        model = User
        fields = ['username', 'first_name', 'last_name', 'email']
        widgets = {
            'username': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Tên đăng nhập'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if 'class' not in field.widget.attrs:
                field.widget.attrs['class'] = 'form-control'


class WeeklyReflectionForm(forms.ModelForm):
    class Meta:
        model = WeeklyReflection
        fields = ['mood', 'went_well', 'to_improve', 'next_focus']
        widgets = {
            'mood': forms.RadioSelect(attrs={'class': 'mood-radio'}),
            'went_well': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Điều gì diễn ra tốt tuần này?'}),
            'to_improve': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Điều gì cần cải thiện?'}),
            'next_focus': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': '1-3 việc quan trọng nhất cho tuần sau'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Bỏ lựa chọn rỗng "---------" khỏi nhóm radio cảm xúc
        self.fields['mood'].choices = WeeklyReflection.Mood.choices


class EventForm(forms.ModelForm):
    class Meta:
        model = Event
        fields = ['title', 'kind', 'date', 'start_time', 'end_time', 'location', 'remind_minutes', 'note']
        labels = {
            'title': 'Tên', 'kind': 'Loại', 'date': 'Ngày', 'start_time': 'Bắt đầu', 'end_time': 'Kết thúc',
            'location': 'Địa điểm', 'remind_minutes': 'Nhắc tôi', 'note': 'Ghi chú',
        }
        widgets = {
            'title': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'VD: Họp nhóm đồ án, Sinh nhật Mai'}),
            'kind': forms.Select(attrs={'class': 'form-select'}),
            'date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}, format='%Y-%m-%d'),
            'start_time': forms.TimeInput(attrs={'class': 'form-control', 'type': 'time'}, format='%H:%M'),
            'end_time': forms.TimeInput(attrs={'class': 'form-control', 'type': 'time'}, format='%H:%M'),
            'location': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Tuỳ chọn'}),
            'remind_minutes': forms.Select(attrs={'class': 'form-select'}),
            'note': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Tuỳ chọn'}),
        }
        help_texts = {'start_time': 'Bỏ trống giờ: sự kiện cả ngày.'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['remind_minutes'].choices = [('', 'Không nhắc')] + list(Event.Remind.choices)

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get('start_time'), cleaned.get('end_time')
        if end and not start:
            self.add_error('start_time', 'Có giờ kết thúc thì cần giờ bắt đầu.')
        if start and end and end <= start:
            self.add_error('end_time', 'Giờ kết thúc phải sau giờ bắt đầu.')
        return cleaned
