import argparse
import json
import os
import random
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .environment import TASKS, create_database, reset_task
from .verifier import verify_sql


# Endpoint and request format follow the official Interactions API reference:
# https://ai.google.dev/api/interactions-api/create-interaction
GEMINI_INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
OPENROUTER_CHAT_COMPLETIONS_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_GEMINI_MODEL = "gemini-flash-latest"
DEFAULT_OPENROUTER_MODEL = "nvidia/nemotron-3-ultra-550b-a55b:free"
PROJECT_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


def get_api_key(env_name: str) -> str:
    api_key = os.environ.get(env_name, "").strip()
    if api_key:
        return api_key

    if not PROJECT_ENV_FILE.exists():
        return ""

    for line in PROJECT_ENV_FILE.read_text(encoding="utf-8").splitlines():
        key_name, separator, value = line.partition("=")
        if not separator or key_name.strip() != env_name:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if value.strip():
            return value.strip()
    return ""


def get_gemini_api_key() -> str:
    return get_api_key("GEMINI_API_KEY")


def get_openrouter_api_key() -> str:
    api_key = get_api_key("OPENROUTER_API_KEY")
    if api_key:
        return api_key

    # Earlier setup instructions called this GEMINI_API_KEY; recognize only
    # OpenRouter's documented key prefix to avoid sending Google keys to OpenRouter.
    previous_key = get_api_key("GEMINI_API_KEY")
    return previous_key if previous_key.startswith("sk-or-v1-") else ""


# Mock model để thử pipeline offline; chọn provider thật để gọi API.
def mock_candidate(task: dict, rng: random.Random) -> str:
    # Candidate sai luôn có kết quả không trùng bất kỳ task hiện tại.
    # Giữ --pass-rate=0 thực sự bằng 0 PASS thay vì phụ thuộc may rủi SQL sai.
    del task
    candidates = [
        "SELECT name FROM employees WHERE department = '__NO_MATCH__'",
        "SELECT name FROM employees LIMIT 1",
        "SELECT name, salary FROM employees",
        "SELECT COUNT(*) FROM employees WHERE department = 'Finance'",
    ]
    return rng.choice(candidates)


