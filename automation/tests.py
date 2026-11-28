"""Kiểm thử các tính năng tự động: thói quen tự tick, luật Nếu–thì, nhiệm vụ ngày, gợi ý, danh mục tự học, task ôn thi."""
from datetime import datetime, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from academic.models import Course, Exam, Note, Semester
from academic.services_exam import remove_exam, sync_exam_tasks
from finance.categorize import guess_category, learn
from finance.models import Category, CategoryRule, SavingGoal, Subscription, Transaction, Wallet, WorkoutLog
from finance.services import import_transactions_csv, record_transaction
from library.models import MediaItem
from productivity.models import Goal, Habit, HabitLog, PomodoroSession, Task

from .insights import week_insights
from .models import AutomationRule, DailyQuest, Dismissal, RuleRun
from .quests import BONUS_XP, QUEST_XP, daily_quests, ensure_quests, evaluate
from .suggestions import accept_recurring, recurring_suggestions, stale_tasks

User = get_user_model()


class Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('an', password='password123')
        self.client.force_login(self.user)
        self.today = timezone.localdate()
        self.wallet = Wallet.objects.create(user=self.user, name='Tiền mặt', balance=Decimal('5000000'))
        self.food = Category.objects.get(user=self.user, type='expense', name='Ăn uống')
        self.goal = Goal.objects.create(user=self.user, title='Mục tiêu')

    def spend(self, amount, note='', day=None, category=None, **extra):
        return record_transaction(
            self.user, wallet=self.wallet, transaction_type='expense', amount=Decimal(amount),
            date=day or self.today, note=note, category=category, **extra)

    def xp(self):
        self.user.profile.refresh_from_db()
        return self.user.profile.xp


class AutoHabitTests(Base):
    def habit(self, source):
        return Habit.objects.create(user=self.user, name=f'Thói quen {source}', auto_source=source)

    def ticked(self, habit):
        return HabitLog.objects.filter(habit=habit, date=self.today, completed=True, auto=True).exists()

    def test_transaction_ticks_habit_and_awards_xp_once(self):
        habit = self.habit('transaction')
        self.spend('30000', 'cafe')
        self.assertTrue(self.ticked(habit))
        xp = self.xp()
        self.spend('20000', 'bánh mì')  # giao dịch thứ hai trong ngày: không tick/cộng XP lần nữa
        self.assertEqual(HabitLog.objects.filter(habit=habit).count(), 1)
        self.assertEqual(self.xp(), xp)

    def test_backdated_transaction_does_not_tick_today(self):
        habit = self.habit('transaction')
        self.spend('30000', 'cafe', day=self.today - timedelta(days=2))
        self.assertFalse(HabitLog.objects.filter(habit=habit).exists())

    def test_manual_untick_is_respected(self):
        habit = self.habit('transaction')
        self.spend('30000', 'cafe')
        self.client.post(reverse('productivity:toggle_habit', args=[habit.pk]))  # người dùng bỏ tick
        self.spend('10000', 'trà đá')
        log = HabitLog.objects.get(habit=habit, date=self.today)
        self.assertFalse(log.completed)
        self.assertFalse(log.auto)

    def test_each_source_ticks_only_its_own_habit(self):
        habits = {s: self.habit(s) for s in ('workout', 'pomodoro', 'reading', 'task', 'note')}
        task = Task.objects.create(goal=self.goal, title='Việc')

        WorkoutLog.objects.create(user=self.user, activity_type='running', duration_minutes=30)
        self.assertTrue(self.ticked(habits['workout']))
        self.assertFalse(self.ticked(habits['pomodoro']))

        now = timezone.now()
        PomodoroSession.objects.create(task=task, start_time=now, end_time=now, completed=True)
        self.assertTrue(self.ticked(habits['pomodoro']))

        book = MediaItem.objects.create(user=self.user, title='Sách', status='in_progress', progress_total=100)
        self.assertFalse(self.ticked(habits['reading']))  # mới thêm sách chưa phải là đọc
        book.progress_current = 20
        book.save()
        self.assertTrue(self.ticked(habits['reading']))

        task.status = 'done'
        task.save()
        self.assertTrue(self.ticked(habits['task']))

        Note.objects.create(user=self.user, title='Ghi chú', content='...')
        self.assertTrue(self.ticked(habits['note']))

    def test_subscription_transaction_does_not_tick(self):
        habit = self.habit('transaction')
        Transaction.objects.create(user=self.user, wallet=self.wallet, transaction_type='expense',
                                   amount=Decimal('100'), source='subscription')
        self.assertFalse(HabitLog.objects.filter(habit=habit).exists())

    def test_today_page_toggle_redirects_home(self):
        habit = self.habit('')
        r = self.client.post(reverse('productivity:toggle_habit', args=[habit.pk]), {'via': 'form', 'next': 'today'})
        self.assertRedirects(r, reverse('core:dashboard'))


