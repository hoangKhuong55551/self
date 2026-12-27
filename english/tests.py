"""Học tiếng Anh: nội dung chuyên ngành hợp lệ, lịch ôn thuật ngữ, chấm bài, tiến độ và quyền riêng tư."""
import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import XPEvent
from toeic import services as toeic_services

from . import content, review, services, validate
from .models import TermProgress, UnitActivity

User = get_user_model()


def right_answers(exercises):
    return [ex['answer'] if ex['type'] in ('mcq', 'error') else ex['answers'][0] for ex in exercises]


class Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('an', password='password123')
        self.client.force_login(self.user)
        self.course = content.course('it')
        self.unit = self.course['units'][0]
        self.today = timezone.localdate()

    def post_json(self, url, data):
        return self.client.post(url, json.dumps(data), content_type='application/json')

    def learn_all(self, unit=None):
        unit = unit or self.unit
        return self.post_json(reverse('english:learn', args=[unit['id']]), {'ids': [w['id'] for w in unit['words']]})


class ContentTests(TestCase):
    def test_all_content_files_are_valid(self):
        validate.errors.clear()
        validate.warnings.clear()
        validate.stats.clear()
        self.assertEqual(validate.main(), 0, validate.errors[:10])

    def test_it_course_follows_the_25_units_of_the_book(self):
        course = content.course('it')
        self.assertEqual([u['order'] for u in course['units']], list(range(1, 26)))
        self.assertEqual([u['id'] for u in course['units']], [f'it-{n:02d}' for n in range(1, 26)])
        self.assertEqual([u['order'] for u in course['units'] if u['kind'] == 'interview'], [5, 10, 15, 20, 25])
        self.assertEqual(course['word_count'], sum(len(u['words']) for u in course['units']))

    def test_word_ids_are_unique_and_every_word_can_be_quizzed(self):
        words = [w for c in content.courses() for u in c['units'] for w in u['words']]
        self.assertEqual(len(content.word_index()), len(words))
        for word in words:
            self.assertLessEqual(len(word['id']), 120)
            self.assertIsNotNone(word['cloze'], word['id'])
            self.assertEqual(word['cloze']['before'] + word['cloze']['answer'] + word['cloze']['after'], word['ex'])


    def test_courses_follow_order_with_it_first(self):
        self.assertEqual([c['id'] for c in content.courses()],
                         ['it', 'business', 'finance', 'medicine', 'engineering', 'construction', 'tourism', 'law'])


