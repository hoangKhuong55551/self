"""Phân hệ TOEIC: nội dung hợp lệ, chấm điểm, lịch ôn từ, tiến độ và quyền riêng tư."""
import json
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import XPEvent

from . import audio, content, services, validate
from .models import LessonProgress, OfficialScore, PracticeAttempt, QuestionProgress, ToeicProfile, WordProgress

User = get_user_model()


class Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('an', password='password123')
        self.client.force_login(self.user)
        self.today = timezone.localdate()

    def post_json(self, url, data):
        return self.client.post(url, json.dumps(data), content_type='application/json')


class ContentTests(TestCase):
    def test_all_content_files_are_valid(self):
        validate.errors.clear()
        validate.stats.clear()
        self.assertEqual(validate.main(), 0, validate.errors[:10])

    def test_expected_amount_of_material(self):
        self.assertEqual(len(content.grammar_lessons()), 24)
        self.assertEqual([lesson['order'] for lesson in content.grammar_lessons()], list(range(1, 25)))
        counts = {s: sum(len(t['words']) for t in content.section_topics(s)) for s in content.SECTIONS}
        self.assertEqual(counts, {'lv1': 1034, 'lv2': 1520, 'lv3': 2212, 'lc': 400, 'rc': 400, 'topics': 600})
        self.assertEqual([len(content.section_topics(s)) for s in content.LEVELS], [40, 62, 90])
        self.assertEqual(len(content.word_index()), 6166)          # mã từ không trùng nhau
        for part in content.PARTS:
            self.assertTrue(content.part_sets(part), f'Part {part} chưa có bộ câu hỏi')
        self.assertTrue(content.dictations())

    def test_ids_are_unique_and_url_safe(self):
        ids = [s['id'] for s in content.practice_sets()] + [d['id'] for d in content.dictations()]
        ids += [t['id'] for t in content.vocab_topics()] + [lesson['id'] for lesson in content.grammar_lessons()]
        self.assertEqual(len(ids), len(set(ids)))
        for value in ids:
            self.assertRegex(value, r'^[a-z0-9-]+$')

    def test_full_tests_follow_the_real_blueprint(self):
        for exam in content.tests():
            if not exam['full']:
                continue
            self.assertEqual((exam['count'], exam['listening'], exam['reading']), (200, 100, 100))
            numbers = [q['n'] for g in content.test_groups(exam) for q in g['questions']]
            self.assertEqual(numbers, list(range(1, 201)))

    def test_test_payload_never_contains_keys(self):
        groups = content.client_groups(content.practice_sets()[0]['groups'], 1, with_keys=False)
        self.assertNotIn('answer', json.dumps(groups))
        self.assertNotIn('explain', json.dumps(groups))


class ScoringTests(TestCase):
    def test_scaled_score_bounds_and_monotonic(self):
        for area in ('listening', 'reading'):
            scores = [services.scaled_score(area, n) for n in range(101)]
            self.assertEqual((scores[0], scores[100]), (5, 495))
            self.assertEqual(scores, sorted(scores))
            self.assertTrue(all(s % 5 == 0 for s in scores))
        self.assertEqual(services.scaled_score('reading', 0, 0), 5)

    def test_normalize_and_fill_grading(self):
        self.assertEqual(services.normalize("  Hasn’t   BEEN sent. "), "hasn't been sent")
        fill = {'type': 'fill', 'answers': ['has worked', 'has been working']}
        self.assertTrue(services.grade_exercise(fill, ' Has  Worked.'))
        self.assertFalse(services.grade_exercise(fill, 'worked'))
        self.assertFalse(services.grade_exercise(fill, ''))
        order = {'type': 'order', 'answers': ['The invoice has been sent.']}
        self.assertTrue(services.grade_exercise(order, 'the invoice has been sent'))
        self.assertTrue(services.grade_exercise({'type': 'mcq', 'answer': 2}, '2'))
        self.assertFalse(services.grade_exercise({'type': 'error', 'answer': 0}, ''))

    def test_dictation_counts_matching_words(self):
        self.assertEqual(services.grade_dictation('The store opens at nine thirty.', 'the store open at nine'), (4, 6))
        self.assertEqual(services.grade_dictation('Please call back.', ''), (0, 3))


