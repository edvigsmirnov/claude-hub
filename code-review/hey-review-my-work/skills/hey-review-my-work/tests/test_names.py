"""Tests for review_tool/listings/names.py: python3 -m unittest discover -s tests"""
import contextlib
import json
import os
import select
import shutil
import signal
import subprocess
import sys
import unittest
from pathlib import Path

from review_case import SCRIPT, RepositoryTestCase


class NameListingTest(RepositoryTestCase):
    def test_new_names_lists_declarations_on_added_lines_with_base_mark(self):
        self.commit_files({"src/store.py": "data = {}\ncount = 0\n"})
        self.write("src/app.py", (
            "def run():\n    return 2\n# prose_words in a comment\ndata = 1\nlabel = 'string_word\\tsecond_word'\n"
            "\n\ndef fresh_helper(count):\n    return count\n"
        ))
        self.init_review("--base", "HEAD", "--path", "src/app.py")

        output = self.review("new-names")

        self.assertEqual(output.splitlines(), [
            "new names: 4 declared on added lines, 2 new words",
            "  data  variable  word in base (1 files)  src/app.py:4",
            "  label  variable  new word  src/app.py:5",
            "  fresh_helper  function  new word  uses 0  src/app.py:8",
            "  count  parameter  word in base (1 files)  src/app.py:8",
        ])

    def test_new_names_marks_exactly_new_words_among_thousands(self):
        self.commit_files({"src/base_names.py": "".join(f"BASE_{number} = {number}\n" for number in range(3000))})
        self.write("src/added.py", "".join(f"BASE_{number} = 1\nADDED_{number} = 2\n" for number in range(3000)))
        self.init_review("--base", "HEAD", "--path", "src/added.py")

        output = self.review("new-names").splitlines()

        new_words = {line.split()[0] for line in output if "  new word  " in line}
        self.assertEqual(output[0], "new names: 6000 declared on added lines, 3000 new words")
        self.assertEqual(new_words, {f"ADDED_{number}" for number in range(3000)})

    def test_new_names_word_rule_matches_git_grep_word_search(self):
        base_text = (
            "alphabet = 1\nbeta = 1\ngamma_ray and gammas\nx.delta()\ncall(_eps)\necho $zeta;\necho x$theta;\n"
            "$iota\n"
        )
        self.commit_files({"notes/base_words.txt": base_text})
        self.write("src/names.py", "alpha = 1\nbetamax = 1\ngamma = 1\ndelta = 1\n_eps = 1\niota = 1\n")
        self.write("src/names.php", "<?php\n$zeta = 1;\n$theta = 1;\n")
        self.init_review("--base", "HEAD", "--path", "src/names.py", "src/names.php")
        expected = {
            "alpha": "new word", "betamax": "new word", "gamma": "new word", "delta": "word in base (1 files)",
            "_eps": "word in base (1 files)", "iota": "word in base (1 files)", "$zeta": "word in base (1 files)",
            "$theta": "new word",
        }

        output = self.review("new-names").splitlines()

        marks = {line.split("  ")[1]: line.split("  ")[3] for line in output[1:]}
        self.assertEqual(marks, expected)
        for name, mark in expected.items():
            with self.subTest(name=name):
                grep = subprocess.run(["git", "-C", str(self.repo), "grep", "-q", "-w", "-F", "-e", name, "HEAD"],
                                      env=self.env)
                self.assertEqual(grep.returncode == 0, mark != "new word")

    def test_new_names_reports_data_and_large_files_it_did_not_search(self):
        self.commit_files({
            "data/app.yaml": "handler: data_only_name\n",
            "data/levels.csv": "name,count\ndata_only_name,1\n",
            "src/large.py": "# large_only_name\n" + "X = 1\n" * 360_000,
        })
        self.write("src/app.py", "def run():\n    return 2\n\n\ndata_only_name = 1\nlarge_only_name = 1\n")
        self.init_review("--base", "HEAD", "--path", "src/app.py")

        output = self.review("new-names")

        self.assertEqual(output.splitlines(), [
            "new names: 2 declared on added lines, 2 new words",
            "  data_only_name  variable  new word  src/app.py:5",
            "  large_only_name  variable  new word  src/app.py:6",
            "not searched: data files (2), files over 2 MB (1)",
        ])

    def test_new_names_in_merge_request_mode_reads_pushed_head_only(self):
        self.write("src/app.py", "def run():\n    pushed_total = 2\n    return pushed_total\n")
        self.git(self.repo, "commit", "--quiet", "-m", "pushed change", "--", "src/app.py")
        self.git(self.repo, "push", "--quiet", "origin", "feature:refs/merge-requests/7/head")
        self.write("src/app.py", "def run():\n    local_total = 2\n    return local_total\n")
        self.init_review("--mr", "7")

        output = self.review("new-names")

        self.assertEqual(output.splitlines(), [
            "new names: 1 declared on added lines, 1 new words",
            "  pushed_total  variable  new word  src/app.py:2",
        ])

    def write_blocking_git(self):
        """Puts a git first on PATH whose cat-file --batch writes its PID to a FIFO and blocks; returns the FIFO."""
        real_git = shutil.which("git", path=self.env["PATH"])
        self.assertIsNotNone(real_git, "git is not on PATH")
        folder = self.top / "blocking git"
        folder.mkdir()
        fifo = self.top / "git.pid"
        os.mkfifo(fifo)
        wrapper = folder / "git"
        wrapper.write_text(
            "#!/bin/sh\n"
            'for argument in "$@"; do\n'
            '  if [ "$argument" = --batch ]; then echo $$ > "$PID_FIFO"; exec sleep 300; fi\n'
            "done\n"
            f'exec "{real_git}" "$@"\n'
        )
        wrapper.chmod(0o755)
        self.env.update(PATH=f"{folder}{os.pathsep}{self.env['PATH']}", PID_FIFO=str(fifo))
        return fifo

    def start_blocked_new_names(self):
        """Starts new-names with the blocking git; returns (review process, PID of the blocked git child)."""
        self.write("src/app.py", "def run():\n    blocked_name = 2\n    return blocked_name\n")
        self.init_review("--base", "HEAD", "--path", "src/app.py")
        fifo = self.write_blocking_git()
        reader = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)
        self.addCleanup(os.close, reader)
        # A writer of the test's own keeps the FIFO from reading as ended before the git child opens it.
        idle_writer = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
        self.addCleanup(os.close, idle_writer)
        process = subprocess.Popen([sys.executable, str(SCRIPT), "new-names"], cwd=self.repo, env=self.env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        self.addCleanup(process.stderr.close)
        ready, _writable, _failed = select.select([reader, process.stderr], [], [])
        if reader not in ready:
            process.wait()
            self.fail(f"review.py ended before git cat-file --batch started: {process.stderr.read().decode()}")
        child = int(os.read(reader, 64).decode().strip())
        self.addCleanup(self.kill_if_running, child)
        return process, child

    @staticmethod
    def kill_if_running(pid):
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)

    @staticmethod
    def is_ended_or_killed(pid):
        """Tells whether a process on Linux is gone, a zombie, or holds a pending SIGKILL that ends it."""
        try:
            status = dict(line.split(":\t", 1) for line in Path(f"/proc/{pid}/status").read_text().splitlines()
                          if ":\t" in line)
        # The second error comes from a process that ends between the opening and the reading of the file.
        except (FileNotFoundError, ProcessLookupError):
            return True
        kill_bit = 1 << (signal.SIGKILL - 1)
        pending = int(status["SigPnd"], 16) | int(status["ShdPnd"], 16)
        return status["State"].startswith(("Z", "X")) or bool(pending & kill_bit)

    @unittest.skipIf(os.name == "nt", "the test git is a POSIX shell script")
    def test_new_names_stopped_by_sigterm_stops_its_git_child_and_ends_by_sigterm(self):
        process, child = self.start_blocked_new_names()

        process.send_signal(signal.SIGTERM)

        self.assertEqual(process.wait(), -signal.SIGTERM)
        with self.assertRaises(ProcessLookupError):
            os.kill(child, 0)

    @unittest.skipIf(os.name == "nt", "the test git is a POSIX shell script")
    def test_new_names_stopped_by_sigint_stops_its_git_child_and_ends_by_sigint(self):
        process, child = self.start_blocked_new_names()

        process.send_signal(signal.SIGINT)

        self.assertEqual(process.wait(), -signal.SIGINT)
        with self.assertRaises(ProcessLookupError):
            os.kill(child, 0)

    @unittest.skipUnless(sys.platform.startswith("linux"), "only Linux kills a child when its parent dies")
    def test_new_names_killed_stops_its_git_child(self):
        process, child = self.start_blocked_new_names()

        process.kill()

        self.assertEqual(process.wait(), -signal.SIGKILL)
        self.assertTrue(self.is_ended_or_killed(child), f"git child {child} runs on after review.py was killed")

    def test_new_names_in_whole_review_lists_names_the_group_files_declare(self):
        self.write("src/Dispatch.cs", (
            "public sealed class Dispatcher\n{\n    // speed_note in m/s\n    private float speed = 1f;\n"
            "    public bool Send(Call call, int[] slots)\n    {\n        var url = \"http://x string_word\";\n"
            "        return call.Ready(speed);\n    }\n}\n"
        ))
        self.write("tools/calc.py", (
            "LIMIT = 3  # max_items\n\n\ndef scale(value, *rest, factor=2):\n    \"\"\"Scale value_name.\"\"\"\n"
            "    for item in rest:\n        value += item\n    return lambda extra: extra * factor\n"
        ))
        work, _state = self.init_review("--whole")
        groups = [{"name": "tools", "files": ["src/Dispatch.cs", "tools/calc.py"]},
                  {"name": "app", "files": ["src/app.py"]}]
        (work / "review.json").write_text(json.dumps({"groups": groups}))

        output = self.review("new-names", "--group", "1")

        self.assertEqual(output.splitlines(), [
            "declared names: 13 in 2 files",
            "  Dispatcher  type  uses 0  src/Dispatch.cs:1",
            "  speed  field  uses 1, 0 in tests  src/Dispatch.cs:4",
            "  Send  method  uses 0  src/Dispatch.cs:5",
            "  call  parameter  src/Dispatch.cs:5",
            "  slots  parameter  src/Dispatch.cs:5",
            "  url  variable  src/Dispatch.cs:7",
            "  LIMIT  constant  uses 0  tools/calc.py:1",
            "  scale  function  uses 0  tools/calc.py:4",
            "  value  parameter  tools/calc.py:4",
            "  rest  parameter  tools/calc.py:4",
            "  factor  parameter  tools/calc.py:4",
            "  item  variable  tools/calc.py:6",
            "  extra  parameter  tools/calc.py:8",
        ])

    def list_whole_declared_names(self, path, text):
        """Returns the name lines `new-names` prints for one file in a whole review, without the header and without
        the uses column, which other tests cover."""
        self.write(path, text)
        work, _state = self.init_review("--whole", "--path", path)
        output = self.review("--work", str(work), "new-names").splitlines()
        self.assertTrue(output and output[0].startswith("declared names: "), output)
        return ["  ".join(field for field in line.split("  ") if not field.startswith("uses ")) for line in output[1:]]

    def test_new_names_in_whole_review_gives_each_declaration_its_kind(self):
        cases = {
            "python": ("src/cart.py", (
                "import json as codec\n"
                "MAX_SIZE = 3\n"
                "\n"
                "\n"
                "class Cart:\n"
                "    limit = 2\n"
                "\n"
                "    def total(self, items):\n"
                "        self.count = len(items)\n"
                "        first, *rest = items\n"
                "        squares = [value * value for value in rest]\n"
                "        with open('a') as handle:\n"
                "            match = handle.read()\n"
                "        try:\n"
                "            pass\n"
                "        except ValueError as error:\n"
                "            pass\n"
                "        for key, (entry, [low, high]), cache[slot] in pairs:\n"
                "            pass\n"
                "        result = compute(\n"
                "            retry=True,\n"
                "        )\n"
                "        return squares\n"
                "\n"
                "\n"
                "def helper(amount):\n"
                "    return amount\n"
            ), [
                "  codec  variable  src/cart.py:1",
                "  MAX_SIZE  constant  src/cart.py:2",
                "  Cart  type  src/cart.py:5",
                "  limit  field  src/cart.py:6",
                "  total  method  src/cart.py:8",
                "  items  parameter  src/cart.py:8",
                "  count  field  src/cart.py:9",
                "  first  variable  src/cart.py:10",
                "  rest  variable  src/cart.py:10",
                "  squares  variable  src/cart.py:11",
                "  value  variable  src/cart.py:11",
                "  handle  variable  src/cart.py:12",
                "  match  variable  src/cart.py:13",
                "  error  variable  src/cart.py:16",
                "  key  variable  src/cart.py:18",
                "  entry  variable  src/cart.py:18",
                "  low  variable  src/cart.py:18",
                "  high  variable  src/cart.py:18",
                "  result  variable  src/cart.py:20",
                "  helper  function  src/cart.py:26",
                "  amount  parameter  src/cart.py:26",
            ]),
            "typescript": ("src/client.ts", (
                "const LIMIT = 3;\n"
                "interface Options {\n"
                "    retries?: number;\n"
                "    timeout: number;\n"
                "}\n"
                "class Client {\n"
                "    #controller: AbortController;\n"
                "    private cache = new Map();\n"
                "    constructor(base: string) {}\n"
                "    fetch(path: string): Promise<Response> {\n"
                "        const { headers, body: content } = this.read(path);\n"
                "        const settings = {\n"
                "            method: 'GET',\n"
                "            mode: 'cors',\n"
                "        };\n"
                "        let count = 0;\n"
                "        const parse = (input: string): number => input.length;\n"
                "        return settings;\n"
                "    }\n"
                "}\n"
                "export function build(options: Options) {}\n"
                "export const load = (source: string): string | undefined => {\n"
                "    const trimmed = source.trim();\n"
                "    return trimmed;\n"
                "};\n"
                "export default {\n"
                "    retry: true,\n"
                "};\n"
                "export { load, type Options };\n"
            ), [
                "  LIMIT  constant  src/client.ts:1",
                "  Options  type  src/client.ts:2",
                "  retries  field  src/client.ts:3",
                "  timeout  field  src/client.ts:4",
                "  Client  type  src/client.ts:6",
                "  #controller  field  src/client.ts:7",
                "  cache  field  src/client.ts:8",
                "  base  parameter  src/client.ts:9",
                "  fetch  method  src/client.ts:10",
                "  path  parameter  src/client.ts:10",
                "  headers  variable  src/client.ts:11",
                "  content  variable  src/client.ts:11",
                "  settings  variable  src/client.ts:12",
                "  count  variable  src/client.ts:16",
                "  parse  variable  src/client.ts:17",
                "  input  parameter  src/client.ts:17",
                "  build  function  src/client.ts:21",
                "  options  parameter  src/client.ts:21",
                "  load  constant  src/client.ts:22",
                "  source  parameter  src/client.ts:22",
                "  trimmed  variable  src/client.ts:23",
            ]),
            "csharp": ("src/Dispatcher.cs", (
                "namespace Game.Units\n"
                "{\n"
                "    public class Dispatcher\n"
                "    {\n"
                "        private const int MaxUnits = 4;\n"
                "        private float speed = 1f;\n"
                "        public event Action Finished;\n"
                "        public int Count { get; set; }\n"
                "        public bool Send(Call call, int[] slots)\n"
                "        {\n"
                "            var order = new Order { Target = call, Units = slots };\n"
                "            foreach (KeyValuePair<string, int> entry in pairs) { }\n"
                "            return Ready(order, out var ready);\n"
                "        }\n"
                "    }\n"
                "}\n"
            ), [
                "  Dispatcher  type  src/Dispatcher.cs:3",
                "  MaxUnits  constant  src/Dispatcher.cs:5",
                "  speed  field  src/Dispatcher.cs:6",
                "  Finished  field  src/Dispatcher.cs:7",
                "  Count  field  src/Dispatcher.cs:8",
                "  Send  method  src/Dispatcher.cs:9",
                "  call  parameter  src/Dispatcher.cs:9",
                "  slots  parameter  src/Dispatcher.cs:9",
                "  order  variable  src/Dispatcher.cs:11",
                "  entry  variable  src/Dispatcher.cs:12",
                "  ready  variable  src/Dispatcher.cs:13",
            ]),
            "php": ("src/Order.php", (
                "<?php\n"
                "namespace App\\Models;\n"
                "use App\\Support\\Category;\n"
                "\n"
                "class Order\n"
                "{\n"
                "    const LIMIT = 5;\n"
                "    private $items = [];\n"
                "\n"
                "    public function total($rate, ...$extras)\n"
                "    {\n"
                "        $sum = 0;\n"
                "        foreach ($this->items as $key => $item) {\n"
                "            $sum += $item;\n"
                "        }\n"
                "        if (($cached = $this->read())) {\n"
                "            return $cached;\n"
                "        }\n"
                "        $map = [Category::BUILDING => 1];\n"
                "        return $sum * $rate;\n"
                "    }\n"
                "}\n"
            ), [
                "  Order  type  src/Order.php:5",
                "  LIMIT  constant  src/Order.php:7",
                "  $items  field  src/Order.php:8",
                "  total  method  src/Order.php:10",
                "  $rate  parameter  src/Order.php:10",
                "  $extras  parameter  src/Order.php:10",
                "  $sum  variable  src/Order.php:12",
                "  $key  variable  src/Order.php:13",
                "  $item  variable  src/Order.php:13",
                "  $cached  variable  src/Order.php:16",
                "  $map  variable  src/Order.php:19",
            ]),
        }
        for case, (path, text, expected) in cases.items():
            with self.subTest(case=case):
                self.assertEqual(self.list_whole_declared_names(path, text), expected)

    def test_new_names_with_group_refuses_without_recorded_groups(self):
        self.init_review()
        self.assertIn("record the reading groups in review.json before --group 1",
                      self.read_review_error("new-names", "--group", "1"))

    def test_new_names_counts_head_uses_of_new_functions_split_by_tests(self):
        self.write("src/app.py", (
            "def run():\n    return 2\n\n\ndef helper():\n    return 1\n\n\ndef unused(limit):\n"
            "    total = helper()\n    return total + helper()\n"
        ))
        self.write("tests/test_app.py", "from app import run\n\n\ndef test_helper():\n    assert helper() == 1\n")
        self.init_review("--base", "HEAD", "--path", "src/app.py")

        output = self.review("new-names")

        self.assertEqual(output.splitlines(), [
            "new names: 4 declared on added lines, 4 new words",
            "  helper  function  new word  uses 3, 1 in tests  src/app.py:5",
            "  unused  function  new word  uses 0  src/app.py:9",
            "  limit  parameter  new word  src/app.py:9",
            "  total  variable  new word  src/app.py:10",
        ])

    def test_new_names_pairs_renamed_names_and_lists_renamed_files(self):
        self.commit_files({
            "src/calc.py": (
                "def compute(items):\n    count = len(items)\n    if count > 2:\n        return count\n    return 0\n"
                "\n\ndef pair(a, b):\n    return a + b\n"
            ),
            "src/shapes.py": "".join(f"SHAPE_{number} = {number}\n" for number in range(10)),
        })
        self.write("src/calc.py", (
            "def compute(items):\n    total = len(items)\n    if total > 2:\n        return total\n    return 0\n"
            "\n\ndef pair(x, y):\n    return x + y\n"
        ))
        self.git(self.repo, "mv", "src/shapes.py", "src/forms.py")
        self.init_review("--base", "HEAD", "--path", "src")

        output = self.review("new-names")

        self.assertEqual(output.splitlines(), [
            "new names: 4 declared on added lines, 3 new words",
            "  total  variable  new word  src/calc.py:2",
            "  pair  function  word in base (1 files)  uses 0  src/calc.py:8",
            "  x  parameter  new word  src/calc.py:8",
            "  y  parameter  new word  src/calc.py:8",
            "renamed: 1 names, 1 files",
            "  count -> total  (3 lines)  src/calc.py:2",
            "  src/shapes.py -> src/forms.py",
        ])

    def test_new_names_leaves_out_old_name_that_becomes_two_new_names(self):
        self.commit_files({"src/calc.py": "count = 1\nvalue = count\nother = count\n"})
        self.write("src/calc.py", "count = 1\nvalue = amount\nother = total\n")
        self.init_review("--base", "HEAD", "--path", "src/calc.py")

        output = self.review("new-names")

        self.assertEqual(output.splitlines(), [
            "new names: 2 declared on added lines, 0 new words",
            "  value  variable  word in base (1 files)  src/calc.py:2",
            "  other  variable  word in base (1 files)  src/calc.py:3",
        ])

    def test_new_names_nearby_lists_changed_functions_with_parameters_and_untouched_locals(self):
        self.commit_files({
            "src/flow.py": (
                "def plan(orders, limit):\n    ready = []\n    for order in orders:\n        size = order.size\n"
                "        if size > limit:\n            continue\n        ready.append(order)\n    return ready\n"
                "\n\ndef other():\n    return 1\n"
            ),
            "src/Router.cs": (
                "public class Router\n{\n    public int Route(Call call, int depth)\n    {\n        var hops = 0;\n"
                "        if (call == null)\n        {\n            return hops;\n        }\n"
                "        return hops + depth;\n    }\n}\n"
            ),
        })
        self.write("src/flow.py", (
            "def plan(orders, limit):\n    ready = []\n    for order in orders:\n        size = order.size\n"
            "        if size > limit:\n            continue\n        ready.append(order.id)\n    return ready\n"
            "\n\ndef other():\n    return 1\n"
        ))
        self.write("src/Router.cs", (
            "public class Router\n{\n    public int Route(Call call, int depth)\n    {\n        var hops = 0;\n"
            "        if (call == null)\n        {\n            return hops;\n        }\n"
            "        return hops + depth + 1;\n    }\n}\n"
        ))
        self.init_review("--base", "HEAD", "--path", "src/flow.py", "src/Router.cs")

        output = self.review("new-names", "--nearby")

        self.assertEqual(output.splitlines(), [
            "changed functions: 2",
            "  src/Router.cs:3-11  Route(call, depth)  changed 1 of 9 lines",
            "    hops  variable",
            "  src/flow.py:1-8  plan(orders, limit)  changed 1 of 8 lines",
            "    ready  variable",
            "    order  variable",
            "    size  variable",
        ])

    def test_new_names_nearby_refuses_whole_review(self):
        self.init_review("--whole")
        self.assertIn("a whole review has no changed lines", self.read_review_error("new-names", "--nearby"))

    def commit_renamed_function(self):
        self.commit_files({
            "src/calc.py": (
                "def compute_total(items):\n    return sum(items)\n\n\ndef keep_me():\n    return compute_total([])\n"
            ),
            "src/other.py": "from calc import keep_me\n",
            "docs/usage.md": "Call compute_total for sums.\n",
            "config/app.yaml": "handler: compute_total\n",
            "data/jobs.json": '{"handler": "compute_total"}\n',
        })
        self.write(
            "src/calc.py", "def sum_items(items):\n    return sum(items)\n\n\ndef keep_me():\n    return sum_items([])\n",
        )

    def test_listing_names_a_language_it_found_nothing_in_as_not_checked(self):
        self.commit_files({"src/view.erl": "start() -> ok.\n", "src/old.erl": "stop() -> ok.\n"})
        self.write("src/view.erl", "% view\nstart() -> error.\n")
        (self.repo / "src/old.erl").unlink()
        self.init_review("--base", "HEAD", "--path", "src")
        cases = {
            ("new-names",): ["not checked: no declared name found in 2 files .erl"],
            ("new-names", "--nearby"): ["not checked: no function found in 2 files .erl"],
            ("removed-names",): ["not checked: no declared name found in 2 files .erl"],
            ("comments",): ["not checked: no comment found in 2 files .erl"],
            ("comments", "--nearby"): ["not checked: no function found in 2 files .erl",
                                       "not checked: no comment found in 2 files .erl"],
            ("comments", "--stale-names"): ["not checked: no declared name found in 2 files .erl",
                                            "not checked: no comment found in 2 files .erl"],
        }
        for arguments, expected in cases.items():
            with self.subTest(" ".join(arguments)):
                output = self.review(*arguments).splitlines()
                self.assertEqual(expected, [line for line in output if line.startswith("not checked")])

    def test_listing_of_a_language_it_knows_reports_zero_without_a_not_checked_line(self):
        self.commit_files({"src/main.py": "print(1)\n", "src/tool.rb": "def run\nend\n", "src/data.json": "{}\n"})
        self.write("src/main.py", "print(2)\n")
        self.write("src/tool.rb", "def run\n  1\nend\n")
        self.init_review("--base", "HEAD", "--path", "src/main.py", "--path", "src/tool.rb")

        output = self.review("new-names") + self.review("comments")

        self.assertIn("new names: 0 declared on added lines", output)
        self.assertNotIn("not checked", output)

    def test_removed_names_lists_declarations_gone_from_head_code_with_docs_and_config_hits(self):
        self.commit_renamed_function()
        self.init_review("--base", "HEAD")

        output = self.review("removed-names")

        self.assertEqual(output.splitlines(), [
            "removed names: 1 of 2 declared on deleted lines",
            "  compute_total  function  src/calc.py:1  renamed to sum_items  still in docs, config or data: "
            "docs/usage.md:1 (+1 more)",
            "not searched: data files (1)",
        ])

    def test_removed_names_with_data_option_also_names_data_files(self):
        self.commit_renamed_function()
        self.init_review("--base", "HEAD")

        output = self.review("removed-names", "--data")

        self.assertEqual(output.splitlines(), [
            "removed names: 1 of 2 declared on deleted lines",
            "  compute_total  function  src/calc.py:1  renamed to sum_items  still in docs, config or data: "
            "docs/usage.md:1 (+2 more)",
        ])

    def test_removed_names_skips_comment_words_and_removed_uses(self):
        self.commit_files({
            "src/tools.py": (
                "import json\n\n\ndef old_helper():\n    return 1\n\n\n# Widget handles drawing\ndef keep():\n"
                "    return json.dumps({})\n"
            ),
            "README.md": "# App\n\nCall old_helper first.\n",
        })
        self.write("src/tools.py", "import json\n\n\ndef keep():\n    return 0\n")
        self.init_review("--base", "HEAD", "--path", "src/tools.py")

        output = self.review("removed-names")

        self.assertEqual(output.splitlines(), [
            "removed names: 1 of 1 declared on deleted lines",
            "  old_helper  function  src/tools.py:4  still in docs, config or data: README.md:3",
        ])

    def test_removed_names_searches_a_vendor_folder_the_repository_declares_its_own(self):
        self.commit_files({
            "src/tools.py": "def old_helper():\n    return 1\n\n\ndef keep():\n    return 0\n",
            "vendor/ours/use.py": "from tools import old_helper\n\nold_helper()\n",
            ".gitattributes": "vendor/ours/** -linguist-vendored\n",
        })
        self.write("src/tools.py", "def keep():\n    return 0\n")
        self.init_review("--base", "HEAD", "--path", "src/tools.py")

        output = self.review("removed-names")

        self.assertEqual(output.splitlines()[0], "removed names: 0 of 1 declared on deleted lines")

    def test_removed_names_in_merge_request_mode_reads_pushed_head_only(self):
        self.commit_renamed_function()
        self.git(self.repo, "stash", "--quiet")
        self.git(self.repo, "push", "--quiet", "--force", "origin", "feature:main")
        self.git(self.repo, "stash", "pop", "--quiet")
        self.commit("rename compute_total")
        self.git(self.repo, "push", "--quiet", "origin", "feature:refs/merge-requests/7/head")
        self.write("src/calc.py", "def sum_items(items):\n    return sum(items)\n")
        self.init_review("--mr", "7")

        output = self.review("removed-names")

        self.assertEqual(output.splitlines()[0], "removed names: 1 of 2 declared on deleted lines")
        self.assertNotIn("keep_me", output)

    def test_removed_names_refuses_whole_review(self):
        self.init_review("--whole")
        self.assertIn("a whole review has no base", self.read_review_error("removed-names"))

    @unittest.skipUnless(sys.platform.startswith("linux"), "only Linux keeps file name bytes that are not UTF-8")
    def test_name_listing_reads_file_whose_name_is_not_utf8(self):
        name = self.write_undecodable_name(self.repo)
        self.init_review("--base", "HEAD", "--path", name)

        output = self.review("new-names")

        self.assertEqual(output.splitlines()[:3], [
            "new names: 8 declared on added lines, 8 new words",
            '  CAFE_NAME_1  constant  new word  uses 0  "caf\\351.py":1',
            '  CAFE_NAME_2  constant  new word  uses 0  "caf\\351.py":2',
        ])

    def test_latin1_source_gives_whole_names(self):
        (self.repo / "src/legacy.py").write_bytes("Größe = 1\n".encode("latin-1"))
        self.init_review("--base", "HEAD", "--path", "src/legacy.py")

        output = self.review("new-names")

        self.assertEqual(output.splitlines(), [
            "new names: 1 declared on added lines, 1 new words",
            "  Größe  variable  new word  src/legacy.py:1",
        ])

    def test_utf16_source_change_lists_names_of_decoded_added_line(self):
        (self.repo / "src/wide.cs").write_bytes("class Wide {}\n// WideCount\n".encode("utf-16"))
        self.commit("fixture")
        (self.repo / "src/wide.cs").write_bytes("class Wide {}\n// WideCount\nint WideCount;\n".encode("utf-16"))
        _work, state = self.init_review("--base", "HEAD", "--path", "src/wide.cs")

        output = self.review("new-names")

        self.assertEqual([(entry["added"], entry["deleted"]) for entry in state["files"]], [(1, 0)])
        self.assertEqual(output.splitlines(), [
            "new names: 1 declared on added lines, 0 new words",
            "  WideCount  variable  word in base (1 files)  src/wide.cs:3",
        ])

    def test_utf16_source_added_in_merge_request_lists_decoded_names(self):
        (self.repo / "src/wide.cs").write_bytes("class Wide {}\n".encode("utf-16"))
        self.git(self.repo, "add", "src/wide.cs")
        self.git(self.repo, "commit", "--quiet", "-m", "wide")
        self.git(self.repo, "push", "--quiet", "origin", "HEAD:refs/merge-requests/7/head")
        _work, state = self.init_review("--mr", "7")

        output = self.review("new-names")

        added = {entry["path"]: entry["added"] for entry in state["files"]}
        self.assertEqual(added["src/wide.cs"], 1)
        self.assertEqual([line for line in output.splitlines() if "src/wide.cs" in line],
                         ["  Wide  type  new word  uses 0  src/wide.cs:1"])


if __name__ == "__main__":
    unittest.main()
