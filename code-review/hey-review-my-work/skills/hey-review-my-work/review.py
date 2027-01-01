#!/usr/bin/env python3
"""Work folder, snapshot worktree or folder copy and fix patches for a verified review of code and other work.

Commands (run inside the reviewed repository or folder):
  init [--base REF | --since TREEISH | --mr N [--remote NAME] | --whole | --fixes] [--path P ...]
                     (moves the earlier reviews of this checkout to _done/ in the work base, without their
                      worktrees and scratch files, except a review another running Claude Code session holds,
                      which it prints as a held: line; names the newest archived review that shares a file and has
                      open findings. --fixes reviews everything changed since the open review, or the --work one,
                      began: its applied fixes. Without an open review it takes the closed one whose fixes still
                      need a review, or lists them when there are several)
  estimate [--base REF | --since TREEISH | --whole] [--path P ...]  (sizes a review without starting one)
  list               (the files of the review again, with class, lens, reading units and size)
  criteria [FILE [--draft]]  (lists the project's saved field criteria, or checks one criteria file)
  earlier            (the open findings of the earlier review init named)
  finish [--unreviewed REASON]
                     (moves the review to _done/ now, without its worktrees and scratch files, and prints its new
                      folder and state; refused while its worktree has unsaved edits, and while applied fixes have no
                      finished review, unless --unreviewed says why)
  status             (state: none, in-progress, findings-open, fixed, or outdated for a review recorded by the
                      earlier hey-review-my-work, which only status and finish accept; the first status of a
                      Claude Code session records its context size, where the session's first group starts; a
                      held: line per review of this checkout another running session holds)
  take               (inside a Claude Code session: makes it the holder of the --work review, else of the newest
                      review another session holds; that session no longer sees it)
  tree-key
  mark STEP [--candidates C --proofs P]
                     (steps in order: triage, baseline, overview when the triage planned it, group-N in any order,
                      seams, tests when the tests area applies, fixes, report; each refuses before the steps ahead
                      of it are marked. mark overview refuses while review.json has no "structure".
                      mark triage refuses while the triage record lacks a part or a file with a lens is in no
                      group and not excluded; mark group-N needs the candidates noted and proofs run, refuses
                      while an area other than tests lacks a file of group N whose lens it judges in
                      groups[N-1].judged.<area>, and records the group's context growth and sizes at its first
                      mark)
  now STEP [reading | second-reading | proving] [--finding ID]
                     (the step the session works on, for a group what it does there, and for fixes the finding whose
                      fix it works on; mark STEP clears it)
  progress           (for the plugin: the steps of this session's review and their states as JSON; writes nothing)
  auto [on [--max N] | off]   (automatic sessions for this review; off by default; at most N in a row,
                      without --max no limit)
  handoff [--fixes ID ... | --fixes all] [--keep ID ...]
                     (inside a Claude Code session: the plugin clears the context and continues the review when the
                      turn ends; refused while auto is off, after --max N in a row, or when nothing new was saved
                      since the last automatic session: a step, fix, finding, judged file, test check, applied fix
                      or closed finding. After the report it goes on only while a fix the user asked for is open,
                      named once with --fixes, or while applied fixes have no review. It waits for running
                      background work, except the runs named with --keep)
  handoff take --session ID --reason REASON [--empty-answer]  (for the plugin: prints none, go, held or dropped)
  hook stop          (Stop hook: records running background work in the session's handoff marker and asks Claude
                      once about each command that holds the handoff)
  check record COMMAND RESULT [--log FILE] | check list
  artifact SLUG VERSION
  worktree create [--base] [--sparse [PATH ...]] | reset | link PATH ... | remove
                     (--sparse checks out only the review's files and the paths given; outside git: create, reset
                      and remove a folder copy instead)
  patch save ID
  apply ID ... | apply all
  mutate SPEC.json [--timeout SECONDS]
  test-map [--coverage FILE ...]   (lcov or Cobertura XML)
  new-names [--group N] [--nearby]  (declarations on added lines with their kind, marked new word or word in
                      base, with head uses of functions, types, fields and constants, then renamed names and
                      files; a whole review lists the declarations of the files. --nearby: the functions holding a
                      changed line, with their parameters and the names declared inside)
  comments [--group N] [--all | --nearby | --stale-names]  (comment units on added lines, every one in a whole
                      review, by category: code, task, doc, inline; directive and license only counted unless
                      --all. --nearby: unchanged units in and directly above changed functions. --stale-names:
                      comments that still name removed or renamed names or removed string literals)
  structure [--edges]  (links between files, found by path, import and type name in any language: the ones the change
                      adds by folder, with base counts both ways and the instability of both ends, new outside
                      imports and new circles; a whole review lists folders, large and central files, folder links
                      and circles. "not checked" names a language where no link was found)
  removed-names [--data]  (identifiers on deleted lines that the head's source and test files no longer contain,
                      with the new name of a renamed one and the docs and config that still name them; --data:
                      data files too)
  new-warnings --head FILE [--base FILE] [--filter added|file]  (SARIF or "path:line[:col]: text" and
                      "path(line,col): text" warnings of the head run that no base run entry matches by path, rule,
                      message without numbers and line text; kept on added lines or in changed files)
  copies [--group N] [--renamed]  (added runs of 5+ code lines equal to code elsewhere in the head source and
                      test files, whitespace and comments ignored; a whole review compares each file of group N)
  later-fixes        (commits that changed a file after the newest archived review that covered it, fixes by their
                      subject first: bugs that review may have missed)
  co-change [--since DATE]  (history partners of each changed file: at least 5 shared commits and 30 % degree,
                      marked touched or untouched by the change; a whole review lists partners only)

new-names, comments, removed-names and structure print "not checked: no <item> found in <n> files <suffix>" for a
language they have no rules for when its files show no item at all.

--work DIR before the command picks a work folder. The default is the newest review of this checkout; inside a
Claude Code session, the newest one of this checkout the session holds, else the review it holds in another folder,
else the newest one of this checkout no other running session holds.
"""
import argparse
import contextlib
import os
import signal
import sys
from pathlib import Path

