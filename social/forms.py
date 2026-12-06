from django import forms
from django.utils import timezone

from core.models import UserProfile

from . import privacy


class SocialProfileForm(forms.ModelForm):
    """Hồ sơ mở rộng và quyền riêng tư của từng mục (trường `vis_<mục>`), liên kết mạng xã hội (`link_<khoá>`)."""

    class Meta:
        model = UserProfile
        fields = ['about', 'location', 'school', 'interests', 'birth_date', 'portfolio_url']
        labels = {
            'about': 'Tiểu sử', 'location': 'Nơi sinh sống', 'school': 'Trường học', 'interests': 'Sở thích',
            'birth_date': 'Ngày sinh', 'portfolio_url': 'Portfolio',
        }
        widgets = {
            'about': forms.Textarea(attrs={'class': 'form-control', 'rows': 4, 'maxlength': 1000,
                                           'placeholder': 'Vài dòng về bạn: đang học gì, làm gì, thích gì...'}),
            'location': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'VD: Đà Nẵng'}),
            'school': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'VD: Đại học Kiến trúc Đà Nẵng'}),
            'interests': forms.TextInput(attrs={'class': 'form-control',
                                                'placeholder': 'Cách nhau bằng dấu phẩy. VD: lập trình, bóng đá, đọc sách'}),
            'birth_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}, format='%Y-%m-%d'),
            'portfolio_url': forms.URLInput(attrs={'class': 'form-control', 'placeholder': 'https://...'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        profile = self.instance
        self.fields['portfolio_url'].assume_scheme = 'https'
        for key, (label, _icon, domains) in privacy.LINKS.items():
            self.fields[f'link_{key}'] = forms.CharField(
                label=label, required=False, max_length=300, initial=(profile.links or {}).get(key, ''),
                widget=forms.TextInput(attrs={'class': 'form-control', 'inputmode': 'url',
                                              'placeholder': f'https://{domains[0]}/...' if domains else 'https://...'}))
        for section, (label, _default) in privacy.SECTIONS.items():
            self.fields[f'vis_{section}'] = forms.ChoiceField(
                label=f'Ai xem được: {label}', choices=privacy.LEVELS, initial=privacy.level(profile, section),
                widget=forms.Select(attrs={'class': 'form-select form-select-sm'}))

    def clean_about(self):
        return self.cleaned_data['about'].replace('\r\n', '\n').strip()

    def clean_interests(self):
        return ', '.join(privacy.split_interests(self.cleaned_data['interests']))

    def clean_birth_date(self):
        value = self.cleaned_data['birth_date']
        if value and not 1900 <= value.year <= timezone.localdate().year:
            raise forms.ValidationError('Ngày sinh không hợp lệ.')
        if value and value > timezone.localdate():
            raise forms.ValidationError('Ngày sinh không thể ở tương lai.')
        return value

    def clean(self):
        data = super().clean()
        for key in privacy.LINKS:
            try:
                data[f'link_{key}'] = privacy.clean_link(key, data.get(f'link_{key}', ''))
            except ValueError as error:
                self.add_error(f'link_{key}', str(error))
        return data

    def save(self, commit=True):
        profile = super().save(commit=False)
        data = self.cleaned_data
        profile.links = {key: data[f'link_{key}'] for key in privacy.LINKS if data.get(f'link_{key}')}
        profile.privacy = {section: data[f'vis_{section}'] for section in privacy.SECTIONS}
        profile.save(update_fields=[*self.Meta.fields, 'links', 'privacy'])
        return profile

    # Nhóm trường cho template: (trường nội dung, ô chọn quyền riêng tư)
    def rows(self):
        pairs = [('about', 'about'), ('location', 'location'), ('school', 'school'),
                 ('interests', 'interests'), ('birth_date', 'birthday')]
        return [(self[name], self[f'vis_{section}']) for name, section in pairs]

    def link_fields(self):
        return [(self[f'link_{key}'], icon) for key, (_label, icon, _d) in privacy.LINKS.items()]
