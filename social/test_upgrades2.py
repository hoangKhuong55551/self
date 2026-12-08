"""
@nhắc tên và #hashtag, tìm bài, hai tab bảng tin và tải thêm bài bằng JS, chia sẻ bình luận, báo cáo vi phạm,
thu hồi / trả lời / cảm xúc tin nhắn, cấu hình máy chủ TURN cho cuộc gọi.
"""
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from . import alerts, communities, posts, reports, services, text
from .models import MessageReaction, Notification, Post, PostTag, Report, SavedPost
from .services import SocialError
from .test_features import WEBM
from .test_network import png
from .test_upgrades import XHR, Upgrade

User = get_user_model()
Kind = Notification.Kind


# ─── @nhắc tên và #hashtag ───

class TextTests(Upgrade):
    def test_mentions_are_found_but_emails_are_not(self):
        found = text.mentions('Chào @an, @binh. và @chi-le! gửi a@b.com, x/@y, @an lần nữa @')
        self.assertEqual(found, ['an', 'binh', 'chi-le'])
        self.assertEqual(len(text.mentions(' '.join(f'@u{i}' for i in range(30)))), text.MAX_MENTIONS)

    def test_tags_are_lowercased_unicode_and_skip_numbers(self):
        self.assertEqual(text.tags('#HọcTập mỗi ngày #học_tập #HỌCTẬP #1 #2026 a#b &#x27; #a'), ['họctập', 'học_tập'])
        self.assertEqual((text.clean_tag(' #HọcTập '), text.clean_tag('họctập'), text.clean_tag('# x'),
                          text.clean_tag('a b'), text.clean_tag('')), ('họctập', 'họctập', '', '', ''))

    def test_rich_text_links_mentions_and_tags_and_stays_escaped(self):
        html = text.rich('<script>alert(1)</script> @binh nói #Django rất hay: https://example.com/#top & "x" \'y\'')
        self.assertNotIn('<script>', html)
        self.assertIn('&lt;script&gt;', html)
        self.assertIn(f'<a href="{reverse("social:profile", args=["binh"])}" class="mention">@binh</a>', html)
        self.assertIn('class="hashtag">#Django</a>', html)
        self.assertIn('?q=%23django"', html)
        self.assertIn('href="https://example.com/#top"', html)
        self.assertEqual(html.count('class="hashtag"'), 1)          # #top trong đường link không bị bọc lần nữa
        self.assertNotIn('class="hashtag">#x27', html)              # thực thể HTML của dấu nháy không thành hashtag

    def test_rich_text_cannot_be_used_to_inject_markup(self):
        html = text.rich('@"onmouseover="alert(1) #"><img src=x> @an<b> #<i>x</i> @an"onclick=x')
        for bad in ('<img', '<b>', '<i>', '"onmouseover', '"onclick'):
            self.assertNotIn(bad, html)
        # Mọi thẻ còn lại trong kết quả đều là thẻ <a> do máy chủ dựng
        self.assertEqual({tag.split()[0].strip('<>/') for tag in text._HTML_TAG.findall(html)}, {'a'})

    def test_mention_notifies_people_who_can_see_the_post(self):
        item = self.post(self.an, 'Nhờ @binh và @dung xem, cả @an và @khongco nữa', 'friends')
        got = Notification.objects.filter(kind=Kind.MENTION)
        self.assertEqual([(n.recipient, n.post) for n in got], [(self.binh, item)])   # Dũng không xem được bài
        self.assertEqual(self.shown_alerts(self.binh), ['đã nhắc tới bạn trong một bài viết'])
        url = alerts.recent(self.binh)[0]['url']
        self.assertEqual(self.as_user(self.binh).get(url).status_code, 200)

    def test_mention_in_a_comment(self):
        item = self.post(self.an, 'bài', 'public')
        comment = posts.add_comment(self.binh, item, 'gọi @chi và @an vào xem')
        kinds = sorted(Notification.objects.values_list('recipient__username', 'kind'))
        # An là chủ bài: đã được báo "bình luận", không báo thêm "nhắc tên"
        self.assertEqual(kinds, [('an', 'comment'), ('chi', 'mention')])
        item_alert = alerts.recent(self.chi)[0]
        self.assertEqual(item_alert['phrase'], 'đã nhắc tới bạn trong một bình luận')
        self.assertIn(f'#comment-{comment.pk}', item_alert['url'])

    def test_blocked_people_are_not_notified(self):
        services.block(self.binh, self.an)
        self.post(self.an, 'này @binh', 'public')
        self.assertFalse(Notification.objects.filter(kind=Kind.MENTION).exists())

    def test_editing_only_notifies_newly_mentioned_people(self):
        item = self.post(self.an, 'nhờ @binh', 'public')
        posts.edit_post(self.an, item, 'nhờ @binh và @chi')
        self.assertEqual(sorted(Notification.objects.filter(kind=Kind.MENTION)
                                .values_list('recipient__username', flat=True)), ['binh', 'chi'])

    def test_post_and_comment_pages_render_links(self):
        item = self.post(self.binh, 'Học #Python với @an', 'public')
        posts.add_comment(self.an, item, 'cảm ơn @binh #vui')
        page = self.client.get(reverse('social:post', args=[item.pk]))
        self.assertContains(page, 'class="hashtag">#Python</a>')
        self.assertContains(page, 'class="hashtag">#vui</a>')
        self.assertContains(page, 'class="mention">@binh</a>')


