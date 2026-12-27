# Proof

A candidate becomes a finding only with a proof taken from the code or the work itself, recorded as the exact
command and its real output, trimmed to the lines that show it (`proof`: `method`, `command`, `output`). Rules for
all areas: `common.md`; sources cited in brackets: `sources.md`.

## Methods

| `method` | Proof | Areas |
|---|---|---|
| `test` | an existing test that fails, or passes when it should fail | code |
| `script` | a throwaway script or test that reproduces the problem | code |
| `run` | a command run on the program or the work (running the program or a REPL call; a schema validation, a simulation, an Editor or play run): the command as run and its output | code, work |
| `build` | compiler, type checker or linter output | code |
| `mutation` | a mutation the tests do not catch, run with `mutate` (`tests.md`) | code |
| `exploit` | an input that reaches the vulnerable sink, run against local code only | code |
| `code` | the search command, its match count and `path:line` quotes | code; groups A and B only through an exception |
| `calculation` | numbers taken from the work: each number with its file and position, the arithmetic and its result | work |
| `quote` | a quote or capture of the work (a passage, a data record, a scene object path, a screenshot or recording): its file and position, or the capture's path and the position it shows, and what it shows | work |

An area that judges both lenses (Task fit, Reuse and simplicity) takes the code methods on code-lens files and the
work methods on work-lens files. `build_report.py` refuses a method the area does not take.

## Per area

- Code groups A and B need an executed proof: `test`, `script`, `run`, `build`, `mutation` or `exploit`. `code` is
  refused except through the area's own `proof.exception`: `missing-requirement` (Task fit), `shown-text` (User
  experience), `missing-release` (Performance and resources, at most `should-fix`), `persisted-rename`
  (Compatibility, at most `should-fix`).
- Code group C proves with `code`. Tests also takes `mutation`, `test` and `script`.
- Work areas need `run`, `calculation` or `quote`, plus the criterion they apply with the source opened for it
  (`criterion`: `name`, `source`). A criterion alone proves nothing: heuristics are guidelines, not laws, and a
  violation counts only in its context [NN/g]. A code area may name a criterion; its area file is its criterion.
- A missing part of the work (Task fit Missing) is proven by a search run with its match count.

## Rules for every proof

- A claim the proof makes holds for the conditions it ran in; the `output` names them when they differ from use
  [NASA TA].
- A proof's `output` is copied from a run made for it in this review, after the command ran; an output written from
  what the command should print proves nothing.
- A count names what it counts: the pattern is anchored so that headers, legends and examples of the syntax do not
  match (`grep -c '^- \[ \] '`, not `grep -c '\[ \]'`), and the matched lines are read once before the number is used.
- A candidate the proof does not confirm is dropped by § Dropping a candidate and appears nowhere in the report.
- Unproven risk: a suspected security hole, data loss or data corruption that no available means can prove (it needs
  missing infrastructure, credentials or real data) goes into `questions` as `Unproven risk: <what>, <what was
  tried>, <what would prove it>`. It is never a finding and never changes the verdict.
- A fix is verified by running the finding's proof again on the fixed copy of the code or the work, with the other
  checks of `SKILL.md` § 5; the applied fixes together are reviewed as new work (`SKILL.md` § 8).

## Dropping a candidate

A candidate leaves the review only for a reason that is shown, since a defect that was seen and dropped is lost for
good. `candidates.md` keeps each dropped candidate with its reason in one line. These reasons do not hold:

- "No data does this today." Reach is what the format, schema, contract or specification allows, not what one
  fixture or the present data holds. A specification that allows two rewards of one kind has to say what happens with
  two, whether or not a present record has them. The case is out only when a rule excludes it: a schema limit, a
  validation, a stated non-goal.
- "The run showed nothing", when the run could not show it: a probe that fails on base and head alike, or a fixture
  without the case. Build the case, or prove the point another way, such as a count of the stored records in the old
  format.
- "The rule is stated", when the only statement is a code comment or the code itself. The code cannot be the rule it
  is checked against; the rule stands in the task, the documents, the schema or a recorded decision (`common.md`
  § Rule sources).
- "It comes later", when the work itself does not say so where its reader decides.
- "It belongs to another check." A point noticed while judging one area is noted as its own candidate under the
  area of its effect (`common.md` § Filing) and proven there.

## Judgement list

A point of other work with an opened criterion but no proof from the work (feel, look, tone, pacing, fun) goes to
`judgement`: `title`, `location`, `criterion`. The report lists it under "Needs your judgement", never as a finding,
and it never changes the verdict. Evidence the user can check (a shot, a play record, a quoted line) turns it into a
`quote` finding.

## Data

Before any count in data, build the dictionary of the data's field names from its schemas or the project's docs,
and name it in `checked`. A count over guessed names proves the wrong thing: a search for sinks named `*cost_type`
finds none where the sinks are named `cost_cr`. The method must fit the question and the data collection must be
stated [ACM General, Essential].

## By kind of work

- Configuration and economy data: schema validation (`run`); a source and sink map per resource (`run`); income
  and cost per level or period with their numbers (`calculation`).
- Level and scene data: a parse of placements and component values (`run`); a play or Editor capture with its
  position for readability, landmarks and pacing (`quote`).
- Texts and localization: a quoted line for tone, terms and errors (`quote`); missing keys, placeholder parity and
  length limits belong to User experience (`ux.md`).
- Documents and research: a fetched source for each claim, with the quoted passage (`quote`); a claim traced to the
  measurement and command behind it (`run`); a passage with its location for a clarity fault (`quote`).
