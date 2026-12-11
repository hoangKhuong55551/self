"""Thi đua: bảng xếp hạng bạn bè (tôn trọng quyền riêng tư) và vòng đời của một thử thách."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import XPEvent
from productivity.models import Goal, Habit, HabitLog, PomodoroSession, Task
from social import arena, services
from social.models import Challenge, ChallengeMember, Friendship, Notification
from social.services import SocialError

User = get_user_model()
Status = ChallengeMember.Status


def befriend(a, b):
    Friendship.objects.create(requester=a, addressee=b, status=Friendship.Status.ACCEPTED)


def give_xp(user, amount, key, days_ago=0):
    event = XPEvent.objects.create(user=user, key=key, amount=amount)
    if days_ago:
        XPEvent.objects.filter(pk=event.pk).update(created_at=timezone.now() - timedelta(days=days_ago))


class ArenaBase(TestCase):
    def setUp(self):
        self.me = User.objects.create_user('toi', password='password123', first_name='Tôi')
        self.an = User.objects.create_user('an', password='password123', first_name='An')
        self.binh = User.objects.create_user('binh', password='password123', first_name='Bình')
        self.stranger = User.objects.create_user('la', password='password123')
        befriend(self.me, self.an)
        befriend(self.binh, self.me)
        self.today = timezone.localdate()
        self.client.force_login(self.me)


class LeaderboardTest(ArenaBase):
    def test_ranks_me_and_friends_by_xp_with_ties(self):
        give_xp(self.me, 50, 'a')
        give_xp(self.an, 80, 'a')
        give_xp(self.binh, 50, 'a')
        give_xp(self.stranger, 999, 'a')
        board = arena.leaderboard(self.me, 'xp', 'all')
        self.assertEqual([(r['person'].username, r['rank'], r['score']) for r in board['rows']],
                         [('an', 1, 80), ('toi', 2, 50), ('binh', 2, 50)])
        self.assertEqual(board['me']['rank'], 2)
        self.assertEqual(board['rows'][1]['percent'], 62)   # 50/80

    def test_period_limits_what_counts(self):
        give_xp(self.me, 10, 'now')
        give_xp(self.me, 500, 'old', days_ago=40)
        self.assertEqual(arena.leaderboard(self.me, 'xp', 'week')['me']['score'], 10)
        self.assertEqual(arena.leaderboard(self.me, 'xp', 'month')['me']['score'], 10)
        self.assertEqual(arena.leaderboard(self.me, 'xp', 'all')['me']['score'], 510)

    def test_negative_xp_is_not_counted(self):
        give_xp(self.me, 30, 'a')
        give_xp(self.me, -20, 'penalty')
        self.assertEqual(arena.leaderboard(self.me, 'xp', 'all')['me']['score'], 30)

    def test_friend_who_hides_activity_is_left_out(self):
        self.an.profile.privacy = {'activity': 'me'}
        self.an.profile.save(update_fields=['privacy'])
        give_xp(self.an, 80, 'a')
        board = arena.leaderboard(self.me, 'xp', 'all')
        self.assertNotIn('an', [r['person'].username for r in board['rows']])
        self.assertEqual(board['hidden_friends'], 1)
        response = self.client.get(reverse('social:arena'), {'period': 'all'})
        self.assertNotContains(response, '@an')
        self.assertContains(response, '1 người bạn đang để kín')

    def test_other_metrics_count_real_activity(self):
        goal = Goal.objects.create(user=self.an, title='G')
        task = Task.objects.create(goal=goal, title='T', status='done', completed_at=timezone.now())
        Task.objects.create(goal=goal, title='T2')
        PomodoroSession.objects.create(task=task, start_time=timezone.now(), duration_minutes=25, completed=True)
        PomodoroSession.objects.create(task=task, start_time=timezone.now(), duration_minutes=25, completed=False)
        habit = Habit.objects.create(user=self.an, name='H')
        HabitLog.objects.create(habit=habit, date=self.today, completed=True)
        ids = [self.me.pk, self.an.pk]
        self.assertEqual(arena.scores('task', ids, None, self.today), {self.me.pk: 0, self.an.pk: 1})
        self.assertEqual(arena.scores('focus', ids, None, self.today)[self.an.pk], 25)
        self.assertEqual(arena.scores('habit', ids, self.today, self.today)[self.an.pk], 1)
        self.assertEqual(arena.scores('words', ids, None, self.today), {self.me.pk: 0, self.an.pk: 0})

    def test_bad_query_values_fall_back(self):
        response = self.client.get(reverse('social:arena'), {'metric': 'hack', 'period': 'x'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual((response.context['board']['metric'], response.context['board']['period']), ('xp', 'week'))


class ChallengeTest(ArenaBase):
    def _create(self, **kwargs):
        data = {'title': 'Tuần chăm chỉ', 'metric': 'xp', 'days': 7, 'friend_ids': [self.an.pk, self.binh.pk]}
        data.update(kwargs)
        return arena.create_challenge(self.me, data['title'], data['metric'], data['days'], data['friend_ids'])

    def test_create_invites_friends_only_and_notifies_them(self):
        challenge = self._create(friend_ids=[self.an.pk, self.stranger.pk, 'x'])
        self.assertEqual(challenge.end_date, self.today + timedelta(days=6))
        statuses = {m.user.username: m.status for m in challenge.members.select_related('user')}
        self.assertEqual(statuses, {'toi': Status.JOINED, 'an': Status.INVITED})
        alert = Notification.objects.get(recipient=self.an)
        self.assertEqual((alert.kind, alert.challenge_id, alert.text), ('challenge', challenge.pk, 'Tuần chăm chỉ'))
        self.assertEqual(services.counts(self.an)['challenges'], 1)

    def test_create_validation(self):
        for kwargs in ({'title': '   '}, {'metric': 'money'}, {'days': 5}, {'days': 'x'},
                       {'friend_ids': []}, {'friend_ids': [self.stranger.pk]}):
            with self.subTest(kwargs=kwargs), self.assertRaises(SocialError):
                self._create(**kwargs)
        self.assertFalse(Challenge.objects.exists())

    def test_invitee_sees_no_scores_until_accepting(self):
        challenge = self._create()
        give_xp(self.me, 70, 'a')
        self.client.force_login(self.an)
        url = reverse('social:challenge', args=[challenge.pk])
        response = self.client.get(url)
        self.assertIsNone(response.context['board'])
        self.assertNotContains(response, 'rank-row')
        self.client.post(reverse('social:challenge_action', args=[challenge.pk, 'accept']))
        response = self.client.get(url)
        self.assertEqual([(r['person'].username, r['score']) for r in response.context['board']['rows']],
                         [('toi', 70), ('an', 0)])
        self.assertEqual([p.username for p in response.context['board']['waiting']], ['binh'])

    def test_only_activity_inside_the_window_counts(self):
        challenge = self._create()
        arena.respond(self.an, challenge, True)
        give_xp(self.an, 40, 'in')
        give_xp(self.an, 900, 'before', days_ago=3)
        rows = arena.standings(challenge, self.me)['rows']
        self.assertEqual(rows[0]['person'], self.an)
        self.assertEqual(rows[0]['score'], 40)

    def test_decline_hides_challenge_and_removes_the_alert(self):
        challenge = self._create()
        self.client.force_login(self.an)
        self.client.post(reverse('social:challenge_action', args=[challenge.pk, 'decline']))
        self.assertEqual(self.client.get(reverse('social:challenge', args=[challenge.pk])).status_code, 404)
        self.assertFalse(Notification.objects.filter(recipient=self.an).exists())
        with self.assertRaises(SocialError):
            arena.respond(self.an, challenge, True)

    def test_outsider_cannot_view_or_act(self):
        challenge = self._create(friend_ids=[self.an.pk])
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(reverse('social:challenge', args=[challenge.pk])).status_code, 404)
        for action in ('accept', 'decline', 'leave', 'delete'):
            response = self.client.post(reverse('social:challenge_action', args=[challenge.pk, action]))
            self.assertEqual(response.status_code, 404)
        self.assertTrue(Challenge.objects.filter(pk=challenge.pk).exists())

    def test_leave_and_delete_rules(self):
        challenge = self._create()
        arena.respond(self.an, challenge, True)
        with self.assertRaises(SocialError):
            arena.leave(self.me, challenge)                 # người tạo không rời được
        with self.assertRaises(SocialError):
            arena.delete_challenge(self.an, challenge)      # người khác không xoá được
        arena.leave(self.an, challenge)
        self.assertNotIn(self.an, [r['person'] for r in arena.standings(challenge, self.me)['rows']])
        self.client.post(reverse('social:challenge_action', args=[challenge.pk, 'delete']))
        self.assertFalse(Challenge.objects.exists())
        self.assertFalse(Notification.objects.filter(recipient=self.binh).exists())

    def test_ended_challenge_names_the_winner_and_refuses_late_joiners(self):
        challenge = self._create(days=3)
        arena.respond(self.an, challenge, True)
        give_xp(self.an, 60, 'a')
        give_xp(self.me, 20, 'a')
        later = self.today + timedelta(days=5)
        board = arena.standings(challenge, self.me, today=later)
        self.assertTrue(board['ended'])
        self.assertEqual([r['person'] for r in board['winners']], [self.an])
        Challenge.objects.filter(pk=challenge.pk).update(start_date=self.today - timedelta(days=9),
                                                         end_date=self.today - timedelta(days=2))
        challenge.refresh_from_db()
        with self.assertRaises(SocialError):
            arena.respond(self.binh, challenge, True)
        overview = arena.overview(self.me)
        self.assertEqual((overview['active'], [c.pk for c in overview['ended']]), ([], [challenge.pk]))
        self.assertEqual(arena.pending_invites(self.binh), 0)

    def test_blocked_people_disappear_from_each_others_view(self):
        challenge = self._create()
        arena.respond(self.an, challenge, True)
        arena.respond(self.binh, challenge, True)
        services.block(self.an, self.binh)
        self.assertNotIn(self.binh, [r['person'] for r in arena.standings(challenge, self.an)['rows']])
        self.assertIn(self.binh, [r['person'] for r in arena.standings(challenge, self.me)['rows']])
        services.block(self.an, self.me)       # chặn người tạo: thử thách biến mất với an
        self.assertEqual(arena.get_challenge(self.an, challenge.pk), (None, None))

    def test_limit_on_running_challenges(self):
        for i in range(arena.MAX_ACTIVE_CREATED):
            self._create(title=f'Thử thách {i}')
        with self.assertRaises(SocialError):
            self._create(title='Quá tay')

    def test_pages_and_form(self):
        response = self.client.post(reverse('social:challenge_new'), {
            'title': 'Đua Pomodoro', 'metric': 'focus', 'days': '14', 'friends': [str(self.an.pk)]})
        challenge = Challenge.objects.get()
        self.assertRedirects(response, reverse('social:challenge', args=[challenge.pk]))
        self.assertContains(self.client.get(reverse('social:arena')), 'Đua Pomodoro')
        self.client.force_login(self.an)
        response = self.client.get(reverse('social:arena'))
        self.assertContains(response, 'Lời mời thử thách')
        self.assertContains(self.client.get(reverse('social:alerts')), 'mời bạn tham gia một thử thách')
        response = self.client.post(reverse('social:challenge_new'), {'title': '', 'metric': 'xp', 'days': '7'})
        self.assertRedirects(response, reverse('social:arena') + '#new-challenge', fetch_redirect_response=False)