# python3 -I, which hooks and hey-lets-work use, leaves the script's own folder out of the import path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from review_tool.checks import run_artifact, run_check, run_tree_key  # noqa: E402
from review_tool.criteria import run_criteria  # noqa: E402
from review_tool.errors import ReviewError  # noqa: E402
from review_tool.handoff import run_auto, run_handoff, run_hook  # noqa: E402
from review_tool.lifecycle import run_estimate, run_finish, run_init, run_list  # noqa: E402
from review_tool.listings.comments import run_comments  # noqa: E402
from review_tool.listings.copies import run_copies  # noqa: E402
from review_tool.listings.history import run_co_change, run_later_fixes  # noqa: E402
from review_tool.listings.names import run_new_names, run_removed_names  # noqa: E402
from review_tool.listings.structure_listing import run_structure  # noqa: E402
from review_tool.listings.warnings import run_new_warnings  # noqa: E402
from review_tool.mutations import run_mutate  # noqa: E402
from review_tool.patches import run_apply, run_patch  # noqa: E402
from review_tool.processes import STOP_SIGNALS, StopSignal, stop_on_signal, stop_open_children  # noqa: E402
from review_tool.progress import ACTIVITIES, run_now, run_progress, run_status  # noqa: E402
from review_tool.record import run_earlier  # noqa: E402
from review_tool.source_tests import run_test_map  # noqa: E402
from review_tool.steps import run_mark  # noqa: E402
from review_tool.work_folder import find_work, lock_state, run_take  # noqa: E402
from review_tool.worktrees import run_worktree  # noqa: E402