class GrammarTests(Base):
    def setUp(self):
        super().setUp()
        self.lesson = content.grammar_lessons()[0]
        self.key = [ex.get('answer', (ex.get('answers') or [''])[0]) for ex in self.lesson['exercises']]

    def test_every_exercise_key_grades_as_correct(self):
        for lesson in content.grammar_lessons():
            key = [ex.get('answer', (ex.get('answers') or [''])[0]) for ex in lesson['exercises']]
            self.assertTrue(all(services.grade_lesson(lesson, key)), lesson['id'])

    def test_theory_then_exercises_completes_the_lesson(self):
        lid = self.lesson['id']
        r = self.client.post(reverse('toeic:grammar_flag', args=[lid]), {'action': 'theory'})
        self.assertRedirects(r, reverse('toeic:grammar_practice', args=[lid]))
        progress = LessonProgress.objects.get(user=self.user, lesson_id=lid)
        self.assertTrue(progress.theory_done)
        self.assertFalse(progress.is_completed)          # mới đọc lý thuyết thì chưa tính hoàn thành

        wrong = list(self.key)
        wrong[0] = '' if isinstance(wrong[0], str) else (wrong[0] + 1) % 4
        data = self.post_json(reverse('toeic:grammar_submit', args=[lid]), {'answers': wrong}).json()
        self.assertEqual((data['correct'], data['total'], data['completed']), (len(wrong) - 1, len(wrong), True))
        self.assertFalse(data['results'][0])

        self.post_json(reverse('toeic:grammar_submit', args=[lid]), {'answers': self.key})
        progress.refresh_from_db()
        self.assertEqual((progress.attempts, progress.best_correct, progress.best_percent), (2, len(wrong), 100))
        self.assertEqual(XPEvent.objects.filter(user=self.user, key=f'toeic:lesson:{lid}').count(), 1)
        done = self.client.get(reverse('toeic:grammar') + '?show=done').context['overview']['groups']
        self.assertEqual([i['lesson']['id'] for g in done for i in g['items']], [lid])
        self.assertNotContains(self.client.get(reverse('toeic:grammar') + '?show=todo'), f'/grammar/{lid}/"')

    def test_levels_and_mixed_practice(self):
        groups = self.client.get(reverse('toeic:grammar')).context['overview']['groups']
        self.assertEqual([(g['key'], g['total']) for g in groups], [('lv1', 9), ('lv2', 11), ('lv3', 4)])
        self.assertEqual(groups[2]['advanced'], sum(len(b['exercises']) for b in content.grammar_mix_bank() if b['level'] == 3))
        self.assertGreaterEqual(groups[2]['advanced'], 180)
        for level in content.LEVELS:
            refs, exercises = services.build_mix(level)
            self.assertEqual((len(refs), len(set(refs)), len(exercises)), (20, 20, 20))
        self.assertEqual(sum(r.startswith('gx') for r in services.build_mix('lv3')[0]), 14)
        page = self.client.get(reverse('toeic:grammar_mix', args=['lv3']))
        self.assertContains(page, 'Luyện trộn ngữ pháp · 600–900+')
        self.assertEqual(self.client.get(reverse('toeic:grammar_mix', args=['topics'])).status_code, 404)
        refs = ['gx1.0', 'gx1.25', 'g19.0']
        key = [content.exercise_by_ref(r) for r in refs]
        answers = [str(key[0]['answer']), '3', '']
        url = reverse('toeic:grammar_mix_submit', args=['lv3']) + '?refs=' + ','.join(refs)
        data = self.post_json(url, {'answers': answers, 'seconds': 95}).json()
        self.assertEqual((data['results'], data['correct'], data['total']), ([True, False, False], 1, 3))
        attempt = PracticeAttempt.objects.get(user=self.user, ref='mix-lv3')
        self.assertEqual((attempt.kind, attempt.correct, attempt.total, attempt.seconds), ('grammar', 1, 3, 95))
        self.assertFalse(LessonProgress.objects.filter(user=self.user).exists())
        bad = reverse('toeic:grammar_mix_submit', args=['lv3']) + '?refs=khong.1'
        self.assertEqual(self.post_json(bad, {'answers': ['0']}).status_code, 400)
        lv3 = self.client.get(reverse('toeic:grammar')).context['overview']['groups'][2]
        self.assertEqual((lv3['mix_times'], lv3['mix_percent']), (1, 33))

    def test_star_toggle_and_filter(self):
        lid = self.lesson['id']
        url = reverse('toeic:grammar_flag', args=[lid])
        self.client.post(url, {'action': 'star'})
        self.assertTrue(LessonProgress.objects.get(user=self.user, lesson_id=lid).starred)
        r = self.client.get(reverse('toeic:grammar') + '?show=starred')
        self.assertEqual(sum(len(g['items']) for g in r.context['overview']['groups']), 1)
        self.client.post(url, {'action': 'star'})
        self.assertFalse(LessonProgress.objects.get(user=self.user, lesson_id=lid).starred)

    def test_lesson_page_shows_theory_traps_and_bad_ids_404(self):
        r = self.client.get(reverse('toeic:grammar_lesson', args=[self.lesson['id']]))
        self.assertContains(r, 'Các bẫy hay gặp')
        self.assertContains(r, self.lesson['sections'][0]['heading'])
        self.assertEqual(self.client.get(reverse('toeic:grammar_lesson', args=['khong-co'])).status_code, 404)
        self.assertEqual(self.post_json(reverse('toeic:grammar_submit', args=[self.lesson['id']]), {}).status_code, 400)


