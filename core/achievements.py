"""
Huy hiệu thành tích. Mỗi huy hiệu đo một con số từ dữ liệu sẵn có;
đạt ngưỡng thì mở khoá (lưu vào UserAchievement) và thưởng XP một lần.
"""
from dataclasses import dataclass
from typing import Callable

from django.db.models import Max, Q, Sum
from django.db.models.functions import ExtractHour, TruncDate
from django.utils import timezone


@dataclass(frozen=True)
class Achievement:
    code: str
    title: str
    description: str
    icon: str
    tier: str          # bronze / silver / gold / diamond, quyết định màu huy hiệu
    target: int
    xp: int
    measure: Callable  # measure(user) -> int
    category: str = ''  # mã nhóm trong CATEGORIES, gán khi gom danh sách


# ─── Bộ đếm: mỗi hàm trả về một con số cộng dồn của người dùng ───

def _tasks_done(user):
    from productivity.models import Task
    return Task.objects.filter(goal__user=user, status='done').count()


def _goals_done(user):
    from productivity.models import Goal
    return Goal.objects.filter(user=user, status='completed').count()


def _pomodoros(user):
    from productivity.models import PomodoroSession
    return PomodoroSession.objects.filter(task__goal__user=user, completed=True).count()


def _focus_hours(user):
    from productivity.models import PomodoroSession
    minutes = PomodoroSession.objects.filter(
        task__goal__user=user, completed=True
    ).aggregate(total=Sum('duration_minutes'))['total'] or 0
    return minutes // 60


def _longest_streak(user):
    return user.profile.longest_streak if hasattr(user, 'profile') else 0


def _checkins(user):
    from productivity.models import HabitLog
    return HabitLog.objects.filter(habit__user=user, completed=True).count()


def _habits(user):
    from productivity.models import Habit
    return Habit.objects.filter(user=user).count()


def _media_done(*types):
    def measure(user):
        from library.models import MediaItem
        return MediaItem.objects.filter(user=user, status='done', media_type__in=types).count()
    return measure


# Gán tên một lần để các huy hiệu cùng phép đo dùng chung kết quả
_books = _media_done('book')
_films = _media_done('movie', 'series')
_games = _media_done('game')


def _media_all(user):
    from library.models import MediaItem
    return MediaItem.objects.filter(user=user, status='done').count()


def _reviews(user):
    from library.models import MediaItem
    return MediaItem.objects.filter(user=user).exclude(review='').count()


def _level(user):
    return user.profile.level if hasattr(user, 'profile') else 1


def _active_days(user):
    """Số ngày khác nhau có kiếm được XP."""
    from .models import XPEvent
    return (XPEvent.objects.filter(user=user, amount__gt=0)
            .annotate(day=TruncDate('created_at', tzinfo=timezone.get_current_timezone()))
            .values('day').distinct().count())


def _early_days(user):
    """Số ngày có hoạt động từ 5 giờ tới trước 8 giờ sáng."""
    from .models import XPEvent
    tz = timezone.get_current_timezone()
    return (XPEvent.objects.filter(user=user, amount__gt=0)
            .annotate(hour=ExtractHour('created_at', tzinfo=tz), day=TruncDate('created_at', tzinfo=tz))
            .filter(hour__gte=5, hour__lt=8).order_by().values('day').distinct().count())


def _perfect_days(user):
    """Số ngày hoàn thành cả bộ nhiệm vụ ngày (khoá thưởng trong automation/quests.py)."""
    from .models import XPEvent
    return XPEvent.objects.filter(user=user, key__startswith='quest_bonus:').count()


def _reflections(user):
    from .models import WeeklyReflection
    return WeeklyReflection.objects.filter(user=user).count()


def _quests(user):
    from automation.models import DailyQuest
    return DailyQuest.objects.filter(user=user, completed_at__isnull=False).count()


def _transactions(user):
    from finance.models import Transaction
    return Transaction.objects.filter(user=user).count()


def _ledger_days(user):
    """Số ngày khác nhau có ghi giao dịch."""
    from finance.models import Transaction
    return Transaction.objects.filter(user=user).values('date').distinct().count()


def _budgets(user):
    from finance.models import Budget
    return Budget.objects.filter(user=user).count()


