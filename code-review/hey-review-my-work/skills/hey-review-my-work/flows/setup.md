# Triage: set up the review with the user

The setup of a new review, step 1 of `SKILL.md`. A continued review never repeats it.

1. Read the target from the request's words ("my branch", "the uncommitted changes", "MR 412", "src/auth",
   "docs/design", "all code", "the whole project") and run `init`:
   - the branch, or no target named: `init` (branch plus uncommitted work against the merge base with the default
     branch);
   - uncommitted changes only: `init --base HEAD`; a ref: `init --base REF`;
   - an MR or PR number: `init --mr N`;
   - "since <commit>", or a tree a hey-lets-work review gate recorded: `init --since TREEISH`, which reviews from
     exactly that commit or tree, with no merge base;
   - "all", "current state", a whole folder or project, a folder outside git or a repository with no base:
     `init --whole`;
   - "the applied fixes" of the open review or, without one, of a closed review: `init --fixes` (`SKILL.md` § 8);
   - add `--path P...` to limit any of these to some paths.
   `estimate` takes the same target options except `--mr` and starts no review: it prints the code and other-work
   sizes and the sessions they need; hey-lets-work review gates call it.
2. `init` always starts a new review: it moves the earlier reviews of this checkout to `_done/` in the work base,
   except those another running Claude Code session holds: they stay open, named on `held:` lines. The new review
   reads nothing from the archived ones unless the Earlier review question says so. It prints the work folder,
   base, and per file its class with the evidence for it (`by` a repository declaration, a test runner's
   configuration or default, the file's content or a saved project rule; `guess:` and the name rule when only the
   file's name or folder suggests it), its marks (`lock`, `fixture`), lens and reading size in tokens (code: the
   whole file, or in a diff its changed functions in full, and a test data file its reading units; other work: its
   reading units), the total and the sessions it needs. A `class guesses` block follows when a class is a guess:
   one line per class, rule and pattern, which triage confirms or corrects. When `init` stops for a missing merge base or unmerged files, tell the user what it printed;
   for the base, offer `--base HEAD` or the base it names. When it prints `its applied fixes were not reviewed:` or
   `its review of applied fixes was not finished:`, ask one question before going on: Review those fixes first
   (recommended; run the command of that line, which archives the review just started, then `SKILL.md` § 8), or Go on with this
   review and leave the fixes unreviewed. When the line says that `init --fixes` cannot do it, ask nothing and tell
   the user in the **Earlier fixes** line of the setup (step 7).
3. Find the task, first match wins: the argument; a plan or task file the repository keeps for this branch or work;
   an issue key in the branch name or commits (read it when an issue-tracker tool is connected); the MR or PR
   description; commit messages. With none, the Goal question asks (offering the purpose the README or the work's own
   docs state). Read the plan's next phases too when the user asks to consider planned work. For code, the kind of
   change decides what the requirement is (`flows/code.md` § Profile, kind table). With the rule
   `writing-standards` in context, also find who reads the work's texts: the plan's `Readers:` line, else the
   audience its documents state, else the repository's developers.
4. Read the project docs: agent instructions (`CLAUDE.md`, `AGENTS.md` and the docs they link for the changed area),
   contributing guide, linter and formatter configs, design docs, specs, team guides. Their rules are the
   conventions, and their terms and decided exceptions are the local ones. Decide here whether the overview of how the
   project is built runs (`areas/structure.md` § When it runs). When it does, leave design docs, decision records and
   architecture docs unread for now; its § Order says when to read them.
5. Read `areas/common.md`. Every file has the lens of its class (`init` prints both). Each guessed
   class is confirmed or corrected through the Classes question; any other class is corrected only with a reason
   (`areas/common.md` § Lenses). Both are recorded in `classMoves` by glob, and a corrected file takes the lens of its new class. A
   cross area joins a file of the other
   lens when its trigger holds (`areas/common.md` § Lenses). Then read `flows/code.md` when the code lens has
   files and `flows/work.md` when the work lens has files, and run the § Triage of each: profile,
   areas and checks for code; fields, criteria files and areas for other work.
