import json
import os
import shutil
import socket
import subprocess
import sys
import unittest
from unittest import mock

from memory_case import SKILL, MemoryCase
import setup_limits
from memory_guard import jobs, linux_files, systemd
from memory_guard.settings import Settings, get_settings_path, load_settings

PREFIX = linux_files.SHELL_PREFIX_VARIABLE


class SetupCase(MemoryCase):
    has_systemd = False

    def setUp(self):
        super().setUp()
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        self.set_systemd(self.has_systemd)
        self.start_patch(mock.patch.object(setup_limits, "get_system", lambda: self.system))
        self.reload = self.start_patch(mock.patch.object(setup_limits, "reload_systemd", return_value=[]))
        self.start_patch(mock.patch.object(setup_limits, "read_ended_commands", lambda: []))
        self.start_patch(mock.patch.object(linux_files, "read_terminal_prefix", lambda: "ptyxis-spawn-"))
        self.start_patch(mock.patch.object(setup_limits.shutil, "which", lambda name: f"/bin/{name}"))
        self.claude_settings = self.home / ".claude" / "settings.json"

    def run_setup(self, *arguments):
        return self.run_main(setup_limits, *arguments)

    def write_claude_settings(self, settings):
        self.claude_settings.parent.mkdir(exist_ok=True)
        self.claude_settings.write_text(json.dumps(settings), encoding="utf-8")

    def read_claude_settings(self):
        return json.loads(self.claude_settings.read_text(encoding="utf-8"))

    def list_files(self):
        return {path.relative_to(self.home).as_posix() for path in self.home.rglob("*") if path.is_file()}


