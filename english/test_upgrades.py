"""
Nâng cấp phần Học tiếng Anh: ôn chung mọi loại từ, "Từ của tôi", mục tiêu từ mới mỗi ngày, bản đồ nhiệt cả năm,
audio thu sẵn, và các chỗ nối với phần còn lại của web (nhắc buổi sáng, thói quen, luật, trang Hôm nay,
nhiệm vụ ngày, biểu đồ điểm TOEIC).
"""
import json
from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from automation.models import AutomationRule, DailyQuest, RuleRun
from core.models import XPEvent
from core.reminders import due_reminders
from productivity.models import Habit, HabitLog
from toeic import audio
from toeic import content as toeic_content
from toeic.models import OfficialScore, PracticeAttempt, ToeicProfile, WordProgress

from . import content, review, services
from .models import CustomWord, TermProgress

User = get_user_model()


class Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('binh', password='password123')
        self.other = User.objects.create_user('chi', password='password123')
        self.client.force_login(self.user)
        self.today = timezone.localdate()
        self.unit = content.course('it')['units'][0]
        self.esp_word = self.unit['words'][0]
        self.toeic_word = next(iter(toeic_content.word_index().values()))

    def post_json(self, url, data):
        return self.client.post(url, json.dumps(data), content_type='application/json')

    def due_everywhere(self):
        """Một thuật ngữ, một từ TOEIC và một từ tự thêm, cả ba đều đến hạn hôm nay."""
        TermProgress.objects.create(user=self.user, course='it', unit_id=self.unit['id'],
                                    word_id=self.esp_word['id'], due=self.today)
        WordProgress.objects.create(user=self.user, word_id=self.toeic_word['id'],
                                    topic_id=self.toeic_word['topic_id'], due=self.today)
        return CustomWord.objects.create(user=self.user, w='deploy', vi='triển khai',
                                         ex='We deploy the app every Friday.', due=self.today)


class ReviewAllTests(Base):
    def test_quiz_mixes_all_three_kinds_of_due_words(self):
        mine = self.due_everywhere()
        CustomWord.objects.create(user=self.user, w='later', vi='sau', due=self.today + timedelta(days=3))
        ids = {q['id'] for q in review.build_quiz(self.user, 'due')}
        self.assertEqual(ids, {self.esp_word['id'], self.toeic_word['id'], f'my:{mine.pk}'})
        self.assertEqual(review.due_counts(self.user, self.today),
                         {'esp': 1, 'toeic': 1, 'mine': 1, 'total': 3})

    def test_custom_word_gets_a_cloze_from_its_example(self):
        mine = self.due_everywhere()
        item = next(q for q in review.build_quiz(self.user, 'due') if q['id'] == f'my:{mine.pk}')
        self.assertEqual(item['cloze']['answer'], 'deploy')
        word = CustomWord.objects.create(user=self.user, w='no example', vi='không có ví dụ')
        self.assertIsNone(review.custom_item(word)['cloze'])

    def test_results_go_back_to_the_right_module(self):
        mine = self.due_everywhere()
        response = self.post_json(reverse('english:review_all'), {'results': [
            {'id': self.esp_word['id'], 'ok': True},
            {'id': self.toeic_word['id'], 'ok': False},
            {'id': f'my:{mine.pk}', 'ok': True},
            {'id': f'my:{mine.pk}', 'ok': False},          # lần trả lời thứ hai của cùng từ: bỏ qua
            {'id': 'unknown:word', 'ok': True},
        ]})
        self.assertEqual(response.json(), {'ok': True, 'correct': 2, 'total': 3, 'xp_gained': 10})
        self.assertEqual(TermProgress.objects.get(user=self.user).box, 2)
        self.assertTrue(WordProgress.objects.get(user=self.user).hard)
        mine.refresh_from_db()
        self.assertEqual((mine.box, mine.correct, mine.due), (2, 1, self.today + timedelta(days=3)))
        # Phần từ TOEIC vẫn được ghi vào lịch sử luyện thi
        attempt = PracticeAttempt.objects.get(user=self.user, kind='vocab')
        self.assertEqual((attempt.correct, attempt.total), (0, 1))

    def test_cannot_review_someone_elses_custom_word(self):
        theirs = CustomWord.objects.create(user=self.other, w='secret', vi='bí mật', due=self.today)
        response = self.post_json(reverse('english:review_all'), {'results': [{'id': f'my:{theirs.pk}', 'ok': True}]})
        self.assertEqual(response.json()['total'], 0)
        theirs.refresh_from_db()
        self.assertEqual(theirs.correct, 0)
        self.assertNotContains(self.client.get(reverse('english:review_all') + '?scope=mine'), 'secret')

    def test_page_renders_every_scope(self):
        self.due_everywhere()
        for scope in review.SCOPES:
            response = self.client.get(reverse('english:review_all') + f'?scope={scope}')
            self.assertEqual(response.status_code, 200)
        self.assertContains(self.client.get(reverse('english:review_all')), 'deploy')