class SearchTests(Upgrade):
    def setUp(self):
        super().setUp()
        self.public = self.post(self.dung, 'Học #Django mỗi ngày', 'public')
        self.friends = self.post(self.binh, 'Bí kíp #django của bạn bè', 'friends')
        self.hidden = self.post(self.dung, 'Chỉ mình tôi #django', 'me')
        self.other = self.post(self.chi, 'Nấu ăn #djangoreinhardt', 'public')

    def bodies(self, user, query):
        return [p.body for p in posts.search(user, query)[0]]

    def test_tag_search_is_exact_and_respects_visibility(self):
        self.assertEqual(self.bodies(self.an, '#Django'), ['Bí kíp #django của bạn bè', 'Học #Django mỗi ngày'])
        self.assertEqual(self.bodies(self.chi, '#django'), ['Học #Django mỗi ngày'])
        self.assertEqual(self.bodies(self.dung, '#django'), ['Chỉ mình tôi #django', 'Học #Django mỗi ngày'])

    def test_text_search(self):
        self.assertEqual(self.bodies(self.an, 'bí kíp'), ['Bí kíp #django của bạn bè'])
        self.assertEqual(self.bodies(self.an, '  nấu   ăn '), ['Nấu ăn #djangoreinhardt'])
        self.assertEqual(self.bodies(self.an, 'x'), [])             # quá ngắn
        self.assertEqual(self.bodies(self.an, '#'), [])
        self.assertEqual(self.bodies(self.an, 'chỉ mình tôi'), [])  # bài riêng tư của người khác

    def test_tags_are_kept_in_step_with_the_post(self):
        self.assertEqual(sorted(PostTag.objects.filter(post=self.public).values_list('tag', flat=True)), ['django'])
        posts.delete_post(self.dung, self.public)
        self.assertEqual(PostTag.objects.filter(tag='django').count(), 2)

    def test_trending_counts_only_visible_recent_posts(self):
        self.assertEqual(dict(posts.trending_tags(self.an)), {'django': 2, 'djangoreinhardt': 1})
        self.assertEqual(dict(posts.trending_tags(self.chi)), {'django': 1, 'djangoreinhardt': 1})
        Post.objects.update(created_at=timezone.now() - timedelta(days=30))
        self.assertEqual(posts.trending_tags(self.an), [])

    def test_search_page(self):
        url = reverse('social:search')
        r = self.client.get(url, {'q': '#django'})
        self.assertContains(r, 'Bí kíp')
        self.assertContains(r, 'Học ')
        self.assertNotContains(r, 'Chỉ mình tôi <a')        # bài riêng tư của Dũng
        self.assertContains(self.client.get(url), 'Nhập ít nhất 2 ký tự')
        self.assertContains(self.client.get(url, {'q': 'khongcogi'}), 'Không tìm thấy bài nào')
        self.assertContains(self.client.get(url, {'q': '<b>x'}), '&lt;b&gt;x')
        self.assertContains(self.client.get(reverse('social:feed')), '?q=%23django')   # thẻ chủ đề ở bảng tin
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_search_paging_keeps_the_query(self):
        Post.objects.bulk_create([Post(author=self.an, body=f'ghi chú {i}') for i in range(posts.PAGE_SIZE + 2)])
        r = self.client.get(reverse('social:search'), {'q': 'ghi chú'})
        _, more, _ = posts.search(self.an, 'ghi chú')
        self.assertContains(r, f'?q=ghi+ch%C3%BA&amp;before={more}')


# ─── Hai tab bảng tin, tải thêm bài bằng JS ───