class EverySystemTest(SetupCase):
    def test_on_writes_the_limits_and_the_command_and_leaves_claude_settings_alone(self):
        self.assertEqual(self.run_setup("on")[0], 0)
        launchers = {".local/bin/heavy", ".local/bin/heavy.cmd"} if sys.platform == "win32" else {".local/bin/heavy"}
        self.assertEqual(self.list_files(), {".config/memory-guard/settings.json", *launchers})
        self.assertEqual(load_settings(1).jobs_gb, 9)

    def test_on_keeps_earlier_values_that_are_not_named(self):
        self.run_setup("on", "--jobs", 7, "--free", 3)
        self.run_setup("on", "--jobs", 6)
        settings = load_settings(self.system.get_total_bytes())
        self.assertEqual((settings.jobs_gb, settings.free_gb), (6, 3))

    def test_the_written_command_starts_heavy(self):
        self.run_setup("on")
        launcher = self.home / ".local" / "bin" / ("heavy.cmd" if sys.platform == "win32" else "heavy")
        result = subprocess.run([str(launcher), "--list"], capture_output=True, text=True, check=False)
        self.assertEqual((result.returncode, result.stdout), (0, "no heavy job is running\n"), result.stderr)

    def test_the_written_command_starts_heavy_from_folders_with_special_letters(self):
        home = self.home / "Jürgen"
        skill = home / "50% done" / "memory-guard"
        shutil.copytree(SKILL, skill, ignore=shutil.ignore_patterns("tests", "__pycache__"))
        os.environ.update(HOME=str(home), USERPROFILE=str(home))
        with mock.patch.object(setup_limits, "SKILL", skill):
            self.run_setup("on")
        launcher = home / ".local" / "bin" / ("heavy.cmd" if sys.platform == "win32" else "heavy")
        result = subprocess.run([str(launcher), "--list"], capture_output=True, text=True, check=False)
        self.assertEqual((result.returncode, result.stdout), (0, "no heavy job is running\n"), result.stderr)

    @unittest.skipIf(sys.platform == "win32", "Windows cannot start the shell script that stands for python3")
    def test_the_command_starts_another_python_only_when_its_own_is_gone(self):
        project_python = self.home / "project" / "python3"
        project_python.parent.mkdir()
        project_python.write_text("#!/bin/sh\necho python of the project\n", encoding="utf-8")
        project_python.chmod(0o755)
        search_path = f"{project_python.parent}{os.pathsep}{os.environ['PATH']}"
        cases = {sys.executable: "no heavy job is running\n", str(self.home / "gone"): "python of the project\n"}
        for python, expected in cases.items():
            with self.subTest(python=python), mock.patch.dict(os.environ, {"PATH": search_path}):
                with mock.patch.object(setup_limits.sys, "executable", python):
                    self.run_setup("on")
                launcher = self.home / ".local" / "bin" / "heavy"
                result = subprocess.run([str(launcher), "--list"], capture_output=True, text=True, check=False)
                self.assertEqual(result.stdout, expected, result.stderr)

    def test_on_says_when_the_command_for_powershell_cannot_work(self):
        launcher = self.home / ".local" / "bin" / "heavy.cmd"
        for command, has_note in (("@heavy", False), ("@C:/Büro/heavy", True)):
            files = {launcher: linux_files.MARKER + command}
            with self.subTest(command=command), mock.patch.object(setup_limits, "build_launchers", return_value=files):
                self.assertEqual("not in PowerShell and cmd" in self.run_setup("on")[1], has_note)

    def test_status_accepts_a_command_that_another_python_wrote(self):
        with mock.patch.object(setup_limits.sys, "executable", str(self.home / "other" / "python3")):
            self.run_setup("on")
        self.assertNotIn("problem:", self.run_setup("status")[1])

    def test_a_value_out_of_range_changes_nothing(self):
        code, _, errors = self.run_setup("on", "--jobs", 0)
        self.assertEqual(code, 1)
        self.assertIn("jobs_gb is a whole number from 1, not 0", errors)
        self.assertEqual(self.list_files(), set())

    @unittest.skipUnless(sys.platform == "linux", "only Linux keeps jobs on chosen processors")
    def test_processors_that_jobs_cannot_run_on_change_nothing(self):
        for cpu_list in ("abc", "99999", "-1"):
            with self.subTest(cpu_list=cpu_list):
                code, _, errors = self.run_setup("on", f"--cpus={cpu_list}")
                self.assertEqual(code, 1)
                self.assertIn(f'heavy jobs cannot run on the processors "{cpu_list}" (taskset: ', errors)
                self.assertEqual(self.list_files(), set())

    @unittest.skipUnless(sys.platform == "linux", "only Linux keeps jobs on chosen processors")
    def test_an_empty_list_stands_for_all_processors(self):
        processor = str(min(os.sched_getaffinity(0)))
        for cpu_list in (processor, ""):
            with self.subTest(cpu_list=cpu_list):
                self.assertEqual(self.run_setup("on", "--cpus", cpu_list)[0], 0)
                self.assertEqual(load_settings(1).cpu_list, cpu_list)

    def test_on_does_not_replace_a_heavy_command_of_someone_else(self):
        launcher = self.home / ".local" / "bin" / "heavy"
        launcher.parent.mkdir(parents=True)
        launcher.write_text("#!/bin/sh\necho mine\n", encoding="utf-8")
        code, _, errors = self.run_setup("on")
        self.assertEqual(code, 1)
        self.assertIn(str(launcher), errors)
        self.assertEqual(self.list_files(), {".local/bin/heavy"})
        self.assertIn("echo mine", launcher.read_text(encoding="utf-8"))

    def test_off_removes_everything_on_wrote(self):
        self.run_setup("on", "--jobs", 7)
        code, output, _ = self.run_setup("off")
        self.assertEqual((code, self.list_files()), (0, set()))
        self.assertIn('"jobs_gb": 7', output)

    def test_off_without_on_says_so(self):
        self.assertEqual(self.run_setup("off"), (0, "the memory limits were not on\n", ""))

    def test_status_names_the_limits_and_the_running_jobs(self):
        self.assertIn("are off", self.run_setup("status")[1])
        self.run_setup("on", "--jobs", 8)
        self.add_running_job("unity", 6, used_gb=4.5)
        output = self.run_setup("status")[1]
        self.assertIn("--jobs 8: heavy jobs use at most 8 GB together", output)
        self.assertIn("unity (reserves 6 GB, uses 4.5 GB)", output)
        self.assertNotIn("problem:", output)

    def test_status_names_a_command_that_points_elsewhere(self):
        self.run_setup("on")
        launcher = self.home / ".local" / "bin" / "heavy"
        launcher.write_text("old", encoding="utf-8")
        self.assertIn(f"problem: {launcher} is missing or differs", self.run_setup("status")[1])

    def test_propose_changes_nothing(self):
        code, output, _ = self.run_setup("propose")
        self.assertEqual((code, self.list_files()), (0, set()))
        self.assertIn("memory: 16.0 GB, 12.0 GB available", output)
        self.assertIn("--jobs 9:", output)