def _savings_done(user):
    from finance.models import SavingGoal
    return SavingGoal.objects.filter(user=user, is_completed=True).count()


def _wishlist_bought(user):
    from finance.models import WishlistItem
    return WishlistItem.objects.filter(user=user, is_purchased=True).count()


def _notes(user):
    from academic.models import Note
    return Note.objects.filter(user=user).count()


def _snippets(user):
    from academic.models import CodeSnippet
    return CodeSnippet.objects.filter(user=user).count()


def _courses_done(user):
    from academic.models import Course
    return Course.objects.filter(semester__user=user, is_completed=True).count()


def _courses_a(user):
    """Số môn đạt A hoặc A- (thang 4)."""
    from academic.models import Course
    return Course.objects.filter(semester__user=user, grade__gte=3.7).count()


def _workouts(user):
    from finance.models import WorkoutLog
    return WorkoutLog.objects.filter(user=user).count()


def _workout_hours(user):
    from finance.models import WorkoutLog
    minutes = WorkoutLog.objects.filter(user=user).aggregate(total=Sum('duration_minutes'))['total'] or 0
    return minutes // 60


def _workout_km(user):
    from finance.models import WorkoutLog
    return int(WorkoutLog.objects.filter(user=user).aggregate(total=Sum('distance_km'))['total'] or 0)


def _workout_types(user):
    from finance.models import WorkoutLog
    return WorkoutLog.objects.filter(user=user).values('activity_type').distinct().count()


def _weighins(user):
    from finance.models import BodyMeasurement
    return BodyMeasurement.objects.filter(user=user).count()


def _words(user):
    """Từ vựng đã học: TOEIC cộng tiếng Anh chuyên ngành."""
    from english.models import TermProgress
    from toeic.models import WordProgress
    return WordProgress.objects.filter(user=user).count() + TermProgress.objects.filter(user=user).count()


def _words_mastered(user):
    from english.models import TermProgress
    from toeic.models import WordProgress
    from toeic.services import MASTERED_BOX
    return (WordProgress.objects.filter(user=user, box__gte=MASTERED_BOX).count()
            + TermProgress.objects.filter(user=user, box__gte=MASTERED_BOX).count())


def _grammar_done(user):
    from toeic.models import LessonProgress
    return LessonProgress.objects.filter(user=user, completed_at__isnull=False).count()


def _unit_parts_done(user):
    from english.models import UnitActivity
    return UnitActivity.objects.filter(user=user, completed_at__isnull=False).count()


def _practice_sessions(user):
    from toeic.models import PracticeAttempt
    return PracticeAttempt.objects.filter(user=user).count()


def _mock_tests(user):
    from toeic.models import PracticeAttempt
    return PracticeAttempt.objects.filter(user=user, kind='test').count()


def _best_mock_score(user):
    from toeic.models import PracticeAttempt
    return PracticeAttempt.objects.filter(user=user, kind='test').aggregate(best=Max('score'))['best'] or 0


def _friends(user):
    from social.models import Friendship
    return Friendship.objects.filter(Q(requester=user) | Q(addressee=user), status='accepted').count()


def _posts(user):
    from social.models import Post
    return Post.objects.filter(author=user, is_share=False).count()


def _comments(user):
    from social.models import Comment
    return Comment.objects.filter(author=user).count()


def _communities(user):
    from social.models import CommunityMember
    return CommunityMember.objects.filter(user=user, status='active').count()


def _followers(user):
    from social.models import Follow
    return Follow.objects.filter(target=user).count()


def _reactions_received(user):
    """Lượt bày tỏ cảm xúc người khác dành cho bài viết của mình."""
    from social.models import Reaction
    return Reaction.objects.filter(post__author=user).exclude(user=user).count()


A = Achievement