class FeedTabTests(Upgrade):
    def bodies(self, user, tab):
        return [p.body for p in posts.feed(user, tab=tab)[0]]

    def test_followed_strangers_move_to_home(self):
        self.post(self.dung, 'Dũng công khai', 'public')
        self.assertEqual((self.bodies(self.an, 'home'), self.bodies(self.an, 'explore')), ([], ['Dũng công khai']))
        services.set_follow(self.an, self.dung, True)
        self.assertEqual((self.bodies(self.an, 'home'), self.bodies(self.an, 'explore')), (['Dũng công khai'], []))

    def test_communities_joined_go_home_others_go_to_explore(self):
        mine = communities.create(self.an, 'Của An')
        theirs = communities.create(self.dung, 'Của Dũng')
        secret = communities.create(self.dung, 'Kín của Dũng', is_private=True)
        posts.create_post(self.an, 'trong nhóm An', '', community=mine)
        posts.create_post(self.dung, 'trong nhóm Dũng', '', community=theirs)
        posts.create_post(self.dung, 'trong nhóm kín', '', community=secret)
        self.assertEqual(self.bodies(self.an, 'home'), ['trong nhóm An'])
        self.assertEqual(self.bodies(self.an, 'explore'), ['trong nhóm Dũng'])
        communities.join(self.an, theirs)
        self.assertEqual(self.bodies(self.an, 'home'), ['trong nhóm Dũng', 'trong nhóm An'])
        self.assertEqual(self.bodies(self.an, 'explore'), [])

    def test_a_post_never_shows_in_both_tabs_and_own_posts_stay_out_of_explore(self):
        club = communities.create(self.dung, 'Nhóm mở')
        communities.join(self.an, club)
        posts.create_post(self.an, 'bài An trong nhóm', '', community=club)
        communities.leave(self.an, club)        # rời rồi: bài của chính mình không hiện ở "Khám phá"
        self.post(self.an, 'bài riêng', 'me')
        self.post(self.binh, 'bạn bè', 'friends')
        self.post(self.dung, 'người lạ', 'public')
        home, explore = self.bodies(self.an, 'home'), self.bodies(self.an, 'explore')
        self.assertEqual((home, explore), (['bạn bè', 'bài riêng'], ['người lạ']))

    def test_blocked_people_are_in_neither_tab(self):
        self.post(self.dung, 'người lạ', 'public')
        services.block(self.an, self.dung)
        self.assertEqual((self.bodies(self.an, 'home'), self.bodies(self.an, 'explore')), ([], []))

    def test_tabs_render_and_unknown_tab_falls_back(self):
        self.post(self.dung, 'Dũng công khai', 'public')
        url = reverse('social:feed')
        self.assertNotContains(self.client.get(url), 'Dũng công khai')
        r = self.client.get(url, {'tab': 'explore'})
        self.assertContains(r, 'Dũng công khai')
        self.assertEqual(r.context['feed_tab'], 'explore')
        self.assertEqual(self.client.get(url, {'tab': 'xyz'}).context['feed_tab'], 'home')

    def test_more_link_keeps_the_tab_and_js_gets_only_the_next_cards(self):
        Post.objects.bulk_create([Post(author=self.dung, body=f'bài {i}', visibility='public')
                                  for i in range(posts.PAGE_SIZE + 2)])
        url = reverse('social:feed')
        _, more = posts.feed(self.an, tab='explore')
        page = self.client.get(url, {'tab': 'explore'})
        self.assertContains(page, f'href="?tab=explore&amp;before={more}"')
        part = self.client.get(url, {'tab': 'explore', 'before': more}, **XHR)
        self.assertNotContains(part, '<html')
        self.assertNotContains(part, 'id="composer"')
        self.assertContains(part, 'data-post=', count=2)
        self.assertNotContains(part, 'data-more')                   # hết bài: không còn nút tải thêm
        # Form trong thẻ tải thêm quay về trang đang đứng, không về URL ?before=
        self.assertContains(part, f'name="next" value="{url}?tab=explore"')
        self.assertNotContains(part, 'before=')
        full = self.client.get(url, {'tab': 'explore', 'before': more})   # không JS: vẫn là cả trang
        self.assertContains(full, '<html')

    def test_profile_saved_and_community_lists_page_the_same_way(self):
        club = communities.create(self.an, 'Nhóm')
        Post.objects.bulk_create([Post(author=self.an, body=f'bài {i}', visibility='public')
                                  for i in range(posts.PAGE_SIZE + 1)])
        Post.objects.bulk_create([Post(author=self.an, body=f'nhóm {i}', visibility='public', community=club)
                                  for i in range(posts.PAGE_SIZE + 1)])
        SavedPost.objects.bulk_create([SavedPost(user=self.an, post=p) for p in Post.objects.filter(community=None)])
        for url in (reverse('social:profile', args=['an']), reverse('social:saved'),
                    reverse('social:community', args=[club.pk])):
            page = self.client.get(url)
            self.assertContains(page, 'data-more')
            part = self.client.get(url, {'before': page.context['more']}, **XHR)
            self.assertNotContains(part, '<html')
            self.assertContains(part, 'data-post=', count=1)
        page = self.client.get(reverse('social:profile', args=['an']), {'tab': 'saved'})
        self.assertContains(page, '?tab=saved&amp;before=')