class RuleTests(Base):
    def rule(self, **fields):
        return AutomationRule.objects.create(user=self.user, **fields)

    def test_income_rule_saves_percent_once(self):
        fund = SavingGoal.objects.create(user=self.user, name='Quỹ', target_amount=Decimal('10000000'))
        rule = self.rule(trigger='income_received', action='save_percent', percent=10, saving_goal=fund,
                         threshold=Decimal('1000000'))
        txn = record_transaction(self.user, wallet=self.wallet, transaction_type='income',
                                 amount=Decimal('5000000'), date=self.today, note='Lương')
        fund.refresh_from_db()
        self.assertEqual(fund.current_amount, Decimal('500000'))
        txn.note = 'Lương tháng'
        txn.save()  # lưu lại giao dịch: luật không chạy lần hai
        fund.refresh_from_db()
        self.assertEqual(fund.current_amount, Decimal('500000'))
        rule.refresh_from_db()
        self.assertEqual(rule.run_count, 1)
        self.assertIn('500.000', RuleRun.objects.get(rule=rule).message)

    def test_threshold_and_inactive_rules_are_skipped(self):
        fund = SavingGoal.objects.create(user=self.user, name='Quỹ', target_amount=Decimal('10000000'))
        self.rule(trigger='income_received', action='save_percent', percent=10, saving_goal=fund,
                  threshold=Decimal('1000000'))
        self.rule(trigger='income_received', action='save_percent', percent=50, saving_goal=fund, is_active=False)
        record_transaction(self.user, wallet=self.wallet, transaction_type='income', amount=Decimal('200000'),
                           date=self.today, note='Bán đồ cũ')
        fund.refresh_from_db()
        self.assertEqual(fund.current_amount, Decimal('0'))

    def test_old_backdated_income_does_not_fire(self):
        fund = SavingGoal.objects.create(user=self.user, name='Quỹ', target_amount=Decimal('10000000'))
        self.rule(trigger='income_received', action='save_percent', percent=10, saving_goal=fund)
        record_transaction(self.user, wallet=self.wallet, transaction_type='income', amount=Decimal('5000000'),
                           date=self.today - timedelta(days=40), note='Lương tháng trước')
        fund.refresh_from_db()
        self.assertEqual(fund.current_amount, Decimal('0'))

    def test_media_done_creates_note_with_name(self):
        self.rule(trigger='media_done', media_type='book', action='create_note', text='Tóm tắt {ten}')
        note_habit = Habit.objects.create(user=self.user, name='Viết', auto_source='note')
        movie = MediaItem.objects.create(user=self.user, title='Phim', media_type='movie')
        movie.status = 'done'
        movie.save()
        self.assertFalse(Note.objects.filter(user=self.user).exists())  # luật chỉ dành cho sách
        book = MediaItem.objects.create(user=self.user, title='Nhà Giả Kim', media_type='book')
        book.status = 'done'
        book.save()
        self.assertTrue(Note.objects.filter(user=self.user, title='Tóm tắt Nhà Giả Kim').exists())
        # Ghi chú do luật tạo không được tính là "tôi viết ghi chú"
        self.assertFalse(HabitLog.objects.filter(habit=note_habit).exists())

    def test_expense_rule_creates_task_with_due_date(self):
        self.rule(trigger='expense_over', threshold=Decimal('500000'), action='create_task',
                  text='Xem lại khoản chi {ten}', days=2)
        self.spend('100000', 'cafe')
        self.assertFalse(Task.objects.filter(title__startswith='Xem lại').exists())
        self.spend('800000', 'giày')
        task = Task.objects.get(title='Xem lại khoản chi giày')
        self.assertEqual(task.due_date, self.today + timedelta(days=2))
        self.assertEqual(task.goal.user, self.user)

    def test_streak_rule_awards_xp_once(self):
        self.rule(trigger='habit_streak', threshold=Decimal('3'), action='award_xp', xp=20)
        habit = Habit.objects.create(user=self.user, name='Đọc')
        for back in (2, 1):
            HabitLog.objects.create(habit=habit, date=self.today - timedelta(days=back), count=1)
        before = self.xp()
        log = HabitLog.objects.create(habit=habit, date=self.today, count=1)
        self.assertEqual(self.xp() - before, 10 + 20)  # 10 XP check-in + 20 XP của luật
        log.save()
        self.assertEqual(self.xp() - before, 30)

    def test_rules_of_other_users_do_not_fire(self):
        other = User.objects.create_user('binh', password='password123')
        AutomationRule.objects.create(user=other, trigger='task_done', action='create_task', text='Của Bình')
        task = Task.objects.create(goal=self.goal, title='Việc')
        task.status = 'done'
        task.save()
        self.assertFalse(Task.objects.filter(title='Của Bình').exists())

    def test_form_validation(self):
        url = reverse('automation:home')
        r = self.client.post(url, {'trigger': 'task_done', 'action': 'save_percent', 'percent': 10})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(AutomationRule.objects.exists())
        r = self.client.post(url, {'trigger': 'expense_over', 'action': 'notify', 'text': 'Chi lớn'})
        self.assertFalse(AutomationRule.objects.exists())  # thiếu ngưỡng
        r = self.client.post(url, {'trigger': 'pomodoro_done', 'action': 'award_xp', 'xp': 99})
        self.assertFalse(AutomationRule.objects.exists())  # XP vượt trần
        r = self.client.post(url, {'trigger': 'media_done', 'media_type': 'book', 'action': 'create_note',
                                   'text': 'Tóm tắt {ten}'})
        self.assertRedirects(r, url)
        rule = AutomationRule.objects.get()
        self.assertEqual(rule.user, self.user)
        self.assertContains(self.client.get(url), 'Tóm tắt {ten}')

    def test_cannot_use_another_users_saving_goal(self):
        other = User.objects.create_user('binh', password='password123')
        fund = SavingGoal.objects.create(user=other, name='Quỹ Bình', target_amount=Decimal('1000'))
        self.client.post(reverse('automation:home'), {
            'trigger': 'income_received', 'action': 'save_percent', 'percent': 10, 'saving_goal': fund.pk})
        self.assertFalse(AutomationRule.objects.exists())

    def test_toggle_and_delete(self):
        rule = self.rule(trigger='task_done', action='award_xp', xp=5)
        self.client.post(reverse('automation:rule_toggle', args=[rule.pk]))
        rule.refresh_from_db()
        self.assertFalse(rule.is_active)
        self.client.post(reverse('automation:rule_delete', args=[rule.pk]))
        self.assertFalse(AutomationRule.objects.exists())


