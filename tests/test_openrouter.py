import json
import os
import sys
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lab19_sql.environment import create_database, reset_task
from lab19_sql.generate import (
    DEFAULT_OPENROUTER_MODEL,
    OPENROUTER_CHAT_COMPLETIONS_URL,
    generate_dataset,
    generate_with_openrouter,
)


class OpenRouterCandidateTests(unittest.TestCase):
    def setUp(self):
        self.db = create_database(":memory:")
        self.task = reset_task(self.db, 1)

    def tearDown(self):
        self.db.close()

    @staticmethod
    def response(content):
        payload = {"choices": [{"message": {"content": content}}]}
        return BytesIO(json.dumps(payload).encode("utf-8"))

    def http_error(self, status, body=b'{"error":{"message":"temporary"}}'):
        return HTTPError(
            OPENROUTER_CHAT_COMPLETIONS_URL,
            status,
            f"HTTP {status}",
            None,
            BytesIO(body),
        )

    @patch("lab19_sql.generate.urlopen")
    def test_request_uses_openrouter_endpoint_auth_and_safe_prompt(self, mock_urlopen):
        mock_urlopen.return_value = self.response(self.task["expected_sql"])

        result = generate_with_openrouter(
            self.task,
            api_key="test-key",
            model="test/model",
            seed=23,
        )

        request = mock_urlopen.call_args.args[0]
        body = json.loads(request.data)
        self.assertEqual(result, self.task["expected_sql"])
        self.assertEqual(request.full_url, OPENROUTER_CHAT_COMPLETIONS_URL)
        self.assertEqual(request.method, "POST")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-key")
        self.assertEqual(request.get_header("Content-type"), "application/json")
        self.assertEqual(body["model"], "test/model")
        self.assertEqual(body["seed"], 23)
        self.assertFalse(body["stream"])
        self.assertEqual(body["max_tokens"], 256)
        prompt = "\n".join(message["content"] for message in body["messages"])
        self.assertIn(self.task["question"], prompt)
        self.assertNotIn(self.task["expected_sql"], prompt)
        self.assertNotIn("expected_result", prompt)

    @patch("lab19_sql.generate.urlopen")
    def test_extracts_string_message_content(self, mock_urlopen):
        mock_urlopen.return_value = self.response("SELECT 1")

        result = generate_with_openrouter(self.task, api_key="test-key")

        self.assertEqual(result, "SELECT 1")

    @patch("lab19_sql.generate.urlopen")
    def test_joins_text_parts_from_content_array(self, mock_urlopen):
        mock_urlopen.return_value = self.response(
            [{"type": "text", "text": "SELECT "}, {"type": "text", "text": "1"}]
        )

        result = generate_with_openrouter(self.task, api_key="test-key")

        self.assertEqual(result, "SELECT \n1")

    @patch("lab19_sql.generate.urlopen")
    def test_removes_sql_markdown_fence(self, mock_urlopen):
        mock_urlopen.return_value = self.response("```sql\nSELECT 1\n```")

        result = generate_with_openrouter(self.task, api_key="test-key")

        self.assertEqual(result, "SELECT 1")

    @patch("lab19_sql.generate.urlopen")
    def test_missing_api_key_fails_before_network_request(self, mock_urlopen):
        with self.assertRaisesRegex(ValueError, "OPENROUTER_API_KEY"):
            generate_with_openrouter(self.task, api_key="")

        mock_urlopen.assert_not_called()

    @patch("lab19_sql.generate.urlopen")
    def test_rejects_response_without_choices(self, mock_urlopen):
        mock_urlopen.return_value = BytesIO(b'{"id":"response"}')

        with self.assertRaisesRegex(RuntimeError, "choices"):
            generate_with_openrouter(self.task, api_key="test-key")

    @patch("lab19_sql.generate.urlopen")
    def test_rejects_empty_choices(self, mock_urlopen):
        mock_urlopen.return_value = BytesIO(b'{"choices":[]}')

        with self.assertRaisesRegex(RuntimeError, "choices"):
            generate_with_openrouter(self.task, api_key="test-key")

    @patch("lab19_sql.generate.urlopen")
    def test_rejects_malformed_json_and_response_shapes(self, mock_urlopen):
        responses = (
            (b"not-json", "JSON"),
            (b'{"choices":"invalid"}', "choices"),
            (b'{"choices":[null]}', "choices"),
            (b'{"choices":[{"message":null}]}', "message"),
        )
        for body, error_message in responses:
            with self.subTest(body=body):
                mock_urlopen.return_value = BytesIO(body)
                with self.assertRaisesRegex(RuntimeError, error_message):
                    generate_with_openrouter(self.task, api_key="test-key")

    @patch("lab19_sql.generate.urlopen")
    def test_rejects_non_text_message_content(self, mock_urlopen):
        mock_urlopen.return_value = self.response({"text": "SELECT 1"})

        with self.assertRaisesRegex(RuntimeError, "text"):
            generate_with_openrouter(self.task, api_key="test-key")

    @patch("lab19_sql.generate.urlopen")
    def test_rejects_empty_message_content(self, mock_urlopen):
        mock_urlopen.return_value = self.response(
            [{"type": "image", "data": "ignored"}]
        )

        with self.assertRaisesRegex(RuntimeError, "SQL"):
            generate_with_openrouter(self.task, api_key="test-key")

    @patch("lab19_sql.generate.urlopen")
    def test_retries_http_503_then_returns_sql(self, mock_urlopen):
        mock_urlopen.side_effect = [
            self.http_error(503),
            self.response("SELECT 1"),
        ]

        with patch("lab19_sql.generate.time.sleep") as mock_sleep, patch(
            "lab19_sql.generate.random.uniform", return_value=0.25
        ), patch("sys.stderr"):
            result = generate_with_openrouter(self.task, api_key="test-key")

        self.assertEqual(result, "SELECT 1")
        self.assertEqual(mock_urlopen.call_count, 2)
        mock_sleep.assert_called_once_with(1.25)

    @patch("lab19_sql.generate.urlopen")
    def test_retries_http_429_then_returns_sql(self, mock_urlopen):
        mock_urlopen.side_effect = [
            self.http_error(429),
            self.response("SELECT 1"),
        ]

        with patch("lab19_sql.generate.time.sleep"), patch(
            "lab19_sql.generate.random.uniform", return_value=0
        ), patch("sys.stderr"):
            result = generate_with_openrouter(self.task, api_key="test-key")

        self.assertEqual(result, "SELECT 1")
        self.assertEqual(mock_urlopen.call_count, 2)

    @patch("lab19_sql.generate.urlopen")
    def test_stops_after_four_transient_http_failures(self, mock_urlopen):
        mock_urlopen.side_effect = [self.http_error(503) for _ in range(4)]

        with patch("lab19_sql.generate.time.sleep") as mock_sleep, patch(
            "lab19_sql.generate.random.uniform", return_value=0
        ), patch("sys.stderr"):
            with self.assertRaisesRegex(RuntimeError, "HTTP 503"):
                generate_with_openrouter(self.task, api_key="test-key")

        self.assertEqual(mock_urlopen.call_count, 4)
        self.assertEqual(mock_sleep.call_count, 3)

    @patch("lab19_sql.generate.urlopen")
    def test_does_not_retry_permanent_http_error(self, mock_urlopen):
        mock_urlopen.side_effect = self.http_error(
            401, b'{"error":{"message":"invalid key"}}'
        )

        with patch("lab19_sql.generate.time.sleep") as mock_sleep:
            with self.assertRaisesRegex(RuntimeError, "HTTP 401"):
                generate_with_openrouter(self.task, api_key="test-key")

        self.assertEqual(mock_urlopen.call_count, 1)
        mock_sleep.assert_not_called()

    def test_dataset_uses_local_env_key_and_records_provider_and_model(self):
        with tempfile.TemporaryDirectory() as directory:
            env_file = Path(directory) / ".env"
            env_file.write_text("OPENROUTER_API_KEY=test-key\n", encoding="utf-8")
            output_dir = Path(directory) / "output"
            with patch.dict(os.environ, {"OPENROUTER_API_KEY": ""}), patch(
                "lab19_sql.generate.PROJECT_ENV_FILE", env_file
            ), patch(
                "lab19_sql.generate.generate_with_openrouter",
                return_value=self.task["expected_sql"],
            ) as mock_generate:
                result = generate_dataset(
                    output_dir=str(output_dir),
                    task_count=1,
                    attempts=1,
                    provider="openrouter",
                )

            with Path(result["pass_path"]).open(encoding="utf-8") as stream:
                row = json.loads(stream.readline())

        self.assertEqual(result["pass"], 1)
        self.assertEqual(row["provider"], "openrouter")
        self.assertEqual(row["model"], DEFAULT_OPENROUTER_MODEL)
        self.assertEqual(row["status"], "PASS")
        self.assertEqual(mock_generate.call_args.args[1], "test-key")


if __name__ == "__main__":
    unittest.main()
