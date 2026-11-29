"""
Cây kỹ năng: 5 nhánh mọc ra từ dữ liệu sẵn có của 5 phân hệ. Mỗi nhánh là một lộ trình,
nút sau chỉ mở khi nút trước đã mở (dù con số của nó đã đủ). Không lưu gì thêm vào database:
cây luôn được tính lại từ dữ liệu thật.
"""
import math
from dataclasses import dataclass
from typing import Callable

from django.db.models import Sum

from . import achievements as counters


@dataclass(frozen=True)
class Node:
    title: str
    description: str
    icon: str
    target: int
    measure: Callable  # measure(user) -> int
    unit: str = ''


@dataclass(frozen=True)
class Branch:
    code: str
    title: str
    icon: str
    color: str
    url_name: str
    nodes: tuple


def _courses_done(user):
    from academic.models import Course
    return Course.objects.filter(semester__user=user, is_completed=True).count()


def _budgets(user):
    from finance.models import Budget
    return Budget.objects.filter(user=user).count()


def _savings_done(user):
    from finance.models import SavingGoal
    return SavingGoal.objects.filter(user=user, is_completed=True).count()


def _media_all(user):
    from library.models import MediaItem
    return MediaItem.objects.filter(user=user, status='done').count()


def _workouts(user):
    from finance.models import WorkoutLog
    return WorkoutLog.objects.filter(user=user).count()


def _workout_hours(user):
    from finance.models import WorkoutLog
    minutes = WorkoutLog.objects.filter(user=user).aggregate(total=Sum('duration_minutes'))['total'] or 0
    return minutes // 60


def _weighins(user):
    from finance.models import BodyMeasurement
    return BodyMeasurement.objects.filter(user=user).count()


_books = counters._media_done('book')

BRANCHES = (
    Branch('study', 'Học tập', 'bi-mortarboard-fill', '#38bdf8', 'academic:dashboard', (
        Node('Trang vở đầu tiên', 'Viết ghi chú đầu tiên', 'bi-pencil-fill', 1, counters._notes, 'ghi chú'),
        Node('Vào guồng', 'Tích luỹ 10 giờ tập trung', 'bi-stopwatch-fill', 10, counters._focus_hours, 'giờ'),
        Node('Bộ não thứ hai', 'Viết 20 ghi chú', 'bi-lightbulb-fill', 20, counters._notes, 'ghi chú'),
        Node('Qua môn', 'Hoàn thành 5 môn học', 'bi-patch-check-fill', 5, _courses_done, 'môn'),
        Node('Deep Work', 'Tích luỹ 50 giờ tập trung', 'bi-hourglass-split', 50, counters._focus_hours, 'giờ'),
    )),
    Branch('discipline', 'Kỷ luật', 'bi-check2-square', '#a78bfa', 'productivity:dashboard', (
        Node('Khởi động', 'Hoàn thành task đầu tiên', 'bi-flag-fill', 1, counters._tasks_done, 'task'),
        Node('Một tuần bền bỉ', 'Giữ một thói quen 7 ngày liên tiếp', 'bi-fire', 7, counters._longest_streak, 'ngày'),
        Node('Người thực thi', 'Hoàn thành 25 task', 'bi-check2-all', 25, counters._tasks_done, 'task'),
        Node('Thói quen thép', 'Giữ một thói quen 30 ngày liên tiếp', 'bi-gem', 30, counters._longest_streak, 'ngày'),
        Node('Cỗ máy năng suất', 'Hoàn thành 100 task', 'bi-lightning-charge-fill', 100, counters._tasks_done, 'task'),
    )),
    Branch('money', 'Tài chính', 'bi-wallet2', '#34d399', 'finance:dashboard', (
        Node('Ghi sổ', 'Ghi 10 giao dịch', 'bi-journal-plus', 10, counters._transactions, 'giao dịch'),
        Node('Có kế hoạch', 'Đặt ngân sách đầu tiên', 'bi-pie-chart-fill', 1, _budgets, 'ngân sách'),
        Node('Kế toán cá nhân', 'Ghi 50 giao dịch', 'bi-journal-bookmark-fill', 50, counters._transactions, 'giao dịch'),
        Node('Về đích', 'Hoàn thành một mục tiêu tiết kiệm', 'bi-piggy-bank-fill', 1, _savings_done, 'mục tiêu'),
        Node('Làm chủ dòng tiền', 'Ghi 200 giao dịch', 'bi-bank2', 200, counters._transactions, 'giao dịch'),
    )),
    Branch('culture', 'Tri thức', 'bi-collection-play', '#fbbf24', 'library:shelf', (
        Node('Mở trang đầu', 'Xong mục đầu tiên trong thư viện', 'bi-bookmark-check-fill', 1, _media_all, 'mục'),
        Node('Mọt sách tập sự', 'Đọc xong 3 cuốn sách', 'bi-book-fill', 3, _books, 'cuốn'),
        Node('Người sưu tầm', 'Xong 10 mục trong thư viện', 'bi-collection-fill', 10, _media_all, 'mục'),
        Node('Mọt sách', 'Đọc xong 10 cuốn sách', 'bi-bookshelf', 10, _books, 'cuốn'),
        Node('Kho tàng', 'Xong 30 mục trong thư viện', 'bi-stars', 30, _media_all, 'mục'),
    )),
    Branch('body', 'Thể chất', 'bi-activity', '#fb7185', 'finance:workout_list', (
        Node('Buổi tập đầu tiên', 'Ghi buổi vận động đầu tiên', 'bi-person-walking', 1, _workouts, 'buổi'),
        Node('Hiểu cơ thể', 'Đo cân nặng lần đầu', 'bi-heart-pulse-fill', 1, _weighins, 'lần đo'),
        Node('Thành nếp', 'Ghi 10 buổi vận động', 'bi-bicycle', 10, _workouts, 'buổi'),
        Node('Bền sức', 'Tích luỹ 20 giờ vận động', 'bi-stopwatch', 20, _workout_hours, 'giờ'),
        Node('Chiến binh', 'Ghi 50 buổi vận động', 'bi-trophy-fill', 50, _workouts, 'buổi'),
    )),
)