class CategoryLearningTests(Base):
    def setUp(self):
        super().setUp()
        self.fun = Category.objects.get(user=self.user, type='expense', name='Giải trí')
        self.expense_cats = list(Category.objects.filter(user=self.user, type='expense'))

    def test_learned_keyword_is_used(self):
        self.assertIsNone(guess_category(self.user, 'highland', self.expense_cats))
        learn(self.user, 'Highland', self.food)
        self.assertEqual(guess_category(self.user, 'highland với Nam', self.expense_cats), self.food)

    def test_correction_overrides_default_keyword_and_old_rule(self):
        self.assertEqual(guess_category(self.user, 'cafe', self.expense_cats), self.food)  # từ khoá mặc định
        learn(self.user, 'cafe', self.fun)
        self.assertEqual(guess_category(self.user, 'cafe', self.expense_cats), self.fun)
        learn(self.user, 'cafe', self.food, previous=self.fun)  # sửa lại: quên danh mục cũ
        self.assertEqual(guess_category(self.user, 'cafe', self.expense_cats), self.food)
        self.assertFalse(CategoryRule.objects.filter(keyword='cafe', category=self.fun).exists())

    def test_category_name_in_note_still_wins(self):
        learn(self.user, 'tiền giải trí', self.food)
        self.assertEqual(guess_category(self.user, 'tiền giải trí', self.expense_cats), self.fun)

    def test_numbers_and_common_words_are_not_learned(self):
        learn(self.user, 'thanh toan 123456 cho ngay 12', self.food)
        self.assertFalse(CategoryRule.objects.exists())

    def test_rules_are_per_user(self):
        other = User.objects.create_user('binh', password='password123')
        learn(other, 'highland', Category.objects.get(user=other, type='expense', name='Ăn uống'))
        self.assertIsNone(guess_category(self.user, 'highland', self.expense_cats))

    def test_editing_category_teaches_quick_add_and_csv(self):
        txn = self.spend('45000', 'highland')
        self.assertIsNone(txn.category)
        self.client.post(reverse('finance:transaction_edit', args=[txn.pk]), {
            'wallet': self.wallet.pk, 'category': self.food.pk, 'transaction_type': 'expense',
            'amount': '45000', 'date': self.today.isoformat(), 'note': 'highland',
        })
        txn.refresh_from_db()
        self.assertEqual(txn.category, self.food)

        r = self.client.get(reverse('core:quick_add'), {'q': '-50k highland'})
        self.assertIn('Ăn uống', r.json()['subtitle'])

        csv_bytes = f'Ngày,Số tiền,Nội dung\n{self.today:%d/%m/%Y},-60000,HIGHLAND COFFEE 0123\n'.encode()
        result = import_transactions_csv(self.user, self.wallet, csv_bytes)
        self.assertEqual(result['created'], 1)
        self.assertEqual(Transaction.objects.get(note='HIGHLAND COFFEE 0123').category, self.food)

    def test_forget_keyword(self):
        learn(self.user, 'highland', self.food)
        rule = CategoryRule.objects.get()
        self.assertContains(self.client.get(reverse('automation:home')), 'highland')
        self.client.post(reverse('automation:keyword_delete', args=[rule.pk]))
        self.assertFalse(CategoryRule.objects.exists())


