import sqlite3
import re


# SQLite authorizer dùng các mã này để báo câu truy vấn đang sửa cấu trúc/dữ liệu.
# Lấy mã theo tên để tương thích với phiên bản SQLite khác nhau.
FORBIDDEN_MUTATIONS = {
    getattr(sqlite3, name)
    for name in (
        "SQLITE_INSERT",
        "SQLITE_UPDATE",
        "SQLITE_DELETE",
        "SQLITE_DROP_INDEX",
        "SQLITE_DROP_TABLE",
        "SQLITE_DROP_TEMP_INDEX",
        "SQLITE_DROP_TEMP_TABLE",
        "SQLITE_DROP_TEMP_TRIGGER",
        "SQLITE_DROP_TEMP_VIEW",
        "SQLITE_DROP_TRIGGER",
        "SQLITE_DROP_VIEW",
        "SQLITE_ALTER_TABLE",
        "SQLITE_CREATE_INDEX",
        "SQLITE_CREATE_TABLE",
        "SQLITE_CREATE_TEMP_INDEX",
        "SQLITE_CREATE_TEMP_TABLE",
        "SQLITE_CREATE_TEMP_TRIGGER",
        "SQLITE_CREATE_TEMP_VIEW",
        "SQLITE_CREATE_TRIGGER",
        "SQLITE_CREATE_VIEW",
    )
    if hasattr(sqlite3, name)
}

ALLOWED_TABLES = {"employees"}
FORBIDDEN_FUNCTIONS = {
    "load_extension",
    "readfile",
    "writefile",
}


def has_multiple_statements(sql: str) -> bool:
    quote = None
    line_comment = False
    block_comment = False
    i = 0
    while i < len(sql):
        char = sql[i]
        nxt = sql[i + 1] if i + 1 < len(sql) else ""

        if line_comment:
            if char in "\r\n":
                line_comment = False
            i += 1
            continue
        if block_comment:
            if char == "*" and nxt == "/":
                block_comment = False
                i += 2
            else:
                i += 1
            continue
        if quote:
            if char == quote:
                if nxt == quote:
                    i += 2
                    continue
                quote = None
            elif char == "]" and quote == "[":
                quote = None
            i += 1
            continue
        if char == "-" and nxt == "-":
            line_comment = True
            i += 2
            continue
        if char == "/" and nxt == "*":
            block_comment = True
            i += 2
            continue
        if char in ("'", '"', "`"):
            quote = char
            i += 1
            continue
        if char == "[":
            quote = "["
            i += 1
            continue
        if char == ";":
            suffix = sql[i + 1:].strip()
            if suffix and not suffix.startswith("--") and not suffix.startswith("/*"):
                return True
        i += 1
    return False


def verify_sql(db: sqlite3.Connection, task: dict, sql: str) -> dict:
    if not isinstance(sql, str):
        return {
            "status": "FAIL",
            "reason": "Từ chối: SQL candidate phải là chuỗi text.",
        }

    # Bỏ khoảng trắng thừa ở đầu/cuối trước khi kiểm tra và chạy SQL.
    cleaned = sql.strip()
    if not cleaned:
        return {
            "status": "FAIL",
            "reason": "Từ chối: câu lệnh SQL đang trống.",
        }

    # Một lần chấm chỉ nhận một câu lệnh, tránh nối thêm lệnh khác phía sau.
    if has_multiple_statements(cleaned):
        return {
            "status": "FAIL",
            "reason": "Từ chối: chỉ được gửi một SQL statement.",
        }

    # Chỉ cho phép truy vấn đọc: SELECT hoặc WITH (CTE bắt đầu bằng WITH).
    if not re.match(r"(?is)^\s*(SELECT|WITH)\b", cleaned):
        return {
            "status": "FAIL",
            "reason": "Từ chối: câu lệnh phải là SELECT.",
        }

    # Ghi lại thao tác bị chặn để trả lý do cụ thể sau khi SQLite kiểm tra.
    forbidden = []
    forbidden_reason = []

    def authorizer(action, arg1, arg2, database, source):
        # SQLite gọi hàm này cho từng thao tác trong câu SQL trước khi thực thi.
        if action in FORBIDDEN_MUTATIONS:
            forbidden.append(action)
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_READ:
            table_name = str(arg1).lower() if arg1 else ""
            if table_name not in ALLOWED_TABLES:
                forbidden_reason.append(
                    f"Truy cập table không được phép: {arg1 or 'unknown'}"
                )
                return sqlite3.SQLITE_DENY
        if action == getattr(sqlite3, "SQLITE_ATTACH", -1):
            forbidden_reason.append("Không được phép ATTACH database.")
            return sqlite3.SQLITE_DENY
        if action == getattr(sqlite3, "SQLITE_DETACH", -1):
            forbidden_reason.append("Không được phép DETACH database.")
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_FUNCTION:
            function_name = str(arg2).lower() if arg2 else ""
            if function_name in FORBIDDEN_FUNCTIONS:
                forbidden_reason.append(
                    f"Không được phép dùng hàm SQL: {arg2}"
                )
                return sqlite3.SQLITE_DENY
        # PRAGMA có thể thay đổi cấu hình hoặc tiết lộ thông tin nội bộ SQLite.
        if action == sqlite3.SQLITE_PRAGMA:
            return sqlite3.SQLITE_DENY
        # Các thao tác còn lại được phép; truy vấn bảng không tồn tại vẫn sẽ lỗi.
        return sqlite3.SQLITE_OK

    # Cài bộ lọc tạm thời trong lúc chạy SQL.
    db.set_authorizer(authorizer)
    try:
        try:
            # execute chỉ chạy một statement; fetchall lấy toàn bộ kết quả để so sánh.
            cursor = db.execute(cleaned)
            actual = cursor.fetchall()
        except sqlite3.Error as exc:
            if forbidden_reason:
                return {
                    "status": "FAIL",
                    "reason": f"Từ chối: {forbidden_reason[0]}",
                }
            if forbidden:
                return {
                    "status": "FAIL",
                    "reason": "Từ chối: câu lệnh không được phép làm thay đổi database.",
                }
            return {
                "status": "FAIL",
                "reason": f"Câu SQL không hợp lệ: {exc}",
            }
    finally:
        # Luôn gỡ bộ lọc, kể cả khi SQL lỗi, để không ảnh hưởng lần chấm sau.
        db.set_authorizer(None)

    # Trả về lỗi riêng nếu authorizer đã từ chối thao tác sửa database.
    if forbidden:
        return {
            "status": "FAIL",
            "reason": "Từ chối: câu lệnh không được phép làm thay đổi database.",
        }
    if forbidden_reason:
        return {
            "status": "FAIL",
            "reason": f"Từ chối: {forbidden_reason[0]}",
        }

    # SQL không đảm bảo thứ tự hàng nếu không có ORDER BY; so tập hàng sau
    # khi chuẩn hóa để không đánh FAIL chỉ vì thứ tự trả về khác đáp án.
    actual_rows = sorted(
        tuple((type(value).__name__, repr(value)) for value in row)
        for row in actual
    )
    expected_rows = sorted(
        tuple((type(value).__name__, repr(value)) for value in row)
        for row in task["expected_result"]
    )
    if actual_rows == expected_rows:
        return {
            "status": "PASS",
            "reason": "Kết quả truy vấn khớp hoàn toàn với đáp án.",
        }

    # SQL chạy được nhưng trả dữ liệu khác đáp án thì vẫn là FAIL.
    return {
        "status": "FAIL",
        "reason": "Kết quả truy vấn không khớp đáp án.",
    }
