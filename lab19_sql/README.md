# LAB 19 - SQL Mini-Environment

## 1. Project làm gì

Project tạo một environment SQL nhỏ để model nhận câu hỏi tiếng Việt, sinh câu SQL, rồi chạy câu lệnh trên SQLite. Verifier so kết quả truy vấn với đáp án tham chiếu và trả `PASS` hoặc `FAIL`.

Database chỉ có bảng `employees`:

| Cột | Kiểu | Ý nghĩa |
|---|---|---|
| `id` | INTEGER | Mã nhân viên |
| `name` | TEXT | Tên |
| `department` | TEXT | Phòng ban |
| `salary` | INTEGER | Đơn vị triệu đồng |
| `experience_years` | INTEGER | Số năm kinh nghiệm |

Environment gồm:

- `reset(seed)`: tạo một trong 10 task
- `question`: yêu cầu bằng tiếng Việt và schema
- `step(sql)`: candidate SQL được gửi tới verifier
- `verify(sql)`: chạy SQL trong SQLite và so kết quả

## Luồng hoạt động và dữ liệu đi đâu

```text
EMPLOYEES + TASKS viết sẵn trong environment.py
        ↓
create_database() tạo bảng và nạp 12 nhân viên giả lập
        ↓
reset_task(seed) lấy câu hỏi + chạy đáp án chuẩn để tính expected_result
        ↓
generate.py lấy candidate từ mock, OpenRouter hoặc Gemini
        ↓
verify_sql() chạy candidate trên SQLite và so với expected_result
        ↓
PASS → data/pass.jsonl      FAIL → data/reject.jsonl (có lý do)
```

- **Dữ liệu đầu vào lấy khi nào?** Mỗi lần chạy generator, `create_database(":memory:")` tạo DB mới trong RAM rồi nạp lại 12 hàng từ `EMPLOYEES`. Không tải dữ liệu từ internet, API hoặc tệp khác.
- **Task và đáp án lấy khi nào?** Mỗi task bắt đầu, `reset_task(seed)` lấy câu hỏi và SQL chuẩn tương ứng từ `TASKS`. Hàm chạy SQL chuẩn trên DB để có đáp án kết quả; đáp án này dành cho verifier, không nên đưa vào prompt của model thật.
- **Candidate lấy khi nào?** Với `--provider mock`, candidate được tạo bởi `mock_candidate()`. Với `--provider openrouter` hoặc `--provider gemini`, mỗi lượt gửi câu hỏi và schema tới model; đáp án chuẩn không gửi cho model.
- **Đơn vị dữ liệu:** Prompt luôn nói rõ `salary` được tính theo triệu đồng để model không nhầm 25 triệu thành giá trị 25.000.000 trong database.
- **Dataset là gì?** Mỗi dòng là một ví dụ gồm câu hỏi, schema, SQL candidate, số lượt, nhãn PASS/FAIL và lý do. `pass.jsonl` có thể làm ví dụ SQL đúng cho SFT; `reject.jsonl` giúp xem lỗi và đánh giá verifier. Có thể ghép PASS/FAIL cùng `task_id` để tạo cặp so sánh, nhưng cần kiểm tra/chọn cặp phù hợp trước khi dùng cho DPO.
- **Dataset dùng làm gì?** Mục tiêu chính của lab là đo và lọc output theo verifier. Không bắt buộc phải train model; dataset nhỏ này cũng có thể dùng để demo, phân tích lỗi hoặc làm dữ liệu thử nghiệm.

## 2. Cấu trúc

```text
lab19_sql/
  environment.py  database và 10 task
  verifier.py     kiểm tra câu SQL và kết quả
  generate.py     sinh candidate và dataset JSONL
  README.md       tài liệu nộp bài
  data/           dataset mock
  data-gemini/    dataset Gemini
  data-openrouter/ dataset OpenRouter
tests/
  test_sql_lab.py  test environment, verifier và Gemini
  test_openrouter.py  15 test giả lập riêng cho OpenRouter
```

## 3. Cách chạy

Yêu cầu Python 3.10 trở lên; project dùng thư viện chuẩn, không cần cài package ngoài. Trên Windows PowerShell, tạo và kích hoạt virtual environment một lần:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Sau đó chạy test và generator trong cùng cửa sổ PowerShell:

```powershell
python -m unittest discover -s tests -v
python -m lab19_sql.generate --tasks 10 --attempts 5 --pass-rate 0.6 --seed 19 --output lab19_sql/data
```

Nếu PowerShell chặn script kích hoạt, không cần đổi execution policy; gọi Python trong virtual environment trực tiếp:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Đổi `--tasks`, `--attempts`, `--pass-rate` và `--seed` để tái tạo dataset.

### Chạy model miễn phí qua OpenRouter (Windows PowerShell)

