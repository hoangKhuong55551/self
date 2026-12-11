"""
Báo cáo tải về dạng PDF và Excel: báo cáo tài chính, bảng điểm, tổng kết tuần.

Mỗi báo cáo được dựng một lần thành `Report` (các `Section` gồm vài dòng số liệu và một bảng),
rồi `to_pdf` / `to_xlsx` vẽ ra. Thêm báo cáo mới: viết một hàm dựng và khai báo trong REPORTS.

PDF dùng font Be Vietnam Pro (core/fonts, giấy phép OFL) để hiện đủ dấu tiếng Việt.
"""
import io
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from django.utils import timezone

FONT_DIR = Path(__file__).resolve().parent / 'fonts'
FONT = 'BeVietnamPro'

# Kiểu cột: quyết định căn lề và cách hiện số
TEXT, NUM, MONEY, DAY = 'text', 'num', 'money', 'day'


@dataclass
class Section:
    title: str
    facts: list = field(default_factory=list)      # [(nhãn, giá trị)] hiện thành các dòng "nhãn: giá trị"
    columns: list = field(default_factory=list)    # [(tiêu đề, kiểu)] hoặc [(tiêu đề, kiểu, độ rộng tương đối)]
    rows: list = field(default_factory=list)
    note: str = ''
    sheet: str = ''                                # tên sheet Excel (mặc định lấy từ title)


@dataclass
class Report:
    title: str
    subtitle: str
    filename: str                                  # không kèm đuôi file
    sections: list


def money(value):
    """1234567 -> '1.234.567 đ' (không lẻ, đúng cách viết tiền Việt)."""
    return f'{int(round(Decimal(value or 0))):,}'.replace(',', '.') + ' đ'


def _text(value, kind=TEXT):
    """Giá trị ô dưới dạng chữ, dùng cho PDF."""
    if value is None or value == '':
        return ''
    if kind == MONEY:
        return money(value)
    if isinstance(value, datetime):
        return timezone.localtime(value).strftime('%d/%m/%Y %H:%M') if timezone.is_aware(value) else value.strftime('%d/%m/%Y %H:%M')
    if isinstance(value, date):
        return value.strftime('%d/%m/%Y')
    if isinstance(value, float):
        return f'{value:g}'
    if isinstance(value, Decimal):
        return f'{value.normalize():f}' if value % 1 else str(int(value))
    return str(value)


# ─── PDF ───

