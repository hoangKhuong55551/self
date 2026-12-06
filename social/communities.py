"""
Cộng đồng: nhóm người cùng đăng bài vào một bảng tin chung.
Công khai: ai cũng đọc được và vào ngay. Riêng tư: chỉ thành viên đọc được, vào phải được chủ cộng đồng duyệt.
Ai xem được bài nào vẫn do social/posts.py quyết định; ở đây chỉ lo thành viên.
"""
from django.db import transaction
from django.db.models import Count, Q
from django.urls import reverse

from . import services
from .models import Community, CommunityMember
from .services import SocialError

MAX_NAME = 80
MAX_DESCRIPTION = 500
MAX_OWNED = 20
LIST_LIMIT = 30

OWNER, MEMBER, PENDING, NONE = 'owner', 'member', 'pending', 'none'
ACTIVE = CommunityMember.Status.ACTIVE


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
    """Quan hệ của `user` với cộng đồng: owner | member | pending | none."""
    row = CommunityMember.objects.filter(community=community, user=user).first()
    if row is None:
        return NONE
    if row.status != ACTIVE:
        return PENDING
    return OWNER if community.owner_id == user.pk else MEMBER


def can_read(community, user_state):
    return not community.is_private or user_state in (OWNER, MEMBER)


def mine(user):
    """Cộng đồng `user` đã tham gia hoặc đang chờ duyệt; mỗi dòng có `my_state`."""
    states = dict(CommunityMember.objects.filter(user=user).values_list('community_id', 'status'))
    rows = list(_with_counts(Community.objects.filter(pk__in=states)))
    for row in rows:
        row.my_state = PENDING if states[row.pk] != ACTIVE else OWNER if row.owner_id == user.pk else MEMBER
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
    return (services.User.objects.filter(community_memberships__community=community,
                                         community_memberships__status=ACTIVE, is_active=True)
            .select_related('profile').order_by('community_memberships__id'))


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


def delete(user, community):
    if community.owner_id != user.pk:
        raise SocialError('Chỉ chủ cộng đồng mới xoá được.')
    community.delete()   # bài viết trong cộng đồng bị xoá theo


def join(user, community):
    """Trả về trạng thái mới: member (vào ngay) hoặc pending (chờ duyệt)."""
    status = CommunityMember.Status.PENDING if community.is_private else ACTIVE
    row, created = CommunityMember.objects.get_or_create(community=community, user=user, defaults={'status': status})
    if not created:
        return MEMBER if row.status == ACTIVE else PENDING
    if status != ACTIVE and community.owner_id:
        services.notify(community.owner, f'👥 {community.name}',
                        f'{services.display_name(user)} xin tham gia cộng đồng.',
                        reverse('social:community', args=[community.pk]), tag=f'community-{community.pk}')
    return MEMBER if status == ACTIVE else PENDING


def leave(user, community):
    """Rời cộng đồng (hoặc rút yêu cầu). Chủ rời thì thành viên lâu nhất lên thay; không còn ai thì xoá."""
    with transaction.atomic():
        CommunityMember.objects.filter(community=community, user=user).delete()
        if community.owner_id not in (user.pk, None):
            return
        heir = CommunityMember.objects.filter(community=community, status=ACTIVE).select_related('user').first()
        if heir is None:
            community.delete()
            return
        community.owner = heir.user
        community.save(update_fields=['owner'])


def _as_owner(user, community):
    if community.owner_id != user.pk:
        raise SocialError('Chỉ chủ cộng đồng mới làm được việc này.')


def approve(user, community, target):
    _as_owner(user, community)
    changed = CommunityMember.objects.filter(community=community, user=target,
                                             status=CommunityMember.Status.PENDING).update(status=ACTIVE)
    if not changed:
        raise SocialError('Không còn yêu cầu nào từ người này.')
    services.notify(target, f'👥 {community.name}', 'Yêu cầu tham gia của bạn đã được duyệt.',
                    reverse('social:community', args=[community.pk]), tag=f'community-{community.pk}')


def remove(user, community, target):
    """Từ chối yêu cầu hoặc mời một thành viên ra khỏi cộng đồng."""
    _as_owner(user, community)
    if target.pk == user.pk:
        raise SocialError('Muốn rời cộng đồng, hãy bấm "Rời cộng đồng".')
    CommunityMember.objects.filter(community=community, user=target).delete()