# (mã nhóm, tên nhóm, icon, danh sách huy hiệu). Mã huy hiệu đã phát hành thì không đổi: nó nằm trong database.
_GROUPS = [
    ('discipline', 'Kỷ luật', 'bi-check2-square', [
        A('first_task', 'Khởi động', 'Hoàn thành task đầu tiên', 'bi-flag-fill', 'bronze', 1, 10, _tasks_done),
        A('tasks_10', 'Bắt nhịp', 'Hoàn thành 10 task', 'bi-check2', 'bronze', 10, 25, _tasks_done),
        A('tasks_25', 'Người thực thi', 'Hoàn thành 25 task', 'bi-check2-all', 'silver', 25, 50, _tasks_done),
        A('tasks_100', 'Cỗ máy năng suất', 'Hoàn thành 100 task', 'bi-lightning-charge-fill', 'gold', 100, 150,
          _tasks_done),
        A('tasks_250', 'Không gì cản nổi', 'Hoàn thành 250 task', 'bi-rocket-takeoff-fill', 'gold', 250, 250,
          _tasks_done),
        A('tasks_500', 'Huyền thoại năng suất', 'Hoàn thành 500 task', 'bi-infinity', 'diamond', 500, 400,
          _tasks_done),
        A('goal_1', 'Về đích', 'Hoàn thành mục tiêu đầu tiên', 'bi-bullseye', 'bronze', 1, 30, _goals_done),
        A('goals_5', 'Người chinh phục', 'Hoàn thành 5 mục tiêu', 'bi-flag', 'silver', 5, 100, _goals_done),
        A('goals_10', 'Tầm nhìn xa', 'Hoàn thành 10 mục tiêu', 'bi-binoculars-fill', 'gold', 10, 200, _goals_done),
        A('habits_3', 'Gieo thói quen', 'Tạo 3 thói quen để theo dõi', 'bi-flower1', 'bronze', 3, 15, _habits),
        A('streak_7', 'Một tuần bền bỉ', 'Giữ một thói quen 7 ngày liên tiếp', 'bi-fire', 'bronze', 7, 30,
          _longest_streak),
        A('streak_14', 'Hai tuần không nghỉ', 'Giữ một thói quen 14 ngày liên tiếp', 'bi-fire', 'silver', 14, 60,
          _longest_streak),
        A('streak_30', 'Thói quen thép', 'Giữ một thói quen 30 ngày liên tiếp', 'bi-gem', 'gold', 30, 150,
          _longest_streak),
        A('streak_60', 'Ý chí sắt đá', 'Giữ một thói quen 60 ngày liên tiếp', 'bi-shield-fill-check', 'gold', 60, 250,
          _longest_streak),
        A('streak_100', 'Trăm ngày không nghỉ', 'Giữ một thói quen 100 ngày liên tiếp', 'bi-sun-fill', 'diamond',
          100, 400, _longest_streak),
        A('checkins_100', 'Trăm lần như một', '100 lượt check-in thói quen', 'bi-calendar2-check-fill', 'silver',
          100, 60, _checkins),
        A('checkins_365', 'Một năm check-in', '365 lượt check-in thói quen', 'bi-calendar-heart-fill', 'gold', 365,
          200, _checkins),
        A('checkins_1000', 'Nghìn lần bền bỉ', '1.000 lượt check-in thói quen', 'bi-calendar2-range-fill', 'diamond',
          1000, 400, _checkins),
    ]),
    ('focus', 'Tập trung', 'bi-stopwatch-fill', [
        A('pomodoro_1', 'Quả cà chua đầu tiên', 'Hoàn thành phiên Pomodoro đầu tiên', 'bi-play-circle-fill',
          'bronze', 1, 10, _pomodoros),
        A('pomodoro_10', 'Tập trung', 'Hoàn thành 10 phiên Pomodoro', 'bi-stopwatch-fill', 'bronze', 10, 20,
          _pomodoros),
        A('pomodoro_50', 'Vào guồng', 'Hoàn thành 50 phiên Pomodoro', 'bi-alarm-fill', 'silver', 50, 60, _pomodoros),
        A('pomodoro_100', 'Trăm quả cà chua', 'Hoàn thành 100 phiên Pomodoro', 'bi-bullseye', 'gold', 100, 120,
          _pomodoros),
        A('pomodoro_250', 'Vườn cà chua', 'Hoàn thành 250 phiên Pomodoro', 'bi-tree-fill', 'gold', 250, 250,
          _pomodoros),
        A('focus_10h', 'Mười giờ tĩnh tâm', 'Tích luỹ 10 giờ tập trung', 'bi-hourglass-top', 'bronze', 10, 30,
          _focus_hours),
        A('focus_50h', 'Deep Work', 'Tích luỹ 50 giờ tập trung', 'bi-hourglass-split', 'gold', 50, 150, _focus_hours),
        A('focus_100h', 'Trăm giờ rèn giũa', 'Tích luỹ 100 giờ tập trung', 'bi-hourglass-bottom', 'gold', 100, 250,
          _focus_hours),
        A('focus_250h', 'Bậc thầy tập trung', 'Tích luỹ 250 giờ tập trung', 'bi-yin-yang', 'diamond', 250, 500,
          _focus_hours),
    ]),
    ('study', 'Học tập', 'bi-mortarboard-fill', [
        A('note_1', 'Trang vở đầu tiên', 'Viết ghi chú đầu tiên', 'bi-pencil-fill', 'bronze', 1, 10, _notes),
        A('notes_20', 'Bộ não thứ hai', 'Viết 20 ghi chú', 'bi-lightbulb-fill', 'bronze', 20, 30, _notes),
        A('notes_50', 'Người ghi chép', 'Viết 50 ghi chú', 'bi-journal-text', 'silver', 50, 80, _notes),
        A('notes_100', 'Thư viện cá nhân', 'Viết 100 ghi chú', 'bi-journals', 'gold', 100, 180, _notes),
        A('snippet_1', 'Dòng code để dành', 'Lưu đoạn code đầu tiên', 'bi-code-slash', 'bronze', 1, 10, _snippets),
        A('snippets_10', 'Kho mã nguồn', 'Lưu 10 đoạn code', 'bi-braces', 'silver', 10, 50, _snippets),
        A('snippets_25', 'Hộp đồ nghề lập trình', 'Lưu 25 đoạn code', 'bi-terminal-fill', 'gold', 25, 120, _snippets),
        A('course_1', 'Qua môn đầu tiên', 'Hoàn thành môn học đầu tiên', 'bi-patch-check', 'bronze', 1, 20,
          _courses_done),
        A('courses_5', 'Qua môn', 'Hoàn thành 5 môn học', 'bi-patch-check-fill', 'silver', 5, 60, _courses_done),
        A('courses_15', 'Nửa chặng đường', 'Hoàn thành 15 môn học', 'bi-signpost-split-fill', 'gold', 15, 150,
          _courses_done),
        A('courses_30', 'Sắp tốt nghiệp', 'Hoàn thành 30 môn học', 'bi-mortarboard-fill', 'diamond', 30, 400,
          _courses_done),
        A('grade_a_1', 'Điểm A đầu tiên', 'Đạt A hoặc A- ở một môn', 'bi-award', 'bronze', 1, 30, _courses_a),
        A('grade_a_5', 'Học bá', 'Đạt A hoặc A- ở 5 môn', 'bi-award-fill', 'gold', 5, 150, _courses_a),
        A('grade_a_10', 'Thủ khoa tương lai', 'Đạt A hoặc A- ở 10 môn', 'bi-trophy-fill', 'diamond', 10, 300,
          _courses_a),
    ]),
    ('language', 'Ngoại ngữ', 'bi-translate', [
        A('words_10', 'Những từ đầu tiên', 'Học 10 từ vựng', 'bi-chat-left-text-fill', 'bronze', 10, 10, _words),
        A('words_100', 'Vốn từ cơ bản', 'Học 100 từ vựng', 'bi-alphabet', 'bronze', 100, 40, _words),
        A('words_500', 'Vốn từ vững vàng', 'Học 500 từ vựng', 'bi-book-half', 'silver', 500, 120, _words),
        A('words_1000', 'Nghìn từ trong tay', 'Học 1.000 từ vựng', 'bi-translate', 'gold', 1000, 250, _words),
        A('words_2000', 'Từ điển sống', 'Học 2.000 từ vựng', 'bi-globe-asia-australia', 'diamond', 2000, 500, _words),
        A('mastered_100', 'Nhớ lâu', 'Thuộc lòng 100 từ vựng', 'bi-memory', 'silver', 100, 80, _words_mastered),
        A('mastered_500', 'Trí nhớ siêu phàm', 'Thuộc lòng 500 từ vựng', 'bi-cpu-fill', 'gold', 500, 250,
          _words_mastered),
        A('grammar_1', 'Nắm ngữ pháp', 'Hoàn thành bài ngữ pháp đầu tiên', 'bi-spellcheck', 'bronze', 1, 15,
          _grammar_done),
        A('grammar_10', 'Vững ngữ pháp', 'Hoàn thành 10 bài ngữ pháp', 'bi-diagram-2-fill', 'silver', 10, 80,
          _grammar_done),
        A('grammar_20', 'Chuyên gia ngữ pháp', 'Hoàn thành 20 bài ngữ pháp', 'bi-diagram-3-fill', 'gold', 20, 180,
          _grammar_done),
        A('it_english_10', 'Vững chuyên ngành', 'Hoàn thành 10 phần bài học tiếng Anh chuyên ngành', 'bi-pc-display',
          'silver', 10, 80, _unit_parts_done),
        A('practice_10', 'Chăm luyện đề', 'Làm 10 lượt luyện tập TOEIC', 'bi-pencil-square', 'bronze', 10, 30,
          _practice_sessions),
        A('practice_100', 'Cày đề không mệt', 'Làm 100 lượt luyện tập TOEIC', 'bi-ui-checks', 'gold', 100, 200,
          _practice_sessions),
        A('mock_1', 'Thử sức', 'Làm xong đề thi thử đầu tiên', 'bi-file-earmark-check-fill', 'bronze', 1, 30,
          _mock_tests),
        A('mock_5', 'Dày dạn phòng thi', 'Làm xong 5 đề thi thử', 'bi-files', 'silver', 5, 100, _mock_tests),
        A('toeic_600', 'Chạm mốc 600', 'Đạt 600 điểm trong một đề thi thử', 'bi-graph-up-arrow', 'gold', 600, 200,
          _best_mock_score),
        A('toeic_800', 'Chạm mốc 800', 'Đạt 800 điểm trong một đề thi thử', 'bi-stars', 'diamond', 800, 400,
          _best_mock_score),
    ]),
    ('money', 'Tài chính', 'bi-wallet2', [
        A('ledger_10', 'Ghi sổ', 'Ghi 10 giao dịch', 'bi-journal-plus', 'bronze', 10, 10, _transactions),
        A('ledger_50', 'Kế toán cá nhân', 'Ghi 50 giao dịch', 'bi-journal-bookmark-fill', 'bronze', 50, 30,
          _transactions),
        A('ledger_200', 'Làm chủ dòng tiền', 'Ghi 200 giao dịch', 'bi-bank2', 'silver', 200, 80, _transactions),
        A('ledger_500', 'Sổ sách ngăn nắp', 'Ghi 500 giao dịch', 'bi-receipt-cutoff', 'gold', 500, 180,
          _transactions),
        A('ledger_1000', 'Kiểm toán viên', 'Ghi 1.000 giao dịch', 'bi-safe2-fill', 'diamond', 1000, 400,
          _transactions),
        A('ledger_days_30', 'Ba mươi ngày ghi sổ', 'Ghi giao dịch vào 30 ngày khác nhau', 'bi-calendar3', 'silver',
          30, 60, _ledger_days),
        A('ledger_days_180', 'Nửa năm theo dõi', 'Ghi giao dịch vào 180 ngày khác nhau', 'bi-calendar3-range-fill',
          'gold', 180, 250, _ledger_days),
        A('budget_1', 'Có kế hoạch', 'Đặt ngân sách đầu tiên', 'bi-pie-chart-fill', 'bronze', 1, 15, _budgets),
        A('budgets_12', 'Kỷ luật ngân sách', 'Đặt 12 ngân sách', 'bi-clipboard-data-fill', 'silver', 12, 80,
          _budgets),
        A('saving_1', 'Ống heo đầy', 'Hoàn thành một mục tiêu tiết kiệm', 'bi-piggy-bank-fill', 'silver', 1, 60,
          _savings_done),
        A('savings_3', 'Tích tiểu thành đại', 'Hoàn thành 3 mục tiêu tiết kiệm', 'bi-coin', 'gold', 3, 200,
          _savings_done),
        A('wishlist_1', 'Thưởng cho bản thân', 'Mua được một món trong wishlist', 'bi-bag-heart-fill', 'bronze', 1,
          20, _wishlist_bought),
    ]),
    ('culture', 'Tri thức', 'bi-collection-play', [
        A('book_1', 'Mọt sách tập sự', 'Đọc xong cuốn sách đầu tiên', 'bi-book-fill', 'bronze', 1, 15, _books),
        A('books_10', 'Mọt sách', 'Đọc xong 10 cuốn sách', 'bi-bookshelf', 'silver', 10, 80, _books),
        A('books_25', 'Học giả', 'Đọc xong 25 cuốn sách', 'bi-eyeglasses', 'gold', 25, 200, _books),
        A('books_50', 'Thư viện biết đi', 'Đọc xong 50 cuốn sách', 'bi-building-fill', 'diamond', 50, 400, _books),
        A('films_5', 'Khán giả', 'Xem xong 5 phim lẻ hoặc phim bộ', 'bi-camera-reels-fill', 'bronze', 5, 20, _films),
        A('cinephile_20', 'Tín đồ điện ảnh', 'Xem xong 20 phim lẻ hoặc phim bộ', 'bi-film', 'silver', 20, 60, _films),
        A('films_50', 'Nhà phê bình phim', 'Xem xong 50 phim lẻ hoặc phim bộ', 'bi-projector-fill', 'gold', 50, 150,
          _films),
        A('game_1', 'Phá đảo lần đầu', 'Phá đảo game đầu tiên', 'bi-joystick', 'bronze', 1, 15, _games),
        A('gamer_5', 'Game thủ', 'Phá đảo 5 game', 'bi-controller', 'silver', 5, 50, _games),
        A('gamer_15', 'Game thủ kỳ cựu', 'Phá đảo 15 game', 'bi-dpad-fill', 'gold', 15, 150, _games),
        A('review_1', 'Đôi dòng cảm nhận', 'Viết cảm nhận đầu tiên trong thư viện', 'bi-chat-quote-fill', 'bronze',
          1, 10, _reviews),
        A('reviews_10', 'Cây bút phê bình', 'Viết 10 cảm nhận trong thư viện', 'bi-vector-pen', 'silver', 10, 80,
          _reviews),
        A('library_30', 'Kho tàng', 'Xong 30 mục trong thư viện', 'bi-collection-fill', 'silver', 30, 100,
          _media_all),
        A('library_100', 'Bảo tàng cá nhân', 'Xong 100 mục trong thư viện', 'bi-bank', 'diamond', 100, 400,
          _media_all),
    ]),
    ('body', 'Thể chất', 'bi-activity', [
        A('workout_1', 'Buổi tập đầu tiên', 'Ghi buổi vận động đầu tiên', 'bi-person-walking', 'bronze', 1, 10,
          _workouts),
        A('workouts_10', 'Thành nếp', 'Ghi 10 buổi vận động', 'bi-bicycle', 'bronze', 10, 30, _workouts),
        A('workouts_50', 'Chiến binh', 'Ghi 50 buổi vận động', 'bi-shield-shaded', 'silver', 50, 100, _workouts),
        A('workouts_100', 'Vận động viên', 'Ghi 100 buổi vận động', 'bi-trophy', 'gold', 100, 200, _workouts),
        A('workouts_200', 'Thép đã tôi', 'Ghi 200 buổi vận động', 'bi-lightning-fill', 'diamond', 200, 400,
          _workouts),
        A('workout_20h', 'Bền sức', 'Tích luỹ 20 giờ vận động', 'bi-stopwatch', 'silver', 20, 60, _workout_hours),
        A('workout_100h', 'Trăm giờ mồ hôi', 'Tích luỹ 100 giờ vận động', 'bi-droplet-half', 'gold', 100, 250,
          _workout_hours),
        A('distance_50', 'Năm mươi cây số', 'Đi được tổng cộng 50 km', 'bi-signpost-fill', 'bronze', 50, 40,
          _workout_km),
        A('distance_200', 'Đường dài', 'Đi được tổng cộng 200 km', 'bi-signpost-2-fill', 'silver', 200, 120,
          _workout_km),
        A('distance_500', 'Xuyên Việt', 'Đi được tổng cộng 500 km', 'bi-geo-alt-fill', 'gold', 500, 250, _workout_km),
        A('sports_3', 'Đa môn', 'Thử 3 loại hình vận động khác nhau', 'bi-dribbble', 'bronze', 3, 30, _workout_types),
        A('sports_5', 'Toàn năng', 'Thử 5 loại hình vận động khác nhau', 'bi-universal-access-circle', 'silver', 5,
          80, _workout_types),
        A('weighin_1', 'Hiểu cơ thể', 'Đo cân nặng lần đầu', 'bi-heart-pulse-fill', 'bronze', 1, 10, _weighins),
        A('weighins_30', 'Theo dõi sát sao', 'Đo cân nặng 30 lần', 'bi-clipboard2-pulse-fill', 'silver', 30, 80,
          _weighins),
    ]),
    ('social', 'Kết nối', 'bi-people-fill', [
        A('friend_1', 'Người bạn đầu tiên', 'Kết bạn với một người', 'bi-person-plus-fill', 'bronze', 1, 10,
          _friends),
        A('friends_5', 'Vòng tròn nhỏ', 'Có 5 người bạn', 'bi-people-fill', 'silver', 5, 40, _friends),
        A('friends_20', 'Quảng giao', 'Có 20 người bạn', 'bi-person-hearts', 'gold', 20, 120, _friends),
        A('post_1', 'Lên tiếng', 'Đăng bài viết đầu tiên', 'bi-megaphone-fill', 'bronze', 1, 10, _posts),
        A('posts_20', 'Cây bút', 'Đăng 20 bài viết', 'bi-pen-fill', 'silver', 20, 60, _posts),
        A('posts_100', 'Người kể chuyện', 'Đăng 100 bài viết', 'bi-newspaper', 'gold', 100, 200, _posts),
        A('comments_10', 'Góp lời', 'Viết 10 bình luận', 'bi-chat-dots-fill', 'bronze', 10, 20, _comments),
        A('comments_100', 'Người sôi nổi', 'Viết 100 bình luận', 'bi-chat-square-heart-fill', 'silver', 100, 80,
          _comments),
        A('community_1', 'Tìm thấy hội', 'Tham gia một cộng đồng', 'bi-houses-fill', 'bronze', 1, 15, _communities),
        A('communities_5', 'Người của công chúng', 'Tham gia 5 cộng đồng', 'bi-globe2', 'silver', 5, 60,
          _communities),
        A('reactions_50', 'Được yêu mến', 'Nhận 50 lượt cảm xúc cho bài viết', 'bi-heart-fill', 'silver', 50, 80,
          _reactions_received),
        A('reactions_500', 'Ngôi sao bảng tin', 'Nhận 500 lượt cảm xúc cho bài viết', 'bi-balloon-heart-fill',
          'gold', 500, 250, _reactions_received),
        A('followers_10', 'Có người dõi theo', 'Có 10 người theo dõi', 'bi-broadcast', 'silver', 10, 60, _followers),
    ]),
    ('journey', 'Hành trình', 'bi-compass-fill', [
        A('level_5', 'Lên tầm', 'Đạt level 5', 'bi-star-fill', 'silver', 5, 0, _level),
        A('level_10', 'Huyền thoại', 'Đạt level 10', 'bi-trophy-fill', 'gold', 10, 0, _level),
        A('level_20', 'Bán thần', 'Đạt level 20', 'bi-gem', 'diamond', 20, 0, _level),
        A('level_30', 'Đỉnh cao', 'Đạt level 30', 'bi-suit-diamond-fill', 'diamond', 30, 0, _level),
        A('active_7', 'Bảy ngày có mặt', 'Hoạt động vào 7 ngày khác nhau', 'bi-calendar-week-fill', 'bronze', 7, 20,
          _active_days),
        A('active_30', 'Một tháng đồng hành', 'Hoạt động vào 30 ngày khác nhau', 'bi-calendar-month-fill', 'silver',
          30, 80, _active_days),
        A('active_100', 'Trăm ngày đồng hành', 'Hoạt động vào 100 ngày khác nhau', 'bi-calendar-check-fill', 'gold',
          100, 200, _active_days),
        A('active_365', 'Tròn một năm', 'Hoạt động vào 365 ngày khác nhau', 'bi-cake2-fill', 'diamond', 365, 500,
          _active_days),
        A('quest_1', 'Nhiệm vụ đầu tiên', 'Hoàn thành một nhiệm vụ ngày', 'bi-crosshair', 'bronze', 1, 10, _quests),
        A('quests_25', 'Thợ săn nhiệm vụ', 'Hoàn thành 25 nhiệm vụ ngày', 'bi-crosshair2', 'silver', 25, 80,
          _quests),
        A('quests_100', 'Săn nhiệm vụ chuyên nghiệp', 'Hoàn thành 100 nhiệm vụ ngày', 'bi-binoculars', 'gold', 100,
          250, _quests),
        A('early_1', 'Dậy sớm', 'Hoạt động trong khoảng 5 giờ đến 8 giờ sáng', 'bi-sunrise-fill', 'bronze', 1, 10,
          _early_days),
        A('early_14', 'Bình minh của tôi', 'Hoạt động buổi sáng sớm vào 14 ngày khác nhau', 'bi-brightness-high-fill',
          'silver', 14, 80, _early_days),
        A('perfect_1', 'Một ngày trọn vẹn', 'Hoàn thành cả 3 nhiệm vụ trong một ngày', 'bi-check-circle-fill',
          'bronze', 1, 20, _perfect_days),
        A('perfect_14', 'Trọn vẹn thành quen', 'Hoàn thành cả 3 nhiệm vụ ngày vào 14 ngày khác nhau',
          'bi-calendar2-heart-fill', 'gold', 14, 150, _perfect_days),
        A('reflection_1', 'Nhìn lại', 'Viết tổng kết tuần đầu tiên', 'bi-journal-check', 'bronze', 1, 15,
          _reflections),
        A('reflections_4', 'Một tháng nhìn lại', 'Viết 4 bản tổng kết tuần', 'bi-journal-richtext', 'silver', 4, 60,
          _reflections),
        A('reflections_12', 'Người tự soi mình', 'Viết 12 bản tổng kết tuần', 'bi-moon-stars-fill', 'gold', 12, 180,
          _reflections),
    ]),
]

