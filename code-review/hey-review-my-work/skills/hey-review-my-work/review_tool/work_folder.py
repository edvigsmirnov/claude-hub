"""The review's work folder: where it lies, its state.json and review.json, its lock and its holder."""
import contextlib
import datetime
import glob
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from review_tool.errors import NoWorkFolderError, ReviewError
from review_tool.git import SKILL_NAME, find_repo_root, read_git_text
from review_tool.processes import held_stop, is_process_running

FIELD_AREA_PREFIX = "field-"

# Saved field criteria, one file per field in the reviewed project (areas/criteria.md § Saved criteria).
CRITERIA_FOLDER = ".claude/review-criteria"
STATE_LOCK_WAIT_SECONDS = 30
STATE_LOCK_STALE_SECONDS = 600
EARLIER_SKILL_NOTE = ("recorded by the earlier hey-review-my-work, which this version cannot continue; run finish, "
                      "then init to start the review again")
ARCHIVE_FOLDER = "_done"
PROC = Path("/proc")

# Field 22 of /proc/<pid>/stat is the process start time in clock ticks since boot: with the pid it tells a
# Claude Code session from a later process that reuses its pid.
PROC_START_FIELD = 22


def get_work_base(root, root_kind):
    """Returns the folder of all work folders: in the common git dir, so every checkout of a repository shares it."""
    if root_kind == "git":
        common_dir = read_git_text(root, "rev-parse", "--git-common-dir")
        return (root / common_dir).resolve() / SKILL_NAME
    return get_cache_folder() / f"{root.name}-{hash_root(root)}"


def get_criteria_root(root, root_kind):
    """Returns the folder whose CRITERIA_FOLDER holds the project's saved criteria: the main worktree of a git
    repository, so criteria saved during a review in a temporary worktree outlive it; else the root itself."""
    if root_kind != "git":
        return root
    common_dir = (root / read_git_text(root, "rev-parse", "--git-common-dir")).resolve()
    if common_dir.name != ".git" or common_dir.parent == root.resolve():
        return root
    return common_dir.parent


def get_cache_folder():
    return Path.home() / ".cache" / SKILL_NAME


def hash_root(root):
    return hashlib.sha1(str(root).encode()).hexdigest()[:8]


def locate_root():
    folder = Path.cwd()
    root = find_repo_root(folder)
    if root is not None:
        return root, "git"
    return folder, "folder"


def read_created_time(folder):
    """Returns the work folder's creation time; a damaged state sorts first, so a newer review is found."""
    try:
        return load_state(folder).get("created", "")
    except ReviewError:
        return ""


def get_folder_order(folder):
    return read_created_time(folder), folder.name


def list_work_folders(work_base):
    """Returns the open reviews' work folders, oldest first; archived ones in <work base>/_done/ are left out."""
    if not work_base.is_dir():
        return []
    folders = [folder for folder in work_base.iterdir() if (folder / "state.json").is_file()]
    return sorted(folders, key=get_folder_order)


def list_all_work_folders(work_base):
    """Returns the work folders of open and archived reviews, oldest first."""
    folders = list_work_folders(work_base) + list_work_folders(work_base / ARCHIVE_FOLDER)
    return sorted(folders, key=get_folder_order)


