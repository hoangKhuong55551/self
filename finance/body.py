"""
Máy tính chỉ số cơ thể: từ chiều cao, cân nặng, tuổi, giới tính, vòng eo và mức vận động
tính ra các chỉ số phổ biến, kèm đánh giá và cảnh báo.

Công thức (đều là ước tính dành cho người trưởng thành, chỉ để tham khảo):
  - BMI = cân nặng / chiều cao²; phân loại theo ngưỡng WHO cho người châu Á (IDI & WPRO).
  - BMR (năng lượng nghỉ) theo Mifflin–St Jeor; TDEE = BMR × hệ số vận động.
  - % mỡ ước tính theo Deurenberg (từ BMI, tuổi, giới tính).
  - Vòng eo / chiều cao (WHtR): từ 0,5 trở lên là mỡ bụng tăng nguy cơ tim mạch.
"""
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

# (ngưỡng trên, nhãn, tone) theo ngưỡng châu Á - Thái Bình Dương
BMI_BANDS = [
    (16.0, 'Thiếu cân nặng', 'danger'),
    (18.5, 'Thiếu cân', 'warning'),
    (23.0, 'Bình thường', 'success'),
    (25.0, 'Thừa cân', 'warning'),
    (30.0, 'Béo phì độ I', 'danger'),
    (999.0, 'Béo phì độ II', 'danger'),
]
HEALTHY_BMI = (18.5, 22.9)
ACTIVITY_FACTORS = {'sedentary': 1.2, 'light': 1.375, 'moderate': 1.55, 'active': 1.725, 'very_active': 1.9}
# Vòng eo (cm) từ mức này là béo bụng theo ngưỡng cho người châu Á
WAIST_LIMIT = {'male': 90, 'female': 80}
# (ngưỡng trên % mỡ, nhãn, tone)
FAT_BANDS = {
    'male': [(6, 'Rất thấp', 'warning'), (14, 'Vận động viên', 'success'), (18, 'Săn chắc', 'success'),
             (25, 'Trung bình', 'success'), (999, 'Cao', 'warning')],
    'female': [(14, 'Rất thấp', 'warning'), (21, 'Vận động viên', 'success'), (25, 'Săn chắc', 'success'),
               (32, 'Trung bình', 'success'), (999, 'Cao', 'warning')],
}
MIN_CALORIES = {'male': 1500, 'female': 1200}
SAFE_LOSS_PCT_PER_WEEK = 1.0    # giảm quá 1% cân nặng mỗi tuần là quá nhanh
SAFE_GAIN_KG_PER_WEEK = 0.5
STALE_DAYS = 14


def _band(value, bands):
    for upper, label, tone in bands:
        if value < upper:
            return label, tone
    return bands[-1][1], bands[-1][2]


def bmi(weight_kg, height_cm):
    h = float(height_cm) / 100
    return round(float(weight_kg) / (h * h), 1)


def classify_bmi(value):
    return _band(value, BMI_BANDS)


def healthy_weight_range(height_cm):
    h2 = (float(height_cm) / 100) ** 2
    return round(HEALTHY_BMI[0] * h2, 1), round(HEALTHY_BMI[1] * h2, 1)


def bmr(weight_kg, height_cm, age, sex):
    base = 10 * float(weight_kg) + 6.25 * float(height_cm) - 5 * age
    return round(base + (5 if sex == 'male' else -161))


def body_fat_percent(bmi_value, age, sex):
    return round(1.2 * bmi_value + 0.23 * age - (10.8 if sex == 'male' else 0) - 5.4, 1)


@dataclass
class Metric:
    label: str
    value: str
    unit: str = ''
    verdict: str = ''
    tone: str = 'info'
    hint: str = ''


@dataclass
class Report:
    metrics: list = field(default_factory=list)
    warnings: list = field(default_factory=list)   # [{'tone', 'icon', 'text'}]
    bmi: float = 0.0
    bmi_label: str = ''
    bmi_tone: str = 'info'
    bmi_position: float = 0.0  # vị trí con trỏ trên thước BMI, 0–100
    healthy_range: tuple = (0, 0)
    tdee: int = 0
    target_calories: int = 0
    change_7: float | None = None
    change_30: float | None = None


def _warn(report, tone, icon, text):
    report.warnings.append({'tone': tone, 'icon': icon, 'text': text})


def _num(value, digits=1):
    return f'{value:.{digits}f}'.replace('.', ',')