# ─── Chia sẻ bình luận có lời dẫn và chế độ hiển thị; hỏi lại trước khi xoá bình luận ───

class CommentFormTests(Upgrade):
    def test_share_a_comment_with_caption_and_audience(self):
        item = self.post(self.binh, 'bài', 'public')
        comment = posts.add_comment(self.binh, item, 'câu hay')
        page = self.client.get(reverse('social:post', args=[item.pk]))
        self.assertContains(page, 'Chia sẻ bình luận này lên trang của tôi')
        self.client.post(reverse('social:comment_quote', args=[comment.pk]),
                         {'body': 'Đồng ý với #ýnày', 'visibility': 'public'})
        share = Post.objects.get(is_share=True)
        self.assertEqual((share.body, share.visibility, share.shared_comment), ('Đồng ý với #ýnày', 'public', comment))
        self.assertEqual(list(share.tags.values_list('tag', flat=True)), ['ýnày'])

    def test_delete_asks_first_and_says_how_many_replies_go(self):
        item = self.post(self.an, 'bài', 'public')
        root = posts.add_comment(self.an, item, 'gốc')
        posts.add_comment(self.binh, item, 'trả lời 1', root.pk)
        posts.add_comment(self.binh, item, 'trả lời 2', root.pk)
        page = self.client.get(reverse('social:post', args=[item.pk]))
        self.assertContains(page, 'data-confirm="Xoá bình luận này và 2 câu trả lời của nó?"')
        self.assertContains(page, 'data-confirm="Xoá bình luận này?"', count=2)

    def test_cannot_reply_to_a_blocked_persons_comment(self):
        item = self.post(self.chi, 'bài', 'public')
        theirs = posts.add_comment(self.dung, item, 'của Dũng')
        services.block(self.an, self.dung)
        with self.assertRaises(SocialError):
            posts.add_comment(self.an, item, 'trả lời', theirs.pk)


# ─── Báo cáo vi phạm ───

