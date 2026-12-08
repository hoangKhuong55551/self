"""Chặn, nhóm chat, sticker, tin nhắn thoại, gọi video, trả lời / cảm xúc bình luận, gửi bài qua tin nhắn, cộng đồng."""
import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from . import communities, posts, services
from .models import (Block, Call, Comment, CommentReaction, Community, CommunityMember, Conversation,
                     ConversationMember, Friendship, Message, Post)
from .services import SocialError
from .stickers import IMAGE_STICKERS, STICKERS

User = get_user_model()
SDP = 'v=0\r\no=- 1 2 IN IP4 127.0.0.1\r\n'
WEBM = b'\x1aE\xdf\xa3' + b'\x00' * 400


class Base(TestCase):
    def setUp(self):
        # Mỗi test một thư mục riêng: `test --parallel` chạy các lớp của file này ở nhiều tiến trình cùng lúc,
        # dùng chung một thư mục thì tiến trình xong trước sẽ xoá file của tiến trình còn đang chạy.
        self.tmp = tempfile.mkdtemp(prefix='lifeos-social-features-')
        self.override = override_settings(PRIVATE_MEDIA_ROOT=self.tmp)
        self.override.enable()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.addCleanup(self.override.disable)
        self.an = User.objects.create_user('an', password='password123', first_name='Nguyễn', last_name='An')
        self.binh = User.objects.create_user('binh', password='password123', first_name='Trần', last_name='Bình')
        self.chi = User.objects.create_user('chi', password='password123', first_name='Lê', last_name='Chi')
        self.dung = User.objects.create_user('dung', password='password123')
        self.befriend(self.an, self.binh)
        self.befriend(self.an, self.chi)
        self.client.force_login(self.an)

    def befriend(self, a, b):
        services.send_request(a, b)
        services.accept_request(b, a)

    def as_user(self, user):
        self.client.force_login(user)
        return self.client

    def post(self, author, body, visibility='friends', **extra):
        return posts.create_post(author, body, visibility, **extra)

    def feed_bodies(self, user):
        return [p.body for p in posts.feed(user)[0]]


class BlockTests(Base):
    def block(self, username='binh'):
        return self.client.post(reverse('social:friend_action', args=[username, 'block']))

    def test_block_ends_the_friendship_and_hides_both_people(self):
        self.post(self.an, 'bài của An', 'public')
        self.post(self.binh, 'bài của Bình', 'public')
        self.assertRedirects(self.block(), reverse('social:hub'))
        self.assertTrue(Block.objects.filter(blocker=self.an, blocked=self.binh).exists())
        self.assertFalse(Friendship.objects.filter(requester__in=[self.an, self.binh],
                                                   addressee__in=[self.an, self.binh]).exists())
        self.assertEqual(services.relation(self.an, self.binh), services.BLOCKED)
        self.assertEqual(services.relation(self.binh, self.an), services.NONE)
        # Không thấy bài của nhau, kể cả bài công khai
        self.assertEqual(self.feed_bodies(self.an), ['bài của An'])
        self.assertEqual(self.feed_bodies(self.binh), ['bài của Bình'])
        # Người bị chặn không tìm thấy, không mở được hồ sơ, không gửi được lời mời
        self.assertEqual(services.search_people(self.binh, 'an'), [])
        self.assertEqual(services.search_people(self.an, 'binh'), [])
        binh = self.as_user(self.binh)
        self.assertEqual(binh.get(reverse('social:profile', args=['an'])).status_code, 404)
        self.assertEqual(binh.post(reverse('social:friend_action', args=['an', 'add'])).status_code, 404)
        with self.assertRaises(SocialError):
            services.send_request(self.binh, self.an)
        with self.assertRaises(SocialError):
            services.send_request(self.an, self.binh)

    def test_blocked_list_and_unblock(self):
        self.block()
        page = self.client.get(reverse('social:blocked'))
        self.assertContains(page, 'Trần Bình')
        self.assertContains(page, reverse('social:friend_action', args=['binh', 'unblock']))
        self.assertNotContains(self.as_user(self.binh).get(reverse('social:blocked')), 'Nguyễn An')  # chỉ người chặn thấy
        # Người chặn vẫn mở được hồ sơ để bỏ chặn
        profile = self.as_user(self.an).get(reverse('social:profile', args=['binh']))
        self.assertContains(profile, 'Bỏ chặn')
        self.client.post(reverse('social:friend_action', args=['binh', 'unblock']))
        self.assertFalse(Block.objects.exists())
        self.assertEqual(services.relation(self.an, self.binh), services.NONE)  # bỏ chặn không tự kết bạn lại
        self.assertNotContains(self.client.get(reverse('social:blocked')),
                               reverse('social:friend_action', args=['binh', 'unblock']))

    def test_messages_stay_readable_but_sending_and_calling_stop(self):
        services.send_message(self.binh, self.an, 'Tin cũ')
        self.block()
        thread = self.client.get(reverse('social:thread', args=['binh']))
        self.assertContains(thread, 'Tin cũ')
        self.assertContains(thread, 'Bạn đã chặn người này')
        with self.assertRaises(SocialError):
            services.send_message(self.binh, self.an, 'còn đó không')
        binh = self.as_user(self.binh)
        self.assertEqual(binh.post(reverse('social:thread_send', args=['an']), {'body': 'x'},
                                   HTTP_X_REQUESTED_WITH='XMLHttpRequest').status_code, 400)
        self.assertEqual(binh.post(reverse('social:call_start', args=['an']), {'offer': SDP}).status_code, 400)

    def test_comments_of_blocked_people_are_hidden(self):
        post = self.post(self.chi, 'bài của Chi', 'public')
        self.befriend(self.binh, self.chi)
        posts.add_comment(self.binh, post, 'bình luận của Bình')
        posts.add_comment(self.chi, post, 'bình luận của Chi')
        self.block()
        page = self.client.get(reverse('social:post', args=[post.pk]))
        self.assertNotContains(page, 'bình luận của Bình')
        self.assertContains(page, 'bình luận của Chi')
        self.assertEqual(posts.decorate([post], self.an)[0].comment_count, 1)
        self.assertEqual(posts.decorate([post], self.chi)[0].comment_count, 2)

    def test_cannot_block_self_and_suggestions_skip_blocked(self):
        with self.assertRaises(SocialError):
            services.block(self.an, self.an)
        self.befriend(self.binh, self.dung)   # dung là bạn của bạn -> được gợi ý
        self.assertIn(self.dung, services.suggestions(self.an))
        services.block(self.dung, self.an)
        self.assertNotIn(self.dung, services.suggestions(self.an))