class VocabTests(Base):
    def setUp(self):
        super().setUp()
        self.topic = content.section_topics('topics')[0]
        self.ids = [w['id'] for w in self.topic['words']]

    def test_learn_then_review_updates_boxes_and_hard_list(self):
        url = reverse('toeic:vocab_learn', args=[self.topic['id']])
        self.assertEqual(self.post_json(url, {'ids': self.ids[:5] + ['khong-co']}).json()['added'], 5)
        self.assertEqual(self.post_json(url, {'ids': self.ids[:5]}).json()['added'], 0)      # không cộng trùng
        first = WordProgress.objects.get(user=self.user, word_id=self.ids[0])
        self.assertEqual((first.box, first.due), (1, self.today + timedelta(days=1)))

        r = self.post_json(reverse('toeic:vocab_review'), {'results': [
            {'id': self.ids[0], 'ok': True}, {'id': self.ids[1], 'ok': False}, {'id': self.ids[1], 'ok': True}]})
        self.assertEqual(r.json(), {'ok': True, 'correct': 1, 'total': 2, 'xp_gained': 10})                  # chỉ tính lần đầu
        good, bad = (WordProgress.objects.get(user=self.user, word_id=i) for i in self.ids[:2])
        self.assertEqual((good.box, good.correct, good.hard, good.due), (2, 1, False, self.today + timedelta(days=3)))
        self.assertEqual((bad.box, bad.wrong, bad.hard, bad.streak), (1, 1, True, 0))
        self.assertContains(self.client.get(reverse('toeic:vocab_words', args=['hard'])), self.topic['words'][1]['w'])

        for _ in range(services.HARD_CLEAR_STREAK):                                         # đúng 3 lần liên tiếp
            services.record_answer(self.user, self.ids[1], True)
        bad.refresh_from_db()
        self.assertFalse(bad.hard)

    def test_stats_percentages(self):
        services.mark_learned(self.user, self.ids)
        for i, word_id in enumerate(self.ids[:4]):
            services.record_answer(self.user, word_id, i < 3)
        stats = services.vocab_stats(self.user)
        overall = stats['overall']
        self.assertEqual((overall['learned'], overall['total'], overall['correct'], overall['wrong']), (12, 6166, 3, 1))
        self.assertEqual((overall['correct_percent'], overall['wrong_percent'], overall['hard']), (75, 25, 1))
        section = next(s for s in stats['sections'] if s['key'] == 'topics')
        self.assertEqual((section['stat']['learned'], section['topics'][0]['stat']['percent']), (12, 100))
        self.assertTrue(XPEvent.objects.filter(user=self.user, key=f'toeic:topic:{self.topic["id"]}').exists())
        r = self.client.get(reverse('toeic:vocab'))
        self.assertContains(r, 'Đúng 3 lượt (75%)')
        self.assertContains(r, 'sai 1 lượt (25%)')

    def test_quiz_scopes(self):
        self.assertEqual(services.build_quiz(self.user, 'due'), [])
        services.mark_learned(self.user, self.ids[:6])
        self.assertEqual(services.build_quiz(self.user, 'due'), [])                         # hẹn ôn từ ngày mai
        WordProgress.objects.filter(user=self.user, word_id__in=self.ids[:3]).update(due=self.today)
        due = services.build_quiz(self.user, 'due')
        self.assertEqual({q['id'] for q in due}, set(self.ids[:3]))
        topic_quiz = services.build_quiz(self.user, 'topic', self.topic['id'])
        self.assertEqual(len(topic_quiz), 12)
        for q in topic_quiz:                                                               # câu điền chỗ trống ghép lại đúng câu ví dụ
            self.assertEqual(q['cloze']['before'] + q['cloze']['answer'] + q['cloze']['after'], q['ex'])
        other = content.section_topics('lc')[0]
        both = services.build_quiz(self.user, 'topic', size=60, topics=[self.topic['id'], other['id']])
        self.assertEqual({q['id'].split(':')[0] for q in both}, {self.topic['id'], other['id']})
        self.assertEqual(len(both), 32)
        self.assertEqual(len(services.build_quiz(self.user, 'all', topics=[other['id']])), 0)   # chưa học từ nào ở chủ đề kia
        self.assertEqual(len(services.build_quiz(self.user, 'all', section='topics')), 6)
        services.record_answer(self.user, self.ids[0], False)
        self.assertEqual([q['id'] for q in services.build_quiz(self.user, 'hard')], [self.ids[0]])

    def test_cloze_covers_almost_every_word(self):
        words = list(content.word_index().values())
        missing = [w['id'] for w in words if not w['cloze']]
        self.assertLess(len(missing) / len(words), 0.02)       # từ không tách được chỗ trống chỉ bỏ dạng điền câu
        self.assertEqual(content.make_cloze('bring up', 'Mr. Chen brought up the parking problem.')['answer'], 'brought up')
        self.assertEqual(content.make_cloze('be exposed to', 'New staff are exposed to every procedure.')['answer'], 'are exposed to')
        self.assertIsNone(content.make_cloze('rate', 'I would rather stay at home.'))

    def test_tick_learned_and_untick(self):
        url = reverse('toeic:word_learned')
        r = self.post_json(url, {'id': self.ids[0], 'learned': True})
        self.assertEqual(r.json(), {'ok': True, 'learned': True, 'topic_learned': 1})
        self.assertTrue(WordProgress.objects.filter(user=self.user, word_id=self.ids[0]).exists())
        page = self.client.get(reverse('toeic:vocab_topic', args=[self.topic['id']]))
        self.assertContains(page, 'data-learn-word', count=12)
        self.assertContains(page, ' checked', count=1)
        r = self.post_json(url, {'id': self.ids[0], 'learned': False})
        self.assertEqual(r.json()['topic_learned'], 0)
        self.assertFalse(WordProgress.objects.filter(user=self.user).exists())
        self.assertEqual(self.post_json(url, {'id': 'khong-co', 'learned': True}).status_code, 404)

    def test_three_score_levels(self):
        home = self.client.get(reverse('toeic:home'))
        for band in ('0–300+', '300–600', '600–900+'):
            self.assertContains(home, band)
        vocab = self.client.get(reverse('toeic:vocab'))
        self.assertEqual([s['key'] for s in vocab.context['levels']], ['lv1', 'lv2', 'lv3'])
        self.assertEqual(self.client.get(reverse('toeic:vocab_level', args=['topics'])).status_code, 404)
        first = content.section_topics('lv1')[0]
        services.mark_learned(self.user, [w['id'] for w in first['words']])
        page = self.client.get(reverse('toeic:vocab_level', args=['lv1']))
        self.assertContains(page, 'TOEIC 0–300+')
        self.assertEqual(page.context['s']['stat']['learned'], len(first['words']))
        self.assertEqual(page.context['next_topic']['topic']['id'], content.section_topics('lv1')[1]['id'])
        topic = self.client.get(reverse('toeic:vocab_topic', args=[first['id']]))
        self.assertContains(topic, reverse('toeic:vocab_level', args=['lv1']))
        self.assertTrue(services.build_quiz(self.user, 'all', section='lv1'))
        self.assertFalse(services.build_quiz(self.user, 'all', section='lv3'))

    def test_review_setup_and_custom_selection(self):
        setup = self.client.get(reverse('toeic:vocab_review'))
        self.assertTemplateUsed(setup, 'toeic/vocab_review_setup.html')
        self.assertContains(setup, 'name="topic"', count=len(content.vocab_topics()))
        other = content.section_topics('rc')[0]
        services.mark_learned(self.user, self.ids[:2])
        url = reverse('toeic:vocab_review')
        page = self.client.get(url, {'scope': 'topic', 'topic': [self.topic['id'], other['id']], 'size': '60'})
        self.assertEqual(len(page.context['questions']), 32)
        self.assertIn('2 chủ đề', page.context['title'])
        learned = self.client.get(url, {'scope': 'all', 'topic': [self.topic['id'], other['id']]})
        self.assertEqual({q['id'] for q in learned.context['questions']}, set(self.ids[:2]))
        empty = self.client.get(url, {'scope': 'topic'})
        self.assertEqual(empty.context['questions'], [])
        self.assertContains(empty, 'chưa chọn chủ đề nào')

    def test_star_requires_learned_word(self):
        url = reverse('toeic:word_star')
        self.assertEqual(self.post_json(url, {'id': self.ids[0]}).status_code, 400)
        services.mark_learned(self.user, self.ids[:1])
        self.assertTrue(self.post_json(url, {'id': self.ids[0]}).json()['starred'])
        self.assertContains(self.client.get(reverse('toeic:vocab_words', args=['starred'])), self.topic['words'][0]['w'])
        self.assertEqual(self.post_json(url, {'id': 'x:y'}).status_code, 404)


class PracticeTests(Base):
    def test_set_attempt_is_graded_on_the_server(self):
        practice = content.part_sets(5)[0]
        questions = [q for g in practice['groups'] for q in g['questions']]
        answers = {str(q['n']): q['answer'] for q in questions}
        answers[str(questions[0]['n'])] = (questions[0]['answer'] + 1) % 4
        answers['999'] = 1                                   # số câu không tồn tại
        answers[str(questions[1]['n'])] = 9                  # phương án ngoài khoảng → coi như bỏ trống
        r = self.post_json(reverse('toeic:practice', args=[practice['id']]), {'answers': answers, 'seconds': 120})
        attempt = PracticeAttempt.objects.get(user=self.user)
        self.assertEqual(r.json()['url'], reverse('toeic:attempt', args=[attempt.pk]))
        self.assertEqual((attempt.kind, attempt.correct, attempt.total, attempt.seconds), ('part5', len(questions) - 2, len(questions), 120))
        page = self.client.get(reverse('toeic:attempt', args=[attempt.pk]))
        self.assertContains(page, 'Chưa trả lời')
        self.assertContains(page, questions[0]['explain'][:30])
        wrong_only = self.client.get(reverse('toeic:attempt', args=[attempt.pk]) + '?show=wrong')
        self.assertEqual(sum(1 for g in wrong_only.context['review'] if not g.get('hidden')), 2)
        self.assertContains(self.client.get(reverse('toeic:reading')), f'{attempt.percent}%')

    def test_every_set_page_renders(self):
        for practice in content.practice_sets():
            with self.subTest(set=practice['id']):
                self.assertEqual(self.client.get(reverse('toeic:practice', args=[practice['id']])).status_code, 200)

    def test_dictation_attempt(self):
        lesson = content.dictations()[0]
        typed = [lesson['items'][0]['text'], 'xyz']
        r = self.post_json(reverse('toeic:dictation', args=[lesson['id']]), {'typed': typed})
        attempt = PracticeAttempt.objects.get(user=self.user, kind='dictation')
        self.assertEqual(attempt.correct, len(services.normalize(typed[0]).split()))
        self.assertEqual(attempt.detail['perfect'], 1)
        self.assertContains(self.client.get(r.json()['url']), 'Bạn gõ: xyz')

    def test_mock_test_scoring_and_review(self):
        exams = content.tests()
        if not exams:
            self.skipTest('Chưa có đề thi')
        exam = exams[0]
        page = self.client.get(reverse('toeic:test_take', args=[exam['id']]))
        payload = json.dumps(page.context['groups'])
        self.assertNotIn('"answer"', payload)                # đề thi không gửi đáp án xuống trình duyệt
        answers = {str(q['n']): q['answer'] for g in content.test_groups(exam) for q in g['questions']}
        r = self.post_json(reverse('toeic:test_take', args=[exam['id']]), {'answers': answers, 'seconds': 7000})
        attempt = PracticeAttempt.objects.get(user=self.user, kind='test')
        self.assertEqual(attempt.correct, exam['count'])
        if exam['full']:
            self.assertEqual(attempt.score, 990)
        review = self.client.get(r.json()['url'])
        self.assertContains(review, 'Listening')
        self.assertContains(self.client.get(reverse('toeic:tests')), str(attempt.score))

        self.post_json(reverse('toeic:test_take', args=[exam['id']]), {'answers': {}, 'mode': 'free'})
        empty = PracticeAttempt.objects.filter(user=self.user, kind='test').first()
        self.assertEqual((empty.correct, empty.detail['mode']), (0, 'free'))
        if exam['full']:
            self.assertEqual(empty.score, 10)


