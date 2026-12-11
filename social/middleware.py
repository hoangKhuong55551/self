"""
Chốt chặn chung cho mọi yêu cầu ghi (POST) vào mạng xã hội:
- thân yêu cầu lớn bất thường bị từ chối trước khi Django đọc file tải lên;
- tài khoản đang bị khoá tạm (social/moderation.py) không đăng, bình luận, nhắn tin, kết bạn được.
"""
from django.contrib import messages
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect
from django.urls import Resolver404, resolve, reverse
from django.utils.http import url_has_allowed_host_and_scheme

from . import moderation, posts, services

# Một bài tối đa MAX_POST_IMAGES ảnh, mỗi ảnh tối đa MAX_IMAGE_BYTES; cộng thêm phần chữ và phần bao của form
MAX_BODY_BYTES = posts.MAX_POST_IMAGES * services.MAX_IMAGE_BYTES + 2 * 1024 * 1024
# Người bị khoá vẫn được tự bảo vệ mình và rút lui: chặn, báo cáo, huỷ kết bạn, rời nhóm, kết thúc cuộc gọi...
ALWAYS_ALLOWED = {'report', 'alerts_read'}
ALLOWED_ACTIONS = {
    'friend_action': {'block', 'unblock', 'remove', 'cancel', 'decline', 'unlike', 'unfollow', 'mute', 'unmute'},
    'group_action': {'leave'},
    'community_action': {'leave'},
    'challenge_action': {'decline', 'leave'},
    'call_action': {'end'},
    'post_action': {'hide', 'comments'},
}


class SocialGuardMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response
        self.prefix = None

    def __call__(self, request):
        if request.method == 'POST':
            if self.prefix is None:
                self.prefix = reverse('social:hub')
            if request.path.startswith(self.prefix):
                blocked = self._guard(request)
                if blocked is not None:
                    return blocked
        return self.get_response(request)

    def _guard(self, request):
        wants_json = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
        try:
            length = int(request.META.get('CONTENT_LENGTH') or 0)
        except ValueError:
            length = 0
        if length > MAX_BODY_BYTES:
            text = 'Dữ liệu gửi lên lớn quá. Hãy gửi ít ảnh hơn hoặc ảnh nhỏ hơn.'
            if wants_json:
                return JsonResponse({'ok': False, 'error': text}, status=413)
            return HttpResponse(text, status=413, content_type='text/plain; charset=utf-8')
        if not request.user.is_authenticated:
            return None
        try:
            match = resolve(request.path)
        except Resolver404:
            return None
        if match.url_name in ALWAYS_ALLOWED or match.kwargs.get('action') in ALLOWED_ACTIONS.get(match.url_name, ()):
            return None
        suspension = moderation.suspension_of(request.user)
        if suspension is None:
            return None
        text = (f'Tài khoản của bạn đang bị tạm khoá trên mạng xã hội tới '
                f'{suspension.until.astimezone().strftime("%H:%M %d/%m/%Y")}.')
        if suspension.reason:
            text += f' Lý do: {suspension.reason}'
        if wants_json:
            return JsonResponse({'ok': False, 'error': text}, status=403)
        messages.error(request, text)
        back = request.META.get('HTTP_REFERER', '')
        if not url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}):
            back = reverse('social:feed')
        return redirect(back)
