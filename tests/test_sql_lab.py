import sqlite3
import unittest
from io import BytesIO
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch
from urllib.error import HTTPError


# Thêm thư mục gốc để unittest tìm thấy package lab19_sql khi chạy trong repo.
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Các hàm thật được dùng trong test; không mock database hoặc verifier.
from lab19_sql.environment import create_database, reset_task
from lab19_sql.verifier import verify_sql
from lab19_sql.generate import generate_dataset, generate_with_gemini


class SqlEnvironmentTests(unittest.TestCase):
    def setUp(self):
        # Mỗi test có DB riêng trong RAM, tránh dữ liệu test ảnh hưởng lẫn nhau.
        self.db = create_database(":memory:")

    def tearDown(self):
        # Đóng kết nối sau mỗi test để giải phóng DB trong RAM.
        self.db.close()

    def test_reset_returns_expected_task_and_database(self):
        # Seed 1 phải trả đúng task đầu và schema có các trường cần thiết.
        task = reset_task(self.db, 1)

        self.assertEqual(task["id"], "task-001")
        self.assertIn("employees", task["question"])
        self.assertIn("name", task["schema"])

    def test_salary_unit_is_clear_in_model_question(self):
        task = reset_task(self.db, 2)

        self.assertIn("triệu đồng", task["question"])

    def test_database_contains_seed_data(self):
        # Kiểm tra database thực sự được nạp đủ 12 nhân viên.
        row = self.db.execute(
            "SELECT COUNT(*) FROM employees"
        ).fetchone()[0]

        self.assertEqual(row, 12)


class SqlVerifierTests(unittest.TestCase):
    def setUp(self):
        # Dùng DB và task thật để test quyết định PASS/FAIL đầu cuối.
        self.db = create_database(":memory:")
        self.task = reset_task(self.db, 1)

    def tearDown(self):
        # Mỗi test tự dọn kết nối sau khi hoàn tất.
        self.db.close()

    def test_correct_sql_passes(self):
        # Câu SQL đúng phải trả đúng danh sách tên nhân viên Sale.
        result = verify_sql(
            self.db,
            self.task,
            "SELECT name FROM employees "
            "WHERE department = 'Sale' ORDER BY name",
        )

        self.assertEqual(result["status"], "PASS")

    def test_wrong_result_fails(self):
        # SQL hợp lệ nhưng truy vấn nhầm phòng ban vẫn phải bị đánh FAIL.
        result = verify_sql(
            self.db,
            self.task,
            "SELECT name FROM employees "
            "WHERE department = 'Engineering' ORDER BY name",
        )

        self.assertEqual(result["status"], "FAIL")
        self.assertIn("kết quả", result["reason"].lower())

    def test_same_rows_in_different_order_pass(self):
        task = reset_task(self.db, 8)
        result = verify_sql(
            self.db,
            task,
            "SELECT name, experience_years FROM employees "
            "WHERE experience_years > 4",
        )

        self.assertEqual(result["status"], "PASS")

    def test_multiple_statements_are_rejected(self):
        # Không cho ghép truy vấn đọc với lệnh DROP phía sau.
        result = verify_sql(
            self.db,
            self.task,
            "SELECT name FROM employees; DROP TABLE employees;",
        )

        self.assertEqual(result["status"], "FAIL")
        self.assertIn("statement", result["reason"].lower())

    def test_mutating_sql_is_rejected(self):
        # Không cho model xóa dữ liệu trong database.
        result = verify_sql(
            self.db,
            self.task,
            "DELETE FROM employees",
        )

        self.assertEqual(result["status"], "FAIL")
        self.assertIn("select", result["reason"].lower())


class DatasetGeneratorTests(unittest.TestCase):
    def test_generator_writes_reproducible_pass_and_reject_files(self):
        # Thư mục tạm giữ file test để không ghi đè dataset trong project.
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            # Cấu hình nhỏ, cố định để test có kết quả lặp lại được.
            result = generate_dataset(
                output_dir=directory,
                task_count=10,
                attempts=5,
                pass_rate=0.6,
                seed=19,
            )

            self.assertEqual(result["tasks"], 10)
            self.assertEqual(result["attempts"], 50)
            self.assertEqual(
                result["pass"] + result["reject"],
                50,
            )

            # Generator phải xuất đủ hai file, kể cả khi số lượng một loại là 0.
            pass_file = Path(directory) / "pass.jsonl"
            reject_file = Path(directory) / "reject.jsonl"
            self.assertTrue(pass_file.exists())
            self.assertTrue(reject_file.exists())