class RecurringSuggestionTests(Base):
    def monthly(self, note, amounts, start_back=3):
        from dateutil.relativedelta import relativedelta
        for i, amount in enumerate(amounts):
            self.spend(amount, note, day=self.today - relativedelta(months=start_back - i, days=2))

    def test_detects_monthly_pattern_and_creates_subscription(self):
        self.monthly('Netflix', ['260000', '260000', '260000'])
        found = recurring_suggestions(self.user)
        self.assertEqual(len(found), 1)
        s = found[0]
        self.assertEqual((s['name'], s['cycle'], s['count']), ('Netflix', 'monthly', 3))
        self.assertGreater(s['next_date'], self.today)

        self.assertContains(self.client.get(reverse('core:dashboard')), 'Tạo khoản định kỳ')
        self.client.post(reverse('automation:suggestion_accept'), {'key': s['key']})
        sub = Subscription.objects.get(user=self.user)
        self.assertEqual((sub.name, sub.amount, sub.billing_cycle), ('Netflix', Decimal('260000'), 'monthly'))
        self.assertGreater(sub.next_billing_date, self.today)  # không ghi lại các kỳ đã nhập tay
        self.assertEqual(recurring_suggestions(self.user), [])   # đã có khoản định kỳ: thôi gợi ý

    def test_ignores_irregular_amounts_and_too_few(self):
        self.monthly('Tiền điện', ['300000', '900000', '150000'])
        self.monthly('Tiền nhà', ['2000000', '2000000'], start_back=2)
        self.assertEqual(recurring_suggestions(self.user), [])

    def test_ignores_irregular_dates(self):
        for back in (50, 45, 3):
            self.spend('50000', 'cafe', day=self.today - timedelta(days=back))
        self.assertEqual(recurring_suggestions(self.user), [])

    def test_weekly_pattern(self):
        for back in (22, 15, 8, 1):
            self.spend('120000', 'Học phí guitar', day=self.today - timedelta(days=back))
        self.assertEqual(recurring_suggestions(self.user)[0]['cycle'], 'weekly')

    def test_dismiss_hides_suggestion(self):
        self.monthly('Netflix', ['260000', '260000', '260000'])
        key = recurring_suggestions(self.user)[0]['key']
        self.client.post(reverse('automation:suggestion_dismiss'), {'key': key})
        self.assertEqual(recurring_suggestions(self.user), [])
        self.assertIsNone(accept_recurring(self.user, key))

    def test_stopped_pattern_is_not_suggested(self):
        from dateutil.relativedelta import relativedelta
        for months in (4, 3, 2):
            self.spend('260000', 'Netflix', day=self.today - relativedelta(months=months, days=20))
        self.assertEqual(recurring_suggestions(self.user), [])


