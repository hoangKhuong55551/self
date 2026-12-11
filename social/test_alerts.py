"""Thông báo trong chuông, thích / theo dõi trang cá nhân, chia sẻ bình luận."""
from django.urls import reverse

from . import alerts, posts, services
from .models import Follow, Notification, Post, ProfileLike
from .test_features import Base

Kind = Notification.Kind


class AlertTests(Base):
    def setUp(self):
        super().setUp()
        self.item = self.post(self.an, 'bài của An', 'public')

    def kinds(self, user):
        # Thông báo đã gỡ còn nằm trong bảng một lúc (để chống gửi lại) nhưng không hiện với người dùng
        return list(Notification.objects.filter(recipient=user, retracted_at__isnull=True)
                    .values_list('kind', flat=True))

    def test_reacting_notifies_once_and_removing_it_takes_the_alert_back(self):
        posts.react(self.binh, self.item, 'like')
        posts.react(self.binh, self.item, 'love')          # đổi cảm xúc: không báo thêm
        alert = Notification.objects.get(recipient=self.an)
        self.assertEqual((alert.kind, alert.actor, alert.text), (Kind.POST_REACT, self.binh, '❤️'))
        posts.react(self.binh, self.item, 'love')          # gỡ cảm xúc
        self.assertEqual(self.kinds(self.an), [])

    def test_own_actions_do_not_notify(self):
        posts.react(self.an, self.item, 'like')
        comment = posts.add_comment(self.an, self.item, 'tự bình luận')
        posts.react_comment(self.an, comment, 'like')
        self.assertEqual(Notification.objects.count(), 0)

    def test_comment_reply_and_comment_reaction(self):
        root = posts.add_comment(self.binh, self.item, 'bình luận gốc')
        self.assertEqual(self.kinds(self.an), [Kind.COMMENT])
        posts.add_comment(self.chi, self.item, 'trả lời', parent_id=root.pk)
        self.assertEqual(self.kinds(self.binh), [Kind.REPLY])
        self.assertEqual(sorted(self.kinds(self.an)), [Kind.COMMENT, Kind.COMMENT])
        posts.react_comment(self.an, root, 'haha')
        self.assertEqual(sorted(self.kinds(self.binh)), [Kind.COMMENT_REACT, Kind.REPLY])

    def test_sharing_a_post_and_a_comment(self):
        comment = posts.add_comment(self.binh, self.item, 'câu hay')
        posts.share_post(self.chi, self.item, '', 'friends')
        response = self.as_user(self.chi).post(reverse('social:comment_quote', args=[comment.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertIn(Kind.POST_SHARE, self.kinds(self.an))
        self.assertEqual(self.kinds(self.binh), [Kind.COMMENT_SHARE])
        share = Post.objects.get(shared_comment=comment)
        self.assertEqual((share.author, share.shared), (self.chi, self.item))
        # Lượt chia sẻ bình luận hiện câu bình luận và không tính vào số lượt chia sẻ bài viết
        shown = posts.decorate([posts.base_queryset().get(pk=share.pk)], self.an)[0]
        self.assertEqual(shown.quoted, comment)
        self.assertEqual(posts.decorate([self.item], self.an)[0].share_count, 1)
        self.assertContains(self.as_user(self.an).get(reverse('social:post', args=[share.pk])), 'câu hay')

    def test_blocked_people_do_not_notify_each_other(self):
        posts.react(self.binh, self.item, 'like')
        services.block(self.an, self.binh)
        self.assertEqual(self.kinds(self.an), [])
        self.assertIsNone(alerts.send(self.an, self.binh, Kind.POST_REACT, post=self.item))

    def test_many_people_are_grouped_into_one_line(self):
        for person in (self.binh, self.chi, self.dung):
            posts.react(person, self.item, 'like')
            services.set_follow(person, self.an, True)
        items = alerts.recent(self.an)
        self.assertEqual(len(items), 2)
        by_phrase = {item['phrase']: item for item in items}
        follow = by_phrase['đã bắt đầu theo dõi bạn']
        self.assertEqual((follow['name'], follow['count']), ('dung, Lê Chi và 1 người khác', 3))
        self.assertEqual(by_phrase['đã bày tỏ cảm xúc về bài viết của bạn']['count'], 3)
        services.set_follow(self.dung, self.an, False)
        follow = [item for item in alerts.recent(self.an) if item['phrase'] == follow['phrase']][0]
        self.assertEqual(follow['name'], 'Lê Chi và Trần Bình')

    def test_bell_clears_the_badge_and_a_click_marks_that_alert_read(self):
        posts.react(self.binh, self.item, 'like')
        self.assertEqual(services.counts(self.an)['alerts'], 1)
        response = self.client.get(reverse('social:alerts'), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertContains(response, 'đã bày tỏ cảm xúc về bài viết của bạn')
        self.assertContains(response, 'is-unread')
        # Mở chuông: huy hiệu hết đếm, nhưng thông báo vẫn in đậm cho tới khi được bấm vào
        self.assertEqual(self.client.get(reverse('social:counts')).json()['alerts'], 0)
        self.assertContains(self.client.get(reverse('social:alerts')), 'is-unread')
        alert = Notification.objects.get(recipient=self.an)
        opened = self.client.get(reverse('social:alert_open', args=[alert.pk]))
        self.assertRedirects(opened, reverse('social:post', args=[self.item.pk]), fetch_redirect_response=False)
        self.assertNotContains(self.client.get(reverse('social:alerts')), 'is-unread')

    def test_followers_hear_about_new_posts_they_can_see(self):
        services.set_follow(self.binh, self.an, True)      # bạn bè
        services.set_follow(self.dung, self.an, True)      # người lạ
        Notification.objects.all().delete()
        self.post(self.an, 'chỉ bạn bè', 'friends')
        self.assertEqual(list(Notification.objects.values_list('recipient__username', 'kind')),
                         [('binh', Kind.NEW_POST)])
        self.post(self.an, 'công khai', 'public')
        self.post(self.an, 'riêng tư', 'me')
        self.assertEqual(Notification.objects.filter(recipient=self.dung).count(), 1)


class ProfileFanTests(Base):
    def act(self, action, username='binh'):
        return self.client.post(reverse('social:friend_action', args=[username, action]))

    def test_like_and_follow_show_counts_to_visitor_and_owner(self):
        self.act('like')
        self.act('like')                                   # bấm hai lần vẫn là một lượt
        self.act('follow')
        self.assertEqual((ProfileLike.objects.count(), Follow.objects.count()), (1, 1))
        self.assertEqual(sorted(Notification.objects.filter(recipient=self.binh).values_list('kind', flat=True)),
                         [Kind.FOLLOW, Kind.PROFILE_LIKE])
        page = self.client.get(reverse('social:profile', args=['binh']))
        self.assertContains(page, 'Đã có <strong class="text-white">1</strong> người thích trang cá nhân này')
        self.assertContains(page, 'Đã thích')
        self.assertContains(page, 'Đang theo dõi')
        own = self.as_user(self.binh).get(reverse('social:profile', args=['binh']))
        self.assertContains(own, 'Bạn có <strong class="text-white">1</strong> lượt thích trang cá nhân')
        self.assertContains(own, 'Bạn có <strong class="text-white">1</strong> người theo dõi')
        self.assertNotContains(own, 'Đã thích')

    def test_unlike_unfollow_and_self(self):
        self.act('like')
        self.act('follow')
        self.act('unlike')
        self.act('unfollow')
        shown = Notification.objects.filter(retracted_at__isnull=True).count()
        self.assertEqual((ProfileLike.objects.count(), Follow.objects.count(), shown), (0, 0, 0))
        self.assertEqual(alerts.unread_count(self.binh), 0)
        self.act('like', 'an')
        self.assertEqual(ProfileLike.objects.count(), 0)

    def test_block_removes_likes_and_follows(self):
        self.act('like')
        services.set_follow(self.binh, self.an, True)
        self.act('block')
        self.assertEqual((ProfileLike.objects.count(), Follow.objects.count()), (0, 0))
