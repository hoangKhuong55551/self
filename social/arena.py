"""
Thi đua: bảng xếp hạng giữa bạn bè và các thử thách có thời hạn.

Điểm luôn tính từ dữ liệu thật (XP, Pomodoro, thói quen, task, từ vựng) lúc xem, không lưu riêng.
Quyền riêng tư:
- Bảng xếp hạng chỉ gồm mình và những người bạn cho bạn bè xem mục "Hoạt động" (social/privacy.py).
- Thử thách: ai bấm tham gia là đồng ý cho những người cùng thử thách thấy đúng chỉ số đó trong
  đúng khoảng ngày của thử thách. Người được mời mà chưa nhận lời thì không lộ số liệu nào.
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

from . import alerts, privacy, services
from .models import Challenge, ChallengeMember, Notification
from .services import SocialError

User = get_user_model()
Metric = Challenge.Metric
Status = ChallengeMember.Status

# chỉ số -> (tên ngắn, đơn vị, icon)
METRICS = {
    Metric.XP: ('XP', 'XP', 'bi-lightning-charge-fill'),
    Metric.FOCUS: ('Tập trung', 'phút', 'bi-stopwatch-fill'),
    Metric.HABIT: ('Thói quen', 'lượt', 'bi-fire'),
    Metric.TASK: ('Task', 'task', 'bi-check2-square'),
    Metric.WORDS: ('Từ vựng', 'từ', 'bi-translate'),
}
PERIODS = {'week': 'Tuần này', 'month': 'Tháng này', 'all': 'Từ trước tới nay'}
DURATIONS = (3, 7, 14, 30)          # số ngày của một thử thách
MAX_INVITES = 20
MAX_ACTIVE_CREATED = 10             # số thử thách đang chạy một người được tạo


def period_range(period, today=None):
    """(ngày đầu, ngày cuối) của kỳ xếp hạng; 'all' không giới hạn ngày đầu."""
    today = today or timezone.localdate()
    if period == 'month':
        return today.replace(day=1), today
    if period == 'all':
        return None, today
    return today - timedelta(days=today.weekday()), today


def _totals(queryset, user_field, date_field, start, end, value):
    """{user_id: tổng} của một bảng dữ liệu trong khoảng ngày."""
    if start is not None:
        queryset = queryset.filter(**{f'{date_field}__gte': start})
    queryset = queryset.filter(**{f'{date_field}__lte': end})
    return {row[user_field]: row['total'] or 0
            for row in queryset.values(user_field).annotate(total=value).order_by()}


def scores(metric, user_ids, start, end):
    """{user_id: điểm} của từng người theo chỉ số, trong khoảng [start, end] (start None: từ đầu)."""
    from core.models import XPEvent
    from english.models import TermProgress
    from productivity.models import HabitLog, PomodoroSession, Task
    from toeic.models import WordProgress

    user_ids = list(user_ids)
    if metric == Metric.XP:
        found = _totals(XPEvent.objects.filter(user_id__in=user_ids, amount__gt=0),
                        'user_id', 'created_at__date', start, end, Sum('amount'))
    elif metric == Metric.FOCUS:
        found = _totals(PomodoroSession.objects.filter(task__goal__user_id__in=user_ids, completed=True),
                        'task__goal__user_id', 'start_time__date', start, end, Sum('duration_minutes'))
    elif metric == Metric.HABIT:
        found = _totals(HabitLog.objects.filter(habit__user_id__in=user_ids, completed=True),
                        'habit__user_id', 'date', start, end, Count('id'))
    elif metric == Metric.TASK:
        found = _totals(Task.objects.filter(goal__user_id__in=user_ids, status=Task.Status.DONE),
                        'goal__user_id', 'completed_at__date', start, end, Count('id'))
    elif metric == Metric.WORDS:
        found = _totals(WordProgress.objects.filter(user_id__in=user_ids),
                        'user_id', 'learned_at__date', start, end, Count('id'))
        for user_id, total in _totals(TermProgress.objects.filter(user_id__in=user_ids),
                                      'user_id', 'learned_at__date', start, end, Count('id')).items():
            found[user_id] = found.get(user_id, 0) + total
    else:
        raise ValueError(metric)
    return {user_id: int(found.get(user_id, 0)) for user_id in user_ids}


def _standings(people, points, viewer):
    """Xếp hạng theo điểm giảm dần; bằng điểm thì cùng hạng (1, 2, 2, 4). Hàng của người xem được đánh dấu."""
    rows = sorted(({'person': p, 'score': points.get(p.pk, 0), 'is_me': p.pk == viewer.pk} for p in people),
                  key=lambda r: (-r['score'], not r['is_me'], services.display_name(r['person']).casefold()))
    top = rows[0]['score'] if rows else 0
    rank = 0
    for index, row in enumerate(rows, start=1):
        if index == 1 or row['score'] != rows[index - 2]['score']:
            rank = index
        row['rank'] = rank
        row['percent'] = round(row['score'] / top * 100) if top else 0
    return rows


def ranked_friends(user):
    """Bạn bè xuất hiện trên bảng xếp hạng của `user`: những người cho bạn bè xem mục Hoạt động."""
    return [friend for friend in services.friends_of(user)
            if privacy.can_see(friend.profile, 'activity', 'friends')]


def leaderboard(user, metric=Metric.XP, period='week', today=None):
    metric = metric if metric in METRICS else Metric.XP
    period = period if period in PERIODS else 'week'
    start, end = period_range(period, today)
    friends = ranked_friends(user)
    user = User.objects.select_related('profile').get(pk=user.pk)
    people = [user, *friends]
    rows = _standings(people, scores(metric, [p.pk for p in people], start, end), user)
    return {
        'rows': rows, 'metric': metric, 'period': period, 'start': start, 'end': end,
        'unit': METRICS[metric][1], 'me': next(r for r in rows if r['is_me']),
        'hidden_friends': len(services.friend_ids(user)) - len(friends),
        'visible_to_friends': privacy.can_see(user.profile, 'activity', 'friends'),
    }


# ─── Thử thách ───

def phase(challenge, today=None):
    today = today or timezone.localdate()
    return 'ended' if today > challenge.end_date else 'active'


def _membership(challenge, user):
    return ChallengeMember.objects.filter(challenge=challenge, user=user).first()


def get_challenge(user, challenge_id):
    """Thử thách cùng tư cách của `user` trong đó; None nếu không tồn tại, chưa được mời hoặc đã từ chối."""
    member = (ChallengeMember.objects.filter(challenge_id=challenge_id, user=user)
              .exclude(status=Status.DECLINED).select_related('challenge__creator__profile').first())
    if member is None or services.is_blocked(user, member.challenge.creator):
        return None, None
    return member.challenge, member


@transaction.atomic
def create_challenge(user, title, metric, days, friend_ids, today=None):
    today = today or timezone.localdate()
    title = ' '.join((title or '').split())[:80]
    if not title:
        raise SocialError('Hãy đặt tên cho thử thách.')
    if metric not in METRICS:
        raise SocialError('Chỉ số thi đua không hợp lệ.')
    try:
        days = int(days)
    except (TypeError, ValueError):
        days = 0
    if days not in DURATIONS:
        raise SocialError('Thời lượng thử thách không hợp lệ.')
    wanted = set()
    for raw in friend_ids:
        if str(raw).isdigit():
            wanted.add(int(raw))
    invitees = list(User.objects.filter(pk__in=wanted & services.friend_ids(user), is_active=True))
    if not invitees:
        raise SocialError('Chọn ít nhất một người bạn để mời.')
    if len(invitees) > MAX_INVITES:
        raise SocialError(f'Mỗi thử thách mời tối đa {MAX_INVITES} người.')
    running = Challenge.objects.filter(creator=user, end_date__gte=today).count()
    if running >= MAX_ACTIVE_CREATED:
        raise SocialError(f'Bạn đang có {running} thử thách chưa kết thúc. Đợi một thử thách xong rồi tạo tiếp.')

    challenge = Challenge.objects.create(creator=user, title=title, metric=metric, start_date=today,
                                         end_date=today + timedelta(days=days - 1))
    now = timezone.now()
    ChallengeMember.objects.create(challenge=challenge, user=user, status=Status.JOINED, responded_at=now)
    ChallengeMember.objects.bulk_create([ChallengeMember(challenge=challenge, user=f) for f in invitees])
    for friend in invitees:
        alerts.send(friend, user, Notification.Kind.CHALLENGE, text=challenge.title, challenge=challenge)
    return challenge


def _forget_invite(challenge, user):
    Notification.objects.filter(recipient=user, challenge=challenge).delete()


def respond(user, challenge, accept):
    """Nhận lời hoặc từ chối lời mời đang chờ."""
    member = _membership(challenge, user)
    if member is None or member.status != Status.INVITED:
        raise SocialError('Lời mời này không còn hiệu lực.')
    if accept and phase(challenge) == 'ended':
        raise SocialError('Thử thách đã kết thúc.')
    member.status = Status.JOINED if accept else Status.DECLINED
    member.responded_at = timezone.now()
    member.save(update_fields=['status', 'responded_at'])
    if not accept:
        _forget_invite(challenge, user)
    services.bump_counts(user.pk)
    return member


def leave(user, challenge):
    """Rời thử thách: số liệu của mình không còn hiện với người khác. Người tạo thì phải xoá cả thử thách."""
    member = _membership(challenge, user)
    if member is None or member.status != Status.JOINED:
        raise SocialError('Bạn không ở trong thử thách này.')
    if challenge.creator_id == user.pk:
        raise SocialError('Bạn là người tạo: hãy xoá thử thách thay vì rời đi.')
    member.status = Status.DECLINED
    member.responded_at = timezone.now()
    member.save(update_fields=['status', 'responded_at'])
    _forget_invite(challenge, user)


def delete_challenge(user, challenge):
    if challenge.creator_id != user.pk:
        raise SocialError('Chỉ người tạo mới xoá được thử thách.')
    challenge.delete()


def standings(challenge, viewer, today=None, hidden=None):
    """
    Bảng xếp hạng của thử thách: chỉ những người đã tham gia, bỏ người mà `viewer` và họ đã chặn nhau.
    `hidden`: id những người đó nếu nơi gọi đã có sẵn (đỡ truy vấn lại cho từng thử thách).
    """
    today = today or timezone.localdate()
    if hidden is None:
        hidden = services.blocked_ids(viewer)
    members = list(challenge.members.filter(user__is_active=True).select_related('user__profile'))
    joined = [m.user for m in members if m.status == Status.JOINED and m.user_id not in hidden]
    end = min(challenge.end_date, today)
    rows = _standings(joined, scores(challenge.metric, [p.pk for p in joined], challenge.start_date, end), viewer)
    ended = today > challenge.end_date
    winners = [r for r in rows if r['rank'] == 1 and r['score'] > 0] if ended else []
    total_days = (challenge.end_date - challenge.start_date).days + 1
    return {
        'rows': rows, 'unit': METRICS[challenge.metric][1], 'ended': ended, 'winners': winners,
        'waiting': [m.user for m in members if m.status == Status.INVITED and m.user_id not in hidden],
        'days_left': max((challenge.end_date - today).days, 0), 'total_days': total_days,
        'day_number': min((today - challenge.start_date).days + 1, total_days),
        'time_percent': min(round(((today - challenge.start_date).days + 1) / total_days * 100), 100),
    }


def overview(user, today=None):
    """Các thử thách của `user` cho trang Thi đua: lời mời đang chờ, đang chạy (kèm hạng của mình), đã kết thúc."""
    today = today or timezone.localdate()
    hidden = services.blocked_ids(user)
    memberships = (ChallengeMember.objects.filter(user=user).exclude(status=Status.DECLINED)
                   .exclude(challenge__creator_id__in=hidden)
                   .select_related('challenge__creator__profile')
                   .annotate(joined=Count('challenge__members', filter=Q(challenge__members__status=Status.JOINED))))
    invites, active, ended = [], [], []
    for member in memberships:
        challenge = member.challenge
        challenge.joined_count = member.joined
        challenge.metric_label, challenge.unit, challenge.icon = METRICS[challenge.metric]
        challenge.days_left = max((challenge.end_date - today).days, 0)
        if today > challenge.end_date:
            if member.status == Status.JOINED and (today - challenge.end_date).days <= 30:
                ended.append(challenge)
        elif member.status == Status.INVITED:
            invites.append(challenge)
        else:
            active.append(challenge)
    active.sort(key=lambda c: c.end_date)
    ended.sort(key=lambda c: c.end_date, reverse=True)
    ended = ended[:5]
    # Chỉ tính bảng xếp hạng cho những thử thách thật sự hiện ra
    for challenge in active + ended:
        board = standings(challenge, user, today, hidden)
        challenge.my_row = next((r for r in board['rows'] if r['is_me']), None)
        challenge.leader = board['rows'][0] if board['rows'] else None
    return {'invites': invites, 'active': active, 'ended': ended}


def pending_invites(user):
    """Số lời mời thử thách đang chờ (huy hiệu trên tab Thi đua)."""
    return (ChallengeMember.objects.filter(user=user, status=Status.INVITED, challenge__end_date__gte=timezone.localdate())
            .exclude(challenge__creator_id__in=services.blocked_ids(user)).count())