class SystemdFilesTest(SetupCase):
    has_systemd = True

    def test_on_limits_every_command_and_protects_the_terminal(self):
        self.write_claude_settings({"model": "opus", "env": {"NAME": "ü"}})
        self.run_setup("on", "--jobs", 8, "--command", 5, "--swap", 4)
        units = self.home / ".config" / "systemd" / "user"
        slice_lines = (units / "app-claude.slice").read_text(encoding="utf-8").splitlines()
        self.assertIn("MemoryMax=8G", slice_lines)
        self.assertIn("MemorySwapMax=4G", slice_lines)
        terminal = units / "ptyxis-spawn-.scope.d" / "memory-guard.conf"
        self.assertIn("ManagedOOMPreference=avoid", terminal.read_text(encoding="utf-8"))
        prefix = self.home / ".local" / "bin" / "claude-limited"
        self.assertIn("-p MemoryMax=5G ", prefix.read_text(encoding="utf-8"))
        self.assertEqual(self.read_claude_settings(), {"model": "opus", "env": {"NAME": "ü", PREFIX: str(prefix)}})
        self.reload.assert_called_once()

    def test_off_restores_claude_settings_and_keeps_the_file_that_running_sessions_use(self):
        for before in ({"model": "opus"}, {"model": "opus", "env": {"NAME": "value"}}):
            with self.subTest(before=before):
                self.write_claude_settings(before)
                self.run_setup("on")
                output = self.run_setup("off")[1]
                self.assertEqual(self.read_claude_settings(), before)
                self.assertEqual(self.list_files(), {
                    ".claude/settings.json", ".claude/settings.json.before-memory-guard", ".local/bin/claude-limited",
                })
                self.assertIn("claude-limited: running sessions still start their commands through it", output)
                backup = self.claude_settings.with_name("settings.json.before-memory-guard")
                self.assertEqual(json.loads(backup.read_text(encoding="utf-8")), before)
                self.assertIn(f"kept {backup}", output)

    def test_off_reports_what_it_removed_when_systemd_does_not_answer(self):
        self.run_setup("on")
        self.reload.return_value = ["note: systemd did not answer"]
        code, output, _ = self.run_setup("off")
        self.assertEqual(code, 0)
        self.assertIn("app-claude.slice\n", output)
        self.assertIn("note: systemd did not answer\n", output)
        self.assertIn("claude-limited: running sessions", output)

    def test_on_names_missing_terminal_protection_only_while_no_file_gives_it(self):
        with mock.patch.object(linux_files, "read_terminal_prefix", lambda: None):
            self.assertIn("terminals get no protection", self.run_setup("on")[1])
        self.assertNotIn("terminals get no protection", self.run_setup("on")[1])
        with mock.patch.object(linux_files, "read_terminal_prefix", lambda: None):
            self.assertNotIn("terminals get no protection", self.run_setup("on")[1])

    def test_a_full_disk_leaves_claude_settings_as_they_were(self):
        self.write_claude_settings({"model": "opus"})
        with mock.patch.object(setup_limits, "write_whole_file", side_effect=OSError(28, "No space left on device")):
            code, _, errors = self.run_setup("on")
        self.assertEqual(code, 1)
        self.assertIn("No space left on device; solve this and run the same action again", errors)
        self.assertEqual(self.read_claude_settings(), {"model": "opus"})

    def test_on_stops_before_any_change_when_it_cannot_set_up_claude(self):
        cases = {
            '{"env": {"%s": "/other"}}' % PREFIX: "already sets " + PREFIX,
            "{": "is not valid JSON",
            '{"env": []}': "is no Claude Code settings file",
        }
        self.claude_settings.parent.mkdir()
        for text, reason in cases.items():
            with self.subTest(text=text):
                self.claude_settings.write_text(text, encoding="utf-8")
                code, _, errors = self.run_setup("on")
                self.assertEqual(code, 1)
                self.assertIn(reason, errors)
                self.assertEqual(self.list_files(), {".claude/settings.json"})
                self.assertEqual(self.claude_settings.read_text(encoding="utf-8"), text)

    def test_status_names_a_missing_setting(self):
        self.run_setup("on")
        self.assertNotIn("problem:", self.run_setup("status")[1])
        self.write_claude_settings({})
        self.assertIn(f"problem: {PREFIX} is not set", self.run_setup("status")[1])


@unittest.skipIf(sys.platform == "win32", "Windows cannot start the shell script that stands for systemctl")
class ReloadSystemdTest(MemoryCase):
    def reload_with(self, script):
        command = self.home / "bin" / "systemctl"
        command.parent.mkdir(exist_ok=True)
        command.write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
        command.chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": str(command.parent)}):
            return setup_limits.reload_systemd()

    def test_a_systemd_that_answers_needs_no_note(self):
        self.assertEqual(self.reload_with("exit 0"), [])

    def test_the_note_names_the_reason(self):
        self.assertIn("(Failed to connect to bus)", self.reload_with("echo Failed to connect to bus >&2; exit 1")[0])
        self.assertIn("(exit code 3)", self.reload_with("exit 3")[0])

    def test_a_missing_systemctl_gives_a_note(self):
        with mock.patch.dict(os.environ, {"PATH": str(self.home)}):
            self.assertIn("systemctl", setup_limits.reload_systemd()[0])


