# Nội dung TOEIC

Toàn bộ bài học, từ vựng và câu hỏi nằm trong các file JSON (UTF-8) của thư mục này.
Database chỉ lưu tiến độ của người học. Kiểm tra định dạng bằng:

    python toeic/validate.py

Nội dung là bản soạn mới theo định dạng đề TOEIC Listening & Reading, không sao chép đề thi hay sách đã
xuất bản — **ngoại trừ** ba mục từ vựng theo mức điểm `lv1`–`lv3` lấy từ NAVSEnglish (xem bên dưới).

## Quy ước chung

- Lời giải thích (`explain`), nghĩa, ghi chú viết bằng **tiếng Việt**; câu hỏi và ngữ liệu bằng tiếng Anh.
- `answer` là chỉ số bắt đầu từ 0 của phương án đúng trong `options`.
- `explain` không được nhắc tới chữ cái phương án (A/B/C/D) vì thứ tự có thể bị xáo.
  Hãy trích lại chính từ/cụm từ của phương án.
- Đáp án đúng không được thường xuyên là phương án dài nhất (dễ đoán mò). `validate.py` báo lỗi khi tỉ lệ này vượt
  ngưỡng `LONGEST_LIMIT` của Part 2, 3, 4 hoặc 7.
- Chuỗi văn bản được in đậm bằng `**...**`; xuống dòng bằng `\n`.
- Tên riêng, công ty, sản phẩm đều là hư cấu.

## Từ vựng — `vocab/<lc|rc|topics>/NN-slug.json`

```json
{"id": "topics-01", "section": "topics", "order": 1,
 "title": "Office & Equipment", "title_vi": "Văn phòng & thiết bị",
 "words": [
   {"w": "photocopier", "pos": "n", "ipa": "/ˈfəʊtəʊkɒpiə/", "vi": "máy photocopy",
    "ex": "The photocopier on the third floor is out of order.",
    "ex_vi": "Máy photocopy ở tầng ba đang bị hỏng."}
 ]}
```

`pos`: n, v, adj, adv, prep, conj, phr (cụm từ), idiom. Mục `lc` và `rc`: mỗi chủ đề 20 mục, không trùng `w`
trong cùng một mục lớn.