# Toạ độ trên khung vuông 100 x 100: avatar ở tâm, mỗi nhánh toả ra một hướng
CENTER = 50.0
FIRST_RADIUS, LAST_RADIUS, LABEL_GAP = 15.0, 42.0, 5.5


def _point(angle, radius):
    return CENTER + radius * math.cos(angle), CENTER + radius * math.sin(angle)


def _fmt(value):
    """Số có dấu chấm thập phân bất kể ngôn ngữ đang bật (dùng trong style và SVG)."""
    return f'{value:.2f}'


def build_tree(user):
    """Trả về {'branches': [...], 'unlocked': n, 'total': n, 'percent': n}."""
    measured = {}
    branches = []
    unlocked_total = node_total = 0

    for index, branch in enumerate(BRANCHES):
        angle = -math.pi / 2 + index * 2 * math.pi / len(BRANCHES)
        step = (LAST_RADIUS - FIRST_RADIUS) / (len(branch.nodes) - 1)
        nodes, open_path, unlocked = [], True, 0
        previous = (CENTER, CENTER)

        for position, node in enumerate(branch.nodes):
            if node.measure not in measured:
                measured[node.measure] = node.measure(user)
            value = measured[node.measure]
            reached = value >= node.target
            if open_path and reached:
                state = 'unlocked'
                unlocked += 1
            elif open_path:
                state = 'next'       # nút đang chinh phục
                open_path = False
            else:
                state = 'locked'
            x, y = _point(angle, FIRST_RADIUS + position * step)
            nodes.append({
                'title': node.title, 'description': node.description, 'icon': node.icon, 'unit': node.unit,
                'target': node.target, 'value': min(value, node.target),
                'percent': min(round(value / node.target * 100), 100),
                'state': state, 'x': _fmt(x), 'y': _fmt(y),
                'from_x': _fmt(previous[0]), 'from_y': _fmt(previous[1]),
                # Đường nối sáng lên khi nút ở cuối đường đã mở
                'lit': state == 'unlocked',
            })
            previous = (x, y)

        # Nhãn nằm ngay phía ngoài nút cuối: trên nút với nhánh hướng lên, dưới nút với nhánh hướng xuống
        label_x, label_y = _point(angle, LAST_RADIUS)
        label_y += -LABEL_GAP if math.sin(angle) < 0 else LABEL_GAP
        branches.append({
            'code': branch.code, 'title': branch.title, 'icon': branch.icon, 'color': branch.color,
            'url_name': branch.url_name, 'nodes': nodes,
            'unlocked': unlocked, 'total': len(nodes),
            'percent': round(unlocked / len(nodes) * 100),
            'next': next((n for n in nodes if n['state'] == 'next'), None),
            'label_x': _fmt(label_x), 'label_y': _fmt(label_y),
        })
        unlocked_total += unlocked
        node_total += len(nodes)

    return {
        'branches': branches, 'unlocked': unlocked_total, 'total': node_total,
        'percent': round(unlocked_total / node_total * 100),
    }