6. Split the files into reading groups by cohesion (one module, feature or call chain; one document; one level with
   its data; a feature's code with its design doc), each with a short plain name. A group may mix lenses; each area
   judges only the files of its lens. A group reads at most about 80k tokens of code (no measured source; one group
   of that size fits a session by the context model fitted over 20 review sessions), and `status` gives the
   provisional estimate for other work; the rest of a session's context goes to callers, proofs and notes. Split a
   group larger than that, and order the groups so that related ones share a session; `status` places the groups in
   sessions with the same context model as the stop rule of `SKILL.md` § 3 step 5. Order by risk:
   entry points, external input, player-facing numbers and the parts that hold the task's decisions first; glue
   code, configuration and generated files last; never by path. A file shared by several features may sit in each of
   their groups; its size then counts in each. With more than one session, the review covers every group across
   sessions and never samples to fit one. Every file with a lens sits in a group, or in `excluded` with the reason it
   is not read (a vendored copy, an empty stub, a part the user left out, an office file without a converter). Files
   left out for the same cause get the same reason, word for word, since the report shows one line per reason.
   Generated and binary files are never read. `init` marks lock files `lock`; they are never read, only checked
   against their manifest. A code group that the
   Security threat pass or the Design architecture check marks as high risk gets `"risk": "high"` and a second pass
   (`SKILL.md` § 3).
7. Post the setup, then ask. Start the review only after the answers. A line or sentence in `< >` shows only when its
   condition holds; the numbered steps renumber over the lines shown:

```
**Review setup: <repository or folder>, <what>**

**What:** <scope>. <n> files (+<a> -<d>), mostly <main parts>.
**Kind:** <profile in plain words, such as: a bug fix in released code>.        <code lens>
**Goal:** <what the change should do> (<source>).
**Readers:** <who reads the texts of the work> (<source>).                   <writing-standards in context>
**Fields:** <field>: saved criteria from <date>. <field>: criteria built first.  <work lens with fields>
**Earlier fixes:** the fixes of the last review got no review of their own, since <reason>.  <`init --fixes` cannot do it>

**How the review goes:**
1. Look at how the project is built and compare it with other structures.    <overview>
2. Read the change in <n> parts: <part names>.< It needs <k> sessions.>
   < <part> gets a second reading in a fresh context.>                          <code lens, high-risk group>
3. Check <areas in plain words>.< <Area> is skipped: <reason>.>
4. Check each field against its criteria. You approve new criteria first.      <work lens with fields>
5. Get a starting point: <checks>. <Reused results and why.>                  <code lens>
6. Follow the setup steps in a fresh copy, and judge the tests as a whole.     <whole, code lens>
7. Use the product like its user does, for each main task.                     <Real use: yes>
8. Prove each problem with a run.                                              <code lens only>
   Prove each problem with a run, a calculation or a quote.                    <work lens only>
   Prove code problems with a run. Prove other problems with a run, a calculation or a quote.   <both>
9. Write and test each fix in a separate copy. Your files stay untouched until you ask.
10. Publish a report page and post a numbered summary here.                    <Report page: yes>
    Post a numbered summary here, without a report page.                       <Report page: chat only>
```

   The **What** line names the target read from the request or the menu, so a wrong reading shows before any work.
   Plain words only: no paths, hashes, file lists, commands or tool names; print those on "show details". A limit
   that changes the result goes into its step (outside git: fixes are checked in a folder copy and shown as text).
8. **Questions** go through the question dialog (`AskUserQuestion` in Claude Code), so the user picks an option or
   types an answer. The question text is one short sentence, about 12 words at most, with the one fact the user must
   judge; reasons, costs and consequences go into the option descriptions, one fact each; recommended option first.
   The dialog hides earlier chat text and shows only each option's label and description, so each Scope option's
   description names what that scope covers and its size in parts and sessions. After the answers, post the setup
   with the answers applied. Without a dialog tool, post the setup and a numbered list ending `Reply "go" for the
   recommended answers.` A question the request already answers offers that answer as the recommended one. Never ask
   about tools, methods or which areas are checked.

   When a hey-lets-work task with `Sessions: auto` runs this review, ask none of these questions, since a dialog
   stops the task until somebody answers it. Post the setup and go on with these answers: Scope as the task's plan
   sets it; Goal from the plan; Classes confirmed for this review; Fields only those with saved criteria, naming the
   others in the task's `notes/for-user.md`; no skipped area; Checks and Real use as recommended; Report page as the
   user asked for before, else yes; Sessions automatic, without a limit; Earlier review rechecked.
   - **Scope**, always: "What should the review cover?" The proposed scope (its size in parts and sessions); a
     narrower fit (what it leaves out); "Pick parts" (then the part names as multi-select questions of at most four
     options each).
   - **Goal**, always: "Is this the goal: <goal>?" Yes; "Yes, and check the planned next steps" when a plan has them
     (the plan's next phases count as requirements); with no stage signal for code, "Yes, in released code" and
     "Yes, in unreleased code" (released: compatibility and old data count). The user may type a correction.
   - **Classes**, when `init` printed `class guesses`: "Are these file kinds right: <each pattern and its kind in
     plain words>?", one question for all guesses. Confirm and save (later reviews of this project start from them,
     saved to `.claude/review-criteria/classes.json`, which the project may commit or ignore); Confirm for this
     review; or the user types a correction (a pattern and the kind its files are).
   - **Fields**, when the work lens has a field: "Which fields does the work belong to?" Multi-select, one option
     per proposed field ("Saved criteria from <date> are reused." or "Criteria are built first. You approve
     them."), at most three, and "None" (the general checks only); the user types any other field.
   - **Skipped areas**, when an optional area is skipped: "Check a skipped area anyway?" Multi-select, one option
     per skipped area with its reason, at most four; with more, the four whose reason is weakest, and the user types
     any other.
   - **Checks**, for a slow or heavy check or scan: "Run <check>?" Run once ("Takes about <time>." and "Uses
     <resource>."), or Skip (findings that need it are left out). In a whole review the setup from a fresh copy
     counts as one when its install is slow or large.
   - **Real use**, in a whole review with code when User experience applies: "Use the product like its user does?" Yes
     ("Finds problems no checklist asks for." and "Takes about <time> and <what it needs>."), recommended when the
     product starts here; or Skip (the report says that nobody tried it).
   - **Report page**, always: "Publish a report page?" Yes (recommended; "A page with the evidence of every finding
     and what was checked."), or Chat only ("The numbered summary here is the whole report. The page can still be
     published later.").
   - **Sessions**, when the review has more than one group or session, since a session ends when its context
     fills, whatever the plan says: "The review needs <k> sessions. Start each next one by itself?" I start each
     one (type /hey-review-my-work-fresh-session); Automatically, no limit (each session saves, the plugin clears the
     context and the next one continues; it stops when you are needed and after a session without progress); or
     Automatically, with a limit (it also stops after the number of sessions in a row that the user types).
   - **Earlier review**, when `init` printed an `earlier review:` line: "An earlier review left <k> findings open.
     Recheck them?" Recheck (they are proved again against the current code), or Start fresh (the earlier review is
     not read).
9. The answers are the approval. When Sessions is answered Automatically, run `auto on`, with
   `--max <n>` for a limit. Record the answered triage
   at once at the top level of `<work>/review.json`, so a new session finds it in `status`: `"task"`,
   `"taskSource"`, `"profile"` when the code lens has files (`flows/code.md` § Profile), `"fields"` when the work
   lens has files (empty when none), `"overview": true` when the overview runs, and
   `"criteriaFiles": {"<field>": ".claude/review-criteria/<name>.md"}` for
   the saved criteria each field area applies, `"groups": [{"name": "...",
   "files": ["..."], "judged": {}}]` (`"risk": "high"` only on a high-risk group; `judged` fills during the review),
   `"excluded": {"<path>": "<reason>"}`, `"classMoves": [{"glob": "config/balance/**", "class": "data", "reason":
   "...", "save": true}]` (git wildmatch globs in order, a later entry winning; one entry per guess pattern, with the
   guessed class to confirm it; `"save": true` for the answer Confirm and save and for a correction the user wants
   kept), `"areas": ["task", ...]`, `"areasSkipped": {"performance": "<reason>"}`, with more than one group
   `"sessions": "manual"` or `"auto"`, after an `earlier review:` line `"earlier": "recheck"` or `"fresh"`, and
   after the Real use question `"realUse": true` or `false`, and always `"reportPage": true`, or `false` for Chat
   only. Then,
   per field without saved criteria, build them, ask their approval and save them (`flows/work.md` § Criteria). Then
   run `mark triage`; it refuses and names each missing part, each field area without an approved criteria file, each
   file with a lens in no group and not excluded, each class guess no `classMoves` glob covers, a move whose glob
   matches no file under review, a missing Sessions answer or `auto` with automatic sessions off, and a missing
   Earlier review, Real use or Report page answer. When it passes, it saves the moves marked `"save"` to
   `.claude/review-criteria/classes.json`. Group `n` is the n-th entry; `status` then lists each group's size and
   session and names the next group.