def to_pdf(report):
    from fpdf import FPDF
    from fpdf.enums import XPos, YPos
    from fpdf.fonts import FontFace

    class Document(FPDF):
        def footer(self):
            self.set_y(-12)
            self.set_font(FONT, '', 8)
            self.set_text_color(120, 126, 140)
            self.cell(0, 6, f'Life OS · {report.title} · trang {self.page_no()}/{{nb}}', align='C')

    pdf = Document(format='A4')
    pdf.set_title(report.title)
    pdf.set_creator('Life OS')
    pdf.add_font(FONT, '', str(FONT_DIR / 'BeVietnamPro-Regular.ttf'))
    pdf.add_font(FONT, 'B', str(FONT_DIR / 'BeVietnamPro-Bold.ttf'))
    pdf.set_auto_page_break(True, margin=16)
    pdf.set_margins(15, 15, 15)
    pdf.add_page()
    line = {'new_x': XPos.LMARGIN, 'new_y': YPos.NEXT}

    pdf.set_font(FONT, 'B', 17)
    pdf.set_text_color(30, 41, 59)
    pdf.multi_cell(0, 9, report.title, **line)
    pdf.set_font(FONT, '', 9.5)
    pdf.set_text_color(100, 116, 139)
    pdf.multi_cell(0, 5.5, report.subtitle, **line)
    pdf.ln(2)
    pdf.set_draw_color(99, 102, 241)
    pdf.set_line_width(0.6)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
    pdf.ln(4)

    heading = FontFace(emphasis='BOLD', color=(255, 255, 255), fill_color=(79, 70, 229))
    for section in report.sections:
        if pdf.get_y() > pdf.h - 45:      # không để tiêu đề mục nằm trơ trọi cuối trang
            pdf.add_page()
        pdf.set_font(FONT, 'B', 12)
        pdf.set_text_color(30, 41, 59)
        pdf.multi_cell(0, 7, section.title, **line)
        pdf.ln(1)

        if section.facts:
            label_width = min(max(pdf.get_string_width(str(label)) for label, _ in section.facts) + 10, 80)
            for label, value in section.facts:
                pdf.set_font(FONT, '', 10)
                pdf.set_text_color(100, 116, 139)
                pdf.cell(label_width, 6, str(label))
                pdf.set_font(FONT, 'B', 10)
                pdf.set_text_color(30, 41, 59)
                pdf.multi_cell(0, 6, _text(value), **line)
            pdf.ln(2)

        if section.columns:
            pdf.set_font(FONT, '', 9)
            pdf.set_text_color(30, 41, 59)
            pdf.set_draw_color(203, 213, 225)
            pdf.set_line_width(0.2)
            kinds = [c[1] for c in section.columns]
            widths = tuple(c[2] if len(c) > 2 else (3 if c[1] == TEXT else 2) for c in section.columns)
            aligns = tuple('RIGHT' if k in (NUM, MONEY) else 'LEFT' for k in kinds)
            if section.rows:
                with pdf.table(col_widths=widths, text_align=aligns, headings_style=heading,
                               cell_fill_color=(241, 245, 249), cell_fill_mode='ROWS',
                               line_height=6, padding=(1, 1.5)) as table:
                    head = table.row()
                    for column in section.columns:
                        head.cell(column[0])
                    for values in section.rows:
                        row = table.row()
                        for value, kind in zip(values, kinds):
                            row.cell(_text(value, kind))
            else:
                pdf.set_text_color(100, 116, 139)
                pdf.multi_cell(0, 6, f'{section.columns[0][0]}: chưa có dữ liệu.', **line)

        if section.note:
            pdf.ln(1.5)
            pdf.set_font(FONT, '', 8.5)
            pdf.set_text_color(100, 116, 139)
            pdf.multi_cell(0, 5, section.note, **line)
        pdf.ln(5)
    return bytes(pdf.output())


# ─── Excel ───

def _sheet_title(text, used):
    """Tên sheet hợp lệ của Excel: tối đa 31 ký tự, không chứa []:*?/\\ và không trùng."""
    base = ''.join(' ' if ch in '[]:*?/\\' else ch for ch in text).strip()[:31] or 'Sheet'
    title, n = base, 2
    while title.casefold() in used:
        suffix = f' ({n})'
        title, n = base[:31 - len(suffix)] + suffix, n + 1
    used.add(title.casefold())
    return title


def _excel_value(value):
    if isinstance(value, datetime) and timezone.is_aware(value):
        return timezone.localtime(value).replace(tzinfo=None)   # Excel không nhận ngày giờ có múi giờ
    if isinstance(value, Decimal):
        return float(value)
    if value is None:
        return ''
    if isinstance(value, (int, float, date, datetime, str)):
        return value
    return str(value)


