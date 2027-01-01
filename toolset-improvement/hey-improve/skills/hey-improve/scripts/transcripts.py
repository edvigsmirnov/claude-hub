"""Shared paths, setup facts and the record reader for the transcript scripts."""
import json
import os
import re
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

EXCERPT_LIMIT = 300
SKIPPED_LINE_PREFIX = '{"type":"api-request'
CHARACTERS_PER_TOKEN = 4
PICTURE_KINDS = ("image", "document")


def get_claude_dir():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def get_projects_dir():
    return get_claude_dir() / "projects"


def get_home_prefix():
    """Project folder name of the home folder, as Claude Code names folders under projects/."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(Path.home()))


def list_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from list_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from list_strings(item)


def has_rtk_hook():
    if not shutil.which("rtk"):
        return False
    for name in ("settings.json", "settings.local.json"):
        try:
            settings = json.loads((get_claude_dir() / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        hooks = settings.get("hooks") if isinstance(settings, dict) else None
        if any(re.search(r"\brtk\b", text) for text in list_strings(hooks)):
            return True
    return False


def get_since(days, now=None):
    now = now or datetime.now(timezone.utc)
    return (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M")


def list_transcripts(since, project=None, projects_dir=None, pattern="*/*.jsonl"):
    """Transcripts written at or after the UTC ISO time, optionally of project folders matching a text.
    The default pattern finds main sessions only; `*/**/*.jsonl` adds subagent transcripts."""
    cutoff = datetime.fromisoformat(since).replace(tzinfo=timezone.utc).timestamp()
    for path in sorted((projects_dir or get_projects_dir()).glob(pattern)):
        if project and project not in path.parent.name:
            continue
        if path.stat().st_mtime >= cutoff:
            yield path


def read_records(path):
    """Parsed records of one transcript, without the raw API request records."""
    with open(path, encoding="utf-8") as file:
        for line in file:
            if line.startswith(SKIPPED_LINE_PREFIX):
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict):
                yield record


def list_parts(record, kind):
    message = record.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, list):
        return []
    return [part for part in content if isinstance(part, dict) and part.get("type") == kind]


def get_text(value):
    """Plain text of a message content, a tool result content or a list of strings."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        texts = [get_text(item.get("text", "") if isinstance(item, dict) else item) for item in value]
        return "\n".join(text for text in texts if text)
    return ""


def measure_result(content):
    """The JSON characters of a tool result without its pictures, and the number of pictures; a PDF counts as one.

    A picture is stored as encoded text many times longer than the tokens it costs."""
    if not isinstance(content, list):
        return len(json.dumps(content)), 0
    texts = [part for part in content if not isinstance(part, dict) or part.get("type") not in PICTURE_KINDS]
    return len(json.dumps(texts)), len(content) - len(texts)


def make_excerpt(text):
    return " ".join(text.split())[:EXCERPT_LIMIT]


def make_evidence(session, record, text):
    return {"session": session, "time": (record.get("timestamp") or "")[:16], "excerpt": make_excerpt(text)}


def estimate_tokens(characters):
    return characters // CHARACTERS_PER_TOKEN
