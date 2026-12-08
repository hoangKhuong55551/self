"""
Cây kỹ năng: 8 nhánh mọc ra từ dữ liệu sẵn có của các phân hệ. Mỗi nhánh là một lộ trình,
nút sau chỉ mở khi nút trước đã mở (dù con số của nó đã đủ). Trạng thái của cây luôn được
tính lại từ dữ liệu thật; database chỉ nhớ thời điểm mỗi nút mở lần đầu (SkillUnlock) để có
hiệu ứng mở khoá và lịch sử mở khoá.
"""
import math
from dataclasses import dataclass
from typing import Callable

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


_C = counters

BRANCHES = (
    Branch('study', 'Học tập', 'bi-mortarboard-fill', '#38bdf8', 'academic:dashboard', (
        Node('Trang vở đầu tiên', 'Viết ghi chú đầu tiên', 'bi-pencil-fill', 1, _C._notes, 'ghi chú'),
        Node('Qua môn đầu tiên', 'Hoàn thành môn học đầu tiên', 'bi-patch-check', 1, _C._courses_done, 'môn'),
        Node('Bộ não thứ hai', 'Viết 20 ghi chú', 'bi-lightbulb-fill', 20, _C._notes, 'ghi chú'),
        Node('Kho mã nguồn', 'Lưu 5 đoạn code', 'bi-braces', 5, _C._snippets, 'đoạn code'),
        Node('Qua môn', 'Hoàn thành 5 môn học', 'bi-patch-check-fill', 5, _C._courses_done, 'môn'),
        Node('Học bá', 'Đạt A hoặc A- ở 5 môn', 'bi-award-fill', 5, _C._courses_a, 'môn'),
        Node('Nửa chặng đường', 'Hoàn thành 15 môn học', 'bi-signpost-split-fill', 15, _C._courses_done, 'môn'),
    )),
    Branch('focus', 'Tập trung', 'bi-stopwatch-fill', '#fb923c', 'productivity:pomodoro_timer', (
        Node('Quả cà chua đầu tiên', 'Hoàn thành phiên Pomodoro đầu tiên', 'bi-play-circle-fill', 1, _C._pomodoros,
             'phiên'),
        Node('Tập trung', 'Hoàn thành 10 phiên Pomodoro', 'bi-stopwatch-fill', 10, _C._pomodoros, 'phiên'),
        Node('Mười giờ tĩnh tâm', 'Tích luỹ 10 giờ tập trung', 'bi-hourglass-top', 10, _C._focus_hours, 'giờ'),
        Node('Vào guồng', 'Hoàn thành 50 phiên Pomodoro', 'bi-alarm-fill', 50, _C._pomodoros, 'phiên'),
        Node('Deep Work', 'Tích luỹ 50 giờ tập trung', 'bi-hourglass-split', 50, _C._focus_hours, 'giờ'),
        Node('Trăm giờ rèn giũa', 'Tích luỹ 100 giờ tập trung', 'bi-hourglass-bottom', 100, _C._focus_hours, 'giờ'),
        Node('Bậc thầy tập trung', 'Tích luỹ 250 giờ tập trung', 'bi-yin-yang', 250, _C._focus_hours, 'giờ'),
    )),
    Branch('discipline', 'Kỷ luật', 'bi-check2-square', '#a78bfa', 'productivity:dashboard', (
        Node('Khởi động', 'Hoàn thành task đầu tiên', 'bi-flag-fill', 1, _C._tasks_done, 'task'),
        Node('Một tuần bền bỉ', 'Giữ một thói quen 7 ngày liên tiếp', 'bi-fire', 7, _C._longest_streak, 'ngày'),
        Node('Người thực thi', 'Hoàn thành 25 task', 'bi-check2-all', 25, _C._tasks_done, 'task'),
        Node('Trăm lần như một', '100 lượt check-in thói quen', 'bi-calendar2-check-fill', 100, _C._checkins,
             'lượt'),
        Node('Thói quen thép', 'Giữ một thói quen 30 ngày liên tiếp', 'bi-gem', 30, _C._longest_streak, 'ngày'),
        Node('Cỗ máy năng suất', 'Hoàn thành 100 task', 'bi-lightning-charge-fill', 100, _C._tasks_done, 'task'),
        Node('Trăm ngày không nghỉ', 'Giữ một thói quen 100 ngày liên tiếp', 'bi-sun-fill', 100, _C._longest_streak,
             'ngày'),
    )),
    Branch('money', 'Tài chính', 'bi-wallet2', '#34d399', 'finance:dashboard', (
        Node('Ghi sổ', 'Ghi 10 giao dịch', 'bi-journal-plus', 10, _C._transactions, 'giao dịch'),
        Node('Có kế hoạch', 'Đặt ngân sách đầu tiên', 'bi-pie-chart-fill', 1, _C._budgets, 'ngân sách'),
        Node('Kế toán cá nhân', 'Ghi 50 giao dịch', 'bi-journal-bookmark-fill', 50, _C._transactions, 'giao dịch'),
        Node('Ống heo đầy', 'Hoàn thành một mục tiêu tiết kiệm', 'bi-piggy-bank-fill', 1, _C._savings_done,
             'mục tiêu'),
        Node('Làm chủ dòng tiền', 'Ghi 200 giao dịch', 'bi-bank2', 200, _C._transactions, 'giao dịch'),
        Node('Kỷ luật ngân sách', 'Đặt 12 ngân sách', 'bi-clipboard-data-fill', 12, _C._budgets, 'ngân sách'),
        Node('Tích tiểu thành đại', 'Hoàn thành 3 mục tiêu tiết kiệm', 'bi-coin', 3, _C._savings_done, 'mục tiêu'),
    )),
    Branch('body', 'Thể chất', 'bi-activity', '#fb7185', 'finance:workout_list', (
        Node('Buổi tập đầu tiên', 'Ghi buổi vận động đầu tiên', 'bi-person-walking', 1, _C._workouts, 'buổi'),
        Node('Hiểu cơ thể', 'Đo cân nặng lần đầu', 'bi-heart-pulse-fill', 1, _C._weighins, 'lần đo'),
        Node('Thành nếp', 'Ghi 10 buổi vận động', 'bi-bicycle', 10, _C._workouts, 'buổi'),
        Node('Đa môn', 'Thử 3 loại hình vận động khác nhau', 'bi-dribbble', 3, _C._workout_types, 'loại hình'),
        Node('Bền sức', 'Tích luỹ 20 giờ vận động', 'bi-stopwatch', 20, _C._workout_hours, 'giờ'),
        Node('Chiến binh', 'Ghi 50 buổi vận động', 'bi-shield-shaded', 50, _C._workouts, 'buổi'),
        Node('Vận động viên', 'Ghi 100 buổi vận động', 'bi-trophy-fill', 100, _C._workouts, 'buổi'),
    )),
    Branch('social', 'Kết nối', 'bi-people-fill', '#e879f9', 'social:feed', (
        Node('Người bạn đầu tiên', 'Kết bạn với một người', 'bi-person-plus-fill', 1, _C._friends, 'bạn'),
        Node('Lên tiếng', 'Đăng bài viết đầu tiên', 'bi-megaphone-fill', 1, _C._posts, 'bài viết'),
        Node('Vòng tròn nhỏ', 'Có 5 người bạn', 'bi-people-fill', 5, _C._friends, 'bạn'),
        Node('Góp lời', 'Viết 10 bình luận', 'bi-chat-dots-fill', 10, _C._comments, 'bình luận'),
        Node('Tìm thấy hội', 'Tham gia một cộng đồng', 'bi-houses-fill', 1, _C._communities, 'cộng đồng'),
        Node('Cây bút', 'Đăng 20 bài viết', 'bi-pen-fill', 20, _C._posts, 'bài viết'),
        Node('Được yêu mến', 'Nhận 50 lượt cảm xúc cho bài viết', 'bi-heart-fill', 50, _C._reactions_received,
             'lượt'),
    )),
    Branch('culture', 'Tri thức', 'bi-collection-play', '#fbbf24', 'library:shelf', (
        Node('Mở trang đầu', 'Xong mục đầu tiên trong thư viện', 'bi-bookmark-check-fill', 1, _C._media_all, 'mục'),
        Node('Mọt sách tập sự', 'Đọc xong 3 cuốn sách', 'bi-book-fill', 3, _C._books, 'cuốn'),
        Node('Người sưu tầm', 'Xong 10 mục trong thư viện', 'bi-collection-fill', 10, _C._media_all, 'mục'),
        Node('Đôi dòng cảm nhận', 'Viết 5 cảm nhận trong thư viện', 'bi-chat-quote-fill', 5, _C._reviews,
             'cảm nhận'),
        Node('Mọt sách', 'Đọc xong 10 cuốn sách', 'bi-bookshelf', 10, _C._books, 'cuốn'),
        Node('Kho tàng', 'Xong 30 mục trong thư viện', 'bi-stars', 30, _C._media_all, 'mục'),
        Node('Học giả', 'Đọc xong 25 cuốn sách', 'bi-eyeglasses', 25, _C._books, 'cuốn'),
    )),
    Branch('language', 'Ngoại ngữ', 'bi-translate', '#2dd4bf', 'toeic:home', (
        Node('Những từ đầu tiên', 'Học 10 từ vựng', 'bi-chat-left-text-fill', 10, _C._words, 'từ'),
        Node('Nắm ngữ pháp', 'Hoàn thành bài ngữ pháp đầu tiên', 'bi-spellcheck', 1, _C._grammar_done, 'bài'),
        Node('Vốn từ cơ bản', 'Học 100 từ vựng', 'bi-alphabet', 100, _C._words, 'từ'),
        Node('Thử sức', 'Làm xong đề thi thử đầu tiên', 'bi-file-earmark-check-fill', 1, _C._mock_tests, 'đề'),
        Node('Nhớ lâu', 'Thuộc lòng 100 từ vựng', 'bi-memory', 100, _C._words_mastered, 'từ'),
        Node('Vốn từ vững vàng', 'Học 500 từ vựng', 'bi-book-half', 500, _C._words, 'từ'),
        Node('Chạm mốc 600', 'Đạt 600 điểm trong một đề thi thử', 'bi-graph-up-arrow', 600, _C._best_mock_score,
             'điểm'),
    )),
)