class HomeAndPrivacyTests(Base):
    def test_goal_form_and_summary(self):
        r = self.client.post(reverse('toeic:home'), {'target_score': '752', 'exam_date': str(self.today + timedelta(days=30))})
        self.assertRedirects(r, reverse('toeic:roadmap'))
        profile = ToeicProfile.objects.get(user=self.user)
        self.assertEqual((profile.target_score, profile.exam_date), (750, self.today + timedelta(days=30)))
        self.client.post(reverse('toeic:home'), {'target_score': '5000'})
        profile.refresh_from_db()
        self.assertEqual(profile.target_score, 750)
        page = self.client.get(reverse('toeic:home'))
        self.assertContains(page, 'Còn 30 ngày tới ngày thi')
        self.assertEqual(page.context['summary']['streak'], 0)
        services.save_set_attempt(self.user, content.part_sets(5)[0], {})
        self.assertEqual(self.client.get(reverse('toeic:home')).context['summary']['streak'], 1)

    def test_pages_require_login_and_hide_other_users_progress(self):
        other = User.objects.create_user('binh', password='password123')
        topic = content.vocab_topics()[0]
        services.mark_learned(other, [w['id'] for w in topic['words']])
        theirs = services.save_set_attempt(other, content.part_sets(5)[0], {})
        self.assertEqual(self.client.get(reverse('toeic:attempt', args=[theirs.pk])).status_code, 404)
        self.assertEqual(services.vocab_stats(self.user)['overall']['learned'], 0)
        self.assertNotContains(self.client.get(reverse('toeic:history')), 'Part 5')
        self.client.logout()
        for name in ('home', 'grammar', 'vocab', 'listening', 'reading', 'tests', 'history'):
            self.assertEqual(self.client.get(reverse(f'toeic:{name}')).status_code, 302, name)

    def test_backup_round_trip_keeps_progress(self):
        from core.exports import export_json
        from core.restore import restore

        services.mark_learned(self.user, [content.vocab_topics()[0]['words'][0]['id']])
        services.save_lesson_result(self.user, content.grammar_lessons()[0], [])
        ToeicProfile.objects.create(user=self.user, target_score=800)
        data = json.loads(export_json(self.user))
        restore(self.user, data, mode='replace')
        self.assertEqual(WordProgress.objects.filter(user=self.user).count(), 1)
        self.assertEqual(LessonProgress.objects.get(user=self.user).attempts, 1)
        self.assertEqual(ToeicProfile.objects.get(user=self.user).target_score, 800)
        self.assertEqual(PracticeAttempt.objects.filter(user=self.user).count(), 1)
        restore(self.user, data, mode='merge')                # gộp lần nữa không nhân đôi
        self.assertEqual(WordProgress.objects.filter(user=self.user).count(), 1)
        self.assertEqual(LessonProgress.objects.filter(user=self.user).count(), 1)