class StaleTaskTests(Base):
    def setUp(self):
        super().setUp()
        self.old = Task.objects.create(goal=self.goal, title='Việc rất cũ', due_date=self.today - timedelta(days=20))
        self.late = Task.objects.create(goal=self.goal, title='Việc hơi trễ', due_date=self.today - timedelta(days=2))

    def test_today_page_carries_overdue_and_asks_about_stale(self):
        r = self.client.get(reverse('core:dashboard'))
        self.assertEqual([t.title for t in r.context['tasks']], ['Việc hơi trễ'])
        self.assertEqual(r.context['tasks'][0].days_late, 2)
        self.assertEqual([t.title for t in r.context['stale_tasks']], ['Việc rất cũ'])
        self.assertContains(r, 'Còn làm không?')
        self.assertContains(r, 'trễ 2 ngày')

    def test_triage_actions(self):
        url = reverse('automation:task_triage', args=[self.old.pk])
        self.client.post(url, {'action': 'today'})
        self.old.refresh_from_db()
        self.assertEqual(self.old.due_date, self.today)
        self.assertEqual(stale_tasks(self.user), [])

        self.old.due_date = self.today - timedelta(days=30)
        self.old.save()
        self.client.post(url, {'action': 'keep'})
        self.assertEqual(stale_tasks(self.user), [])
        self.assertTrue(Dismissal.objects.filter(user=self.user).exists())

        self.client.post(reverse('automation:task_triage', args=[self.late.pk]), {'action': 'later'})
        self.late.refresh_from_db()
        self.assertIsNone(self.late.due_date)

        self.client.post(url, {'action': 'drop'})
        self.assertFalse(Task.objects.filter(pk=self.old.pk).exists())

    def test_done_button_completes_task_and_awards_xp(self):
        before = self.xp()
        r = self.client.post(reverse('automation:task_done', args=[self.late.pk]))
        self.assertRedirects(r, reverse('core:dashboard'))
        self.late.refresh_from_db()
        self.assertEqual(self.late.status, 'done')
        self.assertGreater(self.xp(), before)

    def test_next_url_must_be_local(self):
        r = self.client.post(reverse('automation:task_done', args=[self.late.pk]), {'next': 'https://evil.example/'})
        self.assertRedirects(r, reverse('core:dashboard'))