def load_state(work):
    try:
        return json.loads((work / "state.json").read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise ReviewError(
            f"state.json in {work} is damaged ({error}); restore it or delete the work folder"
        ) from error


@contextlib.contextmanager
def lock_state(work):
    """Holds <work>/state.json.lock while a command reads, changes and writes state.json.

    A waiting command retries for STATE_LOCK_WAIT_SECONDS, then stops; a lock older than
    STATE_LOCK_STALE_SECONDS is left from a killed command and is taken over.
    """
    lock_path = work / "state.json.lock"
    deadline = time.monotonic() + STATE_LOCK_WAIT_SECONDS
    holds_lock = False
    try:
        while True:
            try:
                with held_stop():
                    handle = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                    holds_lock = True
                break
            except FileExistsError:
                with contextlib.suppress(FileNotFoundError):
                    if time.time() - lock_path.stat().st_mtime > STATE_LOCK_STALE_SECONDS:
                        lock_path.unlink()
                        print(f"note: took over {lock_path}, left by a stopped command", file=sys.stderr)
                        continue
                if time.monotonic() > deadline:
                    raise ReviewError(
                        f"{lock_path} is held by another review command; retry, or delete it when none runs"
                    )
                time.sleep(0.05)
        with os.fdopen(handle, "w") as lock_file:
            lock_file.write(f"{os.getpid()} {datetime.datetime.now().isoformat(timespec='seconds')}\n")
        yield
    finally:
        if holds_lock:
            lock_path.unlink(missing_ok=True)


def write_json_file(path, data):
    """Writes data as JSON through a temporary file, so a stopped command never leaves half a file."""
    temp_path = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    # A file name that is not UTF-8 holds lone surrogates; backslashreplace writes them as JSON \u escapes,
    # which json.loads reads back unchanged.
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    with held_stop():
        temp_path.write_text(text, encoding="utf-8", errors="backslashreplace")
        os.replace(temp_path, path)


def save_state(work, state):
    write_json_file(work / "state.json", state)


def get_free_path(parent, name):
    """Returns parent/name, or the first free parent/name-2, parent/name-3 and so on when it exists."""
    path = parent / name
    suffix = 2
    while path.exists():
        path = parent / f"{name}-{suffix}"
        suffix += 1
    return path


def create_work_folder(work_base, label):
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M")
    work = get_free_path(work_base, f"{stamp}-{label}")
    work.mkdir(parents=True)
    return work


def format_earlier(earlier, file_count):
    return (f"earlier review: {earlier['path']}; {earlier['state']}, {earlier['open']} open findings, "
            f"{earlier['shared']} of {file_count} files shared")


def find_work(arguments, allows_earlier_skill=False):
    """Returns the work folder named by --work, else the review of this checkout that pick_work chooses. Raises
    ReviewError for a review recorded by the earlier hey-review-my-work unless allows_earlier_skill is set."""
    if arguments.work:
        work = Path(arguments.work)
        if not (work / "state.json").is_file():
            raise ReviewError(f"no state.json in {work}")
    else:
        root, root_kind = locate_root()
        work = pick_work(get_work_base(root, root_kind), root)
    if not allows_earlier_skill and is_recorded_by_earlier_skill(load_state(work)):
        raise ReviewError(f"{work}: {EARLIER_SKILL_NOTE}")
    return work


def pick_work(work_base, root):
    """Returns the open review that a command without --work works on.

    Outside Claude Code: the newest one of this checkout. Inside: the newest one of this checkout this session
    holds, else the review of another folder this session holds, else the newest one of this checkout no other
    running session holds, which this session then holds. Raises NoWorkFolderError when there is none.
    """
    folders = [folder for folder in reversed(list_work_folders(work_base)) if load_state(folder)["root"] == str(root)]
    session = get_session_process()
    if session is None:
        if not folders:
            raise NoWorkFolderError("no review work folder here; run init first")
        return folders[0]
    own = next((folder for folder in folders if is_held_by(load_state(folder), session)), None)
    if own is not None:
        return own
    held_elsewhere = read_held_pointer(session)
    if held_elsewhere is not None:
        return held_elsewhere
    if not folders:
        raise NoWorkFolderError("no review work folder here; run init first")
    for folder in folders:
        if hold_review(folder, session):
            return folder
    held_lines = "\n".join(format_held(folder, holder) for folder, holder in list_held_reviews(work_base, root))
    raise NoWorkFolderError(f"no review of this session here; run init, or take a held review:\n{held_lines}")


def get_session_process():
    """Returns {"pid", "start"} of the Claude Code process that runs this command, or None outside Claude Code.

    The process, not the session id, holds a review: CLAUDE_PID stays the same through /clear and /compact, so the
    session after a handoff goes on with the same review.
    """
    try:
        pid = int(os.environ.get("CLAUDE_PID", ""))
    except ValueError:
        return None
    return {"pid": pid, "start": read_process_start(pid)}


def read_process_start(pid):
    """Returns the start time of a running process as text, or None when it does not run or the system gives no
    start time (Windows). The text is only compared with an earlier read on the same machine."""
    if os.name == "nt":
        return None
    if PROC.is_dir():
        try:
            stat = (PROC / str(pid) / "stat").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        # The process name in parentheses may hold spaces, so the fields are counted after its closing one.
        fields_after_name = stat.rsplit(")", 1)[-1].split()
        return fields_after_name[PROC_START_FIELD - 3]
    try:
        result = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, timeout=5,
                                check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() or None


def make_holder(session):
    """Returns the holder record of a review: the session's process, its session id and when the hold began."""
    return {**session, "session": os.environ.get("CLAUDE_CODE_SESSION_ID"),
            "time": datetime.datetime.now().isoformat(timespec="seconds")}


def read_holder(state):
    """Returns the review's holder record, or None when it has none or the record is damaged."""
    holder = state.get("holder")
    if not isinstance(holder, dict) or not isinstance(holder.get("pid"), int):
        return None
    return holder


def is_held_by(state, session):
    holder = read_holder(state)
    return holder is not None and holder["pid"] == session["pid"] and holder.get("start") == session["start"]


def is_held_by_another(state, session):
    """Returns whether a running Claude Code process other than session (None outside Claude Code) holds the review.

    A process holds its review also while it waits for a prompt, so an open but idle chat keeps its review open.
    """
    holder = read_holder(state)
    if holder is None or (session is not None and is_held_by(state, session)):
        return False
    start = holder.get("start")
    if start is None:
        return is_process_running(holder["pid"])
    return read_process_start(holder["pid"]) == start


def list_held_reviews(work_base, root):
    """Returns (work folder, holder) of each open review of this checkout that another running Claude Code session
    holds, oldest first."""
    session = get_session_process()
    held = []
    for folder in list_work_folders(work_base):
        try:
            state = load_state(folder)
        except ReviewError:
            continue
        if state.get("root") == str(root) and is_held_by_another(state, session):
            held.append((folder, read_holder(state)))
    return held


def format_held(work, holder):
    """Returns the held: line of a review another session holds. Last active is when that session's transcript
    last changed, so the user can tell a working session from a chat left open."""
    since = holder.get("time") or "?"
    transcript = find_session_transcript(holder.get("session"))
    active = since
    if transcript is not None:
        with contextlib.suppress(OSError):
            active = datetime.datetime.fromtimestamp(transcript.stat().st_mtime).isoformat(timespec="seconds")
    return (f"held: {work} by session {holder.get('session') or '?'} (pid {holder['pid']}), since {since}, "
            f"last active {active}")


def print_held_reviews():
    root, root_kind = locate_root()
    for folder, holder in list_held_reviews(get_work_base(root, root_kind), root):
        print(format_held(folder, holder))


def run_take(arguments):
    """Makes this Claude Code session the holder of the review --work names, else of the newest review of this
    checkout that another session holds. Refused while this session holds another review."""
    session = get_session_process()
    if session is None:
        raise ReviewError("take runs only inside a Claude Code session (no CLAUDE_PID)")
    if arguments.work:
        work = find_work(arguments)
        if work.parent.name == ARCHIVE_FOLDER:
            raise ReviewError(f"{work} is already archived")
    else:
        root, root_kind = locate_root()
        held = list_held_reviews(get_work_base(root, root_kind), root)
        if not held:
            raise ReviewError("no review held by another session here")
        work = held[-1][0]
    # A session goes on with the newest review it holds, so a second one it took would not be the one it works on.
    for folder in list_work_folders(work.parent):
        if folder != work and is_held_by(load_state(folder), session):
            raise ReviewError(f"this session holds the review {folder}; finish it first, then take")
    with lock_state(work):
        state = load_state(work)
        holder = read_holder(state)
        if is_held_by(state, session):
            print(f"took: {work} (already this session's)")
            return
        if is_held_by_another(state, session):
            taken_from = f"from session {holder.get('session') or '?'} (pid {holder['pid']})"
        else:
            taken_from = "(not held)"
        state["holder"] = make_holder(session)
        save_state(work, state)
    write_held_pointer(work, session)
    print(f"took: {work} {taken_from}")


def hold_review(work, session):
    """Makes session the holder of the review unless another running session holds it; returns whether it did."""
    with lock_state(work):
        state = load_state(work)
        if is_held_by_another(state, session):
            return False
        if not is_held_by(state, session):
            state["holder"] = make_holder(session)
            save_state(work, state)
    write_held_pointer(work, session)
    return True


def get_held_pointer_path(session):
    return get_cache_folder() / "held" / f"{session['pid']}.json"


def write_held_pointer(work, session):
    """Records the review a Claude Code process holds outside every repository, so a command run from another
    folder, such as the first one after a cleared context, finds it."""
    path = get_held_pointer_path(session)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json_file(path, {"work": str(work), "start": session["start"]})


def read_held_pointer(session):
    """Returns the work folder of the open review this Claude Code process last held, or None when it holds none:
    no pointer, a pointer of an earlier process with the same pid, a finished review, or one another session took."""
    path = get_held_pointer_path(session)
    try:
        pointer = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(pointer, dict) or pointer.get("start") != session["start"]:
        return None
    work = Path(pointer.get("work") or "")
    if not (work / "state.json").is_file() or work.parent.name == ARCHIVE_FOLDER:
        return None
    try:
        state = load_state(work)
    except ReviewError:
        return None
    return work if is_held_by(state, session) else None


def is_recorded_by_earlier_skill(state):
    """Returns whether the earlier hey-review-my-work, which read other work only, recorded the review: its files
    have no lens."""
    return any("lens" not in entry for entry in state.get("files") or [])


def load_review(work):
    """Returns review.json as a dict, None when missing, or the parse error message."""
    review_path = work / "review.json"
    if not review_path.is_file():
        return None
    try:
        return json.loads(review_path.read_text(encoding="utf-8"))
    except ValueError as error:
        return f"review.json is not valid JSON: {error}"


def list_problem_paths(problems, label, paths):
    if paths:
        problems.append(f"{label} ({len(paths)}):\n  " + "\n  ".join(paths))


def find_session_transcript(session_id):
    """Returns the transcript of the Claude Code session with this id, or None without an id or a transcript."""
    if not session_id:
        return None
    configured = os.environ.get("CLAUDE_CONFIG_DIR")
    claude_dir = Path(configured) if configured else Path.home() / ".claude"
    matches = sorted((claude_dir / "projects").glob(f"*/{glob.escape(session_id)}.jsonl"))
    return matches[0] if matches else None


def load_triage(work, command):
    """Returns review.json as a dict; raises ReviewError when it is missing, invalid or holds no groups."""
    review = load_review(work)
    if isinstance(review, str):
        raise ReviewError(review)
    if not review or not review.get("groups"):
        raise ReviewError(f"record the reading groups in review.json before {command}")
    return review


def read_group(review, number):
    groups = review["groups"] if isinstance(review["groups"], list) else []
    if not 1 <= number <= len(groups) or not isinstance(groups[number - 1], dict):
        raise ReviewError(f"review.json has no group {number}; groups recorded: {len(groups)}")
    return groups[number - 1]


def read_auto(state):
    return state.get("auto") or {"on": False}