def _change(measurements, latest, days):
    """Chênh lệch cân nặng so với lần đo gần mốc `days` ngày trước nhất (None nếu không có lần đo đủ cũ)."""
    cutoff = latest.date - timedelta(days=days)
    older = [m for m in measurements if m.date <= cutoff]
    if not older:
        return None
    base = max(older, key=lambda m: m.date)
    if (latest.date - base.date).days > days * 2:  # lần đo quá cũ không còn đại diện cho mốc này
        return None
    return float(latest.weight_kg - base.weight_kg), (latest.date - base.date).days


def age_on(birth_date, today):
    """Tuổi tròn năm tính tới `today` (chưa tới sinh nhật năm nay thì trừ 1)."""
    if not birth_date:
        return 0
    return max(today.year - birth_date.year - ((today.month, today.day) < (birth_date.month, birth_date.day)), 0)


def build_report(profile, measurements, today):
    """
    `profile`: BodyProfile; `measurements`: các BodyMeasurement (thứ tự bất kỳ).
    Trả về Report, hoặc None nếu chưa có lần đo nào.
    """
    measurements = sorted(measurements, key=lambda m: m.date)
    if not measurements:
        return None
    latest = measurements[-1]
    weight, height, sex = float(latest.weight_kg), float(profile.height_cm), profile.sex
    age = age_on(profile.birth_date, today)
    report = Report()

    # --- BMI ---
    value = bmi(weight, height)
    label, tone = classify_bmi(value)
    low, high = healthy_weight_range(height)
    report.bmi, report.bmi_label, report.bmi_tone = value, label, tone
    report.healthy_range = (low, high)
    report.bmi_position = round(min(max((value - 14) / (34 - 14), 0), 1) * 100, 1)
    report.metrics.append(Metric('BMI', _num(value), 'kg/m²', label, tone,
                                 f'Cân nặng hợp lý với chiều cao của bạn: {_num(low)}–{_num(high)} kg'))
    if value < 16:
        _warn(report, 'danger', 'bi-exclamation-octagon',
              f'BMI {_num(value)} ở mức thiếu cân nặng. Nên gặp bác sĩ hoặc chuyên gia dinh dưỡng để được tư vấn.')
    elif value < 18.5:
        _warn(report, 'warning', 'bi-exclamation-triangle',
              f'Bạn đang thiếu cân: cần thêm khoảng {_num(low - weight)} kg để vào vùng bình thường.')
    elif value >= 30:
        _warn(report, 'danger', 'bi-exclamation-octagon',
              f'BMI {_num(value)} ở mức béo phì độ II, nguy cơ cao về tim mạch và tiểu đường. Nên đi khám để có kế hoạch giảm cân an toàn.')
    elif value >= 25:
        _warn(report, 'danger', 'bi-exclamation-triangle',
              f'BMI {_num(value)} ở mức béo phì độ I (ngưỡng châu Á). Giảm khoảng {_num(weight - high)} kg sẽ đưa bạn về vùng bình thường.')
    elif value >= 23:
        _warn(report, 'warning', 'bi-exclamation-triangle',
              f'Bạn đang thừa cân nhẹ: cao hơn vùng bình thường khoảng {_num(weight - high)} kg.')

    # --- Năng lượng ---
    rest = bmr(weight, height, age, sex)
    tdee = round(rest * ACTIVITY_FACTORS.get(profile.activity, 1.2))
    report.tdee = tdee
    report.metrics.append(Metric('Năng lượng nghỉ (BMR)', f'{rest:,}'.replace(',', '.'), 'kcal/ngày', '', 'info',
                                 'Cơ thể tiêu hao chừng này khi nằm yên cả ngày'))
    report.metrics.append(Metric('Năng lượng cả ngày (TDEE)', f'{tdee:,}'.replace(',', '.'), 'kcal/ngày', '', 'info',
                                 'Ăn bằng mức này thì giữ cân'))

    # --- Mỡ cơ thể (ước tính) ---
    fat = body_fat_percent(value, age, sex)
    if 3 <= fat <= 60:
        fat_label, fat_tone = _band(fat, FAT_BANDS[sex])
        report.metrics.append(Metric('Mỡ cơ thể (ước tính)', _num(fat), '%', fat_label, fat_tone,
                                     'Ước tính từ BMI, tuổi và giới tính; người nhiều cơ sẽ bị tính cao hơn thực tế'))

    # --- Vòng eo ---
    if latest.waist_cm:
        waist = float(latest.waist_cm)
        ratio = round(waist / height, 2)
        if ratio >= 0.6:
            verdict, wtone = 'Nguy cơ cao', 'danger'
        elif ratio >= 0.5:
            verdict, wtone = 'Nguy cơ tăng', 'warning'
        elif ratio >= 0.4:
            verdict, wtone = 'Tốt', 'success'
        else:
            verdict, wtone = 'Thấp', 'warning'
        report.metrics.append(Metric('Vòng eo / chiều cao', _num(ratio, 2), '', verdict, wtone,
                                     f'Nên giữ vòng eo dưới {_num(height / 2, 0)} cm (một nửa chiều cao)'))
        if waist >= WAIST_LIMIT[sex]:
            _warn(report, 'danger', 'bi-exclamation-triangle',
                  f'Vòng eo {_num(waist, 0)} cm vượt ngưỡng béo bụng ({WAIST_LIMIT[sex]} cm). Mỡ bụng làm tăng nguy cơ tim mạch kể cả khi cân nặng bình thường.')
        elif ratio >= 0.5:
            _warn(report, 'warning', 'bi-exclamation-triangle',
                  f'Vòng eo đã quá một nửa chiều cao (tỉ lệ {_num(ratio, 2)}): dấu hiệu tích mỡ bụng.')

    # --- Nước ---
    water = weight * 0.033
    report.metrics.append(Metric('Nước nên uống', _num(water), 'lít/ngày', '', 'info', 'Khoảng 33 ml cho mỗi kg; ngày tập nhiều thì uống thêm'))

    # --- Xu hướng ---
    for days, attr in ((7, 'change_7'), (30, 'change_30')):
        found = _change(measurements, latest, days)
        if found:
            setattr(report, attr, round(found[0], 1))
    recent = _change(measurements, latest, 7)
    if recent:
        delta, span = recent
        per_week = delta / span * 7
        if per_week < 0 and abs(per_week) / weight * 100 > SAFE_LOSS_PCT_PER_WEEK:
            _warn(report, 'warning', 'bi-speedometer2',
                  f'Bạn đang giảm khoảng {_num(abs(per_week))} kg/tuần, nhanh hơn mức an toàn (1% cân nặng mỗi tuần). Giảm quá nhanh dễ mất cơ và mệt.')
        elif per_week > SAFE_GAIN_KG_PER_WEEK:
            _warn(report, 'warning', 'bi-speedometer2',
                  f'Bạn đang tăng khoảng {_num(per_week)} kg/tuần. Tăng nhanh như vậy phần lớn là mỡ và nước.')

    # --- Mục tiêu ---
    target = profile.target_weight
    if target:
        target = float(target)
        target_bmi = bmi(target, height)
        gap = target - weight
        if target_bmi < 18.5:
            _warn(report, 'danger', 'bi-bullseye',
                  f'Cân nặng mục tiêu {_num(target)} kg tương ứng BMI {_num(target_bmi)}, dưới mức khoẻ mạnh. Nên đặt mục tiêu từ {_num(low)} kg trở lên.')
        if abs(gap) < 0.5:
            report.target_calories = tdee
            _warn(report, 'success', 'bi-trophy', f'Bạn đang ở đúng cân nặng mục tiêu ({_num(target)} kg). Ăn khoảng {tdee} kcal/ngày để giữ.')
        elif gap < 0:
            report.target_calories = max(tdee - 500, MIN_CALORIES[sex])
            weeks = round(abs(gap) / 0.5)
            _warn(report, 'info', 'bi-bullseye',
                  f'Còn {_num(abs(gap))} kg tới mục tiêu. Ăn khoảng {report.target_calories} kcal/ngày (giảm ~0,5 kg/tuần) thì mất chừng {max(weeks, 1)} tuần.')
        else:
            report.target_calories = tdee + 300
            weeks = round(gap / 0.25)
            _warn(report, 'info', 'bi-bullseye',
                  f'Còn {_num(gap)} kg tới mục tiêu. Ăn khoảng {report.target_calories} kcal/ngày kèm tập sức mạnh (tăng ~0,25 kg/tuần) thì mất chừng {max(weeks, 1)} tuần.')

    if age < 18:
        _warn(report, 'info', 'bi-info-circle',
              'Các ngưỡng ở đây dành cho người từ 18 tuổi. Với tuổi của bạn cần dùng biểu đồ tăng trưởng theo tuổi, kết quả chỉ để tham khảo.')
    if (today - latest.date).days > STALE_DAYS:
        _warn(report, 'info', 'bi-clock-history',
              f'Lần cân gần nhất đã cách đây {(today - latest.date).days} ngày. Cân lại để các chỉ số chính xác hơn.')
    return report


def decimal_or_none(value):
    return Decimal(str(value)) if value is not None else None