class QuestTests(Base):
    def test_new_user_without_data_gets_money_quest_only(self):
        quests = ensure_quests(self.user)
        self.assertEqual([q.code for q in quests], ['log_money'])

    def test_generation_is_stable_and_limited_to_three(self):
        Task.objects.create(goal=self.goal, title='Việc', due_date=self.today)
        Habit.objects.create(user=self.user, name='Đọc')
        Note.objects.create(user=self.user, title='Cũ', content='...')
        WorkoutLog.objects.create(user=self.user, activity_type='gym', duration_minutes=30)
        first = [q.pk for q in ensure_quests(self.user)]
        self.assertEqual(len(first), 3)
        self.assertEqual([q.pk for q in ensure_quests(self.user)], first)
        self.assertEqual(DailyQuest.objects.filter(user=self.user).count(), 3)

    def _make(self, code, **fields):
        return DailyQuest.objects.create(user=self.user, date=self.today, code=code, title=code, **fields)

    def test_completing_all_three_awards_bonus_once(self):
        habit = Habit.objects.create(user=self.user, name='Đọc')
        task = Task.objects.create(goal=self.goal, title='Việc', due_date=self.today)
        self._make('habits'), self._make('tasks_done'), self._make('log_money')
        quests, newly = evaluate(self.user)
        self.assertEqual((sum(q.done for q in quests), newly), (0, []))

        HabitLog.objects.create(habit=habit, date=self.today, count=1)
        task.status = 'done'
        task.save()
        self.spend('20000', 'cafe')
        quests, newly = evaluate(self.user)
        self.assertEqual(len(newly), 3)
        self.assertEqual(self.quest_xp(), 3 * QUEST_XP + BONUS_XP)
        evaluate(self.user)  # đo lại: không thưởng lần hai
        self.assertEqual(self.quest_xp(), 3 * QUEST_XP + BONUS_XP)

    def quest_xp(self):
        # Đếm theo sổ XP (profile.xp quay về 0 mỗi lần lên cấp nên không so trực tiếp được)
        from core.models import XPEvent
        return sum(XPEvent.objects.filter(user=self.user, key__startswith='quest').values_list('amount', flat=True))

    def test_spend_under_is_settled_only_after_the_day_ends(self):
        yesterday = self.today - timedelta(days=1)
        kept = DailyQuest.objects.create(user=self.user, date=yesterday, code='spend_under', title='Chi ít',
                                         params={'limit': 100000})
        self.spend('60000', 'cơm', day=yesterday)
        today_q = self._make('spend_under', params={'limit': 100000})
        quests, newly = daily_quests(self.user)
        kept.refresh_from_db()
        self.assertIsNotNone(kept.completed_at)        # hôm qua giữ được: chốt
        self.assertIn(kept.pk, [q.pk for q in newly])
        today_q = next(q for q in quests if q.pk == today_q.pk)
        self.assertTrue(today_q.pending)               # hôm nay: chưa chốt dù đang giữ được
        self.assertFalse(today_q.done)

    def test_spend_under_fails_when_over_limit(self):
        yesterday = self.today - timedelta(days=1)
        q = DailyQuest.objects.create(user=self.user, date=yesterday, code='spend_under', title='Chi ít',
                                      params={'limit': 50000})
        self.spend('60000', 'cơm', day=yesterday)
        daily_quests(self.user)
        q.refresh_from_db()
        self.assertIsNone(q.completed_at)

    def test_reading_quest(self):
        book = MediaItem.objects.create(user=self.user, title='Sách', status='in_progress',
                                        progress_current=10, progress_total=100)
        self._make('reading', params={'item': book.pk, 'from': 10})
        self.assertFalse(evaluate(self.user)[0][0].done)
        book.progress_current = 25
        book.save()
        self.assertTrue(evaluate(self.user)[0][0].done)

    def test_today_page_shows_quests_and_announces_completion(self):
        r = self.client.get(reverse('core:dashboard'))
        self.assertContains(r, 'Nhiệm vụ hôm nay')
        self.spend('20000', 'cafe')
        r = self.client.get(reverse('core:dashboard'))
        self.assertContains(r, 'Xong nhiệm vụ ngày')