class QuestionTrackingTests(Base):
    """Sổ câu sai, thống kê theo dạng câu, luyện điểm yếu và nhịp làm bài."""

    def setUp(self):
        super().setUp()
        self.practice = content.part_sets(7)[0]
        self.questions = [q for g in self.practice['groups'] for q in g['questions']]
        self.url = reverse('toeic:practice', args=[self.practice['id']])

    def answers(self, wrong=()):
        return {str(q['n']): (q['answer'] + 1) % 4 if q['n'] in wrong else q['answer'] for q in self.questions}

    def test_every_question_has_a_stable_unique_id(self):
        index = content.question_index()
        total = sum(s['count'] for s in content.practice_sets()) + sum(t['count'] for t in content.tests())
        self.assertEqual(len(index), total)
        for qid in index:
            self.assertRegex(qid, r'^[a-z0-9-]+$')
            self.assertLessEqual(len(qid), 60)

    def test_wrong_answers_enter_the_notebook_and_leave_after_two_correct(self):
        first, second = self.questions[0], self.questions[1]
        times = {str(q['n']): 90 for q in self.questions}
        self.post_json(self.url, {'answers': self.answers(wrong=[first['n']]), 'times': times})
        row = QuestionProgress.objects.get(user=self.user, qid=first['qid'])
        self.assertEqual((row.wrong, row.correct, row.noted, row.box, row.due), (1, 0, True, 1, self.today + timedelta(days=1)))
        self.assertEqual((row.seconds, row.timed, row.part, row.tag), (90, 1, 7, first.get('tag', '')))
        self.assertFalse(QuestionProgress.objects.get(user=self.user, qid=second['qid']).noted)
        self.assertContains(self.client.get(reverse('toeic:notebook')), first['options'][first['answer']])

        self.post_json(self.url, {'answers': self.answers()})
        row.refresh_from_db()
        self.assertEqual((row.noted, row.streak, row.box), (True, 1, 2))
        self.post_json(self.url, {'answers': self.answers()})
        row.refresh_from_db()
        self.assertEqual((row.noted, row.due, row.correct), (False, None, 2))

    def test_skipped_questions_are_not_recorded(self):
        answers = self.answers()
        del answers[str(self.questions[0]['n'])]
        self.post_json(self.url, {'answers': answers})
        self.assertEqual(QuestionProgress.objects.filter(user=self.user).count(), len(self.questions) - 1)

    def test_insights_rank_weak_tags_and_drill_targets_them(self):
        weak_tag = services.tag_key(self.questions[0]['tag'])
        wrong = [q['n'] for q in self.questions if services.tag_key(q.get('tag', '')) == weak_tag]
        self.post_json(self.url, {'answers': self.answers(wrong=wrong)})
        data = services.insights(self.user)
        self.assertEqual(data['answered'], len(self.questions))
        self.assertEqual((data['weak'][0]['part'], data['weak'][0]['tag'], data['weak'][0]['percent']), (7, weak_tag, 0))
        page = self.client.get(reverse('toeic:insights'))
        self.assertContains(page, services.tag_label(weak_tag))

        drill = self.client.get(reverse('toeic:drill') + '?mode=weak')
        refs = drill.context['refs']
        self.assertTrue(refs)
        for ref in refs:
            group = content.group_index()[ref]
            self.assertTrue(any((group['part'], services.tag_key(q.get('tag', ''))) == (7, weak_tag) for q in group['questions']))
        groups = content.collection(refs)
        self.assertEqual([q['n'] for g in groups for q in g['questions']], list(range(1, drill.context['count'] + 1)))
        answers = {str(q['n']): q['answer'] for g in groups for q in g['questions']}
        r = self.post_json(reverse('toeic:drill'), {'refs': refs, 'answers': answers, 'title': 'Luyện điểm yếu', 'seconds': 60})
        attempt = PracticeAttempt.objects.get(user=self.user, kind='drill')
        self.assertEqual((attempt.correct, attempt.total, attempt.detail['refs']), (drill.context['count'], drill.context['count'], refs))
        self.assertContains(self.client.get(r.json()['url']), 'Chính xác')
        self.assertEqual(self.post_json(reverse('toeic:drill'), {'refs': ['khong-co'], 'answers': {}}).status_code, 400)

    def test_due_drill_and_empty_states(self):
        self.assertRedirects(self.client.get(reverse('toeic:drill') + '?mode=due'), reverse('toeic:insights'))
        self.post_json(self.url, {'answers': self.answers(wrong=[self.questions[0]['n']])})
        self.assertRedirects(self.client.get(reverse('toeic:drill') + '?mode=due'), reverse('toeic:insights'))   # hẹn ngày mai
        refs, _ = services.build_drill(self.user, 'due', today=self.today + timedelta(days=1))
        self.assertEqual(refs, [self.practice['groups'][0]['ref']])
        self.assertEqual(self.client.get(reverse('toeic:drill') + '?mode=notebook').context['refs'], refs)

    def test_pace_report_flags_slow_parts(self):
        times = {str(q['n']): 120 for q in self.questions}
        r = self.post_json(self.url, {'answers': self.answers(wrong=[self.questions[0]['n']]), 'times': times, 'seconds': 999})
        page = self.client.get(r.json()['url'])
        pace = page.context['pace']
        self.assertEqual((pace['rows'][0]['part'], pace['rows'][0]['average'], pace['rows'][0]['slow'], pace['over']), (7, 120, True, True))
        self.assertEqual(pace['slowest'][0]['over'], 120 - services.PACE[7])
        self.assertContains(page, 'Nhịp làm bài phần đọc')
        self.assertEqual(services.clean_times(self.practice['groups'], {'1': 'x', '2': -5, '3': 99999, '999': 10}), {})
        self.assertIsNone(services.pace_report(self.practice['groups'], {}))


class MixedTestTests(Base):
    def test_mixed_test_follows_blueprint_and_is_repeatable(self):
        exam = content.test('mix-4242')
        self.assertEqual({p['part']: p['count'] for p in exam['parts']}, content.TEST_BLUEPRINT)
        self.assertTrue(exam['full'])
        numbers = [q['n'] for g in content.test_groups(exam) for q in g['questions']]
        self.assertEqual(numbers, list(range(1, 201)))
        refs = [g['ref'] for g in content.test_groups(exam)]
        self.assertEqual(len(refs), len(set(refs)))
        content.mixed_test.cache_clear()
        self.assertEqual([g['ref'] for g in content.test_groups(content.test('mix-4242'))], refs)
        self.assertNotEqual([g['ref'] for g in content.test_groups(content.test('mix-4243'))], refs)
        fixed = {g['ref'] for t in content.tests() for g in content.test_groups(t)}
        self.assertFalse(fixed & set(refs))                    # đề cố định không bị lấy vào đề ghép
        self.assertIsNone(content.test('mix-abc'))

    def test_new_mixed_test_redirects_and_scores(self):
        r = self.client.get(reverse('toeic:test_mix'))
        self.assertRegex(r.url, r'/tests/mix-\d+/$')
        test_id = r.url.rstrip('/').split('/')[-1]
        exam = content.test(test_id)
        page = self.client.get(r.url)
        self.assertNotIn('"answer"', json.dumps(page.context['groups']))
        answers = {str(q['n']): q['answer'] for g in content.test_groups(exam) for q in g['questions']}
        done = self.post_json(r.url, {'answers': answers, 'seconds': 7000})
        attempt = PracticeAttempt.objects.get(user=self.user, kind='test')
        self.assertEqual((attempt.score, attempt.ref, len(attempt.detail['refs'])), (990, test_id, len(content.test_groups(exam))))
        self.assertNotContains(self.client.get(done.json()['url']), 'tq-dawn')
        self.assertContains(self.client.get(done.json()['url'] + '?done=1'), 'tq-dawn')
        self.assertEqual(QuestionProgress.objects.filter(user=self.user).count(), 200)

    def test_mixed_test_prefers_unseen_questions(self):
        first = self.client.get(reverse('toeic:test_mix')).url
        exam = content.test(first.rstrip('/').split('/')[-1])
        answers = {str(q['n']): q['answer'] for g in content.test_groups(exam) for q in g['questions']}
        self.post_json(first, {'answers': answers, 'unsure': ['3', '999', None]})
        url = self.client.get(reverse('toeic:test_mix')).url
        self.assertIn('?refs=', url)
        page = self.client.get(url)
        self.assertContains(page, '?refs=')                       # địa chỉ nộp bài giữ nguyên danh sách câu
        old = {g['ref'] for g in content.test_groups(exam)}
        new = [g['ref'] for g in page.context['groups']]
        self.assertFalse(old & set(new))                          # ngân hàng còn đủ câu mới
        exam2 = content.mixed_from_refs('mix-1', new)
        self.assertEqual({p['part']: p['count'] for p in exam2['parts']}, content.TEST_BLUEPRINT)
        right = {str(q['n']): q['answer'] for g in content.test_groups(exam2) for q in g['questions']}
        self.post_json(url, {'answers': right})
        self.post_json(url, {'answers': right})
        again, second, earlier = PracticeAttempt.objects.filter(user=self.user, kind='test').order_by('-pk')
        self.assertEqual((second.correct, second.detail['met'], again.detail['met']), (200, 0, 200))
        self.assertContains(self.client.get(reverse('toeic:attempt', args=[again.pk])), '100% câu trong đề bạn đã gặp')
        self.assertEqual(earlier.detail['unsure'], [3])
        shown = self.client.get(reverse('toeic:attempt', args=[earlier.pk]) + '?show=unsure')
        self.assertContains(shown, 'Câu chưa chắc (1)')
        self.assertContains(shown, 'id="q', count=1)

    def test_mixed_test_rejects_bad_refs(self):
        for refs in ('khong-co', 'r5-01-g1', 'test-01-p1-g1'):
            url = reverse('toeic:test_take', args=['mix-1']) + '?refs=' + refs
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_validator_flags_answers_that_are_always_longest(self):
        validate.errors.clear()
        validate.stats.clear()
        with mock.patch.dict(validate.LONGEST_LIMIT, {2: 1}):
            self.assertEqual(validate.main(), 1)
        self.assertIn('Part 2', validate.errors[-1])

    def test_reading_only_test(self):
        r = self.client.get(reverse('toeic:test_mix') + '?section=reading')
        test_id = r.url.rstrip('/').split('/')[-1]
        exam = content.test(test_id)
        self.assertEqual((exam['count'], exam['listening'], exam['reading'], exam['section']), (100, 0, 100, 'reading'))
        self.assertEqual(content.test_groups(exam)[0]['first'], 1)
        answers = {str(q['n']): q['answer'] for g in content.test_groups(exam) for q in g['questions']}
        done = self.post_json(r.url, {'answers': answers, 'times': {str(n): 30 for n in range(1, 101)}})
        attempt = PracticeAttempt.objects.get(user=self.user, kind='test')
        self.assertEqual((attempt.score, attempt.detail['section']), (495, 'reading'))
        page = self.client.get(done.json()['url'])
        self.assertContains(page, 'chỉ phần Reading')
        self.assertFalse(page.context['pace']['over'])
        self.assertIsNone(services.home_summary(self.user)['best_test'])      # điểm 495 không tính là điểm đề đủ


