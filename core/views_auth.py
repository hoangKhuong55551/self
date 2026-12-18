"""Quên mật khẩu (đặt lại qua email) và tự xoá tài khoản."""
import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse_lazy

from social.limits import allow

from .forms import DeleteAccountForm, StyledPasswordResetForm, StyledSetPasswordForm

logger = logging.getLogger(__name__)

RESET_PER_IP = (5, 3600)        # số lần một địa chỉ IP được yêu cầu đặt lại mật khẩu mỗi giờ
RESET_PER_EMAIL = (3, 3600)     # số email đặt lại gửi tới cùng một địa chỉ mỗi giờ
DELETE_ATTEMPTS = (5, 900)      # số lần gõ sai khi xác nhận xoá tài khoản trong 15 phút


def _client_ip(request):
    from axes.helpers import get_client_ip_address
    return get_client_ip_address(request) or 'unknown'


class ResetEnabledMixin:
    """Chưa cấu hình gửi email thì cả luồng đặt lại mật khẩu coi như không tồn tại."""

    def dispatch(self, request, *args, **kwargs):
        if not settings.PASSWORD_RESET_ENABLED:
            raise Http404('Chưa bật đặt lại mật khẩu qua email')
        return super().dispatch(request, *args, **kwargs)


class PasswordResetRequestView(ResetEnabledMixin, auth_views.PasswordResetView):
    form_class = StyledPasswordResetForm
    template_name = 'registration/password_reset_form.html'
    email_template_name = 'registration/password_reset_email.txt'
    subject_template_name = 'registration/password_reset_subject.txt'
    success_url = reverse_lazy('password_reset_done')

    def form_valid(self, form):
        if not allow(f'pwreset-ip:{_client_ip(self.request)}', *RESET_PER_IP):
            form.add_error(None, 'Bạn yêu cầu nhiều lần quá. Chờ khoảng một giờ rồi thử lại.')
            return self.form_invalid(form)
        email = form.cleaned_data['email'].strip().lower()
        if not allow(f'pwreset-mail:{email}', *RESET_PER_EMAIL):
            # Không báo gì khác thường: người lạ không dò được email nào có tài khoản, và hộp thư của
            # chủ tài khoản không bị dội thư
            return redirect(self.get_success_url())
        return super().form_valid(form)


class PasswordResetDoneView(ResetEnabledMixin, auth_views.PasswordResetDoneView):
    template_name = 'registration/password_reset_done.html'


class PasswordResetConfirmView(ResetEnabledMixin, auth_views.PasswordResetConfirmView):
    form_class = StyledSetPasswordForm
    template_name = 'registration/password_reset_confirm.html'
    success_url = reverse_lazy('password_reset_complete')

    def form_valid(self, form):
        response = super().form_valid(form)
        # Vừa chứng minh mình là chủ tài khoản: gỡ luôn khoá đăng nhập do gõ sai mật khẩu cũ nhiều lần
        try:
            from axes.utils import reset
            reset(username=form.user.get_username())
        except Exception:
            logger.exception('Không gỡ được khoá đăng nhập sau khi đặt lại mật khẩu')
        return response


class PasswordResetCompleteView(ResetEnabledMixin, auth_views.PasswordResetCompleteView):
    template_name = 'registration/password_reset_complete.html'


@login_required
def account_delete(request):
    """Trang xác nhận xoá tài khoản. Tài khoản quản trị phải xoá ở trang admin để không lỡ tay mất quyền quản trị."""
    from .account import delete_account

    user = request.user
    blocked = user.is_superuser
    form = DeleteAccountForm(user, request.POST or None)

    if request.method == 'POST' and not blocked:
        if not allow(f'account-delete:{user.pk}', *DELETE_ATTEMPTS):
            form.add_error(None, 'Bạn thử quá nhiều lần. Chờ 15 phút rồi thử lại.')
        elif form.is_valid():
            username = user.get_username()
            delete_account(user)
            logout(request)
            messages.success(request, f'Tài khoản {username} và toàn bộ dữ liệu đã được xoá. Tạm biệt bạn!')
            return redirect('login')

    return render(request, 'core/account_delete.html', {'form': form, 'blocked': blocked})
