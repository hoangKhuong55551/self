from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from . import services
from .services import SocialError

User = get_user_model()


def _person(request, username):
    """Người được nhắc tới trong URL; 404 nếu không tồn tại hoặc người xem không được thấy."""
    person = get_object_or_404(User.objects.select_related('profile'), username=username, is_active=True)
    if not services.can_view(request.user, person):
        raise Http404
    return person


def _back(request, fallback):
    target = request.POST.get('next', '')
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
        return redirect(target)
    return redirect(fallback)


@login_required
def hub(request):
    """Bạn bè: tìm người, lời mời đang chờ và danh sách bạn."""
    query = request.GET.get('q', '').strip()
    return render(request, 'social/hub.html', {
        'query': query,
        'results': services.search_people(request.user, query) if query else None,
        'incoming': services.incoming_requests(request.user),
        'outgoing': services.outgoing_requests(request.user),
        'friends': services.friends_of(request.user),
        'discoverable': services.is_discoverable(request.user),
    })


@login_required
@require_POST
def friend_action(request, username, action):
    person = _person(request, username)
    name = services.display_name(person)
    try:
        if action == 'add':
            now = services.send_request(request.user, person)
            messages.success(request, f'Bạn và {name} đã là bạn bè.' if now == services.FRIENDS
                             else f'Đã gửi lời mời kết bạn tới {name}.')
        elif action == 'accept':
            services.accept_request(request.user, person)
            messages.success(request, f'Bạn và {name} đã là bạn bè.')
        elif action == 'decline':
            services.decline_request(request.user, person)
            messages.info(request, 'Đã từ chối lời mời.')
        elif action == 'cancel':
            services.cancel_request(request.user, person)
            messages.info(request, 'Đã thu hồi lời mời.')
        elif action == 'remove':
            services.unfriend(request.user, person)
            messages.info(request, f'Đã huỷ kết bạn với {name}.')
        else:
            raise Http404
    except SocialError as error:
        messages.error(request, str(error))
    return _back(request, reverse('social:hub'))


@login_required
def profile(request, username):
    """Hồ sơ của một người. Người lạ chỉ thấy phần giới thiệu; bạn bè thấy thêm hoạt động và huy hiệu."""
    from core.profile import activity_grid, headline_stats, recent_badges
    from core.skills import build_tree

    person = _person(request, username)
    rel = services.relation(request.user, person)
    context = {
        'person': person, 'person_profile': getattr(person, 'profile', None), 'relation': rel,
        'is_open': rel in (services.SELF, services.FRIENDS),
        'friend_count': services.friends_of(person).count(),
    }
    if context['is_open']:
        context.update({
            'stats': headline_stats(person),
            'activity': activity_grid(person, timezone.localdate()),
            'recent_badges': recent_badges(person, limit=6),
            'tree': build_tree(person),
        })
    return render(request, 'social/profile.html', context)


@login_required
def inbox(request):
    conversations = services.conversations_of(request.user)
    talked_to = {c.partner.pk for c in conversations}
    return render(request, 'social/inbox.html', {
        'conversations': conversations,
        'fresh_friends': [f for f in services.friends_of(request.user) if f.pk not in talked_to][:12],
    })


def _thread(request, username):
    """(người kia, cuộc trò chuyện hoặc None, có nhắn tiếp được không). Người lạ chưa từng nhắn: 404."""
    person = get_object_or_404(User.objects.select_related('profile'), username=username)
    if person.pk == request.user.pk:
        raise Http404
    conversation = services.get_conversation(request.user, person)
    can_send = person.is_active and services.are_friends(request.user, person)
    if not can_send and not (conversation and conversation.last_message_at):
        raise Http404
    return person, conversation, can_send


@login_required
def thread(request, username):
    person, conversation, can_send = _thread(request, username)
    rows, has_older = [], False
    if conversation:
        services.mark_read(conversation, request.user)
        latest = list(conversation.messages.order_by('-id')[:services.PAGE_SIZE + 1])
        has_older = len(latest) > services.PAGE_SIZE
        rows = [services.serialize(m, request.user) for m in reversed(latest[:services.PAGE_SIZE])]
    return render(request, 'social/thread.html', {
        'person': person, 'person_profile': getattr(person, 'profile', None), 'can_send': can_send,
        'chat': {
            'messages': rows, 'has_older': has_older,
            'seen': services.last_seen_id(conversation, request.user) if conversation else 0,
            'send_url': reverse('social:thread_send', args=[person.username]),
            'messages_url': reverse('social:thread_messages', args=[person.username]),
            'can_send': can_send, 'max_length': services.MAX_MESSAGE_LENGTH,
            'max_image_bytes': services.MAX_IMAGE_BYTES, 'max_file_bytes': services.MAX_FILE_BYTES,
        },
    })


@login_required
@require_POST
def thread_send(request, username):
    person, _, _ = _thread(request, username)
    wants_json = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    try:
        message = services.send_message(request.user, person, request.POST.get('body', ''),
                                        upload=request.FILES.get('file'))
    except SocialError as error:
        if wants_json:
            return JsonResponse({'ok': False, 'error': str(error)}, status=400)
        messages.error(request, str(error))
        return redirect('social:thread', username=person.username)
    if wants_json:
        return JsonResponse({'ok': True, 'message': services.serialize(message, request.user)})
    return redirect('social:thread', username=person.username)


@login_required
@require_GET
def thread_messages(request, username):
    """?after=<id>: tin mới hơn (trang chat hỏi định kỳ). ?before=<id>: một trang tin cũ hơn."""
    person, conversation, can_send = _thread(request, username)
    if not conversation:
        return JsonResponse({'messages': [], 'seen': 0, 'has_older': False, 'can_send': can_send})

    def number(name):
        try:
            return max(int(request.GET.get(name, '')), 0)
        except ValueError:
            return None

    before, after = number('before'), number('after')
    has_older = False
    if before is not None:
        rows = list(conversation.messages.filter(id__lt=before).order_by('-id')[:services.PAGE_SIZE + 1])
        has_older = len(rows) > services.PAGE_SIZE
        rows = rows[:services.PAGE_SIZE][::-1]
    else:
        services.mark_read(conversation, request.user)
        rows = list(conversation.messages.filter(id__gt=after or 0).order_by('id')[:200])
    return JsonResponse({
        'messages': [services.serialize(m, request.user) for m in rows],
        'seen': services.last_seen_id(conversation, request.user),
        'has_older': has_older, 'can_send': can_send,
    })


@login_required
@require_GET
def attachment(request, message_id):
    """Ảnh / file trong tin nhắn: chỉ hai người trong cuộc trò chuyện tải được."""
    from .models import Message

    message = get_object_or_404(
        Message.objects.filter(Q(conversation__user_low=request.user) | Q(conversation__user_high=request.user)),
        pk=message_id)
    if not message.attachment or not message.attachment.storage.exists(message.attachment.name):
        raise Http404
    if message.is_image:
        response = FileResponse(message.attachment.open('rb'), content_type='image/jpeg')
    else:
        # Luôn tải về dưới dạng file thô: trình duyệt không bao giờ mở HTML/SVG của người khác trên site này
        response = FileResponse(message.attachment.open('rb'), as_attachment=True,
                                filename=message.attachment_name, content_type='application/octet-stream')
    response['Cache-Control'] = 'private, max-age=86400'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@login_required
@require_GET
def counts(request):
    return JsonResponse(services.counts(request.user))