class MyWordsTests(Base):
    def test_add_word_schedules_it_for_tomorrow(self):
        response = self.client.post(reverse('english:my_words'), {
            'w': '  pull   request ', 'pos': 'phr', 'ipa': 'pʊl rɪˈkwest', 'vi': 'yêu cầu gộp mã', 'ex': '', 'ex_vi': ''})
        self.assertRedirects(response, reverse('english:my_words'))
        word = CustomWord.objects.get(user=self.user)
        self.assertEqual((word.w, word.ipa, word.due), ('pull request', '/pʊl rɪˈkwest/', self.today + timedelta(days=1)))

    def test_duplicate_word_is_rejected_case_insensitively(self):
        CustomWord.objects.create(user=self.user, w='Deploy', vi='triển khai')
        response = self.client.post(reverse('english:my_words'), {'w': 'deploy', 'vi': 'x'})
        self.assertContains(response, 'Bạn đã thêm từ này rồi.')
        # Người khác có cùng từ thì không sao
        CustomWord.objects.create(user=self.other, w='commit', vi='x')
        self.client.post(reverse('english:my_words'), {'w': 'commit', 'vi': 'cam kết'})
        self.assertTrue(CustomWord.objects.filter(user=self.user, w='commit').exists())

    def test_edit_star_and_delete(self):
        word = CustomWord.objects.create(user=self.user, w='merge', vi='gộp')
        self.client.post(reverse('english:my_word_edit', args=[word.pk]), {'w': 'merge', 'vi': 'hợp nhất'})
        word.refresh_from_db()
        self.assertEqual(word.vi, 'hợp nhất')
        self.client.post(reverse('english:my_word_star', args=[word.pk]))
        word.refresh_from_db()
        self.assertTrue(word.starred)
        self.client.post(reverse('english:my_word_delete', args=[word.pk]))
        self.assertFalse(CustomWord.objects.filter(pk=word.pk).exists())

    def test_list_only_shows_own_words_and_searches(self):
        CustomWord.objects.create(user=self.user, w='rollback', vi='quay lui')
        CustomWord.objects.create(user=self.user, w='cache', vi='bộ nhớ đệm')
        CustomWord.objects.create(user=self.other, w='secret', vi='bí mật')
        response = self.client.get(reverse('english:my_words') + '?q=quay')
        self.assertContains(response, 'rollback')
        self.assertNotContains(response, 'bộ nhớ đệm')
        self.assertNotContains(self.client.get(reverse('english:my_words')), 'secret')

    def test_backup_round_trip_keeps_custom_words(self):
        from core.exports import export_json
        CustomWord.objects.create(user=self.user, w='deploy', vi='triển khai', box=3)
        data = json.loads(export_json(self.user))
        self.assertEqual(len(data['models']['english.CustomWord']), 1)


class GoalAndHomeTests(Base):
    def test_goal_is_saved_and_clamped(self):
        self.client.post(reverse('english:set_goal'), {'daily_new_words': '100'})
        self.assertEqual(ToeicProfile.objects.get(user=self.user).daily_new_words, 60)
        self.client.post(reverse('english:set_goal'), {'daily_new_words': 'abc'})
        self.assertEqual(ToeicProfile.objects.get(user=self.user).daily_new_words, 60)
        self.assertEqual(review.daily_goal(self.user), 60)

    def test_home_shows_goal_progress_and_year_heatmap(self):
        ToeicProfile.objects.create(user=self.user, daily_new_words=10)
        for word in self.unit['words'][:4]:
            TermProgress.objects.create(user=self.user, course='it', unit_id=self.unit['id'], word_id=word['id'],
                                        due=self.today + timedelta(days=1))
        CustomWord.objects.create(user=self.user, w='deploy', vi='triển khai')
        old = timezone.make_aware(datetime.combine(self.today - timedelta(days=200), time(12)))
        PracticeAttempt.objects.create(user=self.user, kind='part5', correct=1, total=2, created_at=old)
        response = self.client.get(reverse('english:home'))
        rhythm = response.context['rhythm']
        self.assertEqual((rhythm['today'], rhythm['goal'], rhythm['goal_percent']), (5, 10, 50))
        cells = {c['date']: c for col in rhythm['heatmap']['columns'] for c in col if c}
        self.assertEqual(cells[self.today]['value'], 5)
        self.assertEqual(cells[self.today - timedelta(days=200)]['value'], 1)
        self.assertEqual(rhythm['active_days_year'], 2)
        self.assertContains(response, 'Một năm học tiếng Anh')