def to_xlsx(report):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    book = Workbook()
    book.remove(book.active)
    used = set()
    head_font = Font(bold=True, color='FFFFFF')
    head_fill = PatternFill('solid', fgColor='4F46E5')

    for section in report.sections:
        sheet = book.create_sheet(_sheet_title(section.sheet or section.title, used))
        sheet['A1'] = report.title
        sheet['A1'].font = Font(bold=True, size=14)
        sheet['A2'] = f'{section.title} · {report.subtitle}'
        sheet['A2'].font = Font(color='64748B')
        at = 4
        for label, value in section.facts:
            sheet.cell(at, 1, str(label)).font = Font(color='64748B')
            cell = sheet.cell(at, 2, _excel_value(value))
            cell.font = Font(bold=True)
            cell.alignment = Alignment(horizontal='left')
            at += 1
        if section.facts:
            at += 1

        widths = {1: 16, 2: 14}
        if section.columns:
            kinds = [c[1] for c in section.columns]
            for col, column in enumerate(section.columns, start=1):
                cell = sheet.cell(at, col, column[0])
                cell.font, cell.fill = head_font, head_fill
                cell.alignment = Alignment(horizontal='right' if column[1] in (NUM, MONEY) else 'left')
                widths[col] = max(widths.get(col, 0), len(column[0]) + 2)
            sheet.freeze_panes = sheet.cell(at + 1, 1)
            for values in section.rows:
                at += 1
                for col, (value, kind) in enumerate(zip(values, kinds), start=1):
                    cell = sheet.cell(at, col, _excel_value(value))
                    if kind == MONEY:
                        cell.number_format = '#,##0'
                    elif isinstance(cell.value, datetime):
                        cell.number_format = 'DD/MM/YYYY HH:MM'
                    elif isinstance(cell.value, date):
                        cell.number_format = 'DD/MM/YYYY'
                    shown = _text(value, kind)
                    widths[col] = max(widths.get(col, 0), min(len(shown) + 2, 60))
            at += 1
        if section.note:
            sheet.cell(at + 1, 1, section.note).font = Font(italic=True, color='64748B')
        for col, width in widths.items():
            sheet.column_dimensions[get_column_letter(col)].width = width

    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def table_xlsx(title, header, rows):
    """Một bảng dữ liệu thô (các mục xuất CSV) dưới dạng file Excel một sheet."""
    columns = [(label, TEXT) for label in header]
    report = Report(title=title, subtitle=f'Xuất ngày {timezone.localdate():%d/%m/%Y}', filename='',
                    sections=[Section(title=title, columns=columns, rows=[list(r) for r in rows])])
    return to_xlsx(report)


# ─── Các báo cáo ───

def _owner(user):
    return user.get_full_name() or user.username


def _stamp(user):
    return f'{_owner(user)} · xuất ngày {timezone.localdate():%d/%m/%Y}'


def _percent(value):
    return 'Chưa tính được' if value is None else f'{value:g}%'


def finance_report(user, params):
    """Báo cáo tài chính một năm và chi theo danh mục của một tháng (?year=&month=)."""
    from finance.services import category_comparison, top_expenses, yearly_overview

    today = timezone.localdate()
    try:
        year = int(params.get('year', today.year))
        month = int(params.get('month', today.month if year == today.year else 12))
        if not (2000 <= year <= today.year + 1 and 1 <= month <= 12):
            raise ValueError
    except (TypeError, ValueError):
        year, month = today.year, today.month

    overview = yearly_overview(user, year, today)
    shown = [m for m in overview['months'] if not m['future']]
    best, worst = overview['best'], overview['worst']
    summary = Section(
        title=f'Tổng quan năm {year}', sheet='Tổng quan',
        facts=[
            ('Tổng thu nhập', money(overview['income'])),
            ('Tổng chi tiêu', money(overview['expense'])),
            ('Tích luỹ', money(overview['net'])),
            ('Tỉ lệ tiết kiệm', _percent(overview['rate'])),
            ('Chi trung bình mỗi tháng', money(overview['avg_expense'])),
            ('Tháng tốt nhất', f"Tháng {best['month']} ({money(best['net'])})" if best else ''),
            ('Tháng kém nhất', f"Tháng {worst['month']} ({money(worst['net'])})" if worst else ''),
        ],
    )
    monthly = Section(
        title=f'Thu chi từng tháng năm {year}', sheet='Theo tháng',
        columns=[('Tháng', TEXT, 2), ('Thu nhập', MONEY, 3), ('Chi tiêu', MONEY, 3), ('Tích luỹ', MONEY, 3),
                 ('Tỉ lệ tiết kiệm', NUM, 3)],
        rows=[[f"Tháng {m['month']}", m['income'], m['expense'], m['net'],
               '' if m['rate'] is None else f"{m['rate']:g}%"] for m in shown],
    )
    categories = Section(
        title=f'Chi theo danh mục tháng {month}/{year}', sheet='Theo danh mục',
        columns=[('Danh mục', TEXT, 4), ('Tháng này', MONEY, 3), ('Tháng trước', MONEY, 3),
                 ('TB 3 tháng trước', MONEY, 3), ('Thay đổi', NUM, 2)],
        rows=[[c['name'], c['this'], c['last'], c['avg3'],
               '' if c['change'] is None else f"{c['change']:+d}%"] for c in category_comparison(user, year, month)],
        note='Thay đổi: so với tháng liền trước.',
    )
    top = Section(
        title=f'Khoản chi lớn nhất tháng {month}/{year}', sheet='Khoản chi lớn',
        columns=[('Ngày', DAY, 2), ('Danh mục', TEXT, 3), ('Ví', TEXT, 2), ('Ghi chú', TEXT, 5), ('Số tiền', MONEY, 3)],
        rows=[[t.date, t.category.name if t.category else 'Chưa phân loại', t.wallet.name, t.note, t.amount]
              for t in top_expenses(user, year, month, limit=10)],
    )
    return Report(title=f'Báo cáo tài chính {year}', subtitle=_stamp(user),
                  filename=f'lifeos-bao-cao-tai-chinh-{year}-{month:02d}',
                  sections=[summary, monthly, categories, top])


