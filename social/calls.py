"""
Gọi thoại / gọi video giữa hai người bạn bằng WebRTC. Máy chủ không có WebSocket nên hai trình duyệt
trao đổi offer / answer qua các lần hỏi định kỳ; mỗi bên gom xong địa chỉ mạng (ICE) rồi mới gửi, nên
chỉ cần đúng hai gói tin để nối máy. Lời mời luôn có sẵn đường hình nên bật camera hay chia sẻ màn
hình giữa cuộc gọi không cần thương lượng lại (xem static/js/chat.js).
"""
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from . import limits, services
from .models import Call, Conversation, Message
from .services import SocialError

RING_SECONDS = 45
MAX_CALL_HOURS = 4
MAX_SDP_LENGTH = 60000   # có cả đường hình và kênh dữ liệu nên dài hơn cuộc gọi chỉ có tiếng


def _log(call, text):
    """Ghi một dòng vào cuộc trò chuyện để cả hai thấy lịch sử cuộc gọi."""
    message = Message.objects.create(conversation=call.conversation, sender=call.caller, body=text)
    Conversation.objects.filter(pk=call.conversation_id).update(last_message_at=message.created_at)


def _finish(call, status):
    """Đóng cuộc gọi đúng một lần (hai bên có thể bấm kết thúc cùng lúc)."""
    now = timezone.now()
    with transaction.atomic():
        changed = Call.objects.filter(pk=call.pk, status__in=[Call.Status.RINGING, Call.Status.ACTIVE]) \
            .update(status=status, ended_at=now)
        if not changed:
            call.refresh_from_db()
            return call
        call.status, call.ended_at = status, now
        video = call.kind == Call.Kind.VIDEO
        icon, name = ('📹', 'video') if video else ('📞', 'thoại')
        if status == Call.Status.ENDED and call.answered_at:
            seconds = int((now - call.answered_at).total_seconds())
            _log(call, f'{icon} Cuộc gọi {name} · {seconds // 60} phút {seconds % 60:02d} giây')
        elif status == Call.Status.DECLINED:
            _log(call, f'{icon} Cuộc gọi {name} bị từ chối' if video else '📞 Cuộc gọi bị từ chối')
        else:
            _log(call, f'{icon} Cuộc gọi {name} nhỡ' if video else '📞 Cuộc gọi nhỡ')
    return call


def expire(call):
    """Đổ chuông quá lâu thành gọi nhỡ; cuộc gọi treo quá lâu (đóng tab giữa chừng) thì đóng lại."""
    now = timezone.now()
    if call.status == Call.Status.RINGING and now - call.created_at > timedelta(seconds=RING_SECONDS):
        return _finish(call, Call.Status.MISSED)
    if call.status == Call.Status.ACTIVE and now - call.created_at > timedelta(hours=MAX_CALL_HOURS):
        return _finish(call, Call.Status.ENDED)
    return call


def _check_sdp(sdp):
    sdp = sdp or ''
    if not sdp.startswith('v=0') or len(sdp) > MAX_SDP_LENGTH:
        raise SocialError('Dữ liệu cuộc gọi không hợp lệ.')
    return sdp


def start(caller, callee, offer, kind=''):
    offer = _check_sdp(offer)
    kind = kind if kind in Call.Kind.values else Call.Kind.VOICE
    if not services.are_friends(caller, callee):
        raise SocialError('Chỉ gọi được cho bạn bè.')
    limits.check(caller, 'call', 'Bạn gọi nhiều quá, chờ vài phút rồi gọi lại.')
    busy = Call.objects.filter(Q(caller__in=[caller, callee]) | Q(callee__in=[caller, callee]),
                               status__in=[Call.Status.RINGING, Call.Status.ACTIVE])
    for other in busy:
        if expire(other).is_open:
            if caller.pk in (other.caller_id, other.callee_id):
                raise SocialError('Bạn đang có một cuộc gọi khác.')
            raise SocialError(f'{services.display_name(callee)} đang bận cuộc gọi khác.')
    conversation = services.get_conversation(caller, callee, create=True)
    call = Call.objects.create(conversation=conversation, caller=caller, callee=callee, offer=offer, kind=kind)
    icon = '📹' if kind == Call.Kind.VIDEO else '📞'
    services.notify(callee, f'{icon} {services.display_name(caller)} đang gọi', 'Mở Life OS để trả lời.',
                    reverse('social:thread', args=[caller.username]), tag=f'call-{caller.pk}')
    return call


def get(user, call_id):
    call = Call.objects.filter(Q(caller=user) | Q(callee=user), pk=call_id).first()
    return expire(call) if call else None


def answer(user, call, sdp):
    sdp = _check_sdp(sdp)
    if call.callee_id != user.pk:
        raise SocialError('Bạn không trả lời được cuộc gọi này.')
    changed = Call.objects.filter(pk=call.pk, status=Call.Status.RINGING).update(
        status=Call.Status.ACTIVE, answer=sdp, answered_at=timezone.now())
    if not changed:
        raise SocialError('Cuộc gọi đã kết thúc.')
    call.refresh_from_db()
    return call


def end(user, call):
    """Người gọi huỷ khi đang đổ chuông: gọi nhỡ. Người nhận bấm từ chối: bị từ chối. Đang gọi: kết thúc."""
    if call.status == Call.Status.RINGING:
        return _finish(call, Call.Status.MISSED if call.caller_id == user.pk else Call.Status.DECLINED)
    return _finish(call, Call.Status.ENDED)


def incoming(user):
    """Cuộc gọi đang đổ chuông tới `user`, hoặc None."""
    call = (Call.objects.filter(callee=user, status=Call.Status.RINGING)
            .select_related('caller').order_by('-id').first())
    if call and expire(call).status == Call.Status.RINGING:
        return call
    return None


def serialize(call, user):
    mine = call.caller_id == user.pk
    return {
        'id': call.pk, 'status': call.status, 'outgoing': mine, 'kind': call.kind,
        'offer': '' if mine else call.offer,
        'answer': call.answer if mine else '',
    }