CATEGORIES = [{'code': code, 'title': title, 'icon': icon} for code, title, icon, _ in _GROUPS]
ACHIEVEMENTS = [
    Achievement(**{**a.__dict__, 'category': code}) for code, _, _, items in _GROUPS for a in items
]
ACHIEVEMENTS_BY_CODE = {a.code: a for a in ACHIEVEMENTS}


def evaluate_achievements(user):
    """
    Tính tiến độ mọi huy hiệu, mở khoá cái mới đạt ngưỡng.
    Trả về (danh sách tiến độ, danh sách huy hiệu vừa mở khoá).
    """
    from .models import UserAchievement

    unlocked = dict(UserAchievement.objects.filter(user=user).values_list('code', 'unlocked_at'))
    measured = {}
    progress, newly_unlocked = [], []

    for ach in ACHIEVEMENTS:
        if ach.code in unlocked:
            # Đã mở thì giữ nguyên, khỏi đo lại: trang chỉ cần ngày mở khoá
            value = ach.target
        else:
            # Nhiều huy hiệu dùng chung một phép đo, chỉ query một lần
            if ach.measure not in measured:
                measured[ach.measure] = ach.measure(user)
            value = measured[ach.measure]

        if ach.code not in unlocked and value >= ach.target:
            _, created = UserAchievement.objects.get_or_create(user=user, code=ach.code)
            if created:
                unlocked[ach.code] = timezone.now()
                newly_unlocked.append(ach)
                if ach.xp and hasattr(user, 'profile'):
                    user.profile.award_xp_once(f'achievement:{ach.code}', ach.xp, f'Huy hiệu: {ach.title}')

        progress.append({
            'achievement': ach,
            'value': min(value, ach.target),
            'percent': min(round(value / ach.target * 100), 100),
            'unlocked_at': unlocked.get(ach.code),
        })

    return progress, newly_unlocked


def group_progress(progress):
    """Gom tiến độ theo nhóm để trang Thành tích hiện từng mục riêng."""
    groups = []
    for category in CATEGORIES:
        items = [p for p in progress if p['achievement'].category == category['code']]
        groups.append({
            **category, 'items': items,
            'unlocked': sum(1 for p in items if p['unlocked_at']), 'total': len(items),
        })
    return groups