class ExamPlanTests(Base):
    def setUp(self):
        super().setUp()
        sem = Semester.objects.create(user=self.user, name='HK1', year=2026, term='spring', is_current=True)
        self.course = Course.objects.create(semester=sem, name='Cấu trúc dữ liệu')

    def exam(self, days, kind='exam'):
        return Exam.objects.create(course=self.course, title='Thi cuối kỳ', kind=kind,
                                   date=self.today + timedelta(days=days))

    def test_creates_three_countdown_tasks_linked_to_course(self):
        exam = self.exam(10)
        self.assertEqual(sync_exam_tasks(exam), 3)
        tasks = list(exam.generated_tasks.order_by('due_date'))
        self.assertEqual([(exam.date - t.due_date).days for t in tasks], [7, 3, 1])
        self.assertTrue(all(t.course == self.course and t.goal.user == self.user for t in tasks))
        self.assertIn('Cấu trúc dữ liệu', tasks[0].title)

    def test_skips_milestones_already_past(self):
        self.assertEqual(sync_exam_tasks(self.exam(2)), 1)   # chỉ còn mốc "trước 1 ngày"
        late = self.exam(0)
        self.assertEqual(sync_exam_tasks(late), 1)           # thi ngay hôm nay: một việc cho hôm nay
        self.assertEqual(late.generated_tasks.get().due_date, self.today)
        self.assertEqual(sync_exam_tasks(self.exam(-3)), 0)

    def test_moving_date_reschedules_undone_and_keeps_done(self):
        exam = self.exam(10)
        sync_exam_tasks(exam)
        first = exam.generated_tasks.order_by('due_date').first()
        first.status = 'done'
        first.save()
        exam.date = self.today + timedelta(days=20)
        exam.save()
        sync_exam_tasks(exam)
        tasks = list(exam.generated_tasks.order_by('due_date'))
        self.assertEqual(len(tasks), 3)  # 1 đã xong (giữ nguyên) + 2 mốc còn lại dời theo
        self.assertEqual(sum(t.status == 'done' for t in tasks), 1)
        self.assertEqual([(exam.date - t.due_date).days for t in tasks if t.status != 'done'], [3, 1])

    def test_delete_removes_only_undone_tasks(self):
        exam = self.exam(10)
        sync_exam_tasks(exam)
        done = exam.generated_tasks.first()
        done.status = 'done'
        done.save()
        remove_exam(exam)
        self.assertEqual(list(Task.objects.filter(course=self.course)), [Task.objects.get(pk=done.pk)])

    def test_views(self):
        url = reverse('academic:exam_list')
        r = self.client.post(url, {'course': self.course.pk, 'kind': 'deadline', 'title': 'Nộp đồ án',
                                   'date': (self.today + timedelta(days=8)).isoformat()})
        self.assertRedirects(r, url)
        exam = Exam.objects.get()
        self.assertEqual(exam.generated_tasks.count(), 3)
        self.assertContains(self.client.get(url), 'Nộp đồ án')
        self.assertContains(self.client.get(reverse('core:dashboard')), 'Nộp đồ án')
        self.assertTrue(any(e['kind'] == 'exam' for d in self.client.get(
            reverse('core:calendar'), {'m': f'{exam.date:%Y-%m}'}).context['agenda'] for e in d['events']))

        self.client.post(reverse('academic:exam_delete', args=[exam.pk]))
        self.assertFalse(Exam.objects.exists())
        self.assertFalse(Task.objects.filter(course=self.course).exists())

    def test_cannot_pick_another_users_course(self):
        other = User.objects.create_user('binh', password='password123')
        sem = Semester.objects.create(user=other, name='HK', year=2026, term='spring')
        course = Course.objects.create(semester=sem, name='Môn của Bình')
        self.client.post(reverse('academic:exam_list'), {
            'course': course.pk, 'kind': 'exam', 'title': 'Thi', 'date': self.today.isoformat()})
        self.assertFalse(Exam.objects.exists())


