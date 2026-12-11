"""
Trang môn học: điểm thành phần (thang 10, có trọng số) và điểm danh.

Thang quy đổi 10 -> chữ -> 4 là thang phổ biến ở các trường đại học Việt Nam; mỗi trường có thể
lệch một chút, nên trang chỉ gợi ý và người dùng tự bấm "Ghi vào bảng điểm".
"""
from decimal import Decimal

# (điểm thang 10 tối thiểu, điểm chữ, điểm thang 4), từ cao xuống thấp
LETTER_SCALE = [
    (Decimal('8.5'), 'A', 4.0),
    (Decimal('8.0'), 'B+', 3.5),
    (Decimal('7.0'), 'B', 3.0),
    (Decimal('6.5'), 'C+', 2.5),
    (Decimal('5.5'), 'C', 2.0),
    (Decimal('5.0'), 'D+', 1.5),
    (Decimal('4.0'), 'D', 1.0),
    (Decimal('0'), 'F', 0.0),
]
PASS_SCORE = Decimal('4.0')
TWO_PLACES = Decimal('0.01')


def letter_for(score):
    """(điểm chữ, điểm thang 4) ứng với điểm thang 10."""
    score = Decimal(str(score))
    for minimum, letter, grade in LETTER_SCALE:
        if score >= minimum:
            return letter, grade
    return 'F', 0.0


def grade_summary(items):
    """
    Tổng hợp các cột điểm của một môn.

    - earned: số điểm (thang 10) đã chắc chắn có, tính trên cả môn.
    - current: trung bình có trọng số của các cột đã có điểm (đang học ở mức nào).
    - final: điểm tổng kết, chỉ có khi tổng trọng số đủ 100% và mọi cột đã có điểm.
    - targets: với mỗi mức điểm chữ, phần còn lại cần trung bình bao nhiêu để đạt.
    """
    items = list(items)
    total_weight = sum(i.weight for i in items)
    graded = [i for i in items if i.score is not None]
    graded_weight = sum(i.weight for i in graded)
    earned = sum((i.score * i.weight for i in graded), Decimal('0')) / 100
    current = (earned * 100 / graded_weight).quantize(TWO_PLACES) if graded_weight else None
    complete = total_weight == 100 and graded_weight == 100
    final = earned.quantize(TWO_PLACES) if complete else None
    # Phần chưa có điểm: cột chưa chấm, cộng phần trọng số chưa khai báo (nếu tổng chưa đủ 100%)
    remaining = max(100 - graded_weight, 0)

    targets = []
    if not complete and total_weight <= 100:
        for minimum, letter, grade in LETTER_SCALE[:-1]:
            if earned >= minimum:
                state, need = 'reached', None
            elif not remaining:
                state, need = 'lost', None
            else:
                need = ((minimum - earned) * 100 / remaining).quantize(TWO_PLACES)
                state = 'lost' if need > 10 else 'open'
            targets.append({'letter': letter, 'grade': grade, 'minimum': minimum, 'state': state, 'need': need})

    letter = grade4 = None
    if final is not None:
        letter, grade4 = letter_for(final)
    return {
        'items': items, 'total_weight': total_weight, 'graded_weight': graded_weight, 'remaining': remaining,
        'earned': earned.quantize(TWO_PLACES), 'current': current, 'final': final,
        'letter': letter, 'grade4': grade4, 'targets': targets,
        'over': total_weight > 100, 'missing_weight': max(100 - total_weight, 0),
        'passed': final is not None and final >= PASS_SCORE,
    }


def absence_summary(course, absences=None):
    """Số buổi vắng không phép so với giới hạn của môn (nếu có đặt)."""
    absences = list(course.absences.all() if absences is None else absences)
    unexcused = sum(1 for a in absences if not a.excused)
    limit = course.absence_limit
    left = None if limit is None else limit - unexcused
    if limit is None:
        state = 'none'
    elif left < 0:
        state = 'over'
    elif left == 0:
        state = 'limit'
    elif left == 1:
        state = 'warn'
    else:
        state = 'ok'
    return {
        'absences': absences, 'total': len(absences), 'unexcused': unexcused,
        'excused': len(absences) - unexcused, 'limit': limit, 'left': left, 'state': state,
        'percent': min(round(unexcused / limit * 100), 100) if limit else 0,
    }
