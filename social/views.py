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

from . import calls, posts, privacy, services
from .models import Post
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
        'suggestions': services.suggestions(request.user),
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
    person_profile = getattr(person, 'profile', None)
    info = privacy.visible_info(person, rel)
    can_saved = privacy.can_see(person_profile, 'saved', rel)
    tab = request.GET.get('tab', 'posts')
    if tab not in ('posts', 'about', 'saved') or (tab == 'saved' and not can_saved):
        tab = 'posts'
    context = {
        'person': person, 'person_profile': person_profile, 'relation': rel, 'tab': tab,
        'info': info, 'can_saved': can_saved,
        'age': services.age_of(info['birth_date']) if info.get('birth_date') else None,
        'is_open': privacy.can_see(person_profile, 'activity', rel),
        'friend_count': services.friends_of(person).count(),
    }
    if tab == 'about' and context['is_open']:
        context.update({
            'stats': headline_stats(person),
            'activity': activity_grid(person, timezone.localdate()),
            'recent_badges': recent_badges(person, limit=6),
            'tree': build_tree(person),
        })
    if tab in ('posts', 'saved'):
        load = posts.posts_of if tab == 'posts' else posts.saved_of
        context['posts'], context['more'] = load(person, request.user, _before(request))
        context['visibilities'] = Post.Visibility.choices
        context['reactions'] = posts.REACTIONS
    return render(request, 'social/profile.html', context)


def _before(request):
    try:
        return max(int(request.GET.get('before', '')), 1)
    except ValueError:
        return None


def _wants_fragment(request):
    return request.headers.get('X-Requested-With') == 'XMLHttpRequest'


def _post_card(request, post, with_comments=False, status=200):
    """Một thẻ bài viết đã cập nhật: JS thay thẻ cũ bằng thẻ này sau mỗi thao tác."""
    post = posts.decorate([posts.base_queryset().get(pk=post.pk)], request.user, with_comments=with_comments)[0]
    back = request.POST.get('next', '')
    if not url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}):
        back = reverse('social:feed')
    return render(request, 'social/partials/post.html', {
        'post': post, 'visibilities': Post.Visibility.choices, 'reactions': posts.REACTIONS, 'back': back,
    }, status=status)


@login_required
def feed(request):
    """Bảng tin: bài của mình, của bạn bè và bài công khai. POST: đăng bài mới."""
    if request.method == 'POST':
        try:
            posts.create_post(request.user, request.POST.get('body', ''), request.POST.get('visibility', ''),
                              upload=request.FILES.get('image'))
            messages.success(request, 'Đã đăng bài.')
        except SocialError as error:
            messages.error(request, str(error))
        return redirect('social:feed')
    rows, more = posts.feed(request.user, _before(request))
    return render(request, 'social/feed.html', {
        'posts': rows, 'more': more, 'visibilities': Post.Visibility.choices, 'reactions': posts.REACTIONS,
        'suggestions': services.suggestions(request.user, limit=4),
        'max_length': posts.MAX_POST_LENGTH,
    })


@login_required
def saved(request):
    rows, more = posts.saved_of(request.user, request.user, _before(request))
    return render(request, 'social/saved.html', {
        'posts': rows, 'more': more, 'visibilities': Post.Visibility.choices, 'reactions': posts.REACTIONS,
        'saved_level': dict(privacy.LEVELS)[privacy.level(request.user.profile, 'saved')],
    })


@login_required
def post_detail(request, post_id):
    post = posts.get_visible(request.user, post_id)
    if post is None:
        raise Http404
    post = posts.decorate([post], request.user, with_comments=True)[0]
    return render(request, 'social/post_detail.html', {
        'post': post, 'visibilities': Post.Visibility.choices, 'reactions': posts.REACTIONS,
    })


