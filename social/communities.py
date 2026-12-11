"""
Cộng đồng: nhóm người cùng đăng bài vào một bảng tin chung.
Công khai: ai cũng đọc được và vào ngay. Riêng tư: chỉ thành viên đọc được, vào phải được chủ cộng đồng duyệt.
Ai xem được bài nào vẫn do social/posts.py quyết định; ở đây chỉ lo thành viên.
Ba vai trò: chủ cộng đồng (sửa, xoá cộng đồng, chọn quản trị viên), quản trị viên (duyệt người mới, mời
thành viên ra, xoá bài và bình luận), thành viên.
"""
from django.db import transaction
from django.db.models import Count, F, Q
from django.urls import reverse

from . import alerts, limits, services
from .models import Community, CommunityMember, Notification
from .services import SocialError

MAX_NAME = 80
MAX_DESCRIPTION = 500
MAX_OWNED = 20
LIST_LIMIT = 30
MAX_JOIN_REQUESTS_PER_DAY = 3   # số lần một người xin vào cùng một cộng đồng riêng tư trong một ngày

OWNER, MOD, MEMBER, PENDING, NONE = 'owner', 'mod', 'member', 'pending', 'none'
INSIDE = (OWNER, MOD, MEMBER)     # các trạng thái là thành viên chính thức
STAFF = (OWNER, MOD)              # được duyệt người mới, mời thành viên ra, xoá bài
ACTIVE = CommunityMember.Status.ACTIVE
ROLE_MOD = CommunityMember.Role.MOD
ROLE_MEMBER = CommunityMember.Role.MEMBER


def _with_counts(queryset):
    return queryset.annotate(member_count=Count('memberships', filter=Q(memberships__status=ACTIVE)))


def _clean(name, description):
    name = ' '.join((name or '').split())
    description = (description or '').replace('\r\n', '\n').strip()
    if len(name) < 3:
        raise SocialError('Tên cộng đồng cần ít nhất 3 ký tự.')
    if len(name) > MAX_NAME:
        raise SocialError(f'Tên cộng đồng dài quá {MAX_NAME} ký tự.')
    if len(description) > MAX_DESCRIPTION:
        raise SocialError(f'Phần giới thiệu dài quá {MAX_DESCRIPTION} ký tự.')
    return name, description


def get(community_id):
    return _with_counts(Community.objects.select_related('owner__profile')).filter(pk=community_id).first()


def state(community, user):
    """Quan hệ của `user` với cộng đồng: owner | mod | member | pending | none."""
    row = CommunityMember.objects.filter(community=community, user=user).first()
    if row is None:
        return NONE
    return _state_of(community, user.pk, row.status, row.role)


def _state_of(community, user_id, status, role):
    if status != ACTIVE:
        return PENDING
    if community.owner_id == user_id:
        return OWNER
    return MOD if role == ROLE_MOD else MEMBER


def can_read(community, user_state):
    return not community.is_private or user_state in INSIDE


def mine(user):
    """Cộng đồng `user` đã tham gia hoặc đang chờ duyệt; mỗi dòng có `my_state`."""
    states = {community_id: (status, role) for community_id, status, role in
              CommunityMember.objects.filter(user=user).values_list('community_id', 'status', 'role')}
    rows = list(_with_counts(Community.objects.filter(pk__in=states)))
    for row in rows:
        row.my_state = _state_of(row, user.pk, *states[row.pk])
    return rows


def joined(user):
    """Cộng đồng `user` là thành viên chính thức (đăng bài vào được), theo tên."""
    return Community.objects.filter(memberships__user=user, memberships__status=ACTIVE).order_by('name', 'id')


def discover(user, query=''):
    """Cộng đồng `user` chưa tham gia, đông thành viên trước. Cộng đồng riêng tư vẫn hiện tên và giới thiệu."""
    joined = CommunityMember.objects.filter(user=user).values('community_id')
    rows = Community.objects.exclude(pk__in=joined)
    query = ' '.join((query or '').split())[:50]
    if query:
        rows = rows.filter(Q(name__icontains=query) | Q(description__icontains=query))
    rows = list(_with_counts(rows).order_by('-member_count', 'name')[:LIST_LIMIT])
    for row in rows:
        row.my_state = NONE
    return rows


def members(community):
    """Thành viên chính thức, người vào trước đứng trước; mỗi người có `member_role` ('member' | 'mod')."""
    return (services.User.objects.filter(community_memberships__community=community,
                                         community_memberships__status=ACTIVE, is_active=True)
            .annotate(member_role=F('community_memberships__role'))
            .select_related('profile').order_by('community_memberships__id'))


def staff(community):
    """Chủ cộng đồng và các quản trị viên (những người nhận yêu cầu tham gia)."""
    return services.User.objects.filter(
        Q(pk=community.owner_id) | Q(community_memberships__community=community,
                                     community_memberships__status=ACTIVE,
                                     community_memberships__role=ROLE_MOD), is_active=True).distinct()


def pending(community):
    return (services.User.objects.filter(community_memberships__community=community,
                                         community_memberships__status=CommunityMember.Status.PENDING,
                                         is_active=True)
            .select_related('profile').order_by('community_memberships__id'))


def create(owner, name, description='', is_private=False):
    name, description = _clean(name, description)
    if Community.objects.filter(owner=owner).count() >= MAX_OWNED:
        raise SocialError('Bạn đã tạo quá nhiều cộng đồng.')
    with transaction.atomic():
        community = Community.objects.create(owner=owner, name=name, description=description,
                                             is_private=bool(is_private))
        CommunityMember.objects.create(community=community, user=owner)
    return community