class TerminalPrefixTest(unittest.TestCase):
    def test_terminals_are_recognised_by_the_name_of_their_unit(self):
        apps = "0::/user.slice/user-1000.slice/user@1000.service/app.slice/"
        cases = {
            "ptyxis-spawn-6b50d660-01bd-4351-a9f7-ea5b57e4d167.scope": "ptyxis-spawn-",
            "vte-spawn-6b50d660-01bd-4351-a9f7-ea5b57e4d167.scope": "vte-spawn-",
            "app-gnome-kitty-12345.scope": "app-gnome-kitty-",
            "app-claude.slice/run-p2463223-i6662387.scope": None,
            "app-claude.slice/heavy-6g-unity-123.scope": None,
            "session-4.scope": None,
            "ssh.service": None,
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(linux_files.find_terminal_prefix(f"{apps}{name}\n"), expected)


@unittest.skipUnless(sys.platform == "linux" and shutil.which("bash"), "claude-limited is a Linux script")
class ShellPrefixTest(MemoryCase):
    COMMAND = "echo 'a  b' | cat; exit 4"
    # Claude Code loads a snapshot of the user's shell before each command of the Bash tool.
    COMMAND_WITH_SNAPSHOT = f"source /dev/null shell-snapshots; {COMMAND}"

    def setUp(self):
        super().setUp()
        runtime = self.home / "run"
        limits = Settings(jobs_gb=8, free_gb=2, command_gb=6, swap_gb=6)
        self.script = self.home / "claude-limited"
        self.script.write_text(linux_files.build_shell_prefix(limits).replace("/run/user/$UID", str(runtime)),
                               encoding="utf-8")
        self.connection = runtime / "systemd" / "private"
        self.connection.parent.mkdir(parents=True)
        self.options = self.home / "options"
        systemd_run = self.home / "bin" / "systemd-run"
        systemd_run.parent.mkdir()
        systemd_run.write_text(
            f"#!/bin/bash\nwhile [[ $1 != -- ]]; do echo \"$1\" >> '{self.options}'; shift; done\nshift\nexec \"$@\"\n",
            encoding="utf-8",
        )
        systemd_run.chmod(0o755)
        os.environ["PATH"] = f"{systemd_run.parent}{os.pathsep}{os.environ['PATH']}"

    def start_systemd(self):
        connection = socket.socket(socket.AF_UNIX)
        self.addCleanup(connection.close)
        connection.bind(str(self.connection))

    def run_script(self, command):
        """Returns the options that systemd-run got, none when the command ran without it."""
        result = subprocess.run(["bash", str(self.script), command], capture_output=True, text=True, check=False)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (4, "a  b\n", ""))
        return self.options.read_text(encoding="utf-8").splitlines() if self.options.exists() else []

    def test_a_command_of_the_bash_tool_runs_under_its_limit(self):
        self.start_systemd()
        options = self.run_script(self.COMMAND_WITH_SNAPSHOT)
        self.assertIn("MemoryMax=6G", options)
        self.assertIn(f"--slice={systemd.SLICE}", options)

    def test_a_command_without_a_shell_snapshot_runs_unchanged(self):
        self.start_systemd()
        self.assertEqual(self.run_script(self.COMMAND), [])

    def test_a_command_runs_without_a_limit_while_systemd_does_not_run(self):
        self.assertEqual(self.run_script(self.COMMAND_WITH_SNAPSHOT), [])


class EndedJobsTest(MemoryCase):
    def test_a_line_of_the_linux_log_is_shortened(self):
        line = ("2026-12-27T01:57:42+01:00 host kernel: Memory cgroup out of memory: Killed process 2568079 (python3) "
                "total-vm:7292408kB, anon-rss:1033952kB, file-rss:7032kB")
        self.assertEqual(setup_limits.shorten_kill_line(line), "2026-12-27 01:57 python3 at 1.0 GB")

    def test_the_newest_ended_jobs_are_listed_oldest_first(self):
        with jobs.hold_queue():
            pass
        for number in range(25):
            jobs.log_ended_job(f"job {number}")
        lines = [line.split(" ", 2)[2] for line in setup_limits.read_ended_commands()]
        self.assertEqual(lines, [f"job {number}" for number in range(20, 25)])
        self.assertFalse(get_settings_path().exists())


if __name__ == "__main__":
    unittest.main()