class CommentTests(Base):
    def setUp(self):
        super().setUp()
        self.item = self.post(self.an, 'bài viết', 'friends')

    def act(self, action, **data):
        return self.client.post(reverse('social:post_action', args=[self.item.pk, action]), data,
                                HTTP_X_REQUESTED_WITH='XMLHttpRequest')

    def test_reply_is_nested_one_level(self):
        root = posts.add_comment(self.binh, self.item, 'bình luận gốc')
        response = self.act('comment', body='trả lời 1', parent=root.pk)
        self.assertEqual(response.status_code, 200)
        first = Comment.objects.get(body='trả lời 1')
        self.assertEqual(first.parent, root)
        # Trả lời một câu trả lời: gắn vào bình luận gốc
        second = posts.add_comment(self.binh, self.item, 'trả lời 2', parent_id=first.pk)
        self.assertEqual(second.parent, root)
        thread = posts.decorate([self.item], self.an, with_comments=True)[0].comment_list
        self.assertEqual([c.body for c in thread], ['bình luận gốc'])
        self.assertEqual([c.body for c in thread[0].reply_list], ['trả lời 1', 'trả lời 2'])
        html = self.act('comments').content.decode()
        self.assertIn('comment-replies', html)
        self.assertLess(html.index('bình luận gốc'), html.index('trả lời 1'))
        self.assertEqual(posts.decorate([self.item], self.an)[0].comment_count, 3)

    def test_reply_to_a_comment_of_another_post_is_rejected(self):
        other = posts.add_comment(self.an, self.post(self.an, 'bài khác'), 'ở bài khác')
        self.assertEqual(self.act('comment', body='lạc chỗ', parent=other.pk).status_code, 400)
        self.assertEqual(self.act('comment', body='lạc chỗ', parent='abc').status_code, 400)
        self.assertFalse(Comment.objects.filter(body='lạc chỗ').exists())

    def test_deleting_a_comment_removes_its_replies(self):
        root = posts.add_comment(self.binh, self.item, 'gốc')
        posts.add_comment(self.an, self.item, 'đáp', parent_id=root.pk)
        self.client.post(reverse('social:comment_delete', args=[root.pk]))
        self.assertFalse(Comment.objects.exists())

    def test_comment_reactions_set_change_and_remove(self):
        comment = posts.add_comment(self.binh, self.item, 'hay quá')
        url = reverse('social:comment_react', args=[comment.pk])
        html = self.client.post(url, {'kind': 'love'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest').content.decode()
        self.assertIn('comment-reacts', html)
        self.assertEqual(CommentReaction.objects.get().kind, 'love')
        self.client.post(url, {'kind': 'haha'})
        self.assertEqual(CommentReaction.objects.get().kind, 'haha')
        self.client.post(url, {'kind': 'haha'})   # bấm lại: gỡ
        self.assertFalse(CommentReaction.objects.exists())
        self.assertEqual(self.client.post(url, {'kind': 'nope'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest').status_code, 400)
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_cannot_react_to_comments_on_posts_i_cannot_see(self):
        private = self.post(self.binh, 'riêng', 'me')
        comment = posts.add_comment(self.binh, private, 'tự nhủ')
        self.assertEqual(self.client.post(reverse('social:comment_react', args=[comment.pk]), {'kind': 'like'}).status_code, 404)

    def test_reaction_picker_opens_on_hover_or_hold_not_an_arrow(self):
        html = self.client.get(reverse('social:feed')).content.decode()
        self.assertIn('react-picker', html)
        self.assertNotIn('data-react-toggle', html)
        self.assertNotIn('react-more', html)
        # Cả cụm là một form: nút nào cũng gửi `kind` của nó
        self.assertEqual(self.act('react', kind='care').status_code, 200)
        self.assertEqual(self.item.reactions.get().kind, 'care')


class ShareInMessageTests(Base):
    def setUp(self):
        super().setUp()
        self.item = self.post(self.binh, 'bài chỉ cho bạn bè', 'friends')

    def send(self, to, post=None, **data):
        return self.client.post(reverse('social:post_action', args=[(post or self.item).pk, 'send']),
                                {'to': to, **data}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')

    def test_send_to_a_friend(self):
        response = self.send('u:chi', body='xem nè')
        self.assertEqual(response.json()['ok'], True)
        message = Message.objects.get()
        self.assertEqual((message.shared_post, message.body), (self.item, 'xem nè'))
        mine = services.serialize(message, self.an)
        self.assertEqual(mine['post']['url'], reverse('social:post', args=[self.item.pk]))
        self.assertEqual(mine['post']['author'], 'Trần Bình')
        # Chi không phải bạn của Bình nên không được xem bài "bạn bè": chỉ thấy thẻ báo không có quyền
        self.assertEqual(services.serialize(message, self.chi)['post'], {'gone': True})
        self.assertEqual(services.serialize_many([message], self.chi)[0]['post'], {'gone': True})
        self.assertEqual(services.conversations_of(self.chi)[0].preview, 'xem nè')

    def test_rules(self):
        self.assertEqual(self.send('u:dung').status_code, 400)       # không phải bạn bè
        self.assertEqual(self.send('u:nobody').status_code, 400)
        self.assertEqual(self.send('g:999').status_code, 400)
        self.assertEqual(self.send('').status_code, 400)
        private = self.post(self.an, 'nhật ký', 'me')
        self.assertEqual(self.send('u:chi', post=private).status_code, 400)
        hidden = self.post(self.dung, 'của người lạ', 'friends')
        self.assertEqual(self.send('u:chi', post=hidden).status_code, 404)
        self.assertFalse(Message.objects.exists())

    def test_share_targets_lists_friends_and_groups(self):
        group = services.create_group(self.an, 'Nhóm học', [self.binh.pk, self.chi.pk])
        out = self.client.get(reverse('social:share_targets')).json()
        self.assertEqual({row['value'] for row in out['friends']}, {'u:binh', 'u:chi'})
        self.assertEqual(out['groups'], [{'value': f'g:{group.pk}', 'label': 'Nhóm học'}])
        self.assertEqual(self.send(f'g:{group.pk}').status_code, 200)
        self.assertEqual(group.messages.filter(shared_post=self.item).count(), 1)


class GroupChatTests(Base):
    def make(self, title='Nhóm đồ án'):
        return self.client.post(reverse('social:group_new'), {'title': title, 'members': [self.binh.pk, self.chi.pk]})

    def group(self):
        return Conversation.objects.get(is_group=True)

    def send(self, group, **data):
        return self.client.post(reverse('social:group_send', args=[group.pk]), data,
                                HTTP_X_REQUESTED_WITH='XMLHttpRequest')

    def test_create_needs_two_friends(self):
        bad = self.client.post(reverse('social:group_new'), {'title': 'x', 'members': [self.binh.pk, self.dung.pk]})
        self.assertRedirects(bad, reverse('social:inbox'))   # dung không phải bạn: chỉ còn 1 người
        self.assertFalse(Conversation.objects.filter(is_group=True).exists())
        response = self.make()
        group = self.group()
        self.assertRedirects(response, reverse('social:group', args=[group.pk]))
        self.assertEqual((group.title, group.owner), ('Nhóm đồ án', self.an))
        self.assertEqual(set(services.group_members(group)), {self.an, self.binh, self.chi})
        self.assertEqual(group.messages.get().is_system, True)
        self.assertEqual(self.client.get(reverse('social:group_new')).status_code, 405)

    def test_default_title_uses_member_names(self):
        self.make(title='  ')
        self.assertIn('Nguyễn An', self.group().title)

    def test_members_talk_and_outsiders_cannot(self):
        self.make()
        group = self.group()
        sent = self.send(group, body='Chào cả nhóm').json()
        self.assertEqual((sent['ok'], sent['message']['mine'], sent['message']['sender']), (True, True, ''))

        binh = self.as_user(self.binh)
        page = binh.get(reverse('social:group', args=[group.pk]))
        self.assertContains(page, 'Chào cả nhóm')
        self.assertContains(page, 'Nhóm đồ án')
        self.assertNotContains(page, 'id="callBtn"')    # nhóm không có gọi thoại
        got = binh.get(reverse('social:group_messages', args=[group.pk]), {'after': 0}).json()['messages']
        self.assertEqual([(m['body'], m['system'], m['sender']) for m in got],
                         [('Nguyễn An đã tạo nhóm.', True, ''), ('Chào cả nhóm', False, 'Nguyễn An')])

        dung = self.as_user(self.dung)
        for name in ('group', 'group_messages'):
            self.assertEqual(dung.get(reverse(f'social:{name}', args=[group.pk])).status_code, 404)
        self.assertEqual(dung.post(reverse('social:group_send', args=[group.pk]), {'body': 'x'}).status_code, 404)
        self.assertEqual(dung.post(reverse('social:group_action', args=[group.pk, 'leave'])).status_code, 404)

    def test_unread_counts_per_member(self):
        self.make()
        group = self.group()
        self.send(group, body='một')
        self.send(group, body='hai')
        self.assertEqual(services.counts(self.an)['unread'], 0)
        self.assertEqual(services.counts(self.binh)['unread'], 3)   # dòng "đã tạo nhóm" + 2 tin
        row = services.conversations_of(self.binh)[0]
        self.assertEqual((row.is_group, row.unread, row.preview), (True, 3, 'Nguyễn: hai'))
        self.assertContains(self.as_user(self.binh).get(reverse('social:inbox')), 'Nhóm đồ án')
        self.client.get(reverse('social:group', args=[group.pk]))    # mở nhóm: đã đọc
        self.assertEqual(services.counts(self.binh)['unread'], 0)
        self.assertEqual(services.counts(self.chi)['unread'], 3)

    def test_add_remove_rename_leave(self):
        self.make()
        group = self.group()
        group_id = group.pk
        self.befriend(self.an, self.dung)
        act = lambda action, **data: self.client.post(reverse('social:group_action', args=[group.pk, action]), data)  # noqa: E731
        act('add', members=[self.dung.pk, self.binh.pk, 'abc'])
        self.assertIn(self.dung, services.group_members(group))
        self.assertEqual(ConversationMember.objects.filter(conversation=group).count(), 4)
        self.assertEqual(services.counts(self.dung)['unread'], 1)    # chỉ dòng "đã thêm", không tính tin cũ
        act('rename', title='Tên mới')
        group.refresh_from_db()
        self.assertEqual(group.title, 'Tên mới')

        # Chỉ trưởng nhóm xoá được thành viên
        binh = self.as_user(self.binh)
        binh.post(reverse('social:group_action', args=[group.pk, 'remove']), {'username': 'dung'})
        self.assertIn(self.dung, services.group_members(group))
        self.as_user(self.an)
        act('remove', username='dung')
        self.assertNotIn(self.dung, services.group_members(group))
        self.assertEqual(self.as_user(self.dung).get(reverse('social:group', args=[group.pk])).status_code, 404)

        # Trưởng nhóm rời: người vào sớm nhất lên thay. Người cuối cùng rời: nhóm bị xoá.
        self.as_user(self.an)
        self.assertRedirects(act('leave'), reverse('social:inbox'))
        group.refresh_from_db()
        self.assertEqual(group.owner, self.binh)
        services.leave_group(self.binh, group)
        services.leave_group(self.chi, group)
        self.assertFalse(Conversation.objects.filter(pk=group_id).exists())
        self.assertEqual(self.as_user(self.an).post(reverse('social:group_action', args=[group_id, 'leave'])).status_code, 404)

    def test_group_attachments_are_for_members_only(self):
        self.make()
        group = self.group()
        upload = SimpleUploadedFile('ghi chú.txt', b'noi dung', content_type='text/plain')
        sent = self.send(group, file=upload).json()['message']
        url = sent['attachment']['url']
        self.assertEqual(self.as_user(self.chi).get(url).status_code, 200)
        self.assertEqual(self.as_user(self.dung).get(url).status_code, 404)

    def test_stickers(self):
        self.make()
        group = self.group()
        sent = self.send(group, sticker=STICKERS[0], body='bị bỏ qua').json()['message']
        self.assertEqual((sent['sticker'], sent['body']), (STICKERS[0], ''))
        self.assertEqual(self.send(group, sticker='<b>').status_code, 400)
        self.assertEqual(self.send(group, sticker='abc').status_code, 400)
        # Chat hai người cũng gửi được sticker
        one = self.client.post(reverse('social:thread_send', args=['binh']), {'sticker': STICKERS[3]},
                               HTTP_X_REQUESTED_WITH='XMLHttpRequest').json()['message']
        self.assertEqual(one['sticker'], STICKERS[3])
        self.assertEqual(services.conversations_of(self.binh)[0].preview, f'{STICKERS[3]} Sticker')
        self.assertContains(self.client.get(reverse('social:thread', args=['binh'])), 'data-emoji-stickers')

    def test_image_stickers(self):
        """Nhãn dán hình: gửi bằng mã, máy chủ trả URL ảnh tĩnh; mã lạ bị từ chối."""
        from django.contrib.staticfiles import finders

        self.make()
        group = self.group()
        sent = self.send(group, sticker='ck:07').json()['message']
        self.assertEqual(sent['sticker'], 'ck:07')
        self.assertTrue(sent['sticker_url'].endswith('stickers/chiikawa/07.webp'))
        self.assertEqual(self.send(group, sticker=STICKERS[0]).json()['message']['sticker_url'], '')
        for bad in ('ck:17', 'ck:7', 'xx:01', '../01'):
            self.assertEqual(self.send(group, sticker=bad).status_code, 400)
        self.send(group, sticker='ck:16')
        self.assertEqual(services.conversations_of(self.binh)[0].preview, 'Nguyễn: Nhãn dán')   # nhóm: kèm tên người gửi
        # Mọi nhãn dán trong danh sách đều có file ảnh thật, và trang chat nhận đủ cả bộ
        for path in IMAGE_STICKERS.values():
            self.assertTrue(finders.find(path), path)
        page = self.client.get(reverse('social:group', args=[group.pk]))
        self.assertEqual(len(page.context['chat']['sticker_packs'][0]['items']), 16)


class VoiceMessageTests(Base):
    def send(self, content=WEBM, name='voice.webm', **extra):
        upload = SimpleUploadedFile(name, content, content_type='audio/webm')
        return self.client.post(reverse('social:thread_send', args=['binh']),
                                {'file': upload, 'voice': '1', 'duration': '7', **extra},
                                HTTP_X_REQUESTED_WITH='XMLHttpRequest')

    def test_voice_message_is_stored_and_played_inline(self):
        sent = self.send().json()['message']
        att = sent['attachment']
        self.assertEqual((att['audio'], att['image'], att['duration']), (True, False, 7))
        message = Message.objects.get()
        self.assertEqual((message.attachment_kind, message.attachment_name), ('audio', 'voice.webm'))
        response = self.as_user(self.binh).get(att['url'])
        self.assertEqual(response['Content-Type'], 'audio/webm')
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(response['Accept-Ranges'], 'bytes')
        self.assertEqual(response.content, WEBM)
        self.assertEqual(services.conversations_of(self.binh)[0].preview, '🎤 Tin nhắn thoại')
        self.assertEqual(self.as_user(self.chi).get(att['url']).status_code, 404)

    def test_range_requests(self):
        url = self.send().json()['message']['attachment']['url']
        part = self.client.get(url, HTTP_RANGE='bytes=0-9')
        self.assertEqual((part.status_code, part.content, part['Content-Range']),
                         (206, WEBM[:10], f'bytes 0-9/{len(WEBM)}'))
        tail = self.client.get(url, HTTP_RANGE='bytes=-4')
        self.assertEqual((tail.status_code, tail.content), (206, WEBM[-4:]))
        rest = self.client.get(url, HTTP_RANGE='bytes=400-')
        self.assertEqual((rest.status_code, rest.content), (206, WEBM[400:]))
        self.assertEqual(self.client.get(url, HTTP_RANGE='bytes=9999-').status_code, 416)
        self.assertEqual(self.client.get(url, HTTP_RANGE='bytes=abc').status_code, 200)

    def test_only_real_audio_containers_are_accepted(self):
        self.assertEqual(self.send(content=b'<html><script>alert(1)</script></html>').status_code, 400)
        self.assertEqual(self.send(content=b'').status_code, 400)
        self.assertEqual(self.send(content=WEBM + b'\x00' * services.MAX_VOICE_BYTES).status_code, 400)
        self.assertFalse(Message.objects.exists())
        ogg = self.send(content=b'OggS' + b'\x00' * 50, duration='99999').json()['message']['attachment']
        self.assertEqual(ogg['duration'], services.MAX_VOICE_SECONDS)
        self.assertEqual(self.client.get(ogg['url'])['Content-Type'], 'audio/ogg')
        mp4 = self.send(content=b'\x00\x00\x00\x18ftypM4A ' + b'\x00' * 50, duration='x').json()['message']['attachment']
        self.assertEqual(self.client.get(mp4['url'])['Content-Type'], 'audio/mp4')


class VideoCallTests(Base):
    def test_video_call_is_logged_as_video(self):
        started = self.client.post(reverse('social:call_start', args=['binh']), {'offer': SDP, 'kind': 'video'}).json()
        self.assertEqual(started['call']['kind'], 'video')
        call_id = started['call']['id']
        binh = self.as_user(self.binh)
        self.assertEqual(binh.get(reverse('social:counts')).json()['call']['kind'], 'video')
        binh.post(reverse('social:call_action', args=[call_id, 'end']))
        self.assertEqual(Message.objects.get().body, '📹 Cuộc gọi video bị từ chối')

    def test_unknown_kind_falls_back_to_voice_and_page_has_both_buttons(self):
        self.client.post(reverse('social:call_start', args=['binh']), {'offer': SDP, 'kind': 'hologram'})
        self.assertEqual(Call.objects.get().kind, 'voice')
        page = self.client.get(reverse('social:thread', args=['binh']))
        for marker in ('id="callBtn"', 'id="videoBtn"', 'id="callScreen"', 'id="callCamera"', 'id="chatMic"'):
            self.assertContains(page, marker)


class CommunityTests(Base):
    def setUp(self):
        super().setUp()
        self.open = communities.create(self.binh, 'Tự học lập trình', 'Cùng nhau học code')
        self.closed = communities.create(self.binh, 'Nhóm kín', 'Chỉ thành viên', is_private=True)

    def act(self, community, action, **data):
        return self.client.post(reverse('social:community_action', args=[community.pk, action]), data)

    def test_create_from_the_page(self):
        response = self.client.post(reverse('social:communities'), {'name': '  Hội  đọc sách ', 'description': 'Mỗi tuần một cuốn', 'is_private': '1'})
        made = Community.objects.get(name='Hội đọc sách')
        self.assertRedirects(response, reverse('social:community', args=[made.pk]))
        self.assertEqual((made.owner, made.is_private, communities.state(made, self.an)), (self.an, True, 'owner'))
        self.client.post(reverse('social:communities'), {'name': 'ab'})
        self.assertEqual(Community.objects.count(), 3)
        page = self.client.get(reverse('social:communities'))
        self.assertContains(page, 'Hội đọc sách')
        self.assertContains(page, 'Tự học lập trình')    # ở mục khám phá
        self.assertContains(self.client.get(reverse('social:communities'), {'q': 'kín'}), 'Nhóm kín')
        self.assertNotContains(self.client.get(reverse('social:communities'), {'q': 'kín'}), 'Cùng nhau học code')

    def test_public_community_join_post_and_feed(self):
        binh_post = self.post(self.binh, 'Chào cộng đồng', community=self.open)
        # Chưa tham gia: đọc được ở trang cộng đồng nhưng không hiện trên bảng tin của mình
        self.assertContains(self.client.get(reverse('social:community', args=[self.open.pk])), 'Chào cộng đồng')
        self.assertNotIn('Chào cộng đồng', self.feed_bodies(self.an))
        self.assertEqual(self.client.get(reverse('social:post', args=[binh_post.pk])).status_code, 200)
        with self.assertRaises(SocialError):
            self.post(self.an, 'chưa vào mà đăng', community=self.open)
        self.act(self.open, 'join')
        self.assertEqual(communities.state(self.open, self.an), 'member')
        self.assertIn('Chào cộng đồng', self.feed_bodies(self.an))
        self.client.post(reverse('social:community', args=[self.open.pk]), {'body': 'Bài của An trong cộng đồng'})
        mine = Post.objects.get(body='Bài của An trong cộng đồng')
        self.assertEqual(mine.community, self.open)
        # Người lạ (dung) không phải bạn của An vẫn đọc được vì cộng đồng công khai
        self.assertIsNotNone(posts.get_visible(self.dung, mine.pk))
        # Bài trong cộng đồng không hiện ở trang cá nhân
        self.assertEqual(posts.posts_of(self.an, self.an)[0], [])
        self.assertEqual(communities.get(self.open.pk).member_count, 2)

    def test_private_community_needs_approval(self):
        secret = self.post(self.binh, 'Chuyện nội bộ', community=self.closed)
        page = self.client.get(reverse('social:community', args=[self.closed.pk]))
        self.assertContains(page, 'Cộng đồng riêng tư')
        self.assertNotContains(page, 'Chuyện nội bộ')
        self.assertEqual(self.client.get(reverse('social:post', args=[secret.pk])).status_code, 404)
        self.act(self.closed, 'join')
        self.assertEqual(communities.state(self.closed, self.an), 'pending')
        self.assertIsNone(posts.get_visible(self.an, secret.pk))
        # Chỉ chủ cộng đồng duyệt được
        self.as_user(self.chi)
        self.act(self.closed, 'approve', username='an')
        self.assertEqual(communities.state(self.closed, self.an), 'pending')
        self.as_user(self.binh)
        self.assertContains(self.client.get(reverse('social:community', args=[self.closed.pk])), 'Yêu cầu tham gia')
        self.act(self.closed, 'approve', username='an')
        self.assertEqual(communities.state(self.closed, self.an), 'member')
        self.as_user(self.an)
        self.assertContains(self.client.get(reverse('social:community', args=[self.closed.pk])), 'Chuyện nội bộ')
        self.assertIn('Chuyện nội bộ', self.feed_bodies(self.an))
        # Bài của cộng đồng riêng tư không chia sẻ ra ngoài được
        self.assertIsNone(posts.decorate([posts.get_visible(self.an, secret.pk)], self.an)[0].share_target)
        with self.assertRaises(SocialError):
            posts.share_post(self.an, secret, '', 'public')
        with self.assertRaises(SocialError):
            posts.send_in_message(self.an, secret, 'u:chi')

    def test_decline_remove_and_leave(self):
        self.act(self.closed, 'join')
        self.as_user(self.binh)
        self.act(self.closed, 'decline', username='an')
        self.assertEqual(communities.state(self.closed, self.an), 'none')
        communities.join(self.an, self.open)
        self.act(self.open, 'remove', username='an')
        self.assertEqual(communities.state(self.open, self.an), 'none')
        self.act(self.open, 'remove', username='binh')    # chủ không tự mời mình ra
        self.assertEqual(communities.state(self.open, self.binh), 'owner')
        # Chủ rời: thành viên lâu nhất lên thay; người cuối cùng rời thì cộng đồng bị xoá cùng bài viết
        communities.join(self.an, self.open)
        self.post(self.an, 'bài còn lại', community=self.open)
        self.assertRedirects(self.act(self.open, 'leave'), reverse('social:communities'))
        self.open.refresh_from_db()
        self.assertEqual(self.open.owner, self.an)
        communities.leave(self.an, self.open)
        self.assertFalse(Community.objects.filter(pk=self.open.pk).exists())
        self.assertFalse(Post.objects.filter(body='bài còn lại').exists())

    def test_owner_moderates_edits_and_deletes(self):
        communities.join(self.an, self.open)
        an_post = self.post(self.an, 'bài của An', community=self.open)
        # Thành viên thường không sửa, không xoá được cộng đồng, không xoá bài người khác
        self.act(self.open, 'edit', name='Đổi tên trộm', description='')
        self.act(self.open, 'delete')
        self.open.refresh_from_db()
        self.assertEqual(self.open.name, 'Tự học lập trình')
        binh_post = self.post(self.binh, 'bài của chủ', community=self.open)
        self.client.post(reverse('social:post_action', args=[binh_post.pk, 'delete']))
        self.assertTrue(Post.objects.filter(pk=binh_post.pk).exists())

        self.as_user(self.binh)
        self.client.post(reverse('social:post_action', args=[an_post.pk, 'delete']))   # chủ xoá được bài của thành viên
        self.assertFalse(Post.objects.filter(pk=an_post.pk).exists())
        communities.join(self.chi, self.closed)
        self.act(self.closed, 'edit', name='Nhóm mở', description='Giờ ai cũng vào được')
        self.closed.refresh_from_db()
        self.assertEqual((self.closed.name, self.closed.is_private), ('Nhóm mở', False))
        self.assertEqual(communities.state(self.closed, self.chi), 'member')   # mở công khai: người chờ duyệt vào luôn
        self.act(self.closed, 'delete')
        self.assertFalse(Community.objects.filter(pk=self.closed.pk).exists())
        self.assertEqual(self.act(self.open, 'explode').status_code, 404)
        self.assertEqual(self.client.get(reverse('social:community_action', args=[self.open.pk, 'join'])).status_code, 405)
        self.assertEqual(self.client.get(reverse('social:community', args=[99999])).status_code, 404)

    def test_blocked_authors_are_hidden_inside_communities_too(self):
        communities.join(self.an, self.open)
        self.post(self.binh, 'bài của người bị chặn', community=self.open)
        services.block(self.an, self.binh)
        self.assertNotContains(self.client.get(reverse('social:community', args=[self.open.pk])), 'bài của người bị chặn')

    def test_post_into_a_community_from_the_feed(self):
        """Ô soạn bài ở bảng tin: thành viên chọn được cộng đồng để đăng; người ngoài và id lạ bị từ chối."""
        feed = reverse('social:feed')
        self.assertNotContains(self.client.get(feed), 'composerTarget')   # chưa tham gia cộng đồng nào
        communities.join(self.an, self.open)
        communities.join(self.an, self.closed)                            # mới xin vào, chưa được duyệt
        page = self.client.get(feed)
        self.assertContains(page, 'composerTarget')
        self.assertEqual([c.name for c in page.context['my_communities']], ['Tự học lập trình'])

        self.client.post(feed, {'body': 'gửi cả cộng đồng', 'visibility': 'me', 'community': self.open.pk})
        made = Post.objects.get(body='gửi cả cộng đồng')
        self.assertEqual((made.community, made.visibility), (self.open, 'public'))
        self.assertIn('gửi cả cộng đồng', [p.body for p in posts.community_posts(self.open, self.binh)[0]])

        self.client.post(feed, {'body': 'bài cá nhân', 'visibility': 'me', 'community': ''})
        self.assertEqual(Post.objects.get(body='bài cá nhân').community, None)
        for target in (self.closed.pk, 99999, 'abc'):
            self.client.post(feed, {'body': 'không được đăng', 'community': target})
        self.assertFalse(Post.objects.filter(body='không được đăng').exists())

    def test_membership_rows(self):
        self.assertEqual(CommunityMember.objects.filter(community=self.open).count(), 1)
        self.assertEqual(communities.join(self.an, self.open), 'member')
        self.assertEqual(communities.join(self.an, self.open), 'member')   # bấm hai lần không tạo dòng thứ hai
        self.assertEqual(CommunityMember.objects.filter(community=self.open).count(), 2)
        self.assertEqual([c.my_state for c in communities.mine(self.an)], ['member'])
        self.assertEqual([c.name for c in communities.discover(self.an)], ['Nhóm kín'])


class CoverTests(Base):
    def setUp(self):
        super().setUp()
        self.media = tempfile.mkdtemp(prefix='lifeos-social-cover-')
        override = override_settings(MEDIA_ROOT=self.media)
        override.enable()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        self.addCleanup(override.disable)

    def picture(self, size=(900, 900)):
        from io import BytesIO

        from PIL import Image

        out = BytesIO()
        Image.new('RGB', size, (200, 80, 80)).save(out, 'PNG')
        return SimpleUploadedFile('bia.png', out.getvalue(), content_type='image/png')

    def test_change_and_remove_the_cover_on_the_profile_page(self):
        from PIL import Image

        mine = reverse('social:profile', args=['an'])
        page = self.client.get(mine)
        self.assertContains(page, 'Thêm ảnh bìa')
        self.assertNotContains(self.client.get(reverse('social:profile', args=['binh'])), 'coverForm')

        self.assertRedirects(self.client.post(reverse('social:cover'), {'cover': self.picture()}), mine)
        profile = self.an.profile
        profile.refresh_from_db()
        with profile.cover.open('rb') as handle:
            image = Image.open(handle)
            self.assertEqual((image.size, image.format), ((1500, 500), 'JPEG'))
        first = profile.cover.name
        self.assertContains(self.client.get(mine), 'Đổi ảnh bìa')
        self.assertContains(self.as_user(self.binh).get(mine), profile.cover.url)   # bạn bè thấy ảnh bìa

        # Đổi ảnh khác: file cũ bị xoá. File không phải ảnh: giữ nguyên ảnh đang có.
        self.as_user(self.an).post(reverse('social:cover'), {'cover': self.picture((300, 200))})
        profile.refresh_from_db()
        self.assertFalse(profile.cover.storage.exists(first) and first != profile.cover.name)
        kept = profile.cover.name
        self.client.post(reverse('social:cover'), {'cover': SimpleUploadedFile('x.png', b'khong phai anh')})
        profile.refresh_from_db()
        self.assertEqual(profile.cover.name, kept)

        self.client.post(reverse('social:cover'), {'remove': '1'})
        profile.refresh_from_db()
        self.assertFalse(profile.cover)
        self.assertFalse(profile.cover.storage.exists(kept))
        self.assertEqual(self.client.get(reverse('social:cover')).status_code, 405)


class MentionSuggestTests(Base):
    def names(self, q):
        out = self.client.get(reverse('social:mention_suggest'), {'q': q}).json()['people']
        return [row['username'] for row in out]

    def test_friends_first_then_discoverable_people(self):
        self.assertEqual(set(self.names('')), {'binh', 'chi'})           # chưa gõ gì: chỉ bạn bè
        self.assertEqual(self.names('bi'), ['binh'])
        self.assertEqual(self.names('Bình'), ['binh'])                   # tìm theo họ tên
        self.assertEqual(self.names('du'), ['dung'])                     # người lạ vẫn nhắc được
        self.assertEqual(self.names('an'), [])                           # không gợi ý chính mình
        row = self.client.get(reverse('social:mention_suggest'), {'q': 'chi'}).json()['people'][0]
        self.assertEqual(row, {'username': 'chi', 'name': 'Lê Chi', 'avatar': ''})

    def test_hides_blocked_and_undiscoverable_people(self):
        from core.models import UserProfile
        UserProfile.objects.update_or_create(user=self.dung, defaults={'is_discoverable': False})
        self.assertEqual(self.names('du'), [])
        services.block(self.an, self.binh)
        self.assertEqual(self.names('bi'), [])

    def test_needs_login_and_feed_passes_the_url(self):
        self.assertContains(self.client.get(reverse('social:feed')), reverse('social:mention_suggest'))
        self.client.logout()
        self.assertEqual(self.client.get(reverse('social:mention_suggest')).status_code, 302)


class PagesTests(Base):
    def test_new_pages_render_and_need_login(self):
        group = services.create_group(self.an, 'Nhóm', [self.binh.pk, self.chi.pk])
        community = communities.create(self.an, 'Cộng đồng thử')
        urls = [reverse('social:communities'), reverse('social:community', args=[community.pk]),
                reverse('social:blocked'), reverse('social:group', args=[group.pk]), reverse('social:inbox'),
                reverse('social:share_targets')]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertContains(self.client.get(reverse('social:inbox')), 'Tạo nhóm chat')
        self.assertContains(self.client.get(reverse('social:feed')), 'emoji-data.js')
        self.client.logout()
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 302, url)
