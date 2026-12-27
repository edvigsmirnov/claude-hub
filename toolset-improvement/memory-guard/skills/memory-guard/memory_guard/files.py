"""Writes text files so that a full disk, a crash or a reader in between never meets half of one."""
import os
import stat
import tempfile
import time
from pathlib import Path

REPLACE_ATTEMPTS = 50
REPLACE_POLL_SECONDS = 0.02


def replace_file(source: str, target: Path) -> None:
    """Moves source to target. Windows refuses that while another process reads the target, so it tries for a second."""
    for _ in range(REPLACE_ATTEMPTS - 1):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            time.sleep(REPLACE_POLL_SECONDS)
    os.replace(source, target)


def write_whole_file(path: Path, text: str, mode: int | None = None) -> None:
    """Writes the text with \\n line ends and creates missing folders; a link keeps pointing to its file.

    mode: the permissions of the file; None keeps those of an existing file and makes a new one private to the user.
    Raises OSError and leaves an existing file as it was when the text cannot be written.
    """
    target = path.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    if mode is None:
        mode = stat.S_IMODE(target.stat().st_mode) if target.exists() else 0o600
    descriptor, unfinished = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")
    try:
        with open(descriptor, "w", encoding="utf-8", newline="\n") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        os.chmod(unfinished, mode)
        replace_file(unfinished, target)
    except BaseException:
        Path(unfinished).unlink(missing_ok=True)
        raise