def transcript_report(user, params):
    """Bảng điểm: từng học kỳ, GPA học kỳ và GPA tích luỹ."""
    from academic.models import Semester
    from academic.services import TERM_ORDER

    semesters = sorted(Semester.objects.filter(user=user).prefetch_related('courses'),
                       key=lambda s: (s.year, TERM_ORDER.get(s.term, 9)))
    sections, total_weighted, total_credits, studying = [], 0.0, 0, 0
    for sem in semesters:
        courses = list(sem.courses.all())
        graded = [c for c in courses if c.is_completed and c.grade is not None]
        credits = sum(c.credits for c in graded)
        weighted = sum(c.grade * c.credits for c in graded)
        total_weighted += weighted
        total_credits += credits
        studying += sum(c.credits for c in courses if not c.is_completed)
        sections.append(Section(
            title=sem.name, sheet=sem.name,
            facts=[('GPA học kỳ', f'{weighted / credits:.2f}' if credits else 'Chưa có điểm'),
                   ('Tín chỉ đã có điểm', credits),
                   ('GPA tích luỹ tới kỳ này', f'{total_weighted / total_credits:.2f}' if total_credits else 'Chưa có điểm')],
            columns=[('Mã môn', TEXT, 2), ('Tên môn học', TEXT, 6), ('Tín chỉ', NUM, 1.5), ('Điểm chữ', TEXT, 1.8),
                     ('Thang 4', NUM, 1.5), ('Trạng thái', TEXT, 2.5)],
            rows=[[c.code, c.name, c.credits,
                   (c.get_grade_display() or '').split(' ')[0] if c.grade is not None else '',
                   c.grade if c.grade is not None else '',
                   'Đã hoàn thành' if c.is_completed else 'Đang học'] for c in courses],
        ))
    summary = Section(
        title='Tổng kết', sheet='Tổng kết',
        facts=[('Sinh viên', _owner(user)),
               ('GPA tích luỹ (thang 4)', f'{total_weighted / total_credits:.2f}' if total_credits else 'Chưa có điểm'),
               ('Tín chỉ tích luỹ', total_credits),
               ('Tín chỉ đang học', studying),
               ('Số học kỳ', len(semesters))],
        note='GPA = tổng (điểm thang 4 × tín chỉ) chia tổng tín chỉ của các môn đã hoàn thành và có điểm.',
    )
    return Report(title='Bảng điểm', subtitle=_stamp(user), filename='lifeos-bang-diem',
                  sections=[summary, *sections])