def generate_with_gemini(
    task: dict,
    api_key: str,
    model: str = DEFAULT_GEMINI_MODEL,
    seed: int | None = None,
    timeout: int = 60,
) -> str:
    """Gửi một task tới Gemini và trả về phần text chứa câu SQL."""
    if not api_key:
        raise ValueError("Thiếu API key. Hãy đặt biến môi trường GEMINI_API_KEY.")

    # Chỉ gửi câu hỏi và schema; không gửi SQL đáp án hay expected_result.
    request_body = {
        "model": model,
        "system_instruction": (
            "Bạn là trợ lý tạo SQL cho SQLite. Chỉ trả về một câu SELECT "
            "hoặc WITH ... SELECT, không dùng markdown, không giải thích, "
            "không sửa dữ liệu."
        ),
        "input": f"Câu hỏi:\n{task['question']}\n\nSchema:\n{task['schema']}",
        "generation_config": {"max_output_tokens": 256},
    }
    if seed is not None:
        request_body["generation_config"]["seed"] = seed

    # Key gửi trong header, không nằm trong URL hoặc nội dung prompt.
    request = Request(
        GEMINI_INTERACTIONS_URL,
        data=json.dumps(request_body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-Goog-Api-Key": api_key,
        },
        method="POST",
    )

    # Google khuyến nghị exponential backoff cho lỗi tạm thời như 429 và 5xx.
    # Tổng cộng tối đa 4 request, tránh vòng lặp vô hạn khi dịch vụ đang lỗi.
    max_retries = 3
    response_data = None
    for retry_index in range(max_retries + 1):
        try:
            with urlopen(request, timeout=timeout) as response:
                response_data = json.loads(response.read().decode("utf-8"))
            break
        except HTTPError as exc:
            details = exc.read().decode("utf-8", errors="replace")
            is_transient = exc.code in (408, 429) or 500 <= exc.code < 600
            if not is_transient or retry_index == max_retries:
                raise RuntimeError(
                    f"Gemini API trả HTTP {exc.code}: {details[:1000]}"
                ) from exc
            error_message = f"HTTP {exc.code}"
        except URLError as exc:
            if retry_index == max_retries:
                raise RuntimeError(
                    f"Không kết nối được Gemini API sau {max_retries + 1} lần: "
                    f"{exc.reason}"
                ) from exc
            error_message = f"lỗi kết nối ({exc.reason})"
        except TimeoutError as exc:
            if retry_index == max_retries:
                raise RuntimeError(
                    f"Gemini API timeout sau {max_retries + 1} lần."
                ) from exc
            error_message = "timeout"
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError(
                "Gemini API trả response không phải JSON hợp lệ."
            ) from exc

        delay = min(8, 2**retry_index) + random.uniform(0, 0.5)
        print(
            f"Gemini tạm thời gặp {error_message}; thử lại "
            f"{retry_index + 1}/{max_retries} sau {delay:.1f}s.",
            file=sys.stderr,
        )
        time.sleep(delay)

    if not isinstance(response_data, dict):
        raise RuntimeError("Gemini API trả response không đúng định dạng object.")

    # Không coi phản hồi thiếu hoặc bị dừng giữa chừng là câu SQL dùng được.
    status = response_data.get("status")
    if status and status != "completed":
        raise RuntimeError(f"Gemini interaction chưa hoàn tất (status={status}).")

    # Interactions API trả câu trả lời qua các step kiểu model_output.
    steps = response_data.get("steps")
    if not isinstance(steps, list):
        raise RuntimeError("Gemini API response thiếu danh sách steps.")

    text_parts = []
    for step in steps:
        if not isinstance(step, dict):
            raise RuntimeError("Gemini API trả step không đúng định dạng object.")
        if step.get("type") == "model_output":
            content = step.get("content", [])
            if not isinstance(content, list):
                raise RuntimeError("Gemini API trả content không đúng định dạng list.")
            text_parts.extend(
                item["text"]
                for item in content
                if isinstance(item, dict)
                and item.get("type") == "text"
                and isinstance(item.get("text"), str)
            )
    sql = "\n".join(text_parts).strip()
    if not sql:
        raise RuntimeError("Gemini không trả về nội dung SQL dạng text.")

    # Một số model vẫn bọc SQL trong code fence dù đã được yêu cầu không làm vậy.
    if sql.startswith("```"):
        lines = sql.splitlines()
        if len(lines) >= 3 and lines[-1].strip() == "```":
            sql = "\n".join(lines[1:-1]).strip()
            if sql.lower().startswith("sql"):
                sql = sql[3:].lstrip()
    return sql


