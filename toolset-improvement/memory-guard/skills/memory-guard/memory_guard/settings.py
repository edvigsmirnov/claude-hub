"""The limits: read from the settings file, or proposed from the memory of the computer."""
import dataclasses
import json
from pathlib import Path

from memory_guard.files import write_whole_file

GIGABYTE = 1024**3
# Of 16 GB, 9 go to heavy jobs; the rest holds the desktop, the editor, the browser and the Claude sessions.
JOBS_SHARE = 0.6
FREE_SHARE = 1 / 8
MIN_FREE_GB = 2
MIN_JOBS_GB = 1


class SettingsError(Exception):
    """The settings file cannot be used; the message says why."""


@dataclasses.dataclass(frozen=True)
class Settings:
    """Whole gigabytes, except cpu_list.

    jobs_gb: what all heavy jobs may reserve together.
    free_gb: what stays free for the desktop when a job starts.
    command_gb, swap_gb: Linux with systemd only: the memory of one ordinary command, the swap of all commands.
    cpu_list: Linux only: the processors heavy jobs may use, as `taskset -c` takes them; "" means all.
    """

    jobs_gb: int
    free_gb: int
    command_gb: int
    swap_gb: int
    cpu_list: str = ""


def get_settings_path() -> Path:
    return Path.home() / ".config" / "memory-guard" / "settings.json"


def propose_settings(total_bytes: int) -> Settings:
    total_gb = total_bytes / GIGABYTE
    jobs_gb = max(MIN_JOBS_GB, int(total_gb * JOBS_SHARE))
    command_gb = max(MIN_JOBS_GB, jobs_gb * 3 // 4)
    return Settings(
        jobs_gb=jobs_gb,
        free_gb=max(MIN_FREE_GB, round(total_gb * FREE_SHARE)),
        command_gb=command_gb,
        swap_gb=command_gb,
    )


def check_settings(settings: Settings) -> None:
    for field in dataclasses.fields(Settings):
        value = getattr(settings, field.name)
        if field.name == "cpu_list":
            if not isinstance(value, str):
                raise SettingsError(f"cpu_list is a text such as \"0-3\", not {value!r}")
            continue
        lowest = 0 if field.name in ("free_gb", "swap_gb") else 1
        if type(value) is not int or value < lowest:
            raise SettingsError(f"{field.name} is a whole number from {lowest}, not {value!r}")


def load_settings(total_bytes: int) -> Settings:
    """Values missing in the file, or all without a file, are the proposed ones."""
    path = get_settings_path()
    proposed = propose_settings(total_bytes)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return proposed
    try:
        values = json.loads(text)
    except ValueError as error:
        raise SettingsError(f"{path} is not valid JSON: {error}") from error
    if not isinstance(values, dict):
        raise SettingsError(f"{path} holds no JSON object")
    known = {field.name for field in dataclasses.fields(Settings)}
    unknown = sorted(set(values) - known)
    if unknown:
        raise SettingsError(f"{path} has unknown names: {', '.join(unknown)}; known: {', '.join(sorted(known))}")
    settings = dataclasses.replace(proposed, **values)
    try:
        check_settings(settings)
    except SettingsError as error:
        raise SettingsError(f"{path}: {error}") from error
    return settings


def save_settings(settings: Settings) -> None:
    check_settings(settings)
    write_whole_file(get_settings_path(), json.dumps(dataclasses.asdict(settings), indent=2) + "\n")