class CalibrationTests(Base):
    def test_official_score_shifts_the_estimate(self):
        exam = content.tests()[0]
        answers = {str(q['n']): q['answer'] for g in content.test_groups(exam) for q in g['questions']}
        for n in range(1, 21):                                   # sai 20 câu nghe
            answers[str(n)] = (answers[str(n)] + 1) % 3
        self.post_json(reverse('toeic:test_take', args=[exam['id']]), {'answers': answers, 'seconds': 7000})
        attempt = PracticeAttempt.objects.get(user=self.user, kind='test')
        self.assertIsNone(services.calibration(self.user))
        mock = attempt.detail['areas']
        url = reverse('toeic:insights')
        self.client.post(url, {'date': self.today.isoformat(), 'listening': mock['listening']['score'] - 40,
                               'reading': mock['reading']['score'] - 25, 'note': 'ETS'})
        self.assertEqual(services.calibration(self.user), {'listening': -40, 'reading': -25, 'pairs': 1})
        page = self.client.get(reverse('toeic:attempt', args=[attempt.pk]))
        self.assertEqual(page.context['calibrated']['total'], attempt.score - 65)
        self.client.post(url, {'date': self.today.isoformat(), 'listening': 900, 'reading': 100})     # ngoài thang điểm
        self.assertEqual(OfficialScore.objects.filter(user=self.user).count(), 1)
        self.client.post(url, {'delete': OfficialScore.objects.get(user=self.user).pk})
        self.assertIsNone(services.calibration(self.user))


class AudioTests(Base):
    def test_sentences_voices_and_clip_names(self):
        self.assertEqual(audio.split_sentences("Hi Mr. Lee. It's 3 p.m. now, right? Yes! Call Dr. Wu at No. 5. Thanks."),
                         ['Hi Mr. Lee.', "It's 3 p.m. now, right?", 'Yes!', 'Call Dr. Wu at No. 5.', 'Thanks.'])
        self.assertEqual(audio.cast('l3-01-g1'), audio.cast('l3-01-g1'))
        voices = audio.cast('l3-01-g1')
        self.assertNotEqual(voices['M'], voices['M2'])
        self.assertNotEqual(voices['W'], voices['W2'])
        self.assertNotEqual(audio.clip_name('en-US-GuyNeural', 'Hello.'), audio.clip_name('en-GB-RyanNeural', 'Hello.'))
        accents = {audio.accent_of(c['voice']) for g in content.group_index().values() if g['part'] <= 4 for c in audio.group_lines(g)}
        self.assertEqual(accents, {'Mỹ', 'Anh', 'Úc', 'Canada'})

    def test_every_listening_group_has_lines_and_a_dictation(self):
        for ref, group in content.group_index().items():
            if group['part'] > 4:
                continue
            lines = audio.client_lines(group)
            self.assertTrue(lines, ref)
            self.assertNotIn('voice', lines[0])
            if group['part'] >= 3:
                self.assertEqual(' '.join(l['text'] for l in lines), ' '.join(' '.join(a['text'].split()) for a in group['audio']))
        group = content.part_sets(3)[0]['groups'][0]
        lesson = content.dictation('x-' + group['ref'])
        self.assertTrue(lesson['items'])
        page = self.client.get(reverse('toeic:dictation', args=[lesson['id']]))
        self.assertEqual(page.status_code, 200)
        typed = [item['text'] for item in lesson['items']]
        r = self.post_json(reverse('toeic:dictation', args=[lesson['id']]), {'typed': typed})
        attempt = PracticeAttempt.objects.get(user=self.user, kind='dictation')
        self.assertEqual((attempt.percent, attempt.ref), (100, lesson['id']))
        self.assertEqual(self.client.get(r.json()['url']).status_code, 200)
        self.assertEqual(self.client.get(reverse('toeic:dictation', args=['x-r5-01-g1'])).status_code, 404)