def week_report(user, params):
    """Tổng kết một tuần (?week=YYYY-MM-DD, ngày bất kỳ trong tuần)."""
    from .models import WeeklyReflection
    from .services import get_week_review

    today = timezone.localdate()
    this_monday = today - timedelta(days=today.weekday())
    try:
        picked = date.fromisoformat(params.get('week', ''))
        week_start = min(picked - timedelta(days=picked.weekday()), this_monday)
    except (TypeError, ValueError):
        week_start = this_monday

    data = get_week_review(user, week_start)
    span = f"{week_start:%d/%m} – {data['week_end']:%d/%m/%Y}"
    sections = [
        Section(title='Tài chính', facts=[
            ('Thu nhập', money(data['income'])), ('Chi tiêu', money(data['expense'])),
            ('Tích luỹ', money(data['savings'])), ('Tỉ lệ tiết kiệm', _percent(data['savings_rate']))],
            columns=[('Danh mục chi nhiều nhất', TEXT, 5), ('Số tiền', MONEY, 3)],
            rows=[[r['category__name'] or 'Chưa phân loại', r['total']] for r in data['top_expenses']]),
        Section(title='Năng suất', facts=[
            ('Task hoàn thành', len(data['tasks_done'])), ('Phiên Pomodoro', data['focus_sessions']),
            ('Giờ tập trung', data['focus_hours']), ('Lượt check-in thói quen', data['checkins']),
            ('Tỉ lệ giữ thói quen', f"{data['habit_rate']}%"), ('XP kiếm được', data['xp_week'])],
            columns=[('Task đã xong', TEXT, 6), ('Mục tiêu', TEXT, 4), ('Hoàn thành lúc', DAY, 3)],
            rows=[[t.title, t.goal.title, t.completed_at] for t in data['tasks_done']]),
        Section(title='Học tập và giải trí', facts=[
            ('Ghi chú đã viết', data['notes_written']), ('Đoạn code đã lưu', data['snippets_saved']),
            ('Sách, phim, game đã xong', len(data['media_done'])),
            ('Huy hiệu mới', ', '.join(b.title for b in data['badges']) or 'Không có')],
            columns=[('Môn học', TEXT, 6), ('Phút tập trung', NUM, 3)],
            rows=[[c.name, c.focus_minutes] for c in data['study_courses']]),
    ]
    reflection = WeeklyReflection.objects.filter(user=user, week_start=week_start).first()
    if reflection:
        sections.append(Section(title='Suy ngẫm cuối tuần', facts=[
            ('Tâm trạng', reflection.get_mood_display() if reflection.mood else ''),
            ('Điều làm tốt', reflection.went_well), ('Cần cải thiện', reflection.to_improve),
            ('Trọng tâm tuần tới', reflection.next_focus)]))
    return Report(title=f'Tổng kết tuần {span}', subtitle=_stamp(user),
                  filename=f'lifeos-tong-ket-tuan-{week_start:%Y%m%d}', sections=sections)


# mã -> (nhãn, icon, hàm dựng, mô tả)
REPORTS = {
    'finance': ('Báo cáo tài chính', 'bi-bar-chart-line', finance_report, 'Thu chi 12 tháng của năm nay và chi theo danh mục tháng này'),
    'transcript': ('Bảng điểm', 'bi-mortarboard', transcript_report, 'Mọi học kỳ, GPA từng kỳ và GPA tích luỹ'),
    'week': ('Tổng kết tuần', 'bi-calendar-heart', week_report, 'Số liệu tuần này và phần suy ngẫm đã viết'),
}
FORMATS = {
    'pdf': ('application/pdf', to_pdf),
    'xlsx': ('application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', to_xlsx),
}


def build(user, kind, fmt, params):
    """(tên file, content type, nội dung bytes) của báo cáo `kind` ở định dạng `fmt`."""
    report = REPORTS[kind][2](user, params)
    content_type, render = FORMATS[fmt]
    return f'{report.filename}.{fmt}', content_type, render(report)