def update(user, community, name, description, is_private):
    if community.owner_id != user.pk:
        raise SocialError('Chỉ chủ cộng đồng mới sửa được.')
    name, description = _clean(name, description)
    with transaction.atomic():
        community.name, community.description, community.is_private = name, description, bool(is_private)
        community.save(update_fields=['name', 'description', 'is_private'])
        if not community.is_private:
            # Mở công khai: ai đang chờ duyệt thì vào luôn
            CommunityMember.objects.filter(community=community).update(status=ACTIVE)
        else:
            # Đóng lại: người ngoài không còn đọc được bài nên thông báo về các bài đó cũng gỡ
            inside = CommunityMember.objects.filter(community=community, status=ACTIVE).values('user_id')
            Notification.objects.filter(post__community=community).exclude(recipient_id__in=inside).delete()


def delete(user, community):
    if community.owner_id != user.pk:
        raise SocialError('Chỉ chủ cộng đồng mới xoá được.')
    community.delete()   # bài viết trong cộng đồng bị xoá theo


def join(user, community):
    """Trả về trạng thái mới: member (vào ngay) hoặc pending (chờ duyệt)."""
    status = CommunityMember.Status.PENDING if community.is_private else ACTIVE
    row = CommunityMember.objects.filter(community=community, user=user).first()
    if row is not None:
        return MEMBER if row.status == ACTIVE else PENDING
    limits.check(user, 'join')
    pair = f'{community.pk}:{user.pk}'
    # Xin vào, rút lại (hoặc bị từ chối), rồi xin lại liên tục: chặn sau vài lần mỗi ngày
    if status != ACTIVE and not limits.allow(f'join:{pair}', MAX_JOIN_REQUESTS_PER_DAY, 86400):
        raise SocialError('Bạn đã xin vào cộng đồng này vài lần hôm nay. Hãy thử lại vào ngày mai.')
    row, created = CommunityMember.objects.get_or_create(community=community, user=user, defaults={'status': status})
    if not created:
        return MEMBER if row.status == ACTIVE else PENDING
    # Chủ và quản trị viên chỉ nhận một thông báo đẩy mỗi ngày cho mỗi người xin vào
    if status != ACTIVE and limits.allow(f'join-push:{pair}', 1, 86400):
        for person in staff(community):
            services.notify(person, f'👥 {community.name}',
                            f'{services.display_name(user)} xin tham gia cộng đồng.',
                            reverse('social:community', args=[community.pk]), tag=f'community-{community.pk}')
    return MEMBER if status == ACTIVE else PENDING


def leave(user, community):
    """
    Rời cộng đồng (hoặc rút yêu cầu). Chủ rời thì quản trị viên lâu nhất lên thay, không có thì thành viên
    lâu nhất; không còn ai thì cộng đồng bị xoá.
    """
    with transaction.atomic():
        CommunityMember.objects.filter(community=community, user=user).delete()
        if community.owner_id in (user.pk, None):
            active = CommunityMember.objects.filter(community=community, status=ACTIVE).select_related('user')
            heir = active.filter(role=ROLE_MOD).first() or active.first()
            if heir is None:
                community.delete()
                return
            community.owner = heir.user
            community.save(update_fields=['owner'])
            if heir.role != ROLE_MEMBER:
                heir.role = ROLE_MEMBER   # đã là chủ thì không cần vai trò quản trị viên nữa
                heir.save(update_fields=['role'])
    alerts.prune(user)


def _as_owner(user, community):
    if community.owner_id != user.pk:
        raise SocialError('Chỉ chủ cộng đồng mới làm được việc này.')


def can_moderate(community, user):
    return state(community, user) in STAFF


def _as_staff(user, community):
    if not can_moderate(community, user):
        raise SocialError('Chỉ chủ cộng đồng và quản trị viên mới làm được việc này.')


def approve(user, community, target):
    _as_staff(user, community)
    changed = CommunityMember.objects.filter(community=community, user=target,
                                             status=CommunityMember.Status.PENDING).update(status=ACTIVE)
    if not changed:
        raise SocialError('Không còn yêu cầu nào từ người này.')
    services.notify(target, f'👥 {community.name}', 'Yêu cầu tham gia của bạn đã được duyệt.',
                    reverse('social:community', args=[community.pk]), tag=f'community-{community.pk}')


def remove(user, community, target):
    """Từ chối yêu cầu hoặc mời một thành viên ra khỏi cộng đồng. Quản trị viên không mời được chủ hay quản trị viên khác."""
    _as_staff(user, community)
    if target.pk == user.pk:
        raise SocialError('Muốn rời cộng đồng, hãy bấm "Rời cộng đồng".')
    if target.pk == community.owner_id:
        raise SocialError('Không mời được chủ cộng đồng ra khỏi cộng đồng.')
    row = CommunityMember.objects.filter(community=community, user=target).first()
    if row is None:
        return
    if row.role == ROLE_MOD and community.owner_id != user.pk:
        raise SocialError('Chỉ chủ cộng đồng mới mời được quản trị viên ra.')
    row.delete()
    alerts.prune(target)


def set_role(user, community, target, make_mod):
    """Chủ cộng đồng chọn (hoặc thôi chọn) một thành viên làm quản trị viên."""
    _as_owner(user, community)
    if target.pk == user.pk:
        raise SocialError('Bạn đang là chủ cộng đồng.')
    role = ROLE_MOD if make_mod else ROLE_MEMBER
    row = CommunityMember.objects.filter(community=community, user=target, status=ACTIVE).first()
    if row is None:
        raise SocialError('Người này không phải thành viên của cộng đồng.')
    if row.role == role:
        return
    row.role = role
    row.save(update_fields=['role'])
    if make_mod:
        services.notify(target, f'👥 {community.name}', 'Bạn vừa được chọn làm quản trị viên của cộng đồng.',
                        reverse('social:community', args=[community.pk]), tag=f'community-{community.pk}')
