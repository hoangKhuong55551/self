# Life OS

Website quản lý cuộc sống cá nhân "tất cả trong một" cho sinh viên: tiền bạc, công việc, việc học và thư viện sách/phim/game ở cùng một nơi, có XP, cấp độ và huy hiệu để tạo động lực.

- **Dùng thử:** https://lifeos-x43r.onrender.com/ (tự đăng ký tài khoản; web chạy gói miễn phí nên lần mở đầu có thể chờ 30–60 giây)
- **Công nghệ:** Python 3.13, Django 5.2, Bootstrap 5, Chart.js, PostgreSQL (Neon), lưu file trong database hoặc bucket S3 (Cloudflare R2...), Claude API, triển khai trên Render

![Trang tổng quan](docs/screenshots/dashboard.jpg)

## Chức năng

| Phân hệ | Chức năng chính |
|---|---|
| **Tổng quan** (`core`) | Trang "Hôm nay" tự gom việc trong ngày, lịch tháng/tuần/ngày có sự kiện, deadline, kéo thả dời ngày, nhắc nhở và đồng bộ `.ics`, tổng kết tuần, tìm kiếm và thêm nhanh bằng `Ctrl+K`, huy hiệu, sao lưu/khôi phục, quên mật khẩu (đặt lại qua email), tự xoá tài khoản, xuất báo cáo PDF / Excel (báo cáo tài chính, bảng điểm, tổng kết tuần), thông báo đẩy, nhận xét tuần do AI viết từ số liệu tổng hợp |
| **Tài chính** (`finance`) | Ví, giao dịch kèm ảnh hoá đơn (AI đọc ảnh rồi điền sẵn số tiền, ngày, danh mục), nhập CSV, chuyển tiền, ngân sách tháng, khoản định kỳ, quỹ tiết kiệm, wishlist, tài sản, vay/mượn và chia hoá đơn, báo cáo thu chi |
| **Năng suất** (`productivity`) | Mục tiêu, bảng Kanban kéo thả, ma trận Eisenhower, task lặp lại, thói quen với bản đồ nhiệt, đồng hồ Pomodoro (tự chuyển tập trung / nghỉ, chạy đúng cả khi đổi tab hay tải lại trang, thống kê 7 ngày và chuỗi ngày, server kiểm tra để không ghi khống số phút) |
| **Học tập** (`academic`) | Học kỳ, môn học, GPA thang 4, mô phỏng GPA, điểm thành phần có trọng số (tự tính điểm tổng kết và điểm cần đạt ở phần còn lại), điểm danh với cảnh báo vượt số buổi vắng, thời khoá biểu, ghi chú Markdown, kho đoạn code |
| **Sức khoẻ** (trong `finance`) | Nhật ký vận động, cân nặng, máy tính chỉ số cơ thể (BMI, BMR, TDEE, % mỡ, vòng eo) kèm đánh giá và cảnh báo, tài sản và dụng cụ |
| **Thư viện** (`library`) | Sách, phim, series, game: trạng thái, tiến độ, đánh giá, mục tiêu đọc theo năm |
| **Mạng xã hội** (`social`) | Bảng tin với bài viết (chữ, ảnh), 6 cảm xúc (rê chuột hoặc đè giữ nút Thích để chọn), bình luận có trả lời và cảm xúc, lưu, chia sẻ lên trang cá nhân hoặc gửi qua tin nhắn; cộng đồng công khai / riêng tư có bảng tin riêng; kết bạn, gợi ý bạn bè, chặn và danh sách đã chặn; nhắn tin riêng và nhóm chat kèm ảnh, file, tin nhắn thoại, emoji, sticker; gọi thoại, gọi video và chia sẻ màn hình; hồ sơ có tiểu sử, portfolio, liên kết mạng xã hội; thi đua: bảng xếp hạng bạn bè theo tuần / tháng (XP, phút tập trung, thói quen, task, từ vựng) và thử thách có thời hạn do mình tạo rồi mời bạn bè. Mỗi mục hồ sơ và mỗi bài viết chọn được "chỉ mình tôi / bạn bè / công khai"; dữ liệu riêng (tiền, ghi chú, task) không bao giờ hiện cho người khác |
| **Tiếng Anh** (`english`, `toeic`) | Tiếng Anh chuyên ngành CNTT và luyện thi TOEIC: từ vựng theo lịch ôn, ngữ pháp, nghe, đọc, chép chính tả, đề thi thử, luyện phát âm chấm bằng nhận diện giọng nói của trình duyệt (Chrome, Edge); ôn chung mọi từ đến hạn trong một lượt, "Từ của tôi" (tự thêm từ để ôn), mục tiêu từ mới mỗi ngày, bản đồ nhiệt cả năm, biểu đồ diễn biến điểm TOEIC, thuật ngữ và bài đọc có giọng đọc thu sẵn |
| **Tự động hoá** (`automation`) | 3 nhiệm vụ mỗi ngày sinh từ dữ liệu thật, luật "Nếu… thì…", thói quen tự tick, danh mục tự học, phát hiện khoản lặp lại, task ôn thi tự sinh từ lịch thi, nhận xét tuần tự động |