Mục `topics` gồm 50 chủ đề × 12 từ (mã `ess-01` … `ess-50`). Danh sách từ và tên chủ đề đi theo 50 bài của
cuốn *600 Essential Words for the TOEIC* (Barron's); nghĩa tiếng Việt, phiên âm và câu ví dụ là bản soạn mới,
không chép định nghĩa hay câu ví dụ của sách. Một từ có thể xuất hiện ở hai chủ đề (ví dụ `productive`, `express`).

### Ba chặng theo mức điểm — `vocab/lv1`, `vocab/lv2`, `vocab/lv3`

| Mục | Mức điểm | Số bộ từ | Số từ |
|---|---|---|---|
| `lv1` | 0–300+ (Mất gốc → Nền tảng) | 40 | 1034 |
| `lv2` | 300–600 (Trung cấp công sở) | 62 | 1520 |
| `lv3` | 600–900+ (Cao cấp) | 90 | 2212 |

Từ, phiên âm, nghĩa và câu ví dụ của ba mục này được lấy từ các bộ từ công khai của NAVSEnglish
(navsenglish.com); mỗi file ghi trang gốc ở trường `source`. Đây là nội dung của bên thứ ba, chỉ dùng để tự học
cá nhân — không phát hành lại. Số từ mỗi bộ không cố định; `pos` có thêm `pron`, `det`, `num`, `interj`;
một từ có thể xuất hiện ở nhiều bộ.

## Ngữ pháp — `grammar/NN-slug.json`

```json
{"id": "g09", "order": 9, "level": 1, "group": "Các thì", "title": "Thì hiện tại đơn & hiện tại tiếp diễn",
 "summary": "Một câu tóm tắt bài học.",
 "sections": [{"heading": "Cách dùng", "body": [
     {"t": "p", "text": "Đoạn văn."},
     {"t": "formula", "text": "S + V(s/es) + O"},
     {"t": "list", "items": ["ý 1", "ý 2"]},
     {"t": "table", "head": ["Cột 1", "Cột 2"], "rows": [["a", "b"]]},
     {"t": "example", "en": "She works here.", "vi": "Cô ấy làm ở đây.", "note": "thói quen"},
     {"t": "tip", "text": "Mẹo làm bài."},
     {"t": "warn", "text": "Lỗi hay gặp."}]}],
 "traps": [{"title": "Tên bẫy", "wrong": "Câu sai", "right": "Câu đúng", "why": "Vì sao."}],
 "exercises": [
   {"type": "mcq", "q": "He ___ the report yesterday.", "options": ["a", "b", "c", "d"], "answer": 1, "explain": "..."},
   {"type": "fill", "q": "She ___ (work) here since 2019.", "answers": ["has worked", "has been working"], "explain": "..."},
   {"type": "error", "parts": ["The staff", "have worked", "here", "since three years."], "answer": 3,
    "fix": "for three years", "explain": "..."},
   {"type": "order", "words": ["has", "invoice", "the", "sent", "been"], "answers": ["The invoice has been sent."], "explain": "..."}
 ]}
```

- `fill`: chỗ trống là `___`; `answers` liệt kê mọi đáp án chấp nhận được (không phân biệt hoa thường).
- `error`: câu được chia thành 4 phần, `answer` là phần sai, `fix` là phần sửa lại.
- `order`: `words` là các từ đã xáo trộn (viết thường, không dấu câu); `answers` là câu hoàn chỉnh.

- `level`: chặng điểm của bài — 1 (0–300+), 2 (300–600), 3 (600–900+). Trang Ngữ pháp xếp bài theo chặng.

### Câu trộn chủ đề — `grammar_mix/NN.json`

```json
{"id": "gx1", "level": 3, "title": "Ngữ pháp nâng cao · bộ 1", "exercises": [ ... ]}
```

Ngân hàng câu không gắn với bài lý thuyết nào, cùng định dạng `exercises` như trên. Chế độ **Luyện trộn** của mỗi
chặng lấy ngẫu nhiên 20 câu: tối đa 14 câu từ ngân hàng của chặng đó, phần còn lại từ bài tập của các bài cùng chặng.

## Luyện chuyên sâu — `skills/<kind>-NN.json`

Ba dạng bài cho mức điểm cao: `collocation` (cụm từ đi kèm), `wordfamily` (họ từ / từ loại), `paraphrase`
(nhận ra cách diễn đạt lại giữa bài nghe/đọc và đáp án).

```json
{"id": "col-01", "kind": "collocation", "level": 3, "order": 1,
 "title": "Động từ + giới từ trong văn bản công sở", "summary": "Một câu tóm tắt.",
 "notes": [{"en": "comply with regulations", "vi": "tuân thủ quy định", "note": "tuỳ chọn: ghi chú cách dùng"}],
 "exercises": [ ... ]}
```

- `notes`: bảng tra cứu hiện trước khi làm bài (ít nhất 8 dòng). Với `wordfamily`, `en` liệt kê cả họ từ,
  ví dụ `compete (v) · competition (n) · competitive (adj) · competitively (adv)`. Với `paraphrase`, `en` có dạng
  `call off the meeting → cancel the meeting`.
- `exercises`: cùng định dạng bài tập ngữ pháp (`mcq`, `fill`, `error`, `order`), ít nhất 12 câu.

## Bộ câu hỏi — luyện Nghe, Đọc và đề thi

`reading/partN/set-NN.json`, `listening/partN/set-NN.json`, `tests/test-NN/partN.json`:

```json
{"id": "r5-01", "part": 5, "title": "Bộ 1", "groups": [ ... ]}
```

Mỗi `group` là một ngữ liệu kèm các câu hỏi của nó:

| Part | Trường của group |
|---|---|
| 1 | `image` (tên file SVG trong `static/toeic/p1/`), `image_alt` (mô tả tiếng Việt), một câu hỏi không có `q`, 4 `options` là 4 câu mô tả được đọc lên |
| 2 | một câu hỏi: `q` là câu được đọc, 3 `options` là 3 câu đáp được đọc |
| 3 | `audio`: các lượt lời `{"s": "M", "text": "..."}` (`s`: M, W, M2, W2); 3 câu hỏi, mỗi câu 4 phương án. Có thể kèm `docs` làm bảng/biểu |
| 4 | `audio`: một người nói (`s`: M hoặc W), có thể nhiều đoạn; 3 câu hỏi, mỗi câu 4 phương án |
| 5 | một câu hỏi: `q` chứa `___`, 4 phương án |
| 6 | `docs` gồm 1 văn bản có các chỗ trống `[1]` `[2]` `[3]` `[4]`; 4 câu hỏi theo thứ tự, không có `q` |
| 7 | `docs` gồm 1–3 văn bản; 2–5 câu hỏi, mỗi câu 4 phương án |

`docs`: `{"kind": "email|letter|memo|notice|article|ad|form|chat|schedule|review|webpage|invoice", "title": "...", "text": "..."}`.

Câu hỏi: `{"q": "...", "options": [...], "answer": 0, "explain": "...", "tag": "tùy chọn"}`.

## Chép chính tả — `dictation/level-N.json`

```json
{"id": "d1", "level": 1, "title": "Câu ngắn", "items": [{"text": "The meeting starts at nine.", "vi": "Cuộc họp bắt đầu lúc chín giờ."}]}
```

## Âm thanh phần nghe — `static/toeic/audio/*.mp3`

Lời thoại Part 1–4 và các câu chép chính tả được đọc sẵn bằng giọng neural với bốn accent của đề thật (Mỹ, Anh, Úc,
Canada). Mỗi câu là một file, tên file là mã băm của (giọng, câu); giọng của từng nhóm câu hỏi được chọn cố định theo
mã nhóm (xem `toeic/audio.py`). Sau khi thêm hoặc sửa nội dung nghe:

    pip install edge-tts
    python manage.py toeic_audio --prune

Lệnh chỉ sinh các câu còn thiếu và cần kết nối mạng (câu tiếng Anh được gửi tới dịch vụ đọc văn bản của Microsoft
Edge). Câu nào chưa có file thì trình duyệt tự đọc bằng giọng máy. Khởi động lại server sau khi sinh file.

## Mã câu hỏi

Mỗi group có mã `ref` (`r7-03-g2`, `test-01-p3-g5`) và mỗi câu có mã `qid` (`r7-03-g2-q1`), suy ra từ id của bộ và vị trí
trong file. Tiến độ từng câu, sổ câu sai và các lượt luyện ghép động lưu theo mã này, nên **đừng chèn group hay câu
hỏi vào giữa một file đã phát hành** — hãy thêm vào cuối hoặc tạo bộ mới.
