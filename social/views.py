from datetime import datetime, timedelta, timezone as dt_timezone
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from . import alerts, arena, calls, communities, limits, moderation, posts, presence, privacy, reports, services
from .models import Comment, Message, Post
from .stickers import STICKERS, image_packs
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


FRIENDS_PER_PAGE = 30


def _too_fast(request, action):
    """True (kèm một dòng báo lỗi) nếu người dùng đang làm `action` quá nhanh."""
    try:
        limits.check(request.user, action)
    except SocialError as error:
        messages.error(request, str(error))
        return True
    return False


@login_required
def hub(request):
    """Bạn bè: tìm người, lời mời đang chờ và danh sách bạn (từng trang)."""
    query = request.GET.get('q', '').strip()
    results = None
    if query and not _too_fast(request, 'search'):
        results = services.search_people(request.user, query)
    friends = Paginator(services.friends_of(request.user), FRIENDS_PER_PAGE).get_page(request.GET.get('page'))
    presence.mark(request.user, friends.object_list)
    return render(request, 'social/hub.html', {
        'query': query,
        'results': results,
        'incoming': services.incoming_requests(request.user),
        'outgoing': services.outgoing_requests(request.user),
        'friends': friends,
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
        elif action == 'block':
            services.block(request.user, person)
            messages.info(request, f'Đã chặn {name}. Hai bạn không còn thấy bài viết và không nhắn tin được cho nhau.')
        elif action == 'unblock':
            services.unblock(request.user, person)
            messages.info(request, f'Đã bỏ chặn {name}.')
        elif action in ('like', 'unlike'):
            services.set_profile_like(request.user, person, action == 'like')
        elif action in ('follow', 'unfollow'):
            services.set_follow(request.user, person, action == 'follow')
            if action == 'follow':
                messages.success(request, f'Bạn đang theo dõi {name}. Bạn sẽ được báo khi {name} đăng bài mới.')
        elif action == 'mute':
            moderation.mute(request.user, person)
            messages.info(request, f'Đã tắt tiếng {name}: bài của họ không lên bảng tin của bạn và bạn không nhận '
                                   'thông báo từ họ. Họ không được báo. Bỏ tắt tiếng ở trang "Người đã chặn".')
        elif action == 'unmute':
            moderation.unmute(request.user, person)
            messages.info(request, f'Đã bỏ tắt tiếng {name}.')
        else:
            raise Http404
    except SocialError as error:
        messages.error(request, str(error))
    return _back(request, reverse('social:hub'))


@login_required
def blocked(request):
    """Người mình đã chặn, người đã tắt tiếng và số bài viết đã ẩn; kèm nút bỏ từng thứ."""
    return render(request, 'social/blocked.html', {
        'blocks': services.blocked_people(request.user),
        'mutes': moderation.muted_people(request.user),
        'hidden_count': moderation.hidden_count(request.user),
    })


@login_required
@require_POST
def unhide_posts(request):
    """Hiện lại mọi bài viết mình đã ẩn."""
    count = moderation.unhide_all(request.user)
    messages.info(request, f'Đã hiện lại {count} bài viết.' if count else 'Bạn chưa ẩn bài viết nào.')
    return redirect('social:blocked')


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
        'fans': services.profile_counts(person, request.user),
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
    return _post_page(request, 'social/profile.html', context)


def _before(request):
    try:
        return max(int(request.GET.get('before', '')), 1)
    except ValueError:
        return None


def _wants_fragment(request):
    return request.headers.get('X-Requested-With') == 'XMLHttpRequest'


def _page_query(request):
    """Các tham số của trang hiện tại (tab, q...) trừ `before`, để nối vào link "Xem các bài cũ hơn"."""
    kept = [(key, value) for key, value in request.GET.items() if key != 'before']
    return urlencode(kept) + '&' if kept else ''


def _post_page(request, template, context):
    """Cả trang, hoặc chỉ các bài của trang kế khi social.js tải thêm lúc cuộn tới cuối danh sách."""
    context = {**context, 'page_query': _page_query(request)}
    if _wants_fragment(request) and request.GET.get('before'):
        # Thẻ bài tải thêm vẫn nằm trên trang gốc: form trong thẻ quay về trang đó, không về URL ?before=
        context['back'] = f'{request.path}?{context["page_query"]}'.rstrip('?&')
        return render(request, 'social/partials/post_page.html', context)
    return render(request, template, context)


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
    """Bảng tin, hai tab: "Dành cho bạn" và "Khám phá". POST: đăng bài mới."""
    draft = {}
    if request.method == 'POST':
        try:
            # Ô "Đăng lên": để trống là trang cá nhân, còn lại là id một cộng đồng mình đã tham gia
            community, target = None, request.POST.get('community', '')
            if target:
                community = communities.get(int(target)) if target.isdigit() else None
                if community is None:
                    raise SocialError('Không tìm thấy cộng đồng để đăng bài.')
            posts.create_post(request.user, request.POST.get('body', ''), request.POST.get('visibility', ''),
                              uploads=request.FILES.getlist('image'), community=community)
            messages.success(request, f'Đã đăng bài vào cộng đồng {community.name}.' if community else 'Đã đăng bài.')
            return redirect('social:feed')
        except SocialError as error:
            # Không chuyển trang: giữ lại chữ đã gõ để người dùng sửa rồi đăng lại (ảnh thì phải chọn lại)
            messages.error(request, str(error))
            draft = {'body': request.POST.get('body', ''), 'visibility': request.POST.get('visibility', ''),
                     'community': request.POST.get('community', ''), 'had_images': bool(request.FILES)}
    tab = posts.EXPLORE if request.GET.get('tab') == posts.EXPLORE else posts.HOME
    rows, more = posts.feed(request.user, _before(request), tab)
    return _post_page(request, 'social/feed.html', {
        'posts': rows, 'more': more, 'visibilities': Post.Visibility.choices, 'reactions': posts.REACTIONS,
        'my_communities': communities.joined(request.user), 'feed_tab': tab, 'draft': draft,
        'draft_visibility': draft.get('visibility') or Post.Visibility.FRIENDS,
        'suggestions': services.suggestions(request.user, limit=4),
        'trending': posts.trending_tags(request.user),
        'max_length': posts.MAX_POST_LENGTH, 'max_images': posts.MAX_POST_IMAGES,
        'max_image_bytes': services.MAX_IMAGE_BYTES,
    })


@login_required
def search(request):
    """Tìm bài viết theo chữ hoặc theo #hashtag, trong những bài mình được xem."""
    wanted = request.GET.get('q', '')
    if wanted.strip() and _too_fast(request, 'search'):
        rows, more, query = [], None, ' '.join(wanted.split())[:100]
    else:
        rows, more, query = posts.search(request.user, wanted, _before(request))
    return _post_page(request, 'social/search.html', {
        'posts': rows, 'more': more, 'query': query, 'visibilities': Post.Visibility.choices,
        'reactions': posts.REACTIONS, 'trending': posts.trending_tags(request.user),
        'searched': query.startswith('#') or len(query) >= posts.SEARCH_MIN,
    })


@login_required
def saved(request):
    rows, more = posts.saved_of(request.user, request.user, _before(request))
    return _post_page(request, 'social/saved.html', {
        'posts': rows, 'more': more, 'visibilities': Post.Visibility.choices, 'reactions': posts.REACTIONS,
        'saved_level': dict(privacy.LEVELS)[privacy.level(request.user.profile, 'saved')],
    })


@login_required
def post_detail(request, post_id):
    post = posts.get_visible(request.user, post_id)
    if post is None:
        raise Http404
    # ?shown=: đã bấm "Xem bình luận cũ hơn" (bản không JS). ?c=: mở từ thông báo về một bình luận cụ thể.
    shown = posts.clamp_shown(request.GET.get('shown'))
    focus = request.GET.get('c', '')
    if focus.isdigit():
        shown = max(shown, posts.comments_needed(post, int(focus), request.user))
    post = posts.decorate([post], request.user, with_comments=shown)[0]
    return render(request, 'social/post_detail.html', {
        'post': post, 'visibilities': Post.Visibility.choices, 'reactions': posts.REACTIONS,
    })


@login_required
@require_POST
def post_action(request, post_id, action):
    """
    react | comment | save | share | send | visibility | edit | delete | hide | comments (mở phần bình luận,
    hoặc tải thêm bình luận cũ với `shown`). Trả về thẻ bài viết mới.
    """
    post = posts.get_visible(request.user, post_id)
    if post is None:
        raise Http404
    fragment = _wants_fragment(request)
    open_comments = action in ('comment', 'comments') or request.POST.get('open') == '1'
    # Số bình luận gốc đang hiện trên thẻ: giữ nguyên sau mỗi thao tác, không co về trang đầu
    shown = posts.clamp_shown(request.POST.get('shown')) if open_comments else False
    fallback = reverse('social:post', args=[post.pk])
    try:
        if action == 'react':
            posts.react(request.user, post, request.POST.get('kind', ''))
        elif action == 'comment':
            posts.add_comment(request.user, post, request.POST.get('body', ''), request.POST.get('parent') or None)
        elif action == 'save':
            now_saved = posts.toggle_save(request.user, post)
            if not fragment:
                messages.success(request, 'Đã lưu bài viết.' if now_saved else 'Đã bỏ lưu bài viết.')
        elif action == 'share':
            posts.share_post(request.user, post, request.POST.get('body', ''), request.POST.get('visibility', ''))
            messages.success(request, 'Đã chia sẻ lên trang của bạn.')
            return _back(request, reverse('social:feed'))
        elif action == 'send':
            posts.send_in_message(request.user, post, request.POST.get('to', ''), request.POST.get('body', ''))
            if fragment:
                return JsonResponse({'ok': True, 'message': 'Đã gửi bài viết qua tin nhắn.'})
            messages.success(request, 'Đã gửi bài viết qua tin nhắn.')
        elif action == 'visibility':
            posts.set_visibility(request.user, post, request.POST.get('visibility', ''))
            if not fragment:
                messages.success(request, f'Đã đổi chế độ bài viết thành "{post.get_visibility_display()}".')
        elif action == 'edit':
            posts.edit_post(request.user, post, request.POST.get('body', ''), request.POST.getlist('remove_image'))
            if not fragment:
                messages.success(request, 'Đã lưu bài viết.')
        elif action == 'hide':
            moderation.hide_post(request.user, post)
            messages.info(request, 'Đã ẩn bài viết khỏi bảng tin của bạn. Hiện lại ở trang "Người đã chặn".')
            target = request.POST.get('next', '')
            return redirect('social:feed') if fallback in target else _back(request, reverse('social:feed'))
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
        return _post_card(request, post, with_comments=shown)
    return _back(request, fallback)


@login_required
@require_GET
def share_targets(request):
    """Bạn bè và nhóm chat để chọn khi gửi một bài viết qua tin nhắn."""
    friends = [{'value': f'u:{p.username}', 'label': services.display_name(p)}
               for p in services.friends_of(request.user)[:200]]
    groups = [{'value': f'g:{g.pk}', 'label': g.title} for g in services.groups_of(request.user)[:50]]
    return JsonResponse({'friends': friends, 'groups': groups})


@login_required
@require_GET
def mention_suggest(request):
    """Gợi ý người để nhắc tên khi đang gõ "@..." (social.js gọi sau mỗi lần gõ)."""
    people = []
    try:
        limits.check(request.user, 'mention')
    except SocialError:
        return JsonResponse({'people': []}, status=429)
    for person in services.mention_candidates(request.user, request.GET.get('q', '')):
        avatar = getattr(person, 'profile', None) and person.profile.avatar
        people.append({'username': person.username, 'name': services.display_name(person),
                       'avatar': avatar.url if avatar else ''})
    return JsonResponse({'people': people})


@login_required
@require_POST
def comment_react(request, comment_id):
    comment = get_object_or_404(Comment, pk=comment_id)
    post = posts.get_visible(request.user, comment.post_id)
    if post is None or services.is_blocked(request.user, comment.author):
        raise Http404
    try:
        posts.react_comment(request.user, comment, request.POST.get('kind', ''))
    except SocialError as error:
        if _wants_fragment(request):
            return JsonResponse({'error': str(error)}, status=400)
        messages.error(request, str(error))
    if _wants_fragment(request):
        return _post_card(request, post, with_comments=posts.clamp_shown(request.POST.get('shown')))
    return _back(request, reverse('social:post', args=[post.pk]))


@login_required
@require_POST
def comment_edit(request, comment_id):
    comment = get_object_or_404(Comment.objects.select_related('post', 'author'), pk=comment_id)
    post = posts.get_visible(request.user, comment.post_id)
    if post is None or comment.author_id != request.user.pk:
        raise Http404
    try:
        posts.edit_comment(request.user, comment, request.POST.get('body', ''))
    except SocialError as error:
        if _wants_fragment(request):
            return JsonResponse({'error': str(error)}, status=400)
        messages.error(request, str(error))
    if _wants_fragment(request):
        return _post_card(request, post, with_comments=posts.clamp_shown(request.POST.get('shown')))
    return _back(request, reverse('social:post', args=[post.pk]))


@login_required
@require_POST
def report(request):
    """Báo cáo một bài viết, bình luận, tin nhắn, người dùng hoặc cộng đồng cho quản trị viên của trang."""
    try:
        reports.file(request.user, request.POST.get('kind', ''), request.POST.get('target', ''),
                     request.POST.get('reason', ''), request.POST.get('note', ''))
    except SocialError as error:
        if _wants_fragment(request):
            return JsonResponse({'ok': False, 'error': str(error)}, status=400)
        messages.error(request, str(error))
        return _back(request, reverse('social:feed'))
    done = 'Đã gửi báo cáo. Cảm ơn bạn, quản trị viên sẽ xem xét.'
    if _wants_fragment(request):
        return JsonResponse({'ok': True, 'message': done})
    messages.success(request, done)
    return _back(request, reverse('social:feed'))


@login_required
@require_POST
def comment_quote(request, comment_id):
    """Chia sẻ một bình luận lên trang của mình."""
    comment = get_object_or_404(Comment.objects.select_related('author', 'post__community', 'post__shared'),
                                pk=comment_id)
    post = posts.get_visible(request.user, comment.post_id)
    if post is None or services.is_blocked(request.user, comment.author):
        raise Http404
    try:
        posts.share_comment(request.user, comment, request.POST.get('body', ''), request.POST.get('visibility', ''))
        messages.success(request, 'Đã chia sẻ bình luận lên trang của bạn.')
    except SocialError as error:
        messages.error(request, str(error))
    return _back(request, reverse('social:post', args=[post.pk]))


@login_required
def alert_list(request):
    """
    Thông báo. Chuông trên topbar tải bản rút gọn mỗi lần mở. Mở ra thì huy hiệu hết đếm, nhưng từng thông
    báo vẫn in đậm cho tới khi được bấm vào. Trang đầy đủ tải từng trang với ?before=.
    """
    in_bell = _wants_fragment(request) and not request.GET.get('before')
    if in_bell:
        items, more = alerts.recent(request.user), None
    else:
        items, more = alerts.page(request.user, before=_before(request))
    alerts.mark_seen(request.user)
    return render(request, 'social/partials/alert_items.html' if in_bell else 'social/alerts.html',
                  {'items': items, 'in_bell': in_bell, 'more': more})


@login_required
@require_GET
def alert_open(request, alert_id):
    """Bấm vào một thông báo: đánh dấu cả cụm của nó là đã đọc rồi mở nội dung được nhắc tới."""
    url = alerts.open_alert(request.user, alert_id)
    return redirect(url or reverse('social:alerts'))


@login_required
@require_POST
def alerts_read(request):
    alerts.mark_read(request.user)
    return _back(request, reverse('social:alerts'))


@login_required
@require_POST
def comment_delete(request, comment_id):
    comment = get_object_or_404(Comment.objects.select_related('post__community'), pk=comment_id)
    post = posts.get_visible(request.user, comment.post_id)
    if post is None:
        raise Http404
    try:
        posts.delete_comment(request.user, comment)
    except SocialError:
        raise Http404
    if _wants_fragment(request):
        return _post_card(request, post, with_comments=posts.clamp_shown(request.POST.get('shown')))
    return _back(request, reverse('social:post', args=[post.pk]))


@login_required
@require_GET
def post_image(request, post_id, index=0):
    """Ảnh thứ `index` (tính từ 0) của bài viết: chỉ trả cho người được xem bài."""
    post = posts.get_visible(request.user, post_id)
    images = list(post.images.all()) if post is not None else []
    if index >= len(images) or not images[index].image.storage.exists(images[index].image.name):
        raise Http404
    response = FileResponse(images[index].image.open('rb'), content_type='image/jpeg')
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


@login_required
@require_POST
def cover(request):
    """Đổi hoặc gỡ ảnh bìa của chính mình (form nằm ngay trên ảnh bìa ở trang cá nhân)."""
    from django.forms import ValidationError

    from core.forms import process_cover
    from core.models import UserProfile

    profile, _ = UserProfile.objects.get_or_create(user=request.user)
    upload = request.FILES.get('cover')
    try:
        if upload:
            content = process_cover(upload)
            if profile.cover:
                profile.cover.delete(save=False)
            profile.cover.save(f'u{request.user.pk}.jpg', content, save=False)
            profile.save(update_fields=['cover'])
            messages.success(request, 'Đã đổi ảnh bìa.')
        elif request.POST.get('remove') == '1':
            if profile.cover:
                profile.cover.delete(save=False)
                profile.save(update_fields=['cover'])
            messages.info(request, 'Đã gỡ ảnh bìa.')
        else:
            messages.error(request, 'Bạn chưa chọn ảnh nào.')
    except ValidationError as error:
        messages.error(request, ' '.join(error.messages))
    return redirect('social:profile', username=request.user.username)


# ─── Cộng đồng ───

def _community(community_id):
    community = communities.get(community_id)
    if community is None:
        raise Http404
    return community


@login_required
def community_list(request):
    """Cộng đồng của tôi, khám phá cộng đồng khác. POST: tạo cộng đồng mới."""
    if request.method == 'POST':
        try:
            community = communities.create(request.user, request.POST.get('name', ''),
                                           request.POST.get('description', ''),
                                           request.POST.get('is_private') == '1')
        except SocialError as error:
            messages.error(request, str(error))
            return redirect('social:communities')
        messages.success(request, f'Đã tạo cộng đồng {community.name}.')
        return redirect('social:community', community_id=community.pk)
    query = request.GET.get('q', '').strip()
    return render(request, 'social/communities.html', {
        'query': query, 'mine': communities.mine(request.user),
        'discover': communities.discover(request.user, query),
        'max_name': communities.MAX_NAME, 'max_description': communities.MAX_DESCRIPTION,
    })


@login_required
def community_detail(request, community_id):
    """Trang một cộng đồng: bảng tin riêng, thành viên. POST: đăng bài vào cộng đồng."""
    community = _community(community_id)
    state = communities.state(community, request.user)
    draft = {}
    if request.method == 'POST':
        try:
            posts.create_post(request.user, request.POST.get('body', ''), '',
                              uploads=request.FILES.getlist('image'), community=community)
            messages.success(request, 'Đã đăng bài vào cộng đồng.')
            return redirect('social:community', community_id=community.pk)
        except SocialError as error:
            messages.error(request, str(error))
            draft = {'body': request.POST.get('body', ''), 'had_images': bool(request.FILES)}
    readable = communities.can_read(community, state)
    is_staff = state in communities.STAFF
    context = {
        'community': community, 'state': state, 'readable': readable, 'draft': draft,
        'is_member': state in communities.INSIDE, 'is_staff': is_staff,
        'max_images': posts.MAX_POST_IMAGES, 'max_image_bytes': services.MAX_IMAGE_BYTES,
        'max_length': posts.MAX_POST_LENGTH, 'max_name': communities.MAX_NAME,
        'max_description': communities.MAX_DESCRIPTION,
        'visibilities': Post.Visibility.choices, 'reactions': posts.REACTIONS,
    }
    if readable:
        context['posts'], context['more'] = posts.community_posts(community, request.user, _before(request))
        context['members'] = communities.members(community)[:60]
    if is_staff:
        context['pending'] = communities.pending(community)
        context['community_reports'] = reports.for_community(community)
    return _post_page(request, 'social/community.html', context)


@login_required
@require_POST
def community_action(request, community_id, action):
    """join | leave | approve | decline | remove | promote | demote | edit | delete | report-remove | report-dismiss."""
    community = _community(community_id)
    here = reverse('social:community', args=[community.pk])
    try:
        if action == 'join':
            now = communities.join(request.user, community)
            messages.success(request, f'Bạn đã tham gia {community.name}.' if now == communities.MEMBER
                             else 'Đã gửi yêu cầu tham gia. Chủ cộng đồng sẽ duyệt.')
        elif action == 'leave':
            communities.leave(request.user, community)
            messages.info(request, f'Bạn đã rời {community.name}.')
            return redirect('social:communities')
        elif action in ('approve', 'decline', 'remove'):
            target = get_object_or_404(User, username=request.POST.get('username', ''))
            if action == 'approve':
                communities.approve(request.user, community, target)
                messages.success(request, f'Đã duyệt {services.display_name(target)}.')
            else:
                communities.remove(request.user, community, target)
                messages.info(request, 'Đã từ chối yêu cầu.' if action == 'decline'
                              else f'Đã mời {services.display_name(target)} ra khỏi cộng đồng.')
        elif action in ('promote', 'demote'):
            target = get_object_or_404(User, username=request.POST.get('username', ''))
            communities.set_role(request.user, community, target, action == 'promote')
            name = services.display_name(target)
            messages.success(request, f'{name} đã là quản trị viên.' if action == 'promote'
                             else f'{name} không còn là quản trị viên.')
        elif action in ('report-remove', 'report-dismiss'):
            reports.moderate(request.user, community, request.POST.get('report', ''), action == 'report-remove')
            messages.success(request, 'Đã gỡ nội dung bị báo cáo.' if action == 'report-remove'
                             else 'Đã bỏ qua báo cáo.')
        elif action == 'edit':
            communities.update(request.user, community, request.POST.get('name', ''),
                               request.POST.get('description', ''), request.POST.get('is_private') == '1')
            messages.success(request, 'Đã lưu thông tin cộng đồng.')
        elif action == 'delete':
            communities.delete(request.user, community)
            messages.info(request, f'Đã xoá cộng đồng {community.name}.')
            return redirect('social:communities')
        else:
            raise Http404
    except SocialError as error:
        messages.error(request, str(error))
    return redirect(here)


# ─── Gọi thoại / video ───

@login_required
@require_POST
def call_start(request, username):
    person, _, _ = _thread(request, username)
    try:
        call = calls.start(request.user, person, request.POST.get('offer', ''), request.POST.get('kind', ''))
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


# ─── Tin nhắn ───

@login_required
def inbox(request):
    conversations, more = services.inbox_page(request.user, request.GET.get('before'))
    presence.mark(request.user, [c.partner for c in conversations])
    talked_to = services.talked_to(request.user)
    friends = list(services.friends_of(request.user))
    return render(request, 'social/inbox.html', {
        'conversations': conversations, 'more': more, 'friends': friends,
        'fresh_friends': [f for f in friends if f.pk not in talked_to][:12],
        'max_title': services.MAX_GROUP_TITLE,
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


def _group(request, group_id):
    group = services.get_group(request.user, group_id)
    if group is None:
        raise Http404
    return group


def _chat_data(request, conversation, can_send, send_url, messages_url, is_group=False):
    """Dữ liệu cho static/js/chat.js: trang tin mới nhất và các giới hạn."""
    rows, has_older = [], False
    if conversation:
        services.mark_read(conversation, request.user)
        latest = list(services.history(conversation).order_by('-id')[:services.PAGE_SIZE + 1])
        has_older = len(latest) > services.PAGE_SIZE
        rows = services.serialize_many(latest[:services.PAGE_SIZE][::-1], request.user, group=is_group)
    return {
        'messages': rows, 'has_older': has_older, 'is_group': is_group,
        'seen': services.last_seen_id(conversation, request.user) if conversation else 0,
        'send_url': send_url, 'messages_url': messages_url,
        'can_send': can_send, 'max_length': services.MAX_MESSAGE_LENGTH,
        'max_image_bytes': services.MAX_IMAGE_BYTES, 'max_file_bytes': services.MAX_FILE_BYTES,
        'max_voice_seconds': services.MAX_VOICE_SECONDS, 'stickers': STICKERS, 'sticker_packs': image_packs(),
        # Thu hồi / cảm xúc: chat.js thay __id__ và __action__ bằng id tin và 'unsend' | 'react'
        'message_url': reverse('social:message_action', args=[0, 'x']).replace('/0/x/', '/__id__/__action__/'),
        'reactions': [{'kind': kind, 'emoji': emoji, 'label': label} for kind, emoji, label in posts.REACTIONS],
        'stamp': _stamp(), 'ice_servers': settings.WEBRTC_ICE_SERVERS, 'presence': None,
    }


def _stamp():
    """Mốc thời gian của máy chủ: chat.js gửi lại ở lần hỏi sau để nhận các tin đã đổi kể từ mốc này."""
    return f'{timezone.now().timestamp():.3f}'


@login_required
def thread(request, username):
    person, conversation, can_send = _thread(request, username)
    chat = _chat_data(request, conversation, can_send, reverse('social:thread_send', args=[person.username]),
                      reverse('social:thread_messages', args=[person.username]))
    chat.update({
        'call_start_url': reverse('social:call_start', args=[person.username]),
        'call_url': reverse('social:call_state', args=[0]).replace('/0/', '/__id__/'),
        'partner_name': services.display_name(person),
        'presence': presence.of(request.user, person),
    })
    return render(request, 'social/thread.html', {
        'person': person, 'person_profile': getattr(person, 'profile', None), 'can_send': can_send, 'chat': chat,
        'presence': chat['presence'],
        'blocked': services.relation(request.user, person) == services.BLOCKED,
    })


def _send(request, send, back):
    """Gửi một tin (chữ, ảnh / file, tin nhắn thoại, sticker) bằng hàm `send`; trả JSON cho chat.js."""
    wants_json = _wants_fragment(request)
    try:
        message = send(request.POST.get('body', ''), upload=request.FILES.get('file'),
                       voice=request.POST.get('voice') == '1', duration=request.POST.get('duration'),
                       sticker=request.POST.get('sticker', ''), reply_to=request.POST.get('reply_to'))
    except SocialError as error:
        if wants_json:
            return JsonResponse({'ok': False, 'error': str(error)}, status=400)
        messages.error(request, str(error))
        return redirect(back)
    presence.clear_typing(message.conversation, request.user)
    if wants_json:
        return JsonResponse({'ok': True, 'message': services.serialize(
            message, request.user, group=message.conversation.is_group)})
    return redirect(back)


@login_required
@require_POST
def thread_send(request, username):
    person, _, _ = _thread(request, username)
    return _send(request, lambda body, **extra: services.send_message(request.user, person, body, **extra),
                 reverse('social:thread', args=[person.username]))


def _messages(request, conversation, can_send, call=None, partner=None):
    """
    ?after=<id>: tin mới hơn (trang chat hỏi định kỳ), kèm `changed` = các tin đã bị thu hồi / đổi cảm xúc
    kể từ mốc ?since=<stamp của lần hỏi trước>. ?before=<id>: một trang tin cũ hơn.
    Lần hỏi định kỳ còn mang theo ?typing=1 khi người này đang gõ, và nhận về ai đang gõ (`typing`) cùng
    trạng thái hoạt động của người kia (`presence`, chỉ chat hai người).
    """
    stamp = _stamp()
    presence.touch(request.user)
    if not conversation:
        return JsonResponse({'messages': [], 'changed': [], 'seen': 0, 'has_older': False, 'can_send': can_send,
                             'call': None, 'stamp': stamp, 'typing': [],
                             'presence': presence.of(request.user, partner) if partner else None})

    def number(name):
        try:
            return max(int(request.GET.get(name, '')), 0)
        except ValueError:
            return None

    before, after = number('before'), number('after')
    has_older, changed, typing, online = False, [], [], None
    history = services.history(conversation)
    if before is not None:
        rows = list(history.filter(id__lt=before).order_by('-id')[:services.PAGE_SIZE + 1])
        has_older = len(rows) > services.PAGE_SIZE
        rows = rows[:services.PAGE_SIZE][::-1]
    else:
        services.mark_read(conversation, request.user)
        rows = list(history.filter(id__gt=after or 0).order_by('id')[:200])
        changed = services.changed_since(conversation, _since(request))
        if can_send and request.GET.get('typing') == '1':
            presence.set_typing(conversation, request.user)
        typing = presence.typing_in(conversation, request.user) if can_send else []
        online = presence.of(request.user, partner) if partner else None
    group = conversation.is_group
    return JsonResponse({
        'messages': services.serialize_many(rows, request.user, group=group),
        'changed': services.serialize_many(changed, request.user, group=group),
        'seen': services.last_seen_id(conversation, request.user),
        'has_older': has_older, 'can_send': can_send, 'call': call, 'stamp': stamp,
        'typing': typing, 'presence': online,
    })


def _since(request):
    """Mốc ?since= thành datetime, lùi 2 giây để không sót thay đổi rơi đúng lúc hỏi; None nếu thiếu / sai."""
    try:
        value = float(request.GET.get('since', ''))
        return datetime.fromtimestamp(value, tz=dt_timezone.utc) - timedelta(seconds=2)
    except (ValueError, OverflowError, OSError):
        return None


@login_required
@require_POST
def message_action(request, message_id, action):
    """unsend (thu hồi tin của mình) | react (bày tỏ cảm xúc về một tin). Trả về tin đã cập nhật."""
    message = services.get_message(request.user, message_id)
    if message is None or action not in ('unsend', 'react'):
        raise Http404
    try:
        if action == 'unsend':
            services.unsend_message(request.user, message)
        else:
            services.react_message(request.user, message, request.POST.get('kind', ''))
    except SocialError as error:
        return JsonResponse({'ok': False, 'error': str(error)}, status=400)
    message = services.get_message(request.user, message_id)
    return JsonResponse({'ok': True, 'message': services.serialize(
        message, request.user, group=message.conversation.is_group)})


@login_required
@require_GET
def thread_messages(request, username):
    person, conversation, can_send = _thread(request, username)
    return _messages(request, conversation, can_send, _ringing(request.user, person) if conversation else None,
                     partner=person)


# ─── Nhóm chat ───

@login_required
@require_POST
def group_new(request):
    try:
        group = services.create_group(request.user, request.POST.get('title', ''), request.POST.getlist('members'))
    except SocialError as error:
        messages.error(request, str(error))
        return redirect('social:inbox')
    return redirect('social:group', group_id=group.pk)


@login_required
def group_thread(request, group_id):
    group = _group(request, group_id)
    members = list(services.group_members(group))
    inside = {m.pk for m in members}
    chat = _chat_data(request, group, True, reverse('social:group_send', args=[group.pk]),
                      reverse('social:group_messages', args=[group.pk]), is_group=True)
    return render(request, 'social/thread.html', {
        'group': group, 'members': members, 'can_send': True, 'chat': chat,
        'is_owner': group.owner_id == request.user.pk, 'max_title': services.MAX_GROUP_TITLE,
        'addable': [f for f in services.friends_of(request.user) if f.pk not in inside],
    })


@login_required
@require_POST
def group_send(request, group_id):
    group = _group(request, group_id)
    return _send(request, lambda body, **extra: services.send_group_message(request.user, group, body, **extra),
                 reverse('social:group', args=[group.pk]))


@login_required
@require_GET
def group_messages(request, group_id):
    return _messages(request, _group(request, group_id), True)


@login_required
@require_POST
def group_action(request, group_id, action):
    """add | remove | rename | leave."""
    group = _group(request, group_id)
    try:
        if action == 'add':
            added = services.add_to_group(request.user, group, request.POST.getlist('members'))
            messages.success(request, f'Đã thêm {len(added)} người vào nhóm.')
        elif action == 'remove':
            target = get_object_or_404(User, username=request.POST.get('username', ''))
            services.remove_from_group(request.user, group, target)
            messages.info(request, f'Đã xoá {services.display_name(target)} khỏi nhóm.')
        elif action == 'rename':
            services.rename_group(request.user, group, request.POST.get('title', ''))
            messages.success(request, 'Đã đổi tên nhóm.')
        elif action == 'leave':
            services.leave_group(request.user, group)
            messages.info(request, f'Bạn đã rời nhóm {group.title}.')
            return redirect('social:inbox')
        else:
            raise Http404
    except SocialError as error:
        messages.error(request, str(error))
    return redirect('social:group', group_id=group.pk)


def _ringing(user, person=None):
    """Cuộc gọi đang đổ chuông tới `user` (chỉ từ `person` nếu có), dạng JSON hoặc None."""
    call = calls.incoming(user)
    if call is None or (person is not None and call.caller_id != person.pk):
        return None
    return {**calls.serialize(call, user), 'from': services.display_name(call.caller),
            'url': reverse('social:thread', args=[call.caller.username])}


def _ranged(request, data, content_type):
    """Trả `data` có hỗ trợ Range: Safari chỉ phát được âm thanh khi máy chủ trả từng khoảng byte."""
    total, start, end = len(data), 0, len(data) - 1
    header = request.headers.get('Range', '')
    partial = False
    if header.startswith('bytes=') and ',' not in header:
        first, _, last = header[6:].partition('-')
        try:
            if first:
                start, end = int(first), min(int(last), end) if last else end
            elif last:
                start = max(total - int(last), 0)
            partial = True
        except ValueError:
            partial = False
        if partial and not 0 <= start <= end:
            response = HttpResponse(status=416)
            response['Content-Range'] = f'bytes */{total}'
            return response
    response = HttpResponse(data[start:end + 1] if partial else data, content_type=content_type,
                            status=206 if partial else 200)
    if partial:
        response['Content-Range'] = f'bytes {start}-{end}/{total}'
    response['Accept-Ranges'] = 'bytes'
    return response


@login_required
@require_GET
def attachment(request, message_id):
    """Ảnh / file / tin nhắn thoại: chỉ người trong cuộc trò chuyện (hai người hoặc nhóm) tải được."""
    user = request.user
    message = Message.objects.filter(
        Q(conversation__user_low=user) | Q(conversation__user_high=user) | Q(conversation__members__user=user),
        pk=message_id).first()
    if message is None or not message.attachment or not message.attachment.storage.exists(message.attachment.name):
        raise Http404
    if message.is_image:
        response = FileResponse(message.attachment.open('rb'), content_type='image/jpeg')
    elif message.is_audio:
        # Kiểu nội dung do máy chủ chọn theo chữ ký file lúc nhận, không theo lời trình duyệt gửi lên
        ext = message.attachment_name.rpartition('.')[2]
        with message.attachment.open('rb') as handle:
            response = _ranged(request, handle.read(), services.AUDIO_TYPES.get(ext, 'application/octet-stream'))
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
    # Trang nào cũng hỏi chỗ này 20 giây một lần khi tab đang mở: dùng luôn để ghi nhận "đang hoạt động"
    presence.touch(request.user)
    return JsonResponse({**services.counts(request.user), 'call': _ringing(request.user)})


# ─── Thi đua: bảng xếp hạng bạn bè và thử thách ───

@login_required
def arena_home(request):
    metric = request.GET.get('metric', arena.Metric.XP)
    period = request.GET.get('period', 'week')
    board = arena.leaderboard(request.user, metric, period)
    return render(request, 'social/arena.html', {
        'board': board,
        'metrics': [(code, *info) for code, info in arena.METRICS.items()],
        'periods': arena.PERIODS.items(),
        'challenges': arena.overview(request.user),
        'friends': services.friends_of(request.user),
        'metric_choices': arena.Metric.choices,
        'durations': arena.DURATIONS,
        'max_invites': arena.MAX_INVITES,
    })


@login_required
@require_POST
def challenge_new(request):
    try:
        challenge = arena.create_challenge(
            request.user, request.POST.get('title'), request.POST.get('metric'), request.POST.get('days'),
            request.POST.getlist('friends'))
    except SocialError as error:
        messages.error(request, str(error))
        return redirect(reverse('social:arena') + '#new-challenge')
    messages.success(request, f'Đã tạo thử thách "{challenge.title}" và gửi lời mời.')
    return redirect('social:challenge', challenge_id=challenge.pk)


def _challenge(request, challenge_id):
    challenge, member = arena.get_challenge(request.user, challenge_id)
    if challenge is None:
        raise Http404
    return challenge, member


@login_required
def challenge_detail(request, challenge_id):
    challenge, member = _challenge(request, challenge_id)
    label, unit, icon = arena.METRICS[challenge.metric]
    invited = member.status == arena.Status.INVITED
    return render(request, 'social/challenge.html', {
        'challenge': challenge, 'member': member, 'invited': invited,
        'metric_label': challenge.get_metric_display(), 'unit': unit, 'icon': icon,
        # Chưa nhận lời thì chưa được xem số liệu của người khác
        'board': None if invited else arena.standings(challenge, request.user),
        'joined_count': challenge.members.filter(status=arena.Status.JOINED).count(),
        'is_creator': challenge.creator_id == request.user.pk,
    })


@login_required
@require_POST
def challenge_action(request, challenge_id, action):
    challenge, _ = _challenge(request, challenge_id)
    try:
        if action == 'accept':
            arena.respond(request.user, challenge, True)
            messages.success(request, f'Bạn đã tham gia "{challenge.title}". Cố lên!')
            return redirect('social:challenge', challenge_id=challenge.pk)
        if action == 'decline':
            arena.respond(request.user, challenge, False)
            messages.info(request, 'Đã từ chối lời mời.')
        elif action == 'leave':
            arena.leave(request.user, challenge)
            messages.info(request, f'Bạn đã rời "{challenge.title}".')
        elif action == 'delete':
            arena.delete_challenge(request.user, challenge)
            messages.info(request, f'Đã xoá thử thách "{challenge.title}".')
        else:
            raise Http404
    except SocialError as error:
        messages.error(request, str(error))
        return redirect('social:challenge', challenge_id=challenge.pk)
    return redirect('social:arena')
