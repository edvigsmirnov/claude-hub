# Report

The `review.json` contract, its build and the chat summary. Read in `SKILL.md` § 6 and § 7.

## `review.json`

The triage record (`SKILL.md` § 1 step 9) stays at the top level; the report adds the rest:

```json
{
  "title": "<repository> <branch or topic> review",
  "range": "origin/main...feature/x (+ uncommitted)",
  "stats": "9 files, +312 -40",
  "date": "2026-11-22",
  "verdict": "ship | fix-first | rework",
  "summary": "Two sentences: overall state and the most important finding.",
  "task": "What the change should do.",
  "taskSource": "plan file | issue key | MR description | user",
  "profile": { "kinds": ["fix"], "emergency": false, "stage": "released", "field": "brownfield" },
  "fields": ["level design"],
  "criteriaFiles": { "level design": ".claude/review-criteria/level-design.md" },
  "groups": [{ "name": "Session", "files": ["src/auth/session.ts"], "risk": "high",
    "secondPass": "Ran: a second reader on token refresh and logout.", "judged": {} }],
  "structure": {
    "needs": ["Sessions survive a restart of the browser."],
    "asItIs": ["`src/auth` holds sessions, tokens and the admin login. `src/pages` uses it; nothing in `src/auth` uses `src/pages`."],
    "fromScratch": ["One folder per feature, with the shared request code beside them."],
    "options": { "changes": ["Add a login provider", "Change the token format", "Add an audit log"], "rows": [
      { "name": "Now: by layer", "costs": ["3 files in 2 folders", "1 file", "no home yet"] },
      { "name": "By feature", "costs": ["1 folder", "2 files", "1 new folder"] },
      { "name": "Everything in one package", "costs": ["1 file", "1 file", "1 file, 900 lines"] }] },
    "names": ["`src/utils` holds only date code; `src/dates` would say so."],
    "verdicts": [
      { "part": "Folders by layer", "verdict": "keep", "reason": "Changing the token format takes one file here and two by feature." },
      { "part": "Audit log", "verdict": "change-when", "when": "the first event is logged",
        "reason": "Every layer would write to it.", "firstStep": "Create `src/audit` with its one writer.", "files": 1 }]
  },
  "causes": [{ "cause": "Each client keeps its own list of token kinds.", "prevention": "Read the kinds from one list.",
    "findings": ["B1", "D2"] }],
  "sections": {
    "task": { "checked": ["what was checked and found sound"], "findings": [] },
    "correctness": { "checked": ["..."], "findings": [],
      "results": { "earlierMisses": ["Not checked: no earlier review covered these files."] } },
    "security": { "checked": ["..."], "findings": [],
      "depth": { "run": "probe_session.py replayed an old token and got 401.", "read": "Token signing was only read." } },
    "design": { "checked": ["..."], "findings": [], "depth": { "run": "structure and co-change ran." },
      "results": { "largeClasses": ["`Session` (410 lines) has one job, keeping the login alive."],
        "misplacedMethods": ["None in the changed files."], "circles": ["None between folders or files."],
        "coupling": ["`Session` has nine users; none reads its fields."] } },
    "performance": { "applies": false, "reason": "No hot paths: no loops over growing data, no per-request code." },
    "tests": { "checked": ["..."], "findings": [], "testCount": 42,
      "mutations": [{ "group": "Session", "change": "src/auth/session.ts:88 drops the refresh call",
        "command": "npm test -- auth", "result": "caught" }],
      "testMap": [{ "path": "src/auth/session.ts", "status": "tested", "tests": ["test/session.test.ts"] }],
      "criteria": [{ "name": "Determinism", "result": "met" }] },
    "research": { "applies": false, "reason": "The work is level data, not research." },
    "field-level-design": { "checked": ["Landmarks orient the player in all four areas"], "findings": [],
      "criteria": [{ "name": "Landmarks orient the player", "result": "Met in all four areas" }] },
    "...": "one entry per area in areas and areasSkipped, and per field"
  },
  "judgement": [{ "title": "Wave pacing feels slow", "location": "data/level 1.json:5",
    "criterion": { "name": "Pacing", "source": "docs/design.md § Flow" } }],
  "questions": ["Decisions only the user can make."],
  "verification": [{ "command": "npm test -- auth", "result": "42 passed, 1 failed (B1)" }]
}
```

`profile` only when the code lens has files; `fields`, `criteriaFiles` and `judgement` only when the work lens has
files. A finding of a code area:

