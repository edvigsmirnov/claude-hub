"""Tests for review_tool/processes.py: python3 -m unittest discover -s tests"""
import os
import signal
import subprocess
import sys
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
# Runs in a process of its own, since it replaces the signal handler and a fault makes it hang. The lock stands in for
# a stop signal that arrives just after Popen has taken its lock to look at the child: in wait_for_exit, or with the
# argument "cleanup" when start_child looks at a child that ran past the timeout.
STOP_DURING_LOOK = """
import os, signal, subprocess, sys, threading
sys.path.insert(0, sys.argv[1])
from review_tool import processes

class SignallingLock:
    def __init__(self):
        self.lock, self.has_sent = threading.Lock(), False
    def acquire(self, *arguments):
        is_taken = self.lock.acquire(*arguments)
        if is_taken and not self.has_sent:
            self.has_sent = True
            os.kill(os.getpid(), signal.SIGTERM)
        return is_taken
    def release(self):
        self.lock.release()
    def __enter__(self):
        return self.lock.__enter__()
    def __exit__(self, *arguments):
        return self.lock.__exit__(*arguments)

signal.signal(signal.SIGTERM, processes.stop_on_signal)
try:
    with processes.start_child([sys.executable, "-c", "import time; time.sleep(60)"]) as child:
        if sys.argv[2:] == ["cleanup"]:
            processes.wait_for_exit(child, 0.1)
            child._waitpid_lock = SignallingLock()
        else:
            child._waitpid_lock = SignallingLock()
            processes.wait_for_exit(child, 30)
except processes.StopSignal as stop:
    print("signal", stop.signal_number, "child", child.returncode)
"""

# Runs in a process of its own, since it replaces the signal handler. Sends the stop signal as the child's with block
# is entered, after start_child has handed the child over.
STOP_DURING_ENTRY = """
import os, signal, sys
sys.path.insert(0, sys.argv[1])
from review_tool import processes

children = []

def send_stop_on_entry(frame, event, result):
    block_name = getattr(getattr(frame.f_locals.get("self"), "gen", None), "__name__", None)
    if event == "return" and frame.f_code.co_name == "__enter__" and block_name == "start_child":
        sys.setprofile(None)
        children.append(result)
        signal.raise_signal(signal.SIGTERM)

signal.signal(signal.SIGTERM, processes.stop_on_signal)
sys.setprofile(send_stop_on_entry)
try:
    with processes.start_child([sys.executable, "-c", "import time; time.sleep(60)"]):
        print("block entered")
except processes.StopSignal as stop:
    processes.stop_open_children()
    print("signal", stop.signal_number, "child", children[0].returncode)
"""


class WaitForExitTest(unittest.TestCase):
    def run_script(self, script, *arguments):
        return subprocess.run([sys.executable, "-I", "-B", "-c", script, str(SKILL), *arguments], capture_output=True,
                              text=True, timeout=20, check=False)

    def wait_for_child(self, child_code, timeout_seconds):
        result = self.run_script(
            "import sys; sys.path.insert(0, sys.argv[1]); from review_tool import processes\n"
            f"with processes.start_child([sys.executable, '-c', {child_code!r}]) as child:\n"
            f"    print(processes.wait_for_exit(child, {timeout_seconds}))\n"
        )
        self.assertEqual(result.stderr, "")
        return result.stdout.strip()

    def test_returns_the_exit_code_of_the_child(self):
        self.assertEqual(self.wait_for_child("raise SystemExit(3)", 15), "3")

    def test_returns_none_when_the_child_runs_past_the_timeout(self):
        self.assertEqual(self.wait_for_child("import time; time.sleep(60)", 0.2), "None")

    @unittest.skipIf(os.name == "nt", "Windows has no SIGTERM handler and Popen no lock there")
    def test_stop_signal_during_a_look_at_the_child_ends_it_without_hanging(self):
        for place in ("wait", "cleanup"):
            with self.subTest(place):
                result = self.run_script(STOP_DURING_LOOK, place)

                self.assertEqual((result.stdout, result.stderr),
                                 (f"signal {int(signal.SIGTERM)} child {-int(signal.SIGKILL)}\n", ""))

    @unittest.skipIf(os.name == "nt", "Windows has no SIGTERM handler")
    def test_stop_signal_while_the_block_is_entered_leaves_no_child_running(self):
        result = self.run_script(STOP_DURING_ENTRY)

        self.assertEqual((result.stdout, result.stderr),
                         (f"signal {int(signal.SIGTERM)} child {-int(signal.SIGKILL)}\n", ""))


if __name__ == "__main__":
    unittest.main()