class ReportTests(Upgrade):
    def setUp(self):
        super().setUp()
        self.item = self.post(self.binh, 'Bài quảng cáo ' + 'x' * 400, 'friends')
        self.comment = posts.add_comment(self.chi, self.post(self.an, 'bài của An', 'public'), 'bình luận xấu')

    def send(self, kind, target, reason='spam', **extra):
        return self.client.post(reverse('social:report'), {'kind': kind, 'target': target, 'reason': reason, **extra})

    def test_report_each_kind_of_thing(self):
        club = communities.create(self.dung, 'Nhóm xấu')
        self.send('post', self.item.pk, note='  spam   liên tục ')
        self.send('comment', self.comment.pk, reason='harassment')
        self.send('person', 'dung', reason='hate')
        self.send('community', club.pk, reason='other')
        rows = {r.target_kind: r for r in Report.objects.all()}
        self.assertEqual(set(rows), {'post', 'comment', 'person', 'community'})
        self.assertEqual((rows['post'].post, rows['post'].note, len(rows['post'].excerpt)),
                         (self.item, 'spam liên tục', 300))
        self.assertEqual((rows['comment'].comment, rows['comment'].excerpt), (self.comment, 'bình luận xấu'))
        self.assertEqual((rows['person'].person, rows['community'].community), (self.dung, club))
        self.assertTrue(all(r.reporter == self.an and r.status == 'open' for r in rows.values()))
        self.assertEqual(reports.open_count(), 4)

    def test_reply_tells_the_user_and_goes_back(self):
        r = self.client.post(reverse('social:report'), {'kind': 'post', 'target': self.item.pk, 'reason': 'spam',
                                                        'next': reverse('social:saved')}, follow=True)
        self.assertRedirects(r, reverse('social:saved'))
        self.assertContains(r, 'Đã gửi báo cáo')
        r = self.client.post(reverse('social:report'), {'kind': 'post', 'target': self.item.pk, 'reason': 'spam',
                                                        'next': 'https://evil.example/'})
        self.assertRedirects(r, reverse('social:feed'))
        out = self.client.post(reverse('social:report'), {'kind': 'post', 'target': self.item.pk}, **XHR)
        self.assertEqual((out.status_code, out.json()['ok']), (400, False))
        self.assertEqual(self.client.get(reverse('social:report')).status_code, 405)

    def test_cannot_report_what_you_cannot_see_or_your_own(self):
        self.as_user(self.dung)                 # người lạ: không thấy bài bạn bè của Bình
        self.send('post', self.item.pk)
        self.send('post', 999999)
        self.send('post', 'abc')
        self.send('person', 'dung')
        self.send('person', 'khongco')
        self.send('nothing', 1)
        self.send('post', self.comment.post_id, reason='khong-co')
        self.assertFalse(Report.objects.exists())
        self.as_user(self.chi)
        self.send('comment', self.comment.pk)   # bình luận của chính Chi
        self.assertFalse(Report.objects.exists())
        services.block(self.an, self.chi)
        with self.assertRaises(SocialError):    # đã chặn nhau: không còn thấy bình luận
            reports.file(self.an, 'comment', self.comment.pk, 'spam')

    def test_reporting_again_updates_the_open_report(self):
        self.send('post', self.item.pk, reason='spam')
        self.send('post', self.item.pk, reason='hate', note='đổi lý do')
        row = Report.objects.get()
        self.assertEqual((row.reason, row.note), ('hate', 'đổi lý do'))
        reports.close(row, self.an, Report.Status.DISMISSED)
        self.send('post', self.item.pk)
        self.assertEqual(Report.objects.count(), 2)                 # báo cáo trước đã đóng: tính là báo cáo mới

    def test_daily_limit(self):
        with mock.patch.object(reports, 'MAX_REPORTS_PER_DAY', 1):
            reports.file(self.an, 'post', self.item.pk, 'spam')
            with self.assertRaises(SocialError):
                reports.file(self.an, 'comment', self.comment.pk, 'spam')

    def test_buttons_are_only_on_other_peoples_content(self):
        page = self.client.get(reverse('social:post', args=[self.comment.post_id]))
        self.assertContains(page, 'id="reportModal"')
        self.assertContains(page, f'data-report="comment" data-report-id="{self.comment.pk}"')
        self.assertNotContains(page, 'data-report="post"')          # bài của chính An
        self.assertContains(self.client.get(reverse('social:profile', args=['binh'])), 'data-report="person"')
        self.assertNotContains(self.client.get(reverse('social:profile', args=['an'])), 'data-report="person"')
        self.assertContains(self.client.get(reverse('social:feed')),
                            f'data-report="post" data-report-id="{self.item.pk}"')

    def test_taking_content_down_closes_every_open_report_about_it(self):
        first = reports.file(self.an, 'post', self.item.pk, 'spam')
        second = reports.file(self.chi, 'post', self.post(self.binh, 'bài khác', 'public').pk, 'spam')
        self.befriend(self.chi, self.binh)
        third = reports.file(self.chi, 'post', self.item.pk, 'hate')
        self.assertTrue(reports.take_down(first, self.dung))
        self.assertFalse(Post.objects.filter(pk=self.item.pk).exists())
        for row in (first, second, third):
            row.refresh_from_db()
        self.assertEqual((first.status, third.status, second.status), ('resolved', 'resolved', 'open'))
        self.assertEqual((first.handled_by, first.post, first.excerpt[:13]), (self.dung, None, 'Bài quảng cáo'))
        self.assertFalse(reports.take_down(first, self.dung))       # nội dung đã không còn
        person = reports.file(self.an, 'person', 'dung', 'spam')
        self.assertFalse(reports.take_down(person, self.dung))      # báo cáo về người: không tự xoá gì
        self.assertTrue(User.objects.filter(username='dung').exists())

    def test_taking_a_comment_down(self):
        row = reports.file(self.an, 'comment', self.comment.pk, 'harassment')
        self.assertTrue(reports.take_down(row, self.dung))
        row.refresh_from_db()
        self.assertEqual((row.status, row.comment, row.excerpt), ('resolved', None, 'bình luận xấu'))
        self.assertTrue(Post.objects.filter(pk=self.comment.post_id).exists())   # chỉ bình luận bị gỡ

    def test_admin_pages_and_actions(self):
        boss = User.objects.create_superuser('boss', 'boss@example.com', 'password123')
        post_report = reports.file(self.an, 'post', self.item.pk, 'spam')
        person_report = reports.file(self.an, 'person', 'dung', 'hate')
        self.as_user(boss)
        listing = reverse('admin:social_report_changelist')
        self.assertContains(self.client.get(listing), 'Bài quảng cáo')
        self.assertEqual(self.client.get(reverse('admin:social_report_change', args=[post_report.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('admin:social_report_add')).status_code, 403)
        self.client.post(listing, {'action': 'take_down', '_selected_action': [post_report.pk, person_report.pk]})
        self.assertFalse(Post.objects.filter(pk=self.item.pk).exists())
        post_report.refresh_from_db()
        person_report.refresh_from_db()
        self.assertEqual((post_report.status, post_report.handled_by, person_report.status), ('resolved', boss, 'open'))
        self.client.post(listing, {'action': 'dismiss', '_selected_action': [person_report.pk]})
        person_report.refresh_from_db()
        self.assertEqual((person_report.status, person_report.handled_by), ('dismissed', boss))
        # Trang chi tiết vẫn mở được sau khi nội dung gốc đã bị xoá
        self.assertContains(self.client.get(reverse('admin:social_report_change', args=[post_report.pk])),
                            'Nội dung đã bị xoá')
        self.assertEqual(self.client.get(reverse('admin:social_community_changelist')).status_code, 200)

    def test_report_admin_is_staff_only(self):
        self.assertNotEqual(self.client.get(reverse('admin:social_report_changelist')).status_code, 200)


# ─── Tin nhắn: thu hồi, trả lời, cảm xúc ───

class MessageActionTests(Upgrade):
    def setUp(self):
        super().setUp()
        self.poll_url = reverse('social:thread_messages', args=['binh'])

    def do(self, message, action, **data):
        return self.client.post(reverse('social:message_action', args=[message.pk, action]), data, **XHR)

    def poll(self, since, user=None, url=None):
        if user:
            self.as_user(user)
        return self.client.get(url or self.poll_url, {'after': 10 ** 9, 'since': since}).json()

    def test_unsend_wipes_the_content_for_both_sides(self):
        message = services.send_message(self.an, self.binh, 'Tin gửi nhầm')
        out = self.do(message, 'unsend').json()
        self.assertEqual((out['ok'], out['message']['deleted'], out['message']['body']), (True, True, ''))
        message.refresh_from_db()
        self.assertEqual((message.body, message.is_deleted), ('', True))
        seen = services.serialize(message, self.binh)
        self.assertEqual((seen['deleted'], seen['body'], seen['attachment']), (True, '', None))
        self.assertEqual(services.conversations_of(self.binh)[0].preview, services.DELETED_TEXT)
        self.assertEqual(self.do(message, 'unsend').status_code, 200)       # bấm lần nữa: không lỗi

    def test_unsend_removes_the_file_from_storage(self):
        message = services.send_message(self.an, self.binh, 'kèm ảnh', png())
        storage, name = message.attachment.storage, message.attachment.name
        url = reverse('social:attachment', args=[message.pk])
        served = self.client.get(url)
        self.assertEqual(served.status_code, 200)
        # Đọc hết nội dung để file được đóng (Windows không cho xoá file còn đang mở). Không gọi thẳng
        # served.close(): nó phát request_finished, Django đóng luôn kết nối Postgres đang giữ transaction của test.
        b''.join(served.streaming_content)
        with self.captureOnCommitCallbacks(execute=True):
            self.do(message, 'unsend')
        self.assertFalse(storage.exists(name))
        self.assertEqual(self.client.get(url).status_code, 404)
        message.refresh_from_db()
        self.assertEqual((message.attachment.name, message.attachment_kind, message.attachment_name), ('', '', ''))
        message.delete()        # xoá dòng đã thu hồi không cố xoá file lần nữa

    def test_unsend_voice_sticker_and_shared_post(self):
        item = self.post(self.an, 'bài chia sẻ', 'public')
        voice = services.send_message(self.an, self.binh, '', SimpleUploadedFile('v.webm', WEBM), voice=True,
                                      duration=3)
        sticker = services.send_message(self.an, self.binh, '', sticker=services.stickers.STICKERS[0])
        shared = posts.send_in_message(self.an, item, 'u:binh', 'xem đi')
        for message in (voice, sticker, shared):
            services.unsend_message(self.an, message)
            message.refresh_from_db()
            out = services.serialize(message, self.binh)
            self.assertEqual((out['deleted'], out['sticker'], out['post'], out['attachment'], out['body']),
                             (True, '', None, None, ''))
            self.assertEqual((message.duration, message.shared_post_id), (0, None))

    def test_only_the_sender_unsends(self):
        message = services.send_message(self.an, self.binh, 'của An')
        self.as_user(self.binh)
        r = self.do(message, 'unsend')
        self.assertEqual((r.status_code, r.json()['ok']), (400, False))
        self.as_user(self.chi)                  # không ở trong cuộc trò chuyện: coi như tin không tồn tại
        self.assertEqual(self.do(message, 'unsend').status_code, 404)
        self.assertEqual(self.do(message, 'react', kind='like').status_code, 404)
        message.refresh_from_db()
        self.assertEqual(message.body, 'của An')
        self.assertFalse(MessageReaction.objects.exists())

    def test_bad_action_get_and_system_messages(self):
        message = services.send_message(self.an, self.binh, 'x')
        self.assertEqual(self.do(message, 'delete').status_code, 404)
        self.assertEqual(self.client.get(reverse('social:message_action', args=[message.pk, 'unsend'])).status_code, 405)
        group = services.create_group(self.an, 'Nhóm', [self.binh.pk, self.chi.pk])
        system = group.messages.get(is_system=True)
        self.assertEqual(self.do(system, 'unsend').status_code, 400)
        self.assertEqual(self.do(system, 'react', kind='like').status_code, 400)

    def test_the_other_side_learns_about_it_on_the_next_poll(self):
        message = services.send_message(self.an, self.binh, 'sẽ thu hồi')
        url = reverse('social:thread_messages', args=['an'])
        first = self.poll('', self.binh, url)
        self.assertEqual(first['changed'], [])
        self.as_user(self.an)
        self.do(message, 'unsend')
        second = self.poll(first['stamp'], self.binh, url)
        self.assertEqual([(m['id'], m['deleted'], m['body']) for m in second['changed']], [(message.pk, True, '')])
        later = f'{float(second["stamp"]) + 60:.3f}'    # lần hỏi sau đó một lúc: không nhắc lại nữa
        self.assertEqual(self.poll(later, self.binh, url)['changed'], [])
        self.assertEqual(self.poll('abc', self.binh, url)['changed'], [])
        self.assertEqual(self.poll('1e999', self.binh, url)['changed'], [])
        self.assertEqual(self.poll('nan', self.binh, url)['changed'], [])

    def test_react_toggle_change_and_summary(self):
        message = services.send_message(self.binh, self.an, 'tin vui')
        out = self.do(message, 'react', kind='love').json()['message']
        self.assertEqual((out['reactions'], out['my_reaction']), ([{'emoji': '❤️', 'n': 1}], 'love'))
        services.react_message(self.binh, message, 'haha')
        out = self.do(message, 'react', kind='haha').json()['message']          # đổi từ tim sang haha
        self.assertEqual((out['reactions'], out['my_reaction']), ([{'emoji': '😆', 'n': 2}], 'haha'))
        out = self.do(message, 'react', kind='haha').json()['message']          # bấm lại: gỡ
        self.assertEqual((out['reactions'], out['my_reaction']), ([{'emoji': '😆', 'n': 1}], ''))
        self.assertEqual(self.do(message, 'react', kind='xyz').status_code, 400)
        self.assertEqual(MessageReaction.objects.count(), 1)
        seen = services.serialize_many([message], self.binh)[0]
        self.assertEqual((seen['my_reaction'], seen['reactions']), ('haha', [{'emoji': '😆', 'n': 1}]))

    def test_reactions_reach_the_other_side_and_die_with_the_message(self):
        message = services.send_message(self.an, self.binh, 'x')
        first = self.poll('')
        services.react_message(self.binh, message, 'like')
        changed = self.poll(first['stamp'])['changed']
        self.assertEqual([(m['id'], m['reactions']) for m in changed], [(message.pk, [{'emoji': '👍', 'n': 1}])])
        services.unsend_message(self.an, message)
        self.assertFalse(MessageReaction.objects.exists())
        message.refresh_from_db()
        with self.assertRaises(SocialError):
            services.react_message(self.binh, message, 'like')

    def test_react_in_a_group_and_after_leaving(self):
        group = services.create_group(self.an, 'Nhóm', [self.binh.pk, self.chi.pk])
        message = services.send_group_message(self.binh, group, 'tin nhóm')
        self.assertEqual(self.do(message, 'react', kind='care').json()['message']['my_reaction'], 'care')
        services.react_message(self.chi, message, 'care')
        self.assertEqual(services.serialize(message, self.chi, group=True)['reactions'], [{'emoji': '🥰', 'n': 2}])
        changed = self.poll('0', self.chi, reverse('social:group_messages', args=[group.pk]))['changed']
        self.assertEqual([m['id'] for m in changed], [message.pk])
        services.leave_group(self.an, group)
        self.as_user(self.an)
        self.assertEqual(self.do(message, 'react', kind='like').status_code, 404)

    def test_reply_quotes_a_message_of_the_same_conversation(self):
        first = services.send_message(self.binh, self.an, 'Mai đi cà phê không?')
        send = reverse('social:thread_send', args=['binh'])
        out = self.client.post(send, {'body': 'Đi chứ', 'reply_to': first.pk}, **XHR).json()['message']
        self.assertEqual(out['reply'], {'id': first.pk, 'sender': 'Trần Bình', 'text': 'Mai đi cà phê không?'})
        elsewhere = services.send_message(self.an, self.chi, 'tin ở cuộc trò chuyện khác')
        for bad in (elsewhere.pk, 999999, 'abc', ''):
            out = self.client.post(send, {'body': 'x', 'reply_to': bad}, **XHR).json()['message']
            self.assertIsNone(out['reply'])
        photo = services.send_message(self.binh, self.an, '', png())
        reply = services.send_message(self.an, self.binh, 'đẹp', reply_to=photo.pk)
        self.assertEqual(services.serialize(reply, self.an)['reply']['text'], '📷 Ảnh')

    def test_reply_to_an_unsent_message_hides_the_old_text(self):
        first = services.send_message(self.binh, self.an, 'bí mật')
        reply = services.send_message(self.an, self.binh, 'ừ', reply_to=first.pk)
        services.unsend_message(self.binh, first)
        rows = self.client.get(self.poll_url, {'after': 0}).json()['messages']
        self.assertEqual(rows[-1]['reply']['text'], services.DELETED_TEXT)
        self.assertNotIn('bí mật', str(rows))
        services.unsend_message(self.an, reply)
        reply.refresh_from_db()
        self.assertIsNone(reply.reply_to)

    def test_reply_in_a_group_and_first_page_of_the_thread(self):
        group = services.create_group(self.an, 'Nhóm', [self.binh.pk, self.chi.pk])
        first = services.send_group_message(self.binh, group, 'ai đi?')
        r = self.client.post(reverse('social:group_send', args=[group.pk]), {'body': 'tôi', 'reply_to': first.pk},
                             **XHR)
        self.assertEqual(r.json()['message']['reply']['sender'], 'Trần Bình')
        chat = self.client.get(reverse('social:group', args=[group.pk])).context['chat']
        self.assertEqual(chat['messages'][-1]['reply']['text'], 'ai đi?')
        self.assertTrue(float(chat['stamp']) > 0)
        self.assertIn('__id__/__action__', chat['message_url'])
        self.assertEqual([r['kind'] for r in chat['reactions']], ['like', 'love', 'care', 'haha', 'sad', 'angry'])

    def test_serializing_a_page_does_not_query_per_message(self):
        for i in range(8):
            message = services.send_message(self.binh, self.an, f'tin {i}')
            services.react_message(self.an, message, 'like')
            services.send_message(self.an, self.binh, f'đáp {i}', reply_to=message.pk)
        rows = list(services.history(services.get_conversation(self.an, self.binh)))
        with self.assertNumQueries(2):
            out = services.serialize_many(rows, self.an)
        self.assertEqual((len(out), out[1]['reply']['text'], out[0]['my_reaction']), (16, 'tin 0', 'like'))

    def test_thread_page_without_js_shows_the_placeholder(self):
        message = services.send_message(self.an, self.binh, 'Nội dung đã xoá')
        services.unsend_message(self.an, message)
        page = self.client.get(reverse('social:thread', args=['binh']))
        self.assertContains(page, 'Tin nhắn đã thu hồi')
        self.assertNotContains(page, 'Nội dung đã xoá')


# ─── Cuộc gọi: máy chủ TURN cấu hình được ───

class IceServerTests(Upgrade):
    def chat(self):
        return self.client.get(reverse('social:thread', args=['binh'])).context['chat']

    def test_stun_only_by_default(self):
        servers = self.chat()['ice_servers']
        self.assertTrue(servers and all(url.startswith('stun:') for s in servers for url in s['urls']))

    @override_settings(WEBRTC_ICE_SERVERS=[{'urls': ['stun:stun.example.org']},
                                           {'urls': ['turn:turn.example.org:3478'], 'username': 'u',
                                            'credential': 'p'}])
    def test_turn_server_reaches_the_call_page(self):
        self.assertEqual(self.chat()['ice_servers'][1],
                         {'urls': ['turn:turn.example.org:3478'], 'username': 'u', 'credential': 'p'})