def generate_with_openrouter(
    task: dict,
    api_key: str,
    model: str = DEFAULT_OPENROUTER_MODEL,
    seed: int | None = None,
    timeout: int = 60,
) -> str:
    """Gửi một task tới OpenRouter Chat Completions và trả về SQL."""
    if not api_key:
        raise ValueError("Thiếu API key. Hãy đặt OPENROUTER_API_KEY trong file .env.")

    request_body = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Bạn là trợ lý tạo SQL cho SQLite. Chỉ trả về một câu SELECT "
                    "hoặc WITH ... SELECT, không giải thích, không sửa dữ liệu."
                ),
            },
            {
                "role": "user",
                "content": f"Câu hỏi:\n{task['question']}\n\nSchema:\n{task['schema']}",
            },
        ],
        "max_tokens": 256,
        "stream": False,
    }
    if seed is not None:
        request_body["seed"] = seed

    request = Request(
        OPENROUTER_CHAT_COMPLETIONS_URL,
        data=json.dumps(request_body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )

    max_retries = 3
    response_data = None
    for retry_index in range(max_retries + 1):
        try:
            with urlopen(request, timeout=timeout) as response:
                response_data = json.loads(response.read().decode("utf-8"))
            break
        except HTTPError as exc:
            details = exc.read().decode("utf-8", errors="replace")
            is_transient = exc.code in (408, 429) or 500 <= exc.code < 600
            if not is_transient or retry_index == max_retries:
                raise RuntimeError(
                    f"OpenRouter API trả HTTP {exc.code}: {details[:1000]}"
                ) from exc
            error_message = f"HTTP {exc.code}"
        except URLError as exc:
            if retry_index == max_retries:
                raise RuntimeError(
                    f"Không kết nối được OpenRouter API sau {max_retries + 1} lần: "
                    f"{exc.reason}"
                ) from exc
            error_message = f"lỗi kết nối ({exc.reason})"
        except TimeoutError as exc:
            if retry_index == max_retries:
                raise RuntimeError(
                    f"OpenRouter API timeout sau {max_retries + 1} lần."
                ) from exc
            error_message = "timeout"
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError(
                "OpenRouter API trả response không phải JSON hợp lệ."
            ) from exc

        delay = min(8, 2**retry_index) + random.uniform(0, 0.5)
        print(
            f"OpenRouter tạm thời gặp {error_message}; thử lại "
            f"{retry_index + 1}/{max_retries} sau {delay:.1f}s.",
            file=sys.stderr,
        )
        time.sleep(delay)

    if not isinstance(response_data, dict):
        raise RuntimeError("OpenRouter API trả response không đúng định dạng object.")
    choices = response_data.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise RuntimeError("OpenRouter API response thiếu choices hợp lệ.")
    message = choices[0].get("message")
    if not isinstance(message, dict):
        raise RuntimeError("OpenRouter API response thiếu message hợp lệ.")
    content = message.get("content")
    if isinstance(content, str):
        sql = content.strip()
    elif isinstance(content, list):
        sql = "\n".join(
            part["text"]
            for part in content
            if isinstance(part, dict)
            and part.get("type") == "text"
            and isinstance(part.get("text"), str)
        ).strip()
    else:
        raise RuntimeError("OpenRouter API không trả nội dung text.")
    if not sql:
        raise RuntimeError("OpenRouter API không trả câu SQL dạng text.")

    if sql.startswith("```"):
        lines = sql.splitlines()
        if len(lines) >= 3 and lines[-1].strip() == "```":
            sql = "\n".join(lines[1:-1]).strip()
            if sql.lower().startswith("sql"):
                sql = sql[3:].lstrip()
    return sql


def generate_dataset(
    output_dir: str,
    task_count: int = 10,
    attempts: int = 5,
    pass_rate: float = 0.6,
    seed: int = 19,
    provider: str = "mock",
    model: str | None = None,
) -> dict:
    if task_count < 1 or task_count > len(TASKS):
        raise ValueError(f"task_count must be between 1 and {len(TASKS)}")
    if attempts < 1:
        raise ValueError("attempts must be at least 1")
    if not 0 <= pass_rate <= 1:
        raise ValueError("pass_rate must be between 0 and 1")
    if provider not in {"mock", "gemini", "openrouter"}:
        raise ValueError("provider must be 'mock', 'gemini', or 'openrouter'")

    if model is None:
        model = (
            DEFAULT_OPENROUTER_MODEL
            if provider == "openrouter"
            else DEFAULT_GEMINI_MODEL
        )

    # Ưu tiên environment variable; .env là lựa chọn local được gitignore.
    api_key = None
    if provider == "gemini":
        api_key = get_gemini_api_key()
    elif provider == "openrouter":
        api_key = get_openrouter_api_key()
    if provider in {"gemini", "openrouter"} and not api_key:
        key_name = (
            "OPENROUTER_API_KEY"
            if provider == "openrouter"
            else "GEMINI_API_KEY"
        )
        raise ValueError(
            f"Thiếu API key. Hãy điền {key_name} trong file .env "
            "hoặc đặt biến môi trường cùng tên."
        )

    # Tạo thư mục đầu ra và một database mới trong bộ nhớ cho lượt sinh này.
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    db = create_database(":memory:")
    # RNG có seed giúp tạo lại đúng chuỗi candidate khi dùng cùng cấu hình.
    rng = random.Random(seed)

    # PASS và FAIL được tách để dễ dùng mẫu đúng và xem lỗi riêng.
    pass_rows = []
    reject_rows = []

    # Mỗi task được hỏi nhiều lần để xem model có lúc đúng lúc sai không.
    for task_seed in range(1, task_count + 1):
        task = reset_task(db, task_seed)
        for attempt in range(1, attempts + 1):
            if provider == "gemini":
                # Gọi model một lần cho mỗi lượt; seed riêng giúp lần chạy lặp lại.
                generation_seed = seed + (task_seed - 1) * attempts + attempt
                generated = generate_with_gemini(
                    task,
                    api_key,
                    model=model,
                    seed=generation_seed,
                )
            elif provider == "openrouter":
                generation_seed = seed + (task_seed - 1) * attempts + attempt
                generated = generate_with_openrouter(
                    task,
                    api_key,
                    model=model,
                    seed=generation_seed,
                )
            else:
                # Mock dùng pass_rate để mô phỏng xác suất lấy đáp án chuẩn.
                generated = (
                    task["expected_sql"]
                    if rng.random() < pass_rate
                    else mock_candidate(task, rng)
                )
            # Verifier chạy candidate trên DB và quyết định PASS/FAIL.
            verdict = verify_sql(db, task, generated)
            # Lưu lại prompt, câu trả lời, nhãn và lý do để mỗi dòng tự hiểu được.
            row = {
                "task_id": task["id"],
                "seed": task["seed"],
                "provider": provider,
                "model": model if provider in {"gemini", "openrouter"} else "mock",
                "question": task["question"],
                "schema": task["schema"],
                "attempt": attempt,
                "sql": generated,
                "status": verdict["status"],
                "reason": verdict["reason"],
            }
            # Chỉ phân loại theo kết quả verifier; không tự sửa câu trả lời.
            (pass_rows if verdict["status"] == "PASS" else reject_rows).append(row)

    # DB trong RAM không cần lưu sau khi đã chấm hết các candidate.
    db.close()

    # Ghi mỗi bản ghi thành một dòng JSON (JSON Lines) để đọc/xử lý theo dòng.
    pass_path = output / "pass.jsonl"
    reject_path = output / "reject.jsonl"
    with pass_path.open("w", encoding="utf-8") as stream:
        for row in pass_rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    with reject_path.open("w", encoding="utf-8") as stream:
        for row in reject_rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")

    # Trả số đếm và đường dẫn để CLI in báo cáo chạy.
    return {
        "tasks": task_count,
        "attempts": task_count * attempts,
        "pass": len(pass_rows),
        "reject": len(reject_rows),
        "pass_path": str(pass_path),
        "reject_path": str(reject_path),
    }


def main() -> None:
    # CLI help and dataset JSON include Vietnamese; legacy Windows consoles may
    # otherwise raise UnicodeEncodeError when writing UTF-8 text.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")

    # Khai báo các tùy chọn để chạy generator từ terminal.
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="lab19_sql/data")
    parser.add_argument("--tasks", type=int, default=10)
    parser.add_argument("--attempts", type=int, default=5)
    parser.add_argument(
        "--pass-rate",
        type=float,
        default=0.6,
        help="Chỉ dùng với --provider mock",
    )
    parser.add_argument("--seed", type=int, default=19)
    parser.add_argument(
        "--provider",
        choices=("mock", "gemini", "openrouter"),
        default="mock",
    )
    parser.add_argument("--model")
    args = parser.parse_args()

    # Xác suất phải nằm trong đoạn [0, 1], nếu không thì dừng với thông báo.
    if not 0 <= args.pass_rate <= 1:
        parser.error("--pass-rate must be between 0 and 1")
    if args.provider == "gemini" and not get_gemini_api_key():
        parser.error("Enter GEMINI_API_KEY in the local .env file before using Gemini.")
    if args.provider == "openrouter" and not get_openrouter_api_key():
        parser.error(
            "Enter OPENROUTER_API_KEY in the local .env file before using OpenRouter."
        )

    # Chuyển tùy chọn CLI vào hàm sinh dataset rồi in kết quả dễ đọc.
    try:
        result = generate_dataset(
            args.output,
            args.tasks,
            args.attempts,
            args.pass_rate,
            args.seed,
            args.provider,
            args.model,
        )
    except (RuntimeError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    # Chỉ chạy CLI khi gọi module trực tiếp, không chạy khi module được import.
    main()