```json
{
  "id": "B1", "severity": "blocker", "origin": "change", "status": "open",
  "title": "Refresh token is lost when a request expires",
  "location": "src/auth/session.ts:88", "also": ["src/auth/admin.ts:40-44"],
  "problem": "What is wrong, as the reader would see it in the code or its output.",
  "impact": "Why it matters: who or what breaks, and the path that reaches it.",
  "proof": { "method": "script", "command": "node scratch/expire.mjs", "output": "real output" },
  "solutions": [{ "title": "Keep the refresh token on 401",
    "reason": "Why this fix: what it reuses, what it costs, why not the obvious alternative.",
    "code": "unified diff", "verified": "Applied in worktree; expire.mjs prints 'renewed'.",
    "fixCheck": "A revoked token also ends in a login. The admin client had the same fault and is fixed too.",
    "patch": "fixes/B1.patch" }]
}
```

A finding of a work area names its criterion and may point at any place (a scene object, a record, a capture):

```json
{
  "id": "R1", "severity": "should-fix", "origin": "change", "status": "open",
  "title": "Wave 3 exceeds the unit cap",
  "location": "data/level 1.json:3", "also": ["data/level 2.json:8"],
  "problem": "What is wrong, as the reader would see it in the work.",
  "impact": "Who or what is affected, and how. Then the basis: docs/budget.md caps each wave at 40 units.",
  "criterion": { "name": "Unit cap per wave", "source": "docs/budget.md § Waves" },
  "proof": { "method": "calculation", "command": "data/level 1.json:3 units", "output": "46 - 40 = 6 over the cap" },
  "solutions": [{ "title": "Lower wave 3 to 40 units", "reason": "Why this fix.",
    "verified": "Applied in the copy; the sum is 40.",
    "fixCheck": "Waves 2 and 4 stay under the cap, and no text names the old count.", "patch": "fixes/R1.patch" }]
}
```

A Task fit `missing-requirement` proof, and the record of a finding the user declined:

```json
"proof": { "method": "code", "exception": "missing-requirement", "command": "rg -n clientKind src/auth/session.ts", "output": "src/auth/session.ts:71: if (clientKind === 'web')" }
"status": "skipped", "skip": { "kind": "wrong | declined", "reason": "<the user's words>" }
```

Rules the build enforces:

- `location` and each `also` entry of a code area hold only `path:line` or `path:line-line`, with no words after it;
  what stands at a further place goes into `problem`.
- Only optional areas (`security`, `performance`, `compatibility`, `ux`, `tests`, `research` and field areas) may
  say `"applies": false`.
- `structure` is the overview of `areas/structure.md`; the page shows it first. A whole review with code-lens files
  holds it or `{ "applies": false, "reason": "..." }`; so does any review with `"overview": true`. `options`
  names three likely changes and compares the present structure, as the first row, with two or more others: one cost
  per change. `verdict` is `keep`, `change-now`, `change-when` (with `when`, the event) or `trade-off`; both change
  verdicts name `firstStep` and `files`, the count of files to move or edit.
- `sections.<area>.results` says what was found for each result below, also when nothing was. Each is a list of texts;
  a check that did not run has one text, `Not checked: <reason>`. The rules stand in the area files.

  | Review with code-lens files | Results |
  |---|---|
  | every | `correctness`: `earlierMisses`; `design`: `largeClasses`, `misplacedMethods`, `circles`, `coupling` |
  | with the overview | also `simplicity`: `severalSolutions`, `unneededParts` |
  | whole | also `correctness`: `faultTracing`; `conventions`: `freshStart`; `tests`: `wholeSuite`; `ux`: `realUse` |

- A solution with a `patch` has a `fixCheck`: the cases next to the reported one that ran and what they showed, the
  other places with the fault, and the gaps closed (`SKILL.md` § 5), or `Not run: <reason>`.
- `causes` groups findings that one change would have prevented: `cause`, `prevention` and the ids of two or more
  `findings`. With two or more findings it is required, `[]` when no two share a cause. The page shows it above the
  table of findings; each finding keeps its own fix. To find a cause, ask of each finding what let it happen, and group
  the equal answers [SRE postmortems]. The prevention is a change to the code, a tool, a test or a written rule, since
  "take more care" prevents nothing. A shared area, severity or file is no cause.
- When `tests` applies, `testMap` lists every file `test-map` mapped, each `tested` file has a mutation run, each
  `untested` file a finding, and `criteria` is filled.
- A field section lists every criterion of its saved file in `criteria` (`areas/criteria.md` § Applying).
- `ship` is refused while a `blocker` or `should-fix` of origin `change` is open; with `profile.emergency`, findings
  of code group C areas do not block it and the page lists them under Follow-up review.
- A whole review refuses `"origin": "pre-existing"`.
- The page shows "read x of y files" per lens, the excluded files with one line per reason and, under What was
  checked, from `groups[n-1].judged`, the files each area judged of the files of its lens in the groups.

## Writing