class PageTests(Base):
    def test_every_page_renders(self):
        unit_id = self.unit['id']
        urls = [reverse('english:home'), reverse('english:esp'), reverse('english:course', args=['it']),
                reverse('english:review', args=['it']), reverse('english:review', args=['it']) + f'?scope=unit&unit={unit_id}']
        urls += [reverse(f'english:{name}', args=[unit_id]) for name in ('unit', 'learn', 'focus', 'focus_practice', 'reading')]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_every_unit_page_renders(self):
        for unit in (u for c in content.courses() for u in c['units']):
            for name in ('unit', 'focus', 'reading'):
                self.assertEqual(self.client.get(reverse(f'english:{name}', args=[unit['id']])).status_code, 200, unit['id'])

    def test_hub_links_to_both_sections_and_sidebar_points_to_hub(self):
        response = self.client.get(reverse('english:home'))
        self.assertContains(response, reverse('english:esp'))
        self.assertContains(response, reverse('toeic:home'))
        self.assertContains(response, 'Tiếng Anh theo chuyên ngành')
        self.assertContains(self.client.get(reverse('toeic:home')), reverse('english:home'))

    def test_hub_focus_goes_from_start_to_review_to_continue(self):
        home = reverse('english:home')
        context = self.client.get(home).context
        self.assertEqual((context['focus']['url'], context['rhythm']['streak']), (reverse('english:esp'), 0))

        # Học 3 thuật ngữ hôm qua, đã đến hạn ôn: việc nên làm là ôn, và chuỗi vẫn còn dù hôm nay chưa học
        ids = [w['id'] for w in self.unit['words'][:3]]
        services.mark_learned(self.user, ids)
        yesterday = timezone.now() - timedelta(days=1)
        TermProgress.objects.filter(user=self.user).update(learned_at=yesterday, due=self.today)
        response = self.client.get(home)
        focus, rhythm = response.context['focus'], response.context['rhythm']
        self.assertEqual(focus['url'], reverse('english:review_all') + '?scope=due')
        self.assertIn('3 từ', focus['title'])
        self.assertEqual((rhythm['streak'], rhythm['today'], rhythm['yesterday'], rhythm['studied_today']),
                         (1, 0, 3, False))
        self.assertEqual([d['count'] for d in rhythm['days']], [0, 0, 0, 0, 0, 3, 0])
        self.assertEqual(response.context['learned_total'], 3)
        self.assertContains(response, 'focus-hero')

        # Hết từ đến hạn và hôm nay học thêm: chuyển sang "học thêm", chuỗi thành 2 ngày
        TermProgress.objects.filter(user=self.user).update(due=self.today + timedelta(days=3))
        services.mark_learned(self.user, [self.unit['words'][3]['id']])
        TermProgress.objects.filter(user=self.user).update(due=self.today + timedelta(days=3))
        context = self.client.get(home).context
        self.assertEqual((context['focus']['url'], context['focus']['label']), (reverse('english:esp'), 'Học thêm'))
        self.assertEqual((context['rhythm']['streak'], context['rhythm']['today']), (2, 1))

    def test_hub_and_today_follow_the_most_recently_studied_course(self):
        law = content.course('law')['units'][0]
        self.learn_all()
        TermProgress.objects.filter(user=self.user).update(learned_at=timezone.now() - timedelta(days=1))
        self.learn_all(law)
        path = self.client.get(reverse('english:home')).context['path']
        self.assertEqual(path['o']['course']['id'], 'law')
        self.assertEqual(review.today_summary(self.user)['esp_next']['unit']['id'], law['id'])
        services.save_activity(self.user, self.unit, 'focus', [])       # quay lại CNTT thì lộ trình cũng quay lại
        self.assertEqual(self.client.get(reverse('english:home')).context['path']['o']['course']['id'], 'it')

    def test_hub_rhythm_only_counts_my_activity(self):
        other = User.objects.create_user('binh', password='password123')
        services.mark_learned(other, [self.unit['words'][0]['id']])
        rhythm = self.client.get(reverse('english:home')).context['rhythm']
        self.assertEqual((rhythm['streak'], rhythm['week_total']), (0, 0))

    def test_unknown_course_or_unit_is_404(self):
        self.assertEqual(self.client.get(reverse('english:course', args=['khong-co'])).status_code, 404)
        self.assertEqual(self.client.get(reverse('english:unit', args=['it-99'])).status_code, 404)

    def test_pages_require_login(self):
        self.client.logout()
        for url in (reverse('english:home'), reverse('english:unit', args=[self.unit['id']])):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn('/accounts/login/', response['Location'])

    def test_reading_page_never_shows_another_units_text(self):
        response = self.client.get(reverse('english:reading', args=[self.unit['id']]))
        self.assertContains(response, self.unit['reading']['title'])
        self.assertEqual(response.context['exercises'], self.unit['reading']['questions'])


class VocabTests(Base):
    def test_learning_cards_schedules_words_for_tomorrow(self):
        data = self.learn_all().json()
        self.assertEqual(data, {'ok': True, 'added': len(self.unit['words'])})
        rows = TermProgress.objects.filter(user=self.user)
        self.assertEqual(rows.count(), len(self.unit['words']))
        self.assertEqual(set(rows.values_list('course', 'unit_id', 'box', 'due')),
                         {('it', self.unit['id'], 1, self.today + timedelta(days=1))})
        self.assertEqual(self.learn_all().json()['added'], 0)                       # học lại không nhân đôi
        self.assertTrue(XPEvent.objects.filter(user=self.user, key=f'english:{self.unit["id"]}:words').exists())

    def test_learn_ignores_words_of_other_units(self):
        other = self.course['units'][1]['words'][0]['id']
        response = self.post_json(reverse('english:learn', args=[self.unit['id']]), {'ids': [other, 'nope']})
        self.assertEqual(response.json()['added'], 0)
        self.assertFalse(TermProgress.objects.exists())

    def test_learned_cards_are_skipped_next_time(self):
        first = self.unit['words'][0]['id']
        services.mark_learned(self.user, [first])
        cards = self.client.get(reverse('english:learn', args=[self.unit['id']])).context['cards']
        self.assertNotIn(first, [c['id'] for c in cards])
        self.assertEqual(len(cards), len(self.unit['words']) - 1)

    def test_review_moves_words_between_boxes(self):
        good, bad = self.unit['words'][0]['id'], self.unit['words'][1]['id']
        services.mark_learned(self.user, [good, bad])
        response = self.post_json(reverse('english:review', args=['it']),
                                  {'results': [{'id': good, 'ok': True}, {'id': bad, 'ok': False}, {'id': 'x', 'ok': True}]})
        self.assertEqual(response.json(), {'ok': True, 'correct': 1, 'total': 2, 'xp_gained': 10})
        right, wrong = TermProgress.objects.get(word_id=good), TermProgress.objects.get(word_id=bad)
        self.assertEqual((right.box, right.due, right.hard), (2, self.today + timedelta(days=3), False))
        self.assertEqual((wrong.box, wrong.due, wrong.hard), (1, self.today + timedelta(days=1), True))

    def test_quiz_scopes(self):
        ids = [w['id'] for w in self.unit['words']]
        self.assertEqual(services.build_quiz(self.user, self.course, 'due'), [])
        everything = services.build_quiz(self.user, self.course, 'unit', [self.unit['id']], size=60)
        self.assertEqual(sorted(q['id'] for q in everything), sorted(ids))
        services.mark_learned(self.user, ids[:3])
        TermProgress.objects.filter(word_id=ids[0]).update(due=self.today)
        TermProgress.objects.filter(word_id=ids[1]).update(hard=True)
        self.assertEqual([q['id'] for q in services.build_quiz(self.user, self.course, 'due')], [ids[0]])
        self.assertEqual([q['id'] for q in services.build_quiz(self.user, self.course, 'hard')], [ids[1]])
        self.assertEqual(len(services.build_quiz(self.user, self.course, 'all')), 3)

    def test_tick_and_star(self):
        word = self.unit['words'][0]['id']
        star = reverse('english:word_star')
        self.assertEqual(self.post_json(star, {'id': word}).status_code, 400)        # chưa học thì chưa gắn sao được
        data = self.post_json(reverse('english:word_learned'), {'id': word, 'learned': True}).json()
        self.assertEqual((data['learned'], data['topic_learned']), (True, 1))
        self.assertTrue(self.post_json(star, {'id': word}).json()['starred'])
        data = self.post_json(reverse('english:word_learned'), {'id': word, 'learned': False}).json()
        self.assertEqual(data['topic_learned'], 0)
        self.assertEqual(self.post_json(star, {'id': 'it-01:nope'}).status_code, 404)

    def test_it_words_stay_out_of_toeic_statistics(self):
        self.learn_all()
        self.assertEqual(toeic_services.vocab_stats(self.user)['overall']['learned'], 0)