class AudioTests(Base):
    def test_terms_examples_and_readings_point_at_existing_clips(self):
        word = self.esp_word
        term, example = audio.term_clips(word)
        self.assertEqual(word['clip'], term['src'])
        self.assertEqual(word['ex_clip'], example['src'])
        self.assertTrue(self.unit['reading']['lines'])
        self.assertEqual(' '.join(line['text'] for line in self.unit['reading']['lines']).split(),
                         ' '.join(self.unit['reading']['paragraphs']).split())
        # Clip nào có tên file thì file đó phải nằm trong thư mục audio
        for clip in [word['clip'], word['ex_clip']] + [line['src'] for line in self.unit['reading']['lines']]:
            if clip:
                self.assertTrue((audio.AUDIO_DIR / clip).exists(), clip)

    def test_audio_command_knows_about_esp_clips(self):
        from toeic.management.commands.toeic_audio import wanted
        files = wanted()
        self.assertIn(audio.term_clips(self.esp_word)[0]['file'], files)

    def test_learn_page_sends_clip_names(self):
        response = self.client.get(reverse('english:learn', args=[self.unit['id']]))
        self.assertIn('clip', response.context['cards'][0])
        self.assertContains(response, 'data-audio=')


class AutomationTests(Base):
    def test_studying_ticks_english_habit_and_fires_rule_once_a_day(self):
        habit = Habit.objects.create(user=self.user, name='Học tiếng Anh', auto_source='english')
        rule = AutomationRule.objects.create(user=self.user, trigger='english_study', action='award_xp', xp=5)
        self.post_json(reverse('english:learn', args=[self.unit['id']]), {'ids': [self.esp_word['id']]})
        self.assertTrue(HabitLog.objects.filter(habit=habit, date=self.today).exists())
        PracticeAttempt.objects.create(user=self.user, kind='vocab', correct=1, total=1)
        self.post_json(reverse('english:review_all'), {'results': [{'id': self.esp_word['id'], 'ok': True}]})
        self.assertEqual(RuleRun.objects.filter(rule=rule).count(), 1)
        self.assertIn('học tiếng Anh', rule.sentence)

    def test_unit_activity_counts_as_studying(self):
        habit = Habit.objects.create(user=self.user, name='Tiếng Anh', auto_source='english')
        exercises = self.unit['reading']['questions']
        self.post_json(reverse('english:reading', args=[self.unit['id']]), {'answers': [0] * len(exercises)})
        self.assertTrue(HabitLog.objects.filter(habit=habit, date=self.today).exists())

    def test_morning_digest_mentions_due_words_and_links_to_review(self):
        self.due_everywhere()
        now = timezone.make_aware(datetime.combine(self.today, time(9)))
        digest = next(r for r in due_reminders(self.user, now) if r[0].startswith('digest:'))
        self.assertIn('3 từ tiếng Anh đang chờ ôn', digest[2])
        self.assertEqual(digest[3], reverse('english:review_all') + '?scope=due')

    def test_today_card_combines_all_english(self):
        self.assertIsNone(review.today_summary(self.user, self.today))
        self.due_everywhere()
        card = review.today_summary(self.user, self.today)
        self.assertEqual(card['due'], 3)
        self.assertEqual(card['learned'], 3)
        self.assertEqual(card['esp_next']['unit']['id'], self.unit['id'])
        self.assertIsNotNone(card['lesson'])
        self.assertContains(self.client.get(reverse('core:dashboard')), 'Tiếng Anh hôm nay')

    def test_daily_quest_asks_to_review_due_words_and_completes(self):
        from automation.quests import ensure_quests, evaluate
        self.due_everywhere()
        quest = next(q for q in ensure_quests(self.user, self.today) if q.code.startswith('english'))
        self.assertEqual((quest.code, quest.target), ('english_review', 3))
        self.post_json(reverse('english:review_all'), {'results': [
            {'id': q['id'], 'ok': True} for q in review.build_quiz(self.user, 'due')]})
        quests, _ = evaluate(self.user, self.today)
        self.assertTrue(next(q for q in quests if q.code == 'english_review').done)

    def test_daily_quest_asks_for_new_words_when_nothing_is_due(self):
        from automation.quests import ensure_quests
        CustomWord.objects.create(user=self.user, w='deploy', vi='x', due=self.today + timedelta(days=2))
        codes = [q.code for q in ensure_quests(self.user, self.today)]
        self.assertIn('english_new', codes)
        self.assertNotIn('english_review', codes)
        DailyQuest.objects.all().delete()