class SkillTests(Base):
    def test_skill_pages_and_grading(self):
        skills = content.skills()
        if not skills:
            self.skipTest('Chưa có bài luyện chuyên sâu')
        self.assertEqual({s['kind'] for s in skills}, set(content.SKILL_KINDS))
        self.assertEqual(len({s['id'] for s in skills}), len(skills))
        item = skills[0]
        self.assertContains(self.client.get(reverse('toeic:skills')), item['title'])
        self.assertContains(self.client.get(reverse('toeic:skill', args=[item['id']])), item['notes'][0]['vi'])
        self.assertEqual(self.client.get(reverse('toeic:skill_practice', args=[item['id']])).status_code, 200)
        for s in skills:
            for ex in s['exercises']:
                key = ex['answer'] if ex['type'] in ('mcq', 'error') else ex['answers'][0]
                self.assertTrue(services.grade_exercise(ex, key), s['id'])
        answers = [ex['answer'] if ex['type'] in ('mcq', 'error') else ex['answers'][0] for ex in item['exercises']]
        data = self.post_json(reverse('toeic:skill_practice', args=[item['id']]), {'answers': answers, 'seconds': 200}).json()
        self.assertEqual(data['correct'], len(item['exercises']))
        attempt = PracticeAttempt.objects.get(user=self.user, kind='skill')
        self.assertEqual((attempt.ref, attempt.percent), (item['id'], 100))
        self.assertEqual(self.client.get(reverse('toeic:skill', args=['khong-co'])).status_code, 404)


class PlanTests(Base):
    def plan(self, days=None, target=850):
        profile, _ = ToeicProfile.objects.get_or_create(user=self.user)
        profile.target_score = target
        profile.exam_date = self.today + timedelta(days=days) if days is not None else None
        profile.save()
        return services.daily_plan(self.user, profile, self.today)

    def test_phase_follows_days_left(self):
        self.assertEqual([self.plan(d)['phase']['key'] for d in (None, 120, 30, 10, 1)], ['open', 'base', 'push', 'sprint', 'rest'])
        self.assertEqual(services.study_phase(-3)['key'], 'past')

    def test_new_word_quota_is_spread_over_remaining_days(self):
        remaining = sum(len(t['words']) for level in ('lv2', 'lv3') for t in content.section_topics(level))
        plan = self.plan(120)
        self.assertTrue(remaining / 120 <= plan['new_quota'] <= remaining / 90)   # học xong trước 2–3 tuần cuối
        self.assertEqual(self.plan(None)['new_quota'], 20)
        self.assertEqual(self.plan(30)['new_quota'], 60)          # không giao quá 60 từ/ngày
        keys = [t['key'] for t in plan['tasks']]
        for key in ('new', 'listen', 'read', 'grammar', 'test'):  # ngày nào cũng có từ, nghe, đọc; tuần đầu có đề mốc
            self.assertIn(key, keys)
        self.assertEqual([t['key'] for t in self.plan(1)['tasks']], [])   # trước ngày thi: nghỉ

    def test_backlog_pauses_new_words_and_wrong_answer_only_drops_two_boxes(self):
        ids = list(content.word_index())[:services.DUE_BACKLOG]
        services.mark_learned(self.user, ids)
        WordProgress.objects.filter(user=self.user).update(due=self.today, learned_at=timezone.now() - timedelta(days=3))
        plan = self.plan(60)
        new = next(t for t in plan['tasks'] if t['key'] == 'new')
        self.assertIn('Tạm ngừng', new['title'])
        WordProgress.objects.filter(user=self.user, word_id=ids[0]).update(box=5)
        self.assertEqual(services.record_answer(self.user, ids[0], False).box, 3)
        self.assertEqual(services.record_answer(self.user, ids[0], False).box, 1)

    def test_home_shows_plan_and_saves_daily_words(self):
        self.client.post(reverse('toeic:home'), {'target_score': 850, 'daily_new_words': 35,
                                                 'exam_date': (self.today + timedelta(days=30)).isoformat()})
        self.assertEqual(ToeicProfile.objects.get(user=self.user).daily_new_words, 35)
        page = self.client.get(reverse('toeic:home'))
        self.assertContains(page, 'Kế hoạch hôm nay')
        self.assertContains(page, 'Chặng ')
        self.assertContains(page, reverse('toeic:roadmap'))


