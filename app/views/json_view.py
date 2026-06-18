import json


def render(status_code: int, payload: dict) -> tuple[int, dict[str, str], bytes]:
    body = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Content-Length": str(len(body)),
    }
    return status_code, headers, body


def error(status_code: int, payload: dict) -> tuple[int, dict[str, str], bytes]:
    return render(status_code, payload)
