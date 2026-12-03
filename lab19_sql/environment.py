import sqlite3
from pathlib import Path


# Dữ liệu nhân viên giả lập, không lấy từ API hay file bên ngoài.
# Mỗi tuple đi theo thứ tự: name, department, salary (triệu), số năm kinh nghiệm.
EMPLOYEES = [
    ("An", "Sale", 18, 2),
    ("Binh", "Engineering", 35, 8),
    ("Chi", "Sale", 22, 4),
    ("Dung", "HR", 16, 3),
    ("Hau", "Engineering", 28, 5),
    ("Lan", "Sale", 27, 7),
    ("Mai", "HR", 20, 6),
    ("Nam", "Engineering", 42, 10),
    ("Oanh", "Finance", 24, 5),
    ("Phuc", "Finance", 19, 3),
    ("Quang", "Engineering", 31, 6),
    ("Thu", "Sale", 25, 5),
]


# Mỗi task gồm một câu hỏi tự nhiên và SQL đáp án dùng làm nhãn chuẩn.
# Task seed 1 tương ứng phần tử đầu tiên, seed 2 tương ứng phần tử thứ hai, ...
TASKS = [
    (
        "Liệt kê name của nhân viên thuộc phòng Sale.",
        "SELECT name FROM employees WHERE department = 'Sale' ORDER BY name",
    ),
    (
        "Liệt kê name và salary của nhân viên lương trên 25 triệu.",
        "SELECT name, salary FROM employees WHERE salary > 25 ORDER BY salary DESC, name",
    ),
    (
        "Có bao nhiêu nhân viên thuộc phòng Engineering?",
        "SELECT COUNT(*) FROM employees WHERE department = 'Engineering'",
    ),
    (
        "Liệt kê name của nhân viên có ít nhất 5 năm kinh nghiệm.",
        "SELECT name FROM employees WHERE experience_years >= 5 ORDER BY name",
    ),
    (
        "Liệt kê name và salary của nhân viên lương cao nhất.",
        "SELECT name, salary FROM employees "
        "WHERE salary = (SELECT MAX(salary) FROM employees)",
    ),
    (
        "Tính lương trung bình theo từng department.",
        "SELECT department, AVG(salary) FROM employees "
        "GROUP BY department ORDER BY department",
    ),
    (
        "Liệt kê các department có ít nhất 3 nhân viên.",
        "SELECT department FROM employees "
        "GROUP BY department HAVING COUNT(*) >= 3 "
        "ORDER BY department",
    ),
    (
        "Liệt kê name và experience_years của nhân viên có trên 4 năm kinh nghiệm.",
        "SELECT name, experience_years FROM employees "
        "WHERE experience_years > 4 ORDER BY experience_years DESC, name",
    ),
    (
        "Liệt kê name của nhân viên phòng Finance.",
        "SELECT name FROM employees WHERE department = 'Finance' ORDER BY name",
    ),
    (
        "Tính tổng salary của phòng Engineering.",
        "SELECT SUM(salary) FROM employees WHERE department = 'Engineering'",
    ),
]


# Schema được đưa cho model biết cấu trúc bảng; SQLite tự tạo bảng ở bên dưới.
SCHEMA = (
    "employees(id INTEGER, name TEXT, department TEXT, "
    "salary INTEGER, experience_years INTEGER)"
)


def create_database(path: str = ":memory:") -> sqlite3.Connection:
    # Tạo thư mục cha nếu người gọi muốn lưu DB thành file.
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)

    # Mặc định dùng DB trong RAM nên mỗi lần gọi sẽ có DB mới, sạch.
    db = sqlite3.connect(path)
    # Tạo bảng theo schema của bài toán.
    db.execute(
        "CREATE TABLE employees ("
        "id INTEGER PRIMARY KEY, "
        "name TEXT NOT NULL, "
        "department TEXT NOT NULL, "
        "salary INTEGER NOT NULL, "
        "experience_years INTEGER NOT NULL)"
    )
    # Nạp bộ dữ liệu giả lập vào bảng bằng tham số an toàn, không ghép chuỗi SQL.
    db.executemany(
        "INSERT INTO employees "
        "(name, department, salary, experience_years) "
        "VALUES (?, ?, ?, ?)",
        EMPLOYEES,
    )
    db.commit()
    return db


def reset_task(db: sqlite3.Connection, seed: int) -> dict:
    # Seed là số thứ tự task; báo lỗi rõ ràng nếu vượt ngoài danh sách.
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError(f"seed must be an integer between 1 and {len(TASKS)}")
    if seed < 1 or seed > len(TASKS):
        raise ValueError(f"seed must be between 1 and {len(TASKS)}")

    # Tìm câu hỏi và đáp án chuẩn, rồi tự chạy đáp án trên chính DB để lấy kết quả.
    question, expected_sql = TASKS[seed - 1]
    expected_result = db.execute(expected_sql).fetchall()
    # Trả cả câu hỏi cho model lẫn đáp án nội bộ để verifier dùng.
    # expected_sql/expected_result là dữ liệu chấm, không nên gửi cho model thật.
    return {
        "id": f"task-{seed:03d}",
        "seed": seed,
        "question": f"{question}\nBảng employees gồm các cột: "
                    "id, name, department, salary, experience_years. "
                    "Cột salary được tính theo đơn vị triệu đồng.",
        "schema": SCHEMA,
        "expected_sql": expected_sql,
        "expected_result": expected_result,
    }
