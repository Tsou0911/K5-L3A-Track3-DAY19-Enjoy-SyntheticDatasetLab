# Team

LAB 19 · Dataset từ environment của bạn. Nhóm 1–3 người · 105 phút trong buổi · nộp 12:45–13:00.

Hai phần: **environment** (task + verifier) và **dataset** (sinh → chấm → lọc). Nộp ba thứ: code, dataset, README một trang. Cách chấm: [RUBRIC.md](RUBRIC.md).

## Thông tin nhóm

- Tên nhóm: `LeHuuToan`
- Lớp: `L3A`
- Nơi nộp: [GitHub repository](https://github.com/Tsou0911/K5-L3A-Track3-DAY19-Enjoy-SyntheticDatasetLab)
- Task nhóm chọn: SQL Mini-Environment — sinh và kiểm chứng SQL truy vấn bảng nhân viên.

## Thành viên

Họ tên đầy đủ và MSSV của mọi thành viên. Nhóm một người chỉ điền dòng 1; nhóm hai người để trống dòng 3.

Vai do nhóm tự chia theo hai phần của lab:

- **Environment:** task, `reset` / action / `step`, chỗ model làm việc.
- **Verifier:** code trả PASS hoặc FAIL kèm lý do, và một ca đã thử lừa verifier (kết quả, và cách vá nếu lách được).
- **Dataset và README:** số lượt sinh, số giữ, vài mẫu bị loại kèm lý do, giới hạn còn thiếu.

| STT | Họ và tên | MSSV | Vai |
| --: | --------- | ---- | --- |
|   1 | Lê Hữu Toàn | 2A202603660 | Environment, verifier, dataset và README |
|   2 |           |      |     |
|   3 |           |      |     |

## Cá nhân

Mỗi thành viên tự viết một mục bên dưới (chép mẫu, đổi tiêu đề thành họ tên không dấu và MSSV, ví dụ `## NguyenVanAn-20241234`).

## LeHuuToan-2A202603660

### Phần việc phụ trách

Phụ trách cả hai phần: environment/verifier trong `lab19_sql/environment.py` và `lab19_sql/verifier.py`; sinh, chấm, lọc dataset trong `lab19_sql/generate.py`; kiểm thử trong `tests/test_sql_lab.py` và `tests/test_openrouter.py`.

### Đóng góp cụ thể

Environment có 10 task SQL tiếng Việt trên bảng nhân viên giả lập. Verifier so kết quả truy vấn với đáp án tham chiếu, từ chối nhiều statement, thao tác ghi, truy cập table ngoài và input SQL không hợp lệ. Đã thử truy cập `sqlite_master` và CTE có thao tác DELETE; cả hai bị từ chối.

Dataset mock gồm 50 lượt (10 task × 5 lượt): 29 PASS được giữ trong `lab19_sql/data/pass.jsonl`, 21 FAIL bị loại vào `lab19_sql/data/reject.jsonl`, có kèm lý do. Với model thật, dataset Gemini có 40 PASS/10 FAIL trên 50 lượt; OpenRouter có 50 PASS/0 FAIL trên 50 lượt. Kết quả được lưu riêng theo provider trong `lab19_sql/`. Có sử dụng AI coding assistant (Copilot SDK) để hỗ trợ triển khai và kiểm thử.

### Bằng chứng

Chạy `python -m unittest discover -s tests -v` để chạy 30 test, trong đó có 15 test giả lập riêng cho OpenRouter. Tái tạo dataset mock bằng `python -m lab19_sql.generate --tasks 10 --attempts 5 --pass-rate 0.6 --seed 19 --output lab19_sql/data`. Các lượt OpenRouter đã chạy với model `nvidia/nemotron-3-ultra-550b-a55b:free`; cần tự cung cấp `OPENROUTER_API_KEY` trong file `.env` để chạy lại. Kết quả model có thể thay đổi giữa các lần gọi.
