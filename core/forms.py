from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import PasswordChangeForm, PasswordResetForm, SetPasswordForm, UserCreationForm

from .models import Event, UserProfile, WeeklyReflection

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


AVATAR_MAX_BYTES = 5 * 1024 * 1024
AVATAR_SIDE = 320
COVER_MAX_BYTES = 8 * 1024 * 1024
COVER_SIZE = (1500, 500)


def _process_image(upload, size, max_bytes, name):
    """Kiểm tra đúng là ảnh, xoay theo EXIF, cắt ở giữa cho vừa `size` và lưu JPEG (bỏ hết EXIF)."""
    from io import BytesIO

    from django.core.files.base import ContentFile
    from PIL import Image, ImageOps, UnidentifiedImageError

    if upload.size > max_bytes:
        raise forms.ValidationError(f'Ảnh tối đa {max_bytes // (1024 * 1024)} MB.')
    try:
        image = Image.open(upload)
        image.load()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise forms.ValidationError('File không phải ảnh hợp lệ (JPG, PNG, WebP...).')
    image = ImageOps.exif_transpose(image).convert('RGB')
    image = ImageOps.fit(image, size)
    out = BytesIO()
    image.save(out, 'JPEG', quality=85, optimize=True)
    return ContentFile(out.getvalue(), name=name)


def process_avatar(upload):
    """Ảnh đại diện: cắt vuông ở giữa, thu về 320px."""
    return _process_image(upload, (AVATAR_SIDE, AVATAR_SIDE), AVATAR_MAX_BYTES, 'avatar.jpg')


def process_cover(upload):
    """Ảnh bìa trang cá nhân: cắt ở giữa theo tỉ lệ 3:1, thu về 1500x500."""
    return _process_image(upload, COVER_SIZE, COVER_MAX_BYTES, 'cover.jpg')


class ProfileForm(forms.ModelForm):
    """Hồ sơ: tên, email (trên User) cùng ảnh đại diện và lời giới thiệu (trên UserProfile)."""
    first_name = forms.CharField(label='Họ và tên đệm', max_length=50, required=False,
                                 widget=forms.TextInput(attrs={'class': 'form-control'}))
    last_name = forms.CharField(label='Tên', max_length=50, required=False,
                                widget=forms.TextInput(attrs={'class': 'form-control'}))
    email = forms.EmailField(label='Email', required=False, widget=forms.EmailInput(attrs={'class': 'form-control'}))
    avatar = forms.FileField(label='Ảnh đại diện', required=False,
                             widget=forms.FileInput(attrs={'class': 'form-control', 'accept': 'image/*'}))
    remove_avatar = forms.BooleanField(label='Gỡ ảnh đại diện hiện tại', required=False,
                                       widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}))

    class Meta:
        model = UserProfile
        fields = ['bio', 'is_discoverable']
        labels = {'bio': 'Giới thiệu ngắn', 'is_discoverable': 'Cho phép người khác tìm thấy tôi và gửi lời mời kết bạn'}
        widgets = {
            'bio': forms.TextInput(attrs={
                'class': 'form-control', 'maxlength': 160, 'placeholder': 'VD: Sinh viên năm 3, đang học Django'}),
            'is_discoverable': forms.CheckboxInput(attrs={'class': 'form-check-input', 'role': 'switch'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        user = self.instance.user
        for name in ('first_name', 'last_name', 'email'):
            self.fields[name].initial = getattr(user, name)

    def clean_avatar(self):
        upload = self.cleaned_data.get('avatar')
        return process_avatar(upload) if upload else None

    def save(self, commit=True):
        profile = super().save(commit=False)
        user = profile.user
        for name in ('first_name', 'last_name', 'email'):
            setattr(user, name, self.cleaned_data[name])
        user.save(update_fields=['first_name', 'last_name', 'email'])
        new_avatar = self.cleaned_data.get('avatar')
        if (new_avatar or self.cleaned_data.get('remove_avatar')) and profile.avatar:
            profile.avatar.delete(save=False)
        if new_avatar:
            profile.avatar.save(f'u{user.pk}.jpg', new_avatar, save=False)
        profile.save(update_fields=['bio', 'is_discoverable', 'avatar'])
        return profile


class NotificationForm(forms.ModelForm):
    class Meta:
        model = UserProfile
        fields = ['notify_digest', 'digest_hour', 'notify_weekly']
        labels = {
            'notify_digest': 'Tóm tắt buổi sáng', 'digest_hour': 'Giờ gửi tóm tắt',
            'notify_weekly': 'Nhắc tổng kết tuần (tối Chủ nhật)',
        }
        widgets = {
            'notify_digest': forms.CheckboxInput(attrs={'class': 'form-check-input', 'role': 'switch'}),
            'notify_weekly': forms.CheckboxInput(attrs={'class': 'form-check-input', 'role': 'switch'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['digest_hour'] = forms.TypedChoiceField(
            label='Giờ gửi tóm tắt', coerce=int, choices=[(h, f'{h:02d}:00') for h in range(5, 13)],
            widget=forms.Select(attrs={'class': 'form-select'}))
        # Chưa chọn giờ riêng: hiện giờ mặc định của hệ thống thay vì dòng đầu danh sách
        self.initial['digest_hour'] = self.instance.effective_digest_hour


class StyledPasswordChangeForm(PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-control'
        # Form nằm giữa trang cài đặt: không tự nhảy con trỏ (và cuộn trang) xuống ô mật khẩu
        self.fields['old_password'].widget.attrs.pop('autofocus', None)


# ─── Quên mật khẩu, xoá tài khoản ───

class StyledPasswordResetForm(PasswordResetForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['email'].label = 'Email đã đăng ký'
        self.fields['email'].widget.attrs.update({'class': 'form-control', 'placeholder': 'ban@example.com', 'autofocus': True})


class StyledSetPasswordForm(SetPasswordForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-control'


class DeleteAccountForm(forms.Form):
    """Xác nhận xoá tài khoản: gõ lại tên đăng nhập và mật khẩu hiện tại."""
    username = forms.CharField(label='Gõ lại tên đăng nhập của bạn', widget=forms.TextInput(
        attrs={'class': 'form-control', 'autocomplete': 'off', 'autocapitalize': 'none', 'spellcheck': 'false'}))
    password = forms.CharField(label='Mật khẩu hiện tại', strip=False, widget=forms.PasswordInput(
        attrs={'class': 'form-control', 'autocomplete': 'current-password'}))

    def __init__(self, user, *args, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_username(self):
        username = self.cleaned_data['username'].strip()
        if username != self.user.get_username():
            raise forms.ValidationError('Tên đăng nhập không khớp.')
        return username

    def clean_password(self):
        password = self.cleaned_data['password']
        if not self.user.check_password(password):
            raise forms.ValidationError('Mật khẩu không đúng.')
        return password