def count_argument(text):
    if not text.isdigit():
        raise argparse.ArgumentTypeError(f"{text} is not a count (0 or more)")
    return int(text)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--work", help="work folder; default: the review this Claude Code session holds, else the "
                        "newest review of this checkout no other running session holds")
    commands = parser.add_subparsers(dest="command_name", required=True)

    init = commands.add_parser("init", help="create a work folder and list the changed files")
    target = init.add_mutually_exclusive_group()
    target.add_argument("--base", help="review changes since the merge base with REF")
    target.add_argument("--since", metavar="TREEISH", help="review changes since exactly this commit or tree")
    target.add_argument("--mr", type=int, help="review GitHub pull request or GitLab merge request N")
    target.add_argument("--whole", action="store_true", help="review every file as new work")
    target.add_argument("--fixes", action="store_true",
                        help="review everything changed since the open review, or without one the closed review whose "
                             "fixes still need a review, began: its applied fixes")
    init.add_argument("--remote", default="origin", help="remote of the merge request")
    init.add_argument("--path", nargs="+", default=[], help="limit the review to these paths")
    init.set_defaults(handler=run_init)

    estimate = commands.add_parser("estimate", help="size a review of the target without starting one")
    estimate_target = estimate.add_mutually_exclusive_group()
    estimate_target.add_argument("--base", help="size the changes since the merge base with REF")
    estimate_target.add_argument(
        "--since", metavar="TREEISH", help="size the changes since exactly this commit or tree",
    )
    estimate_target.add_argument("--whole", action="store_true", help="size every file as new work")
    estimate.add_argument("--path", nargs="+", default=[], help="limit the estimate to these paths")
    estimate.set_defaults(handler=run_estimate, mr=None, remote="origin")

    commands.add_parser("list", help="list the files of the review again").set_defaults(handler=run_list)
    criteria = commands.add_parser("criteria", help="list the project's saved field criteria, or check one file")
    criteria.add_argument("file", nargs="?", help="a criteria file to check")
    criteria.add_argument("--draft", action="store_true", help="the file is a draft, not approved yet")
    criteria.set_defaults(handler=run_criteria)

    commands.add_parser("status", help="show the state of the review").set_defaults(handler=run_status)
    commands.add_parser("tree-key", help="print the hash of the working state").set_defaults(handler=run_tree_key)

    commands.add_parser(
        "earlier", help="list the open findings of the earlier review init found"
    ).set_defaults(handler=run_earlier)
    finish = commands.add_parser("finish", help="archive the review to _done/ without its worktrees and scratch files")
    finish.add_argument("--unreviewed", metavar="REASON", help="why the applied fixes get no review of their own")
    finish.set_defaults(handler=run_finish)
    commands.add_parser(
        "take", help="make this Claude Code session the holder of a review another session holds"
    ).set_defaults(handler=run_take)

    mark = commands.add_parser("mark", help="record a finished step")
    mark.add_argument("step", help="triage, baseline, overview, group-N, seams, tests, fixes or report")
    mark.add_argument("--candidates", type=count_argument, help="group-N: candidates noted in the group")
    mark.add_argument("--proofs", type=count_argument, help="group-N: proofs run for them")
    mark.set_defaults(handler=run_mark, changes_state=True)

    now = commands.add_parser("now", help="record the step the session works on, for the plan panel")
    now.add_argument("step", help="overview, group-N, seams, tests, fixes or report")
    now.add_argument("activity", nargs="?", choices=ACTIVITIES, help="group-N: what the session does there")
    now.add_argument("--finding", metavar="ID", help="fixes: the finding whose fix the session works on")
    now.set_defaults(handler=run_now, changes_state=True)
    commands.add_parser(
        "progress", help="print where this session's review stands as JSON, for the plugin; changes nothing"
    ).set_defaults(handler=run_progress)

    auto = commands.add_parser("auto", help="show or switch automatic sessions for this review")
    auto.add_argument("action", nargs="?", choices=["on", "off", "show"], default="show")
    auto.add_argument("--max", type=int, help="on: automatic sessions in a row; no limit without it")
    auto.set_defaults(handler=run_auto, changes_state=True)

    handoff = commands.add_parser("handoff", help="let the plugin start the next session when this turn ends")
    handoff.add_argument("action", nargs="?", choices=["set", "take"], default="set")
    handoff.add_argument("--session", help="take: the Claude Code session id")
    handoff.add_argument("--reason", help="take: why the turn ended (answer, aborted, refusal, error), or reload"
                                          " when the plugin was loaded")
    handoff.add_argument("--empty-answer", action="store_true", help="take: the turn ended without answer text")
    handoff.add_argument("--fixes", nargs="+", metavar="ID",
                         help="set: the open findings the user asked to fix, or all, for a session that ends while"
                              " fixes are applied")
    handoff.add_argument("--keep", nargs="+", default=[], metavar="ID",
                         help="set: background runs that stay open, by the ID the Bash tool gave, such as a server")
    handoff.set_defaults(handler=run_handoff)

    hook = commands.add_parser("hook", help="Claude Code hook: record running background work for a handoff")
    hook.add_argument("event", choices=["stop"])
    hook.set_defaults(handler=run_hook)

    check = commands.add_parser("check", help="record or list check results for the current code")
    check.add_argument("action", choices=["record", "list"])
    check.add_argument("command", nargs="?")
    check.add_argument("result", nargs="?")
    check.add_argument(
        "--log", help="reuse a check that ran outside the review: refused when a file is newer than this log "
        "(a file deleted after the log goes unseen)",
    )
    check.set_defaults(handler=run_check, changes_state=True)

    artifact = commands.add_parser("artifact", help="record the published report")
    artifact.add_argument("slug")
    artifact.add_argument("version")
    artifact.set_defaults(handler=run_artifact, changes_state=True)

    worktree = commands.add_parser(
        "worktree", help="manage the snapshot worktree and the base worktree, or outside git the folder copy",
    )
    worktree.add_argument("action", choices=["create", "reset", "link", "remove"])
    worktree.add_argument("paths", nargs="*", help="link: repository-relative paths to symlink from the user's "
                                                   "repository")
    worktree.add_argument(
        "--base", action="store_true",
        help="create: also a worktree at the base commit, for checks on both sides; remove clears both",
    )
    worktree.add_argument(
        "--sparse", nargs="*", metavar="PATH",
        help="create: check out only the review's files and these paths, for a large repository; run again with "
             "more paths to add them",
    )
    worktree.set_defaults(handler=run_worktree, changes_state=True)

    patch = commands.add_parser("patch", help="save the worktree or folder copy changes as a fix patch")
    patch.add_argument("action", choices=["save"])
    patch.add_argument("id")
    patch.set_defaults(handler=run_patch, changes_state=True)

    apply = commands.add_parser("apply", help="apply saved fix patches to the user's files")
    apply.add_argument("ids", nargs="+", metavar="ID")
    apply.set_defaults(handler=run_apply, changes_state=True)

    mutate = commands.add_parser("mutate", help="run mutations in the worktree and record caught or survived")
    mutate.add_argument("spec", help="JSON list of {group, path, find, replace, command, note}")
    mutate.add_argument("--timeout", type=int, default=600, help="seconds per command (default 600)")
    mutate.set_defaults(handler=run_mutate)

    test_map = commands.add_parser("test-map", help="map each grouped source file to the tests that refer to it")
    test_map.add_argument("--coverage", nargs="+", default=[], help="lcov or Cobertura XML coverage reports")
    test_map.set_defaults(handler=run_test_map, changes_state=True)

    new_names = commands.add_parser(
        "new-names", help="list the declarations on added lines, each marked new word or word in base; "
        "in a whole review, the names the files declare",
    )
    new_names.add_argument("--group", type=int, help="only the files of reading group N")
    new_names.add_argument(
        "--nearby", action="store_true",
        help="list instead the functions holding a changed line, with their parameters and untouched names",
    )
    new_names.set_defaults(handler=run_new_names)
    comments = commands.add_parser(
        "comments", help="list comment units by category: on added lines, or every one in a whole review",
    )
    comments.add_argument("--group", type=int, help="only the files of reading group N")
    listing = comments.add_mutually_exclusive_group()
    listing.add_argument("--all", action="store_true", help="also list directive and license comments")
    listing.add_argument(
        "--nearby", action="store_true", help="list instead the unchanged comments in and above changed functions",
    )
    listing.add_argument(
        "--stale-names", action="store_true",
        help="list instead the comments that still name removed or renamed names or removed literals",
    )
    comments.set_defaults(handler=run_comments)
    structure_listing = commands.add_parser(
        "structure", help="list the links between files and folders the change adds; in a whole review, folders, "
                          "large and central files, links and circles",
    )
    structure_listing.add_argument("--edges", action="store_true", help="whole review: list every folder link")
    structure_listing.set_defaults(handler=run_structure)
    removed_names = commands.add_parser(
        "removed-names", help="list the declarations on deleted lines whose name the head code no longer contains",
    )
    removed_names.add_argument(
        "--data", action="store_true", help="also search data files up to 2 MB for the names (slower)",
    )
    removed_names.set_defaults(handler=run_removed_names)
    new_warnings = commands.add_parser(
        "new-warnings", help="list the warnings of a linter, type checker or analyser run that the base run lacks",
    )
    new_warnings.add_argument("--head", required=True, help="SARIF or text warnings of the run on the head")
    new_warnings.add_argument("--base", help="SARIF or text warnings of the run on the base")
    new_warnings.add_argument(
        "--filter", choices=["added", "file"],
        help="keep warnings on added lines (default) or anywhere in the changed files; refused in a whole review",
    )
    new_warnings.set_defaults(handler=run_new_warnings)
    copies = commands.add_parser(
        "copies", help="list added code blocks with 5 or more code lines equal to code elsewhere in the head",
    )
    copies.add_argument("--group", type=int, help="only the files of reading group N; needed in a whole review")
    copies.add_argument("--renamed", action="store_true", help="also count copies whose names and numbers differ")
    copies.set_defaults(handler=run_copies)
    commands.add_parser(
        "later-fixes",
        help="list the commits, fixes first, that changed files after the archived review that covered them",
    ).set_defaults(handler=run_later_fixes)
    co_change = commands.add_parser(
        "co-change", help="list files that changed together with each changed file in the history",
    )
    co_change.add_argument("--since", default="2 years ago", help="history window (default: 2 years ago)")
    co_change.set_defaults(handler=run_co_change)
    return parser


def install_signal_handlers():
    for signal_number in STOP_SIGNALS:
        signal.signal(signal_number, stop_on_signal)


def end_by_signal(signal_number):
    """Ends review.py by the signal that stopped it, so its caller sees a death by that signal, not an exit code."""
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(OSError, ValueError):
            stream.flush()
    if os.name == "nt":
        sys.exit(128 + signal_number)
    signal.signal(signal_number, signal.SIG_DFL)
    os.kill(os.getpid(), signal_number)


def main():
    with contextlib.suppress(AttributeError):
        sys.stdout.reconfigure(errors="replace")
    install_signal_handlers()
    try:
        arguments = build_parser().parse_args()
        if getattr(arguments, "changes_state", False):
            with lock_state(find_work(arguments)):
                arguments.handler(arguments)
        else:
            arguments.handler(arguments)
    except ReviewError as error:
        print(f"error: {error}", file=sys.stderr)
        sys.exit(2)
    except StopSignal as stop:
        stop_open_children()
        end_by_signal(stop.signal_number)


if __name__ == "__main__":
    main()