`title`, `problem`, `impact`, solution `title` and `reason`, `summary`, `questions`, `checked`, `structure`, `causes`,
`results` and the chat summary are read by the change's author, who did not run the review. With the rule
`writing-standards` in context they meet it, written for that reader; without it, write plain full sentences with one
fact each and the main point first. In both cases, say what review terms mean instead of using them: "the tests still
pass when line 1735 drops the check", not "mutation survived"; no worktree, base side, trace item or probe. An id goes
with its name ("Criterion 2, Landmarks orient the player"), since the reader has not seen the review's lists. Put code
names in backticks. A finding title states the problem; a solution title is an instruction ("Refresh the cache entry").
`build_report.py` rejects a title over 12 words, a sentence over 25 words (split at `.`, `?`, `!` and `;`) in these
texts, in each `checked` item and in the texts of `structure`, `causes` and `results`, a `summary` over 2 sentences,
and an `impact` that opens with a basis label.
Mutations and `verification` are the record of the review, not read first; they keep their detail.

When the user writes in a language other than English, write every text of `review.json` in that language, set
`"language"` to its code (`"de"`), and add `"labels"` with the page texts translated: `build_report.py --labels`
prints the English defaults by group (`page`, `sections`, `severities`, `verdicts`, `verdictsWithoutCode`,
`proofLabels`, `proofExceptions`, `origins`, `statuses`, `profile`); a group or key left out stays English, and each
`{name}` placeholder must stay. `Not run:` at the start of `verified`, of `fixCheck` and of a mutation `result`,
`Ran:` and `Not run:` at the start of a group's `secondPass`, and the mutation results `caught` and `survived`, are
fixed keywords: keep them in English, the text after them in the user's language; the page shows them through the labels.

## Build

```bash
python3 "${CLAUDE_SKILL_DIR}/build_report.py" "<work>/review.json" "<work>/report.html"
```

It rejects data that breaks the contract with a list of problems: fix the data, never the script. It prints
`chat numbers:`, each section with findings with its page number and title, and each finding as
`<section>.<position> <id> <severity>: <title>` in page order.

## Publish

With `"reportPage": false` publish nothing: the page stays in the work folder, since its build checks the data and gives
the chat numbers. When the user asks for the page later, set `reportPage` to `true`, build and publish it.

With artifact tools, read their guide once per session and publish a new private page with the review title. Copy
`<work>/report.html` to a folder the session may attach (its own temp folder, never the user's files) and publish
the copy with a file-publishing tool (`publish_files`), which refuses files inside `.git/`, where the work folder
is; without such a tool, use one that takes the HTML content (`publish_version`). Run `artifact <slug> <version>`. A
later run republishes the same way to the recorded slug with the recorded version as `base_version`, then records
the new version. Without artifact tools, give the local path of `report.html`.

## Chat summary

With an overview, one line follows the title line: `**How the project is built**: <the most important verdict, with its
first step when it has one>`. Post this, nothing after it, also when another skill or workflow started the review. List only the sections with
findings, numbered as the `chat numbers:` lines give them, findings blocker first as on the page, so the user can
answer "7.1 fix" (section 7, first finding). Titles and labels follow the page's language:

```
**<title>**: <verdict label>. Report: <link or local path>

### 2. Correctness

1. `B1` **<title>**
   - <severity label: Blocker | Should fix | Minor>: `path:line`
   - Why: <impact in one sentence>.
   - Fix: <solution title> (patch saved).

### 7. Design and architecture

1. `D1` **<title>**
   - Minor: `path:line`
   - Why: <impact in one sentence>.
   - Fix: <solution title> (patch saved).

No findings in: 1. Task fit, 3. Security, 4. Performance and resources (not applicable: <reason>), ...
Only read, not run: <section>: <read part>. A qualified reviewer is advised.
Follow-up review: <n> findings in <sections> do not block this emergency fix.
Needs your judgement: <k> points, listed on the page.

Fix: `/hey-review-my-work-fix all` or `/hey-review-my-work-fix <open IDs>`
```

With `"reportPage": false` the chat also holds the parts of the page that the reader needs to judge the result. Leave
`Report:` out of the title line and replace "listed on the page" and the overview line:

- With an overview, its parts stand before the sections, under the headings of `SKILL.md` § Structure only.
- `Shared cause: <cause> <prevention> (<IDs>).`, one line per entry of `causes`, after the last section.
- `Not read: <n> files: <reason>.`, one line per reason, after the "No findings in" line; a single file is named by its
  path in place of `<n> files`.
- `Second reading of <group>: <text of secondPass>`, one line per high-risk group, since a second reading that did not run
  limits what the review shows.
- `Needs your judgement:`, then one bullet per entry of `judgement` with its location, title and criterion.

Evidence and the lists of what was checked stay in `review.json`; give them when the user asks.

Keep the layout in every host: sections as `###` headings, the title alone in bold, severity, Why and Fix as nested
bullets, and a blank line between findings so they do not run together. Leave out the "No findings in" line when
every section has findings, and the Fix line when no finding is open. The "Only read, not run" line appears once per
specialist section (Correctness, Security, User experience) whose `depth` has a `read` part; the Follow-up review
line only for an emergency fix with open code group C findings; the judgement line only when `judgement` is not
empty.
