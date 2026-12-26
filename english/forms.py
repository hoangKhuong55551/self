from django import forms

from .models import CustomWord

POS_CHOICES = [('', '—'), ('n', 'n (danh từ)'), ('v', 'v (động từ)'), ('adj', 'adj (tính từ)'), ('adv', 'adv (trạng từ)'),
               ('prep', 'prep (giới từ)'), ('conj', 'conj (liên từ)'), ('phr', 'phr (cụm từ)'), ('idiom', 'idiom (thành ngữ)')]


class CustomWordForm(forms.ModelForm):
    pos = forms.ChoiceField(label='Từ loại', choices=POS_CHOICES, required=False,
                            widget=forms.Select(attrs={'class': 'form-select'}))

    class Meta:
        model = CustomWord
        fields = ['w', 'pos', 'ipa', 'vi', 'ex', 'ex_vi']
        widgets = {
            'w': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'vd: deploy', 'autocapitalize': 'off'}),
            'ipa': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'vd: /dɪˈplɔɪ/ (không bắt buộc)'}),
            'vi': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'vd: triển khai (phần mềm)'}),
            'ex': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'vd: We deploy the app every Friday.'}),
            'ex_vi': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Không bắt buộc'}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user or getattr(self.instance, 'user', None)

    def clean_w(self):
        word = ' '.join(self.cleaned_data['w'].split())
        if not word:
            raise forms.ValidationError('Hãy nhập từ cần học.')
        same = CustomWord.objects.filter(user=self.user, w__iexact=word).exclude(pk=self.instance.pk)
        if self.user is not None and same.exists():
            raise forms.ValidationError('Bạn đã thêm từ này rồi.')
        return word

    def clean_ipa(self):
        ipa = self.cleaned_data['ipa'].strip()
        if ipa and not ipa.startswith('/'):
            ipa = f'/{ipa.strip("/")}/'
        return ipa