class GeminiCandidateTests(unittest.TestCase):
    def setUp(self):
        self.db = create_database(":memory:")
        self.task = reset_task(self.db, 1)

    def tearDown(self):
        self.db.close()

    @patch("lab19_sql.generate.urlopen")
    def test_sends_task_without_answer_and_extracts_gemini_sql(self, mock_urlopen):
        response = {
            "status": "completed",
            "steps": [
                {
                    "type": "model_output",
                    "content": [
                        {
                            "type": "text",
                            "text": "SELECT name FROM employees WHERE department = 'Sale' ORDER BY name",
                        }
                    ],
                }
            ],
        }
        mock_urlopen.return_value = BytesIO(
            json.dumps(response).encode("utf-8")
        )

        sql = generate_with_gemini(
            self.task,
            api_key="test-key",
            model="gemini-flash-latest",
        )

        request = mock_urlopen.call_args.args[0]
        request_body = json.loads(request.data)
        self.assertEqual(sql, self.task["expected_sql"])
        self.assertEqual(request.get_header("X-goog-api-key"), "test-key")
        self.assertEqual(request_body["model"], "gemini-flash-latest")
        self.assertNotIn(self.task["expected_sql"], request_body["input"])
        self.assertNotIn("expected_result", request_body["input"])

    def test_missing_api_key_fails_before_network_request(self):
        with self.assertRaisesRegex(ValueError, "GEMINI_API_KEY"):
            generate_with_gemini(self.task, api_key="", model="gemini-flash-latest")

    @patch("lab19_sql.generate.urlopen")
    def test_malformed_gemini_response_is_reported(self, mock_urlopen):
        mock_urlopen.return_value = BytesIO(
            json.dumps({"status": "completed", "steps": "not-a-list"}).encode("utf-8")
        )

        with self.assertRaisesRegex(RuntimeError, "steps"):
            generate_with_gemini(
                self.task,
                api_key="test-key",
                model="gemini-flash-latest",
            )

    @patch("lab19_sql.generate.time.sleep")
    @patch("lab19_sql.generate.random.uniform", return_value=0.25)
    @patch("lab19_sql.generate.urlopen")
    def test_retries_temporary_503_then_returns_model_output(
        self, mock_urlopen, _mock_jitter, mock_sleep
    ):
        error = HTTPError(
            "https://generativelanguage.googleapis.com/v1beta/interactions",
            503,
            "service unavailable",
            None,
            BytesIO(b'{"error":{"message":"temporary overload"}}'),
        )
        response = {
            "status": "completed",
            "steps": [
                {
                    "type": "model_output",
                    "content": [{"type": "text", "text": self.task["expected_sql"]}],
                }
            ],
        }
        mock_urlopen.side_effect = [
            error,
            BytesIO(json.dumps(response).encode("utf-8")),
        ]

        with patch("sys.stderr"):
            sql = generate_with_gemini(
                self.task,
                api_key="test-key",
                model="gemini-flash-latest",
            )

        self.assertEqual(sql, self.task["expected_sql"])
        self.assertEqual(mock_urlopen.call_count, 2)
        mock_sleep.assert_called_once_with(1.25)

    @patch("lab19_sql.generate.time.sleep")
    @patch("lab19_sql.generate.random.uniform", return_value=0)
    @patch("lab19_sql.generate.urlopen")
    def test_stops_after_bounded_retries_when_service_stays_unavailable(
        self, mock_urlopen, _mock_jitter, mock_sleep
    ):
        mock_urlopen.side_effect = [
            HTTPError(
                "https://generativelanguage.googleapis.com/v1beta/interactions",
                503,
                "service unavailable",
                None,
                BytesIO(b'{"error":{"message":"still overloaded"}}'),
            )
            for _ in range(4)
        ]

        with patch("sys.stderr"):
            with self.assertRaisesRegex(RuntimeError, "HTTP 503"):
                generate_with_gemini(
                    self.task,
                    api_key="test-key",
                    model="gemini-flash-latest",
                )

        self.assertEqual(mock_urlopen.call_count, 4)
        self.assertEqual(mock_sleep.call_count, 3)

    @patch("lab19_sql.generate.generate_with_gemini")
    def test_dataset_generator_records_model_and_provider(self, mock_gemini):
        import tempfile

        mock_gemini.return_value = self.task["expected_sql"]
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
                result = generate_dataset(
                    output_dir=directory,
                    task_count=1,
                    attempts=1,
                    provider="gemini",
                    model="gemini-flash-latest",
                )

            with open(result["pass_path"], encoding="utf-8") as stream:
                row = json.loads(stream.readline())

        self.assertEqual(row["provider"], "gemini")
        self.assertEqual(row["model"], "gemini-flash-latest")
        self.assertEqual(row["status"], "PASS")
        mock_gemini.assert_called_once()


if __name__ == "__main__":
    # Cho phép chạy file test trực tiếp ngoài lệnh unittest discover.
    unittest.main()