class InsightTests(Base):
    def setUp(self):
        super().setUp()
        self.week_start = self.today - timedelta(days=self.today.weekday())

    def test_empty_account_has_no_insights(self):
        self.assertEqual(week_insights(self.user, self.week_start), [])

    def test_spending_spike_per_category(self):
        for week in range(1, 5):
            self.spend('100000', 'cơm', day=self.week_start - timedelta(weeks=week), category=self.food)
        self.spend('400000', 'tiệc', day=self.week_start, category=self.food)
        texts = ' '.join(n['text'] for n in week_insights(self.user, self.week_start))
        self.assertIn('cao hơn 300%', texts)
        self.assertIn('Ăn uống tăng 300%', texts)

    def test_most_productive_day(self):
        stamp = timezone.make_aware(datetime.combine(self.week_start, datetime.min.time())) + timedelta(hours=10)
        for i in range(3):
            t = Task.objects.create(goal=self.goal, title=f'Việc {i}', status='done')
            Task.objects.filter(pk=t.pk).update(completed_at=stamp)
        texts = [n['text'] for n in week_insights(self.user, self.week_start)]
        self.assertTrue(any(t.startswith('Thứ Hai là ngày bạn làm được nhiều nhất') for t in texts))

    def test_review_page_renders_insights(self):
        for week in range(1, 5):
            self.spend('100000', 'cơm', day=self.week_start - timedelta(weeks=week), category=self.food)
        self.spend('400000', 'tiệc', day=self.week_start, category=self.food)
        self.assertContains(self.client.get(reverse('core:weekly_review')), 'Nhận xét tự động')


class ReminderTests(Base):
    def test_sunday_evening_review_push(self):
        from core.reminders import due_reminders

        sunday = self.today + timedelta(days=(6 - self.today.weekday()))
        tz = timezone.get_current_timezone()
        evening = timezone.make_aware(datetime.combine(sunday, datetime.min.time()), tz) + timedelta(hours=20, minutes=5)
        keys = [r[0] for r in due_reminders(self.user, evening)]
        self.assertIn(f'weekreview:{sunday - timedelta(days=6)}', keys)
        afternoon = evening - timedelta(hours=6)
        self.assertFalse([r for r in due_reminders(self.user, afternoon) if r[0].startswith('weekreview:')])

    def test_morning_digest_lists_quests(self):
        from core.reminders import due_reminders

        Task.objects.create(goal=self.goal, title='Nộp báo cáo', due_date=self.today)
        tz = timezone.get_current_timezone()
        morning = timezone.make_aware(datetime.combine(self.today, datetime.min.time()), tz) + timedelta(hours=7, minutes=5)
        digest = next(r for r in due_reminders(self.user, morning) if r[0].startswith('digest:'))
        self.assertIn('Nộp báo cáo', digest[2])
        self.assertIn('🎯', digest[2])
        self.assertEqual(digest[3], reverse('core:dashboard'))


class PagesTests(Base):
    def test_pages_render_for_empty_and_busy_accounts(self):
        for name in ('core:dashboard', 'automation:home', 'academic:exam_list', 'core:weekly_review'):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        Habit.objects.create(user=self.user, name='Ghi chi tiêu', auto_source='transaction')
        self.spend('30000', 'cafe')
        r = self.client.get(reverse('core:dashboard'))
        self.assertContains(r, 'Ghi chi tiêu')
        self.assertContains(r, 'App tự tick')
        self.assertEqual(r.context['spent_today'], Decimal('30000'))

    def test_habit_form_saves_auto_source(self):
        self.client.post(reverse('productivity:habit_tracker'), {
            'name': 'Tập thể dục', 'frequency': 'daily', 'target_per_day': 1, 'icon': '🏃', 'color': '#10b981',
            'auto_source': 'workout',
        })
        self.assertEqual(Habit.objects.get(name='Tập thể dục').auto_source, 'workout')

    def test_backup_round_trip_keeps_rules_and_exams(self):
        from core.exports import export_json
        from core.restore import restore
        import json

        sem = Semester.objects.create(user=self.user, name='HK1', year=2026, term='spring')
        course = Course.objects.create(semester=sem, name='Toán')
        exam = Exam.objects.create(course=course, title='Thi', date=self.today + timedelta(days=10))
        sync_exam_tasks(exam)
        learn(self.user, 'highland', self.food)
        AutomationRule.objects.create(user=self.user, trigger='task_done', action='award_xp', xp=5)
        data = json.loads(export_json(self.user))
        restore(self.user, data, 'replace')
        self.assertEqual(AutomationRule.objects.filter(user=self.user).count(), 1)
        self.assertEqual(CategoryRule.objects.filter(user=self.user).count(), 1)
        new_exam = Exam.objects.get(course__semester__user=self.user)
        self.assertEqual(new_exam.generated_tasks.count(), 3)
