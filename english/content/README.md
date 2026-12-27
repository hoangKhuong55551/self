# Nội dung tiếng Anh chuyên ngành

Mỗi chuyên ngành là một thư mục `content/<mã ngành>/` gồm `course.json` và các bài trong `units/NN-slug.json`
(UTF-8). Thêm một ngành mới chỉ cần thêm một thư mục như vậy, không phải sửa code. Database chỉ lưu tiến độ
của người học. Kiểm tra định dạng bằng:

    python english/validate.py

## Ngành CNTT — `it/`

25 bài đi theo thứ tự, tên bài và trọng tâm ngôn ngữ (Language Work) của giáo trình *Oxford English for
Information Technology* (Glendinning & McEwan). Sách chỉ dùng để chọn chủ đề, thuật ngữ và điểm ngữ pháp của
từng bài: **nghĩa tiếng Việt, câu ví dụ, phần giải thích, bài đọc và câu hỏi đều là bản soạn mới**, không chép
câu, đoạn văn hay bài tập của sách. File PDF của sách không đưa lên repo.

## Các ngành khác

`business`, `finance`, `medicine`, `engineering`, `construction`, `tourism`, `law`: mỗi ngành 4 bài nền tảng, tự chọn
chủ đề, không đi theo giáo trình nào và cũng là bản soạn mới. Thêm bài thì sửa số bài trong `intro` của `course.json`.

## `course.json`

`order` là thứ tự ngành trong danh sách; ngành đầu tiên là ngành gợi ý cho người chưa học ngành nào.

```json
{"id": "it", "order": 1, "title": "English for Information Technology", "title_vi": "Tiếng Anh chuyên ngành CNTT",
 "short": "CNTT", "icon": "bi-cpu", "intro": "Một câu giới thiệu.", "book": "tuỳ chọn: giáo trình đi theo"}
```

## Một bài — `units/NN-slug.json`

```json
{"id": "it-03", "order": 3, "kind": "unit", "title": "Computer Applications", "title_vi": "Ứng dụng của máy tính",
 "summary": "1–2 câu tiếng Việt: bài này học gì.",
 "words": [{"w": "barcode", "pos": "n", "ipa": "/ˈbɑːkəʊd/", "vi": "mã vạch",
            "ex": "The scanner reads the barcode on each product.", "ex_vi": "Máy quét đọc mã vạch trên từng sản phẩm."}],
 "focus": {"title": "Câu bị động ở hiện tại", "summary": "Một câu tóm tắt.",
           "sections": [{"heading": "Cách dùng", "body": [ ...khối... ]}],
           "exercises": [ ...bài tập... ]},
 "reading": {"title": "Tiêu đề tiếng Anh", "text": "Đoạn 1.\n\nĐoạn 2.", "questions": [ ...5 câu mcq... ]}}
```

- `id` là `<mã ngành>-NN`, khớp với `order` và hai chữ số đầu của tên file. `kind`: `unit` hoặc `interview`
  (các bài phỏng vấn người làm nghề).
- `words`: 16–20 thuật ngữ của bài (nên 18). `pos`: n, v, adj, adv, prep, conj, phr, idiom. `ipa` nằm giữa hai dấu `/`.
  Câu ví dụ `ex` **phải chứa chính từ đó** (cho phép biến đổi: số nhiều, -ed, -ing) vì bài ôn tập đục lỗ từ này ra.
  Mỗi thuật ngữ chỉ thuộc một bài của ngành (không lặp `w` giữa các bài).
  Tiến độ lưu theo `id bài + từ`, nên đừng đổi `w` của một từ đã phát hành.
- `focus`: trọng tâm ngôn ngữ của bài. `sections` (ít nhất 2) dùng các khối giống bài ngữ pháp TOEIC:
  `p`, `formula`, `list`, `table`, `example`, `tip`, `warn`. `exercises` ít nhất 10 câu, ít nhất 3 dạng trong
  `mcq`, `fill`, `error`, `order` (định dạng xem `toeic/content/README.md`).
- `reading`: bài đọc 200–360 từ, các đoạn cách nhau bằng `\n\n`, kèm đúng 5 câu `mcq` (4 phương án), có thể gắn
  `tag` (`gist`, `detail`, `inference`, `vocabulary`).

Quy ước chung như nội dung TOEIC: giải thích viết bằng tiếng Việt; `answer` là chỉ số từ 0; `explain` không nhắc
tới chữ cái phương án; in đậm bằng `**...**`, in nghiêng bằng `*...*`; tên người, công ty là hư cấu; đáp án trắc
nghiệm phải rải đều các vị trí.