@login_required
@require_POST
def post_action(request, post_id, action):
    """react | comment | save | share | delete | comments (mở phần bình luận). Trả về thẻ bài viết mới."""
    post = posts.get_visible(request.user, post_id)
    if post is None:
        raise Http404
    fragment = _wants_fragment(request)
    open_comments = action in ('comment', 'comments') or request.POST.get('open') == '1'
    fallback = reverse('social:post', args=[post.pk])
    try:
        if action == 'react':
            posts.react(request.user, post, request.POST.get('kind', ''))
        elif action == 'comment':
            posts.add_comment(request.user, post, request.POST.get('body', ''))
        elif action == 'save':
            now_saved = posts.toggle_save(request.user, post)
            if not fragment:
                messages.success(request, 'Đã lưu bài viết.' if now_saved else 'Đã bỏ lưu bài viết.')
        elif action == 'share':
            posts.share_post(request.user, post, request.POST.get('body', ''), request.POST.get('visibility', ''))
            messages.success(request, 'Đã chia sẻ lên trang của bạn.')
            return _back(request, reverse('social:feed'))
        elif action == 'delete':
            posts.delete_post(request.user, post)
            messages.info(request, 'Đã xoá bài viết.')
            target = request.POST.get('next', '')
            # Đang đứng ở chính trang của bài vừa xoá thì về bảng tin
            return redirect('social:feed') if fallback in target else _back(request, reverse('social:feed'))
        elif action != 'comments':
            raise Http404
    except SocialError as error:
        if fragment:
            return JsonResponse({'error': str(error)}, status=400)
        messages.error(request, str(error))
    if fragment:
        return _post_card(request, post, with_comments=open_comments)
    return _back(request, fallback)


@login_required
@require_POST
def comment_delete(request, comment_id):
    from .models import Comment

    comment = get_object_or_404(Comment.objects.select_related('post'), pk=comment_id)
    post = posts.get_visible(request.user, comment.post_id)
    if post is None:
        raise Http404
    try:
        posts.delete_comment(request.user, comment)
    except SocialError:
        raise Http404
    if _wants_fragment(request):
        return _post_card(request, post, with_comments=True)
    return _back(request, reverse('social:post', args=[post.pk]))


@login_required
@require_GET
def post_image(request, post_id):
    """Ảnh của bài viết: chỉ trả cho người được xem bài."""
    post = posts.get_visible(request.user, post_id)
    if post is None or not post.image or not post.image.storage.exists(post.image.name):
        raise Http404
    response = FileResponse(post.image.open('rb'), content_type='image/jpeg')
    response['Cache-Control'] = 'private, max-age=86400'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@login_required
def edit_profile(request):
    from core.models import UserProfile

    from .forms import SocialProfileForm

    profile, _ = UserProfile.objects.get_or_create(user=request.user)
    form = SocialProfileForm(request.POST or None, instance=profile)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Đã lưu hồ sơ.')
        return redirect(reverse('social:profile', args=[request.user.username]) + '?tab=about')
    return render(request, 'social/edit_profile.html', {'form': form, 'level_icons': privacy.LEVEL_ICONS})


# ─── Gọi thoại ───

@login_required
@require_POST
def call_start(request, username):
    person, _, _ = _thread(request, username)
    try:
        call = calls.start(request.user, person, request.POST.get('offer', ''))
    except SocialError as error:
        return JsonResponse({'ok': False, 'error': str(error)}, status=400)
    return JsonResponse({'ok': True, 'call': calls.serialize(call, request.user)})


@login_required
@require_GET
def call_state(request, call_id):
    call = calls.get(request.user, call_id)
    if call is None:
        raise Http404
    return JsonResponse({'call': calls.serialize(call, request.user)})


@login_required
@require_POST
def call_action(request, call_id, action):
    call = calls.get(request.user, call_id)
    if call is None or action not in ('answer', 'end'):
        raise Http404
    try:
        if action == 'answer':
            call = calls.answer(request.user, call, request.POST.get('answer', ''))
        else:
            call = calls.end(request.user, call)
    except SocialError as error:
        return JsonResponse({'ok': False, 'error': str(error), 'call': calls.serialize(call, request.user)}, status=400)
    return JsonResponse({'ok': True, 'call': calls.serialize(call, request.user)})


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
            'call_start_url': reverse('social:call_start', args=[person.username]),
            'call_url': reverse('social:call_state', args=[0]).replace('/0/', '/__id__/'),
            'partner_name': services.display_name(person),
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
        return JsonResponse({'messages': [], 'seen': 0, 'has_older': False, 'can_send': can_send, 'call': None})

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
        'has_older': has_older, 'can_send': can_send, 'call': _ringing(request.user, person),
    })


def _ringing(user, person=None):
    """Cuộc gọi đang đổ chuông tới `user` (chỉ từ `person` nếu có), dạng JSON hoặc None."""
    call = calls.incoming(user)
    if call is None or (person is not None and call.caller_id != person.pk):
        return None
    return {**calls.serialize(call, user), 'from': services.display_name(call.caller),
            'url': reverse('social:thread', args=[call.caller.username])}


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
    return JsonResponse({**services.counts(request.user), 'call': _ringing(request.user)})