# Toạ độ trên khung vuông 100 x 100: avatar ở tâm, mỗi nhánh toả ra một hướng.
# Nút so le hai bên trục nhánh (ZIGZAG) để nhiều nút vẫn không chạm nhau.
CENTER = 50.0
FIRST_RADIUS, LAST_RADIUS, LABEL_GAP, ZIGZAG = 14.5, 42.0, 5.5, 1.8
LABEL_MIN, LABEL_MAX = 9.0, 91.0   # nhãn của nhánh nằm ngang không tràn khỏi khung


def _point(angle, radius, side=0.0):
    """Điểm cách tâm `radius` theo hướng `angle`, lệch `side` theo phương vuông góc với nhánh."""
    return (CENTER + radius * math.cos(angle) - side * math.sin(angle),
            CENTER + radius * math.sin(angle) + side * math.cos(angle))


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
            x, y = _point(angle, FIRST_RADIUS + position * step, ZIGZAG if position % 2 else -ZIGZAG)
            nodes.append({
                'code': f'{branch.code}-{position + 1}',
                # Nút phải mở trước nút này (rỗng với nút đầu nhánh)
                'requires': branch.nodes[position - 1].title if position else '',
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
        # Nhánh nằm ngang: nhãn nằm dưới hàng nút so le nên phải lùi thêm đúng độ lệch đó
        gap = LABEL_GAP + (ZIGZAG if abs(math.sin(angle)) < 0.5 else 0)
        label_y += -gap if math.sin(angle) < -1e-9 else gap
        label_x = min(max(label_x, LABEL_MIN), LABEL_MAX)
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
        'remaining': node_total - unlocked_total,
        'branches_done': sum(1 for b in branches if b['unlocked'] == b['total']),
    }


def record_unlocks(user, tree):
    """
    Ghi lại thời điểm mở của những nút vừa mở và gắn vào từng nút của `tree`:
    'unlocked_at' (None nếu chưa mở) và 'fresh' (True nếu vừa được ghi ở lần gọi này).
    Trả về số nút mới mở.
    """
    from .models import SkillUnlock

    known = dict(SkillUnlock.objects.filter(user=user).values_list('code', 'unlocked_at'))
    fresh = 0
    for branch in tree['branches']:
        for node in branch['nodes']:
            node['fresh'], node['unlocked_at'] = False, None
            if node['state'] != 'unlocked':
                continue
            if node['code'] not in known:
                row, created = SkillUnlock.objects.get_or_create(user=user, code=node['code'])
                known[node['code']] = row.unlocked_at
                node['fresh'] = created
                fresh += created
            node['unlocked_at'] = known[node['code']]
    tree['fresh'] = fresh
    return fresh


def unlock_history(tree, limit=10):
    """Các nút đã mở, mới nhất trước. Gọi sau record_unlocks()."""
    rows = [
        {**node, 'branch': branch['title'], 'color': branch['color']}
        for branch in tree['branches'] for node in branch['nodes'] if node.get('unlocked_at')
    ]
    # Cùng thời điểm (mở liền một lúc) thì nút sâu hơn trong nhánh đứng trước
    rows.sort(key=lambda n: (n['unlocked_at'], n['code']), reverse=True)
    return rows[:limit]
