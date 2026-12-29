"""말한 글을 내 PC의 history 폴더에 하루 한 파일로 기록한다.

한 줄에 하나씩:
{"id": "20261229-101500", "app": "Code.exe", "text": "말한 글"}
{"fixes": "20261229-101500", "text": "직접 고친 글"}    <- 확인된 정답
"fixes"가 없는 글은 확인되지 않은 것이므로 교정 규칙을 배우는 데 쓰지 않는다.
"""
import json
from pathlib import Path

FOLDER = Path(__file__).parent / "history"


def _file(record_id, folder):
    day = record_id[:8]
    return folder / f"{day[:4]}-{day[4:6]}-{day[6:]}.jsonl"


def _append(path, record):
    path.parent.mkdir(exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def add(record_id, app, text, folder=FOLDER):
    _append(_file(record_id, folder), {"id": record_id, "app": app, "text": text})


def add_fix(record_id, text, folder=FOLDER):
    """기록을 끈 동안 말한 것은 고쳐도 기록하지 않는다."""
    path = _file(record_id, folder)
    if path.exists() and f'"id": "{record_id}"' in path.read_text(encoding="utf-8"):
        _append(path, {"fixes": record_id, "text": text})