class RoadmapTests(Base):
    def build(self, days=None, target=750):
        from . import roadmap
        profile, _ = ToeicProfile.objects.get_or_create(user=self.user)
        profile.target_score, profile.exam_date = target, (self.today + timedelta(days=days) if days is not None else None)
        profile.save()
        return roadmap.build(self.user, profile, self.today)

    def test_stages_run_in_order_until_the_exam(self):
        plan = self.build(182)
        stages = [w['stage'] for w in plan['weeks']]
        order = ['foundation', 'skills', 'tests', 'sprint', 'final']
        self.assertEqual(sorted(stages, key=order.index), stages)
        self.assertEqual((stages[-1], stages.count('sprint'), stages.count('final')), ('final', 2, 1))
        self.assertEqual(set(stages), set(order))
        self.assertLessEqual(plan['weeks'][0]['start'], self.today)
        self.assertEqual(plan['weeks'][-1]['end'], self.today + timedelta(days=182))
        self.assertEqual([w['number'] for w in plan['weeks']], list(range(1, len(plan['weeks']) + 1)))

    def test_every_item_is_scheduled_once_and_in_a_sensible_stage(self):
        plan = self.build(182)
        self.assertEqual(plan['unscheduled'], 0)
        keys = [e['key'] for w in plan['weeks'] for track in ('grammar', 'listening', 'reading', 'skill') for e in w['items'][track]]
        expected = len(content.grammar_lessons()) + len(content.practice_sets()) + len(content.dictations()) + len(content.skills())
        self.assertEqual((len(keys), len(set(keys))), (expected, expected))
        where = {e['key']: w['stage'] for w in plan['weeks'] for group in w['items'].values() for e in group}
        self.assertEqual((where['l1-01'], where['r5-01'], where['g01']), ('foundation', 'foundation', 'foundation'))
        self.assertEqual((where['l3-01'], where['r7-01'], where['col-01']), ('skills', 'skills', 'skills'))
        self.assertEqual((where['r7-12'], where['l3-08'], where['par-01']), ('tests', 'tests', 'tests'))
        for week in plan['weeks']:
            if week['stage'] in ('sprint', 'final'):                    # hai tuần cuối không có kiến thức mới
                self.assertEqual([week['vocab']['count']] + [len(week['items'][t]) for t in ('grammar', 'listening', 'reading', 'skill')], [0] * 5)
        self.assertEqual(sum(w['vocab']['count'] for w in plan['weeks']) + plan['vocab']['unreachable'], plan['vocab']['remaining'])

    def test_tests_get_denser_towards_the_exam(self):
        plan = self.build(182)
        per_stage = {}
        for week in plan['weeks']:
            per_stage.setdefault(week['stage'], []).append(len([t for t in week['items']['test'] if t['key'] != 'mixr']))
        self.assertEqual(plan['weeks'][0]['items']['test'][0]['key'], 'test-01')          # đề mốc ngay tuần đầu
        self.assertEqual(sum(per_stage['foundation']), 1)
        self.assertTrue(all(n == 1 for n in per_stage['tests']))
        self.assertTrue(all(n == 2 for n in per_stage['sprint']))
        self.assertLess(sum(per_stage['skills']) / len(per_stage['skills']), 1)
        self.assertTrue(all(any(t['key'] == 'mixr' for t in w['items']['test']) for w in plan['weeks'] if w['stage'] == 'tests'))

    def test_vocabulary_levels_follow_the_target(self):
        from . import roadmap
        self.assertEqual([roadmap.vocab_levels(t) for t in (250, 550, 750, 950)], [['lv1'], ['lv1', 'lv2'], ['lv2', 'lv3'], ['lv2', 'lv3']])
        plan = self.build(182)
        self.assertEqual(plan['vocab']['next_topic']['section'], 'lv2')
        self.assertEqual(plan['vocab']['unreachable'], 0)
        self.assertGreater(self.build(21)['vocab']['unreachable'], 0)                     # 3 tuần không đủ cho 3.700 từ

    def test_short_and_open_horizons(self):
        plan = self.build(None)
        self.assertTrue(plan['assumed'])
        self.assertEqual((len(plan['weeks']), plan['weeks'][-1]['stage']), (12, 'tests'))
        self.assertEqual([w['stage'] for w in self.build(3)['weeks']][-1], 'final')
        short = self.build(20)
        self.assertGreater(short['unscheduled'], 0)                                        # không xếp kịp thì nói rõ
        for week in short['weeks']:
            self.assertLessEqual(len(week['items']['listening']), 7)

    def test_progress_this_week_and_replanning(self):
        plan = self.build(182)
        first = plan['weeks'][0]['items']['listening'][0]
        planned = len(plan['weeks'][0]['items']['listening'])
        practice = content.practice_set(first['key'])
        services.save_set_attempt(self.user, practice, {})
        again = self.build(182)
        entries = again['weeks'][0]['items']['listening']
        self.assertEqual([(e['key'], e['done']) for e in entries if e['done']], [(first['key'], True)])
        self.assertLessEqual(abs(len(entries) - planned), 1)
        exam = content.tests()[0]
        services.save_test_attempt(self.user, exam, {})
        tests = self.build(182)['weeks'][0]['items']['test']
        self.assertEqual([(t['key'], t['done']) for t in tests], [(exam['id'], True)])

    def test_roadmap_page_and_redirect_after_saving_goal(self):
        r = self.client.post(reverse('toeic:home'), {'target_score': 750, 'exam_date': (self.today + timedelta(days=182)).isoformat()})
        self.assertRedirects(r, reverse('toeic:roadmap'))
        page = self.client.get(reverse('toeic:roadmap'))
        for text in ('Chặng 1 · Nền tảng', 'Tuần 1', 'Đề mốc', 'từ mới mỗi ngày'):
            self.assertContains(page, text)
        self.assertEqual(len(page.context['weeks']), 4)
        full = self.client.get(reverse('toeic:roadmap') + '?all=1')
        self.assertEqual(len(full.context['weeks']), len(full.context['plan']['weeks']))
        self.assertContains(full, 'Tuần thi')
        ToeicProfile.objects.filter(user=self.user).update(exam_date=None)
        self.assertContains(self.client.get(reverse('toeic:roadmap')), 'lộ trình mẫu 12 tuần')


class SpeakingPracticeTest(TestCase):
    """Luyện phát âm: trang dựng được, kết quả được làm sạch trước khi lưu, XP chỉ cộng một lần."""

    def setUp(self):
        self.user = User.objects.create_user('speaker', password='password123')
        self.client.force_login(self.user)
        self.topic = content.vocab_topics()[0]
        self.url = reverse('toeic:vocab_speak', args=[self.topic['id']])
        self.ids = [w['id'] for w in self.topic['words']]

    def _post(self, results, mode='word'):
        return self.client.post(self.url, json.dumps({'mode': mode, 'results': results, 'seconds': 30}),
                                content_type='application/json')

    def test_page_lists_words_and_sentence_mode(self):
        response = self.client.get(self.url)
        self.assertContains(response, 'data-toeic="speak"')
        self.assertEqual(len(response.context['items']), len(self.ids))
        response = self.client.get(self.url, {'mode': 'sentence'})
        self.assertEqual(response.context['mode'], 'sentence')
        self.assertTrue(all(i['ex'] for i in response.context['items']))

    def test_results_are_sanitised_and_saved(self):
        response = self._post([
            {'id': self.ids[0], 'score': 95}, {'id': self.ids[1], 'score': 40},
            {'id': self.ids[1], 'score': 85},                 # trùng mã: lấy lần sau
            {'id': 'khong-co', 'score': 100}, {'id': self.ids[2], 'score': 999}, {'id': self.ids[3], 'score': 'abc'},
            'rac',
        ])
        self.assertEqual(response.json(), {'ok': True, 'passed': 3, 'total': 3, 'average': 93})
        attempt = PracticeAttempt.objects.get(user=self.user, kind='speak')
        self.assertEqual((attempt.correct, attempt.total, attempt.ref), (3, 3, self.topic['id']))
        self.assertEqual(attempt.detail['scores'][self.ids[2]], 100)

    def test_empty_or_invalid_results_are_rejected(self):
        self.assertEqual(self._post([]).status_code, 400)
        self.assertEqual(self._post('x').status_code, 400)
        self.assertEqual(self._post([{'id': 'la', 'score': 90}]).status_code, 400)
        self.assertFalse(PracticeAttempt.objects.exists())

    def test_xp_once_per_topic_and_mode_after_half_the_items(self):
        key = f'toeic:speak:{self.topic["id"]}:word'
        self._post([{'id': self.ids[0], 'score': 90}])
        self.assertFalse(self.user.xp_events.filter(key=key).exists())      # mới nói 1 từ
        full = [{'id': i, 'score': 90} for i in self.ids]
        self._post(full)
        self._post(full)
        self.assertEqual(self.user.xp_events.filter(key=key).count(), 1)
        self._post(full, mode='sentence')
        self.assertTrue(self.user.xp_events.filter(key=f'toeic:speak:{self.topic["id"]}:sentence').exists())

    def test_history_filter_and_english_unit_page(self):
        self._post([{'id': i, 'score': 90} for i in self.ids])
        response = self.client.get(reverse('toeic:history'), {'kind': 'speak'})
        self.assertContains(response, 'Phát âm từ')
        from english import content as english_content
        unit = english_content.course('it')['units'][0]
        url = reverse('english:speak', args=[unit['id']])
        self.assertContains(self.client.get(url), 'data-toeic="speak"')
        response = self.client.post(url, json.dumps({'results': [{'id': unit['words'][0]['id'], 'score': 88}]}),
                                    content_type='application/json')
        self.assertTrue(response.json()['ok'])
        self.assertTrue(PracticeAttempt.objects.filter(ref=f'esp-{unit["id"]}'[:40], kind='speak').exists())
