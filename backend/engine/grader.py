import json

from .docker_runner import run_submission as docker_run
from .harnesses import RESULT_MARKER, build_java_source, build_python_source


def _values_match(actual, expected) -> bool:
    """Compare JSON-decoded actual and expected values without conflating bool and int."""
    if isinstance(actual, bool) != isinstance(expected, bool):
        return False
    if isinstance(actual, list) and isinstance(expected, list):
        return len(actual) == len(expected) and all(
            _values_match(a, e) for a, e in zip(actual, expected)
        )
    return actual == expected


def run_submission(language: str, code: str, problem, test_cases):
    """Execute user code once against all test cases in a single sandbox run."""
    test_cases = list(test_cases)
    total_count = len(test_cases)
    if total_count == 0:
        return _error_result("No test cases configured for this problem.")

    try:
        if language == "python":
            source = build_python_source(code, problem.function_name, problem.parameter_names)
        elif language == "java":
            source = build_java_source(
                code,
                problem.function_name,
                problem.parameter_names,
                problem.parameter_types,
                problem.return_type,
            )
        else:
            return _error_result(f"Unsupported Language: {language}")
    except ValueError as exc:
        return _error_result(str(exc))

    stdin_data = "\n".join(json.dumps(tc.input_data) for tc in test_cases)
    result = docker_run(language, source, stdin_data)

    if result.timed_out:
        return {
            "status": "TIME_LIMIT_EXCEEDED",
            "passed": 0,
            "total": total_count,
            "runtime": result.runtime_ms,
            "stdout": result.stdout.strip(),
            "error_message": result.stderr.strip() or "Time limit exceeded.",
        }

    if not result.passed:
        return {
            "status": "RUNTIME_ERROR",
            "passed": 0,
            "total": total_count,
            "runtime": result.runtime_ms,
            "stdout": result.stdout.strip(),
            "error_message": result.stderr.strip()[:2000],
        }

    if RESULT_MARKER not in result.stdout:
        return {
            "status": "RUNTIME_ERROR",
            "passed": 0,
            "total": total_count,
            "runtime": result.runtime_ms,
            "stdout": result.stdout.strip(),
            "error_message": "Program exited without returning test results.",
        }

    user_stdout, raw_results = result.stdout.rsplit(RESULT_MARKER, 1)
    user_stdout = user_stdout.strip()
    try:
        outputs = json.loads(raw_results.strip())
    except (json.JSONDecodeError, ValueError):
        return {
            "status": "RUNTIME_ERROR",
            "passed": 0,
            "total": total_count,
            "runtime": result.runtime_ms,
            "stdout": user_stdout,
            "error_message": "Failed to parse program output.",
        }

    if not isinstance(outputs, list) or len(outputs) != total_count:
        return {
            "status": "RUNTIME_ERROR",
            "passed": 0,
            "total": total_count,
            "runtime": result.runtime_ms,
            "stdout": user_stdout,
            "error_message": "Program returned an unexpected number of test results.",
        }

    passed_count = 0
    for tc, actual in zip(test_cases, outputs):
        if _values_match(actual, tc.expected_output):
            passed_count += 1
        else:
            return {
                "status": "WRONG_ANSWER",
                "passed": passed_count,
                "total": total_count,
                "runtime": result.runtime_ms,
                "stdout": user_stdout,
                "error_message": (
                    f"Test case {tc.id} failed.\n"
                    f"Expected: {json.dumps(tc.expected_output)}\n"
                    f"Got: {json.dumps(actual)}"
                ),
            }

    return {
        "status": "ACCEPTED",
        "passed": passed_count,
        "total": total_count,
        "runtime": result.runtime_ms,
        "stdout": user_stdout,
        "error_message": "",
    }


def _error_result(message: str):
    return {
        "status": "ERROR",
        "passed": 0,
        "total": 0,
        "runtime": 0,
        "stdout": "",
        "error_message": message,
    }