Ngoài ra web cài được lên điện thoại như một ứng dụng (PWA), có chế độ sáng/tối và giao diện responsive. Các trang đã mở được lưu lại để xem khi mất mạng, và bị xoá khỏi máy ngay khi đăng xuất.

Hai tính năng AI dùng Claude của Anthropic và chỉ hiện khi máy chủ có `ANTHROPIC_API_KEY`; dữ liệu chỉ được gửi đi khi người dùng tự bấm nút (xem [DEPLOY.md](DEPLOY.md)).

| Bảng Kanban | Báo cáo thu chi | Trên điện thoại |
|---|---|---|
| ![Kanban](docs/screenshots/kanban.jpg) | ![Báo cáo](docs/screenshots/report.jpg) | ![Điện thoại](docs/screenshots/mobile.jpg) |

## Chạy trên máy

Cần Python 3.13 và Git. Các lệnh dưới đây viết cho Windows; trên Linux/macOS thay `.venv\Scripts\activate` bằng `source .venv/bin/activate` và `copy` bằng `cp`.

```bash
git clone https://github.com/hoangKhuong55551/self.git
cd self
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
python manage.py migrate
python manage.py seed_data
python manage.py runserver
```

Mở http://127.0.0.1:8000/ để dùng.

- `.env.example` đặt sẵn chế độ phát triển và để trống `DATABASE_URL`, nên dự án dùng SQLite, không cần cài thêm hệ quản trị cơ sở dữ liệu.
- `seed_data` không bắt buộc: lệnh này tạo tài khoản mẫu `student` / `admin123` cùng một ít dữ liệu, chỉ dùng khi phát triển.

## Kiểm thử

```bash
python manage.py test
```

Dự án có hơn 800 ca kiểm thử tự động (số dư ví, GPA, phân quyền dữ liệu, task lặp lại, nhập CSV, luật tự động...). Mỗi lần chạy dùng cơ sở dữ liệu tạm, không đụng dữ liệu thật. GitHub Actions chạy lại toàn bộ khi có commit mới, trên cả SQLite và PostgreSQL.

## Cấu trúc thư mục

```
config/         Cấu hình dự án, định tuyến gốc
core/           Tài khoản, dashboard, XP và huy hiệu, tìm kiếm, lịch, sao lưu, báo cáo PDF / Excel, thông báo đẩy,
                lưu file (database / S3), trợ lý AI
finance/        Phân hệ tài chính
productivity/   Mục tiêu, task, thói quen, Pomodoro
academic/       Học kỳ, môn học, điểm thành phần, điểm danh, thời khoá biểu, ghi chú
english/        Tiếng Anh chuyên ngành
toeic/          Luyện thi TOEIC, luyện phát âm
library/        Thư viện sách, phim, game
social/         Bảng tin, cộng đồng, kết bạn, chặn, nhắn tin và nhóm chat, gọi thoại / video, thi đua, hồ sơ và quyền riêng tư
automation/     Trang Hôm nay, nhiệm vụ ngày, luật Nếu–thì, gợi ý và nhận xét tự động
templates/      Khung giao diện chung (base.html), Service Worker
static/         CSS, JavaScript, biểu tượng, manifest
```

Mỗi app có `models.py`, `views.py`, `forms.py`, `urls.py`, `services.py` (nghiệp vụ dùng chung) và `tests.py`.

## Triển khai

Web chạy trên Render (gói miễn phí) với cơ sở dữ liệu PostgreSQL trên Neon; mỗi lần đẩy mã lên nhánh `main`, Render tự build và deploy lại. Hướng dẫn từng bước nằm trong [DEPLOY.md](DEPLOY.md).

## Tác giả

Nguyễn Ngọc Hoàng Khương, lớp 24CT1, Khoa Công nghệ Thông tin, Trường Đại học Kiến trúc Đà Nẵng. Đề tài môn Công nghệ Web.
