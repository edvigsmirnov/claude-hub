"""Child processes, and stop signals that wait until a child, file or lock can be cleaned up."""
import contextlib
import ctypes
import os
import signal
import subprocess
import sys
import time

FIRST_PAUSE_SECONDS = 0.001
MAX_PAUSE_SECONDS = 0.05
PR_SET_PDEATHSIG = 1
LIBC = ctypes.CDLL(None) if sys.platform.startswith("linux") else None
REVIEW_PID = os.getpid()


def stop_with_review():
    """Runs in a git child on Linux before git starts: the kernel kills the child when review.py ends, even by
    SIGKILL, which no cleanup in review.py can catch."""
    LIBC.prctl(PR_SET_PDEATHSIG, signal.SIGKILL)
    # review.py ended between the fork and the line above, so the kernel will not send the signal.
    if os.getppid() != REVIEW_PID:
        os._exit(1)


STOP_SIGNALS = tuple(getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name))

# depth counts the open held_stop blocks; signal is the stop signal that arrived inside one.
STOP_HOLD = {"depth": 0, "signal": None}

# Each child a start_child block has not cleaned up yet, with the function that stops it.
OPEN_CHILDREN = {}


class StopSignal(SystemExit):
    """Raised by the handler of a stop signal, so every finally block runs; main then ends review.py by the signal."""

    def __init__(self, signal_number):
        super().__init__(128 + signal_number)
        self.signal_number = signal_number


def stop_on_signal(signal_number, _frame):
    if STOP_HOLD["depth"]:
        STOP_HOLD["signal"] = signal_number
        return
    raise StopSignal(signal_number)


@contextlib.contextmanager
def held_stop():
    """Delays a stop signal that arrives inside the block to the block's end.

    Wraps the creation of a child, file or lock together with the assignment that arms its cleanup, since Python
    raises a handler's exception at any bytecode, library code included. The block must end in bounded time.
    """
    STOP_HOLD["depth"] += 1
    try:
        yield
    finally:
        STOP_HOLD["depth"] -= 1
        held_signal = STOP_HOLD["signal"]
        if not STOP_HOLD["depth"] and held_signal:
            STOP_HOLD["signal"] = None
            raise StopSignal(held_signal)


@contextlib.contextmanager
def start_child(command, stop=subprocess.Popen.kill, **options):
    """Yields a started subprocess.Popen of command; options go to Popen.

    On leaving the block, by an exception or a stop signal included, a child still running is stopped with
    stop(process), then its pipes are closed and it is waited for. A stop signal that arrives meanwhile takes effect
    after that, so it cannot leave the child running. One that arrives while the block is entered or left can skip
    this cleanup; the caller that ends the program after a StopSignal calls stop_open_children for that case.
    """
    process = None
    try:
        with held_stop():
            process = subprocess.Popen(command, **options)
            OPEN_CHILDREN[process] = stop
        yield process
    finally:
        if process is not None:
            clean_up_child(process)


def clean_up_child(process):
    with held_stop():
        stop = OPEN_CHILDREN.pop(process, None)
        if stop is None:
            return
        if process.poll() is None:
            stop(process)
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream:
                stream.close()
        process.wait()


def stop_open_children():
    """Stops and waits for every child whose start_child block a stop signal kept from cleaning up."""
    for process in list(OPEN_CHILDREN):
        clean_up_child(process)


def wait_for_exit(process, timeout_seconds):
    """Returns the exit code of a started child, or None when it still runs after the timeout.

    Popen.wait with a timeout takes a lock that a stop signal can leave taken, and every later wait then hangs. Here a
    stop signal takes effect only between two looks at the child.
    """
    deadline = time.monotonic() + timeout_seconds
    pause_seconds = FIRST_PAUSE_SECONDS
    while True:
        with held_stop():
            exit_code = process.poll()
        left_seconds = deadline - time.monotonic()
        if exit_code is not None or left_seconds <= 0:
            return exit_code
        time.sleep(min(pause_seconds, left_seconds))
        pause_seconds = min(2 * pause_seconds, MAX_PAUSE_SECONDS)


def run_child(command, input_bytes=None, **options):
    """Runs command to its end and returns its subprocess.CompletedProcess with stdout and stderr as bytes."""
    stdin = subprocess.PIPE if input_bytes is not None else None
    with start_child(command, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options) as process:
        stdout, stderr = process.communicate(input_bytes)
    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


def is_process_running(pid):
    """Returns True while a process with this id exists."""
    if os.name == "nt":
        # os.kill with signal 0 sends CTRL_C_EVENT on Windows instead of testing the process.
        listing = subprocess.run(
            ["tasklist", "/NH", "/FI", f"PID eq {pid}"], capture_output=True, text=True, check=False,
        ).stdout
        return str(pid) in listing.split()
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True