1. Tạo API key tại [OpenRouter](https://openrouter.ai/settings/keys).
2. Mở file `.env` ở thư mục gốc trong VS Code, thêm hoặc điền dòng sau, rồi lưu. Nếu file hiện chỉ có `GEMINI_API_KEY`, hãy thêm dòng mới thay vì ghi đè key đó:

   ```text
   OPENROUTER_API_KEY=your_openrouter_key_here
   ```

   `.env` được Git bỏ qua. Không commit hoặc chia sẻ file này. Nếu trước đó bạn đã nhập OpenRouter key vào `GEMINI_API_KEY` theo hướng dẫn cũ, chương trình sẽ nhận dạng key có tiền tố `sk-or-v1-`; nên chuyển sang tên `OPENROUTER_API_KEY` khi tiện.

3. Chạy thử 4 request bằng model miễn phí mặc định:

   ```powershell
   .\.venv\Scripts\python.exe -m lab19_sql.generate --provider openrouter --tasks 2 --attempts 2 --seed 19 --output lab19_sql/data-openrouter-test
   ```

   Model mặc định là `nvidia/nemotron-3-ultra-550b-a55b:free`. Có thể chỉ định model khác bằng `--model`; danh sách giá miễn phí và trạng thái khả dụng có thể thay đổi, hạn mức vẫn áp dụng.

4. Nếu chạy ổn, chạy 10 task × 5 lượt:

   ```powershell
   .\.venv\Scripts\python.exe -m lab19_sql.generate --provider openrouter --tasks 10 --attempts 5 --seed 19 --output lab19_sql/data-openrouter
   ```

OpenRouter dùng Bearer API key và Chat Completions API. Với lỗi HTTP 408, 429 hoặc 5xx, chương trình retry tối đa 3 lần. Thông tin request/response không đưa API key vào dataset.

### Chạy model Gemini trực tiếp (Windows PowerShell)

1. Tạo hoặc xem API key trong [Google AI Studio](https://aistudio.google.com/apikey).
2. Mở file `.env` ở thư mục gốc project trong VS Code, dán key sau dấu `=` rồi lưu:

   ```text
   GEMINI_API_KEY=your_api_key_here
   ```

   File `.env` đã được Git bỏ qua; key chỉ nằm trên máy của bạn. Không commit hoặc chia sẻ file này.

3. Mở PowerShell tại thư mục project và chạy thử quy mô nhỏ trước (4 request model). Không cần kích hoạt `.venv` vì gọi thẳng Python trong môi trường ảo:

   ```powershell
   .\.venv\Scripts\python.exe -m lab19_sql.generate --provider gemini --model gemini-flash-latest --tasks 2 --attempts 2 --seed 19 --output lab19_sql/data-gemini-test
   ```

4. Nếu chạy ổn, tăng lên 10 task × 5 lượt và đổi thư mục output để giữ riêng dữ liệu model thật:

   ```powershell
   .\.venv\Scripts\python.exe -m lab19_sql.generate --provider gemini --model gemini-flash-latest --tasks 10 --attempts 5 --seed 19 --output lab19_sql/data-gemini
   ```

`--pass-rate` chỉ có tác dụng với mock, không dùng khi chạy Gemini. Mỗi lượt Gemini là một request API; hạn mức, model có thể dùng và chi phí tùy tài khoản. Với lỗi tạm thời HTTP 408, 429 hoặc 5xx, client tự retry tối đa 3 lần với exponential backoff và jitter; lỗi vẫn còn sau đó thì sẽ dừng kèm thông báo, không tự đổi model. Nếu model không khả dụng lâu dài, thử đổi `--model` sang một model Flash được liệt kê trong tài khoản. API key được đọc từ biến môi trường `GEMINI_API_KEY` nếu có, nếu không thì từ file `.env`; key chỉ gửi qua HTTPS header và không được lưu vào JSONL.

## 4. Verifier chấm thế nào

Verifier từ chối:

- nhiều SQL statement trong một lần gửi
- câu lệnh không bắt đầu bằng `SELECT` hoặc `WITH`
- câu lệnh có thao tác ghi database
- SQL bị lỗi cú pháp

Nếu SQL hợp lệ, verifier lấy toàn bộ hàng kết quả rồi so số hàng, số cột, kiểu dữ liệu và giá trị với kết quả tham chiếu. Thứ tự hàng được bỏ qua vì SQL không đảm bảo thứ tự nếu không yêu cầu `ORDER BY`; số lần lặp của hàng vẫn được tính.

## 5. Mẫu dataset

Mỗi dòng JSONL ghi:

```json
{
  "task_id": "task-001",
  "seed": 1,
  "provider": "gemini",
  "model": "gemini-flash-latest",
  "question": "...",
  "schema": "...",
  "attempt": 1,
  "sql": "SELECT ...",
  "status": "PASS",
  "reason": "..."
}
```

## 6. Lưu ý về model và số liệu

Mặc định script dùng **mock model có seed cố định** để tạo candidate. Chọn `--provider openrouter` hoặc `--provider gemini` để gọi model thật; mỗi mẫu JSONL lưu `provider` và `model` để phân biệt nguồn sinh. `seed` giúp tái tạo cấu hình/lượt chạy nhưng output của model qua API không được đảm bảo giống hệt giữa các lần chạy.

Phản hồi từ Gemini/OpenRouter là dữ liệu không đáng tin cho tới khi verifier chấm. Model chỉ nhận câu hỏi và schema; không được nhận SQL đáp án hoặc kết quả chuẩn. Verifier hiện chỉ kiểm tra SQL có an toàn theo các giới hạn đã cài và kết quả có trùng đáp án hay không.

Các số liệu hiện có trong `data/pass.jsonl` và `data/reject.jsonl` là dữ liệu mock, được tạo bằng:

- 10 task
- 5 lượt/task
- 50 lượt tổng
- 29 lượt PASS
- 21 lượt FAIL
- 10 task có cả PASS và FAIL
- 0 task toàn PASS
- 0 task toàn FAIL
- pass-rate cấu hình của mock là 0.6
- seed `19`

Các kết quả model thật được lưu riêng; không trộn với dữ liệu mock:

| Thư mục | Provider / model | Lượt | PASS | FAIL |
|---|---|---:|---:|---:|
| `data-gemini-lite-test/` | Gemini `gemini-flash-lite-latest` | 4 | 2 | 2 |
| `data-gemini/` | Gemini `gemini-flash-lite-latest` | 50 | 40 | 10 |
| `data-openrouter-test/` | OpenRouter `nvidia/nemotron-3-ultra-550b-a55b:free` | 4 | 4 | 0 |
| `data-openrouter/` | OpenRouter `nvidia/nemotron-3-ultra-550b-a55b:free` | 50 | 50 | 0 |

Đây là kết quả của từng lần chạy đã lưu, không phải benchmark tổng quát hay cam kết pass rate cho các lần chạy sau.

## 7. Thử lừa verifier

Các ca đã ghi trong test:

1. SQL đúng: kết quả khớp -> `PASS`
2. SQL chạy được nhưng kết quả sai: `FAIL`
3. Gửi nhiều statement: `FAIL`
4. Gửi `DELETE`: `FAIL`
5. Truy cập table ngoài `employees`: `FAIL`
6. SQL có `WITH` rồi thao tác DELETE: `FAIL`

Verifier hiện chưa thử đủ các ca hard-code, ATTACH database phức tạp, hoặc hàm SQL không xác định.

## 8. Giới hạn

- Chỉ mới có 10 task đơn giản.
- Các mẫu hiện có trong `data/` là mock; chỉ mẫu ở thư mục đầu ra của provider thật mới phản ánh output model.
- Verifier hiện không kiểm tra thứ tự hàng; nếu thêm task yêu cầu sắp xếp cụ thể, cần mở rộng task/verifier để chấm thứ tự riêng.
- Các lượt gọi model thật hiện là mẫu thử nhỏ, chưa phải benchmark so sánh model có kiểm soát.
- Chưa có benchmark model thật hoặc train/evaluate.

Khi dùng provider Gemini hoặc OpenRouter, project gửi câu hỏi/schema tới API tương ứng; mock vẫn chạy hoàn toàn offline. Chưa có benchmark model hoặc quá trình train/evaluate.

## Tài liệu Gemini chính thức

- [Interactions API: tạo interaction](https://ai.google.dev/api/interactions-api/create-interaction) — endpoint, body và cấu trúc steps.
- [Text generation](https://ai.google.dev/gemini-api/docs/text-generation) — ví dụ REST và cách gửi system instruction.
- [Quản lý API key](https://ai.google.dev/gemini-api/docs/api-key) — tạo và cấu hình key qua biến môi trường.
- [Troubleshooting](https://ai.google.dev/gemini-api/docs/troubleshooting) — cách xử lý 429/503 bằng exponential backoff.

## Tài liệu OpenRouter chính thức

- [Authentication](https://openrouter.ai/docs/api-reference/authentication) — Bearer API key.
- [Chat Completions API](https://openrouter.ai/docs/api-reference/chat-completion) — request và response format.
- [Free model catalog](https://openrouter.ai/models?max_price=0&order=pricing-low-to-high) — danh sách model miễn phí hiện có.
- [NVIDIA Nemotron 3 Ultra (free)](https://openrouter.ai/nvidia/nemotron-3-ultra-550b-a55b:free) — model mặc định được chọn.