class ScoreChartTests(Base):
    def test_history_includes_mock_tests_and_official_scores(self):
        from toeic import services as toeic_services
        self.assertIsNone(toeic_services.score_history(self.user))
        profile = ToeicProfile.objects.create(user=self.user, target_score=700,
                                              exam_date=self.today + timedelta(days=30))
        first = timezone.make_aware(datetime.combine(self.today - timedelta(days=20), time(10)))
        PracticeAttempt.objects.create(user=self.user, kind='test', score=550, total=200, created_at=first,
                                       detail={'section': 'full'})
        PracticeAttempt.objects.create(user=self.user, kind='test', score=300, total=100,
                                       detail={'section': 'listening'})     # nửa đề: không vẽ
        OfficialScore.objects.create(user=self.user, date=self.today - timedelta(days=5), listening=320, reading=300)
        history = toeic_services.score_history(self.user, profile, self.today)
        self.assertEqual([p['score'] for p in history['mocks']], [550])
        self.assertEqual(history['latest']['score'], 620)
        self.assertEqual(history['gap'], 80)
        chart = toeic_services.score_chart(history)
        self.assertEqual(len(chart['labels']), 3)                         # 2 ngày có điểm + ngày thi
        self.assertTrue(chart['labels'][-1].startswith('Thi '))
        self.assertEqual(chart['mocks'], [550, None, None])
        self.assertEqual(chart['officials'], [None, 620, None])
        response = self.client.get(reverse('toeic:home'))
        self.assertContains(response, 'Diễn biến điểm')
        self.assertContains(response, 'scoreChart')


class StudySessionTests(Base):
    def test_daily_review_reward_is_given_once_and_shared_by_every_review_page(self):
        ids = [w['id'] for w in self.unit['words'][:2]]
        services.mark_learned(self.user, ids)
        payload = {'results': [{'id': ids[0], 'ok': True}]}
        first = self.post_json(reverse('english:review', args=['it']), payload).json()
        again = self.post_json(reverse('english:review_all'), payload).json()
        self.assertEqual((first['xp_gained'], again['xp_gained']), (10, 0))
        self.assertEqual(XPEvent.objects.filter(user=self.user, key__startswith='english:review:').count(), 1)

    def test_empty_review_gives_no_reward(self):
        data = self.post_json(reverse('toeic:vocab_review'), {'results': []}).json()
        self.assertEqual((data['total'], data['xp_gained']), (0, 0))

    def test_flight_path_starts_at_first_unit_then_moves_on(self):
        path = self.client.get(reverse('english:home')).context['path']
        self.assertEqual([s['current'] for s in path['stops'][:2]], [True, False])
        self.assertEqual([(s['row'], s['col'], s['link']) for s in path['stops'][4:7]],
                         [(1, 5, 'right'), (2, 5, 'turn-right'), (2, 4, 'left')])
        services.mark_learned(self.user, [w['id'] for w in self.unit['words']])
        path = self.client.get(reverse('english:home')).context['path']
        self.assertEqual(path['next_url'], reverse('english:focus', args=[self.unit['id']]))

    def test_flight_path_when_every_unit_is_done(self):
        for unit in content.course('it')['units']:
            services.mark_learned(self.user, [w['id'] for w in unit['words']])
            for kind in ('focus', 'reading'):
                services.save_activity(self.user, unit, kind, [])
        path = self.client.get(reverse('english:home')).context['path']
        self.assertNotIn('next_url', path)
        self.assertTrue(all(s['reached'] and not s['current'] for s in path['stops']))

    def test_focus_mode_only_when_there_are_words(self):
        url = reverse('english:review_all')
        self.assertNotContains(self.client.get(url), ' data-focus')
        services.mark_learned(self.user, [self.unit['words'][0]['id']])
        TermProgress.objects.filter(user=self.user).update(due=timezone.localdate())
        self.assertContains(self.client.get(url), ' data-focus')