class ActivityTests(Base):
    def test_focus_exercises_are_graded_on_the_server(self):
        exercises = self.unit['focus']['exercises']
        url = reverse('english:focus_practice', args=[self.unit['id']])
        data = self.post_json(url, {'answers': right_answers(exercises)}).json()
        self.assertEqual((data['correct'], data['total'], data['completed']), (len(exercises), len(exercises), True))
        data = self.post_json(url, {'answers': []}).json()
        self.assertEqual((data['correct'], data['best'], data['completed']), (0, len(exercises), False))
        activity = UnitActivity.objects.get(user=self.user, unit_id=self.unit['id'], kind='focus')
        self.assertEqual((activity.attempts, activity.best_correct, activity.last_correct), (2, len(exercises), 0))
        self.assertEqual(self.post_json(url, {'answers': 'abc'}).status_code, 400)

    def test_every_unit_key_grades_as_correct(self):
        for unit in (u for c in content.courses() for u in c['units']):
            for kind in ('focus', 'reading'):
                exercises = services.exercises_of(unit, kind)
                _, results = services.save_activity(self.user, unit, kind, right_answers(exercises))
                self.assertTrue(all(results), f'{unit["id"]} {kind}: {results}')

    def test_finishing_all_three_parts_completes_the_unit(self):
        key = f'english:{self.unit["id"]}:unit'
        self.learn_all()
        services.save_activity(self.user, self.unit, 'focus', [])
        self.assertFalse(XPEvent.objects.filter(user=self.user, key=key).exists())
        self.post_json(reverse('english:reading', args=[self.unit['id']]), {'answers': right_answers(self.unit['reading']['questions'])})
        self.assertTrue(XPEvent.objects.filter(user=self.user, key=key).exists())
        overview = services.course_overview(self.user, self.course)
        self.assertEqual((overview['done'], overview['units'][0]['percent'], overview['next']['unit']['id']), (1, 100, 'it-02'))
        self.assertEqual(overview['learned'], len(self.unit['words']))

    def test_progress_is_private_to_each_user(self):
        self.learn_all()
        services.save_activity(self.user, self.unit, 'reading', [])
        other = User.objects.create_user('binh', password='password123')
        overview = services.course_overview(other, self.course)
        self.assertEqual((overview['learned'], overview['done'], overview['started']), (0, 0, False))
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse('english:unit', args=[self.unit['id']])).context['item']['learned'], 0)


class BackupTests(Base):
    def test_export_includes_english_progress(self):
        from core.exports import export_json
        self.learn_all()
        services.save_activity(self.user, self.unit, 'focus', [])
        models = json.loads(export_json(self.user))['models']
        self.assertEqual(len(models['english.TermProgress']), len(self.unit['words']))
        self.assertEqual(len(models['english.UnitActivity']), 1)
