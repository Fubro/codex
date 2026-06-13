import json
import re
from datetime import datetime, timezone
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def clean_json(raw: str) -> str:
    """Remove JS comments and trailing commas."""
    raw = re.sub(r"//.*", "", raw)
    raw = re.sub(r",\s*([}\]])", r"\1", raw)
    return raw


def json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def parse_json_or_text(response) -> Any:
    try:
        return response.json()
    except Exception:
        return {"raw": response.text[:1000]}
