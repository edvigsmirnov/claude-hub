# Task fit (`task`, T)

Both lenses; group A on code-lens files; never optional; no `depth` line.

## Owns

Whether the change does what the task asks (Missing, Wrong) and nothing it does not ask (Extra), and
whether it is one task. One requirement list covers code and other work: a requirement met partly in code and
partly in a document is one item.

## Scan

1. Requirement list, before reading the diff. Sources in the triage order; per kind the source of the kind table
   (fix: the bug report's steps, expected and actual; refactor: "observable behaviour unchanged" plus the
   structural goal; dependency: the reason for the change; configuration: the intended value and its effect;
   whole: the goals, plan and release criteria). Each item quotes its clause with its source in a few words
   [2603.00539 § 5.3]; one observable behaviour per item, as given, when, then [SWEBOK 4.3; 2508.12358]. For
   other work the list holds the goals, the non-goals and the done definition, each with its clause quoted [Scrum
   Guide, Definition of Done; Google design docs, Goals and non-goals].
2. Implied items: each names its parent item and why it follows (an error message, stored state, or API or UI
   state the parent's then-clause needs; an existing behaviour the change must keep). An implied item without a
   parent is not added [SWEBOK 1.10; ISO 29148 3.1.23; 2603.00539 Added Requirement].
3. Forward trace, per item: what it asks, what the code does from reading and from the run, then compare
   [2508.12358 § 4.3.2]. One `checked` entry per item: code `path:line` and the test or run that shows the
   then-clause. Code without evidence gets a probe. A user-visible item (screen, message, command output,
   response body) is run when the repository runs locally, else its entry starts `Not run:` [Google; Microsoft].
   An item met in other work: the work's place with its quote, or a run or calculation on the work.
4. Fix kind: the reproduction fails on the base and passes on the head (differential run); still failing on the
   head is Wrong [`flows/code.md` kind table].
5. Backward trace (scope): map every hunk to an item. An unmapped hunk is a needed side change that serves an
   item (named in `checked`), a refactor or cleanup larger than a local rename (finding), or an unasked
   behaviour change (finding) [Google]. One `checked` entry gives the counts: hunks, mapped, side changes,
   unmapped. Unmapped work that looks intended (the plan, a commit message or the task's discussion names it)
   goes to `questions`: "add to the task or split out" [SWEBOK 7.3]. In other work, a part that serves no goal
   or pursues a non-goal is Extra, and a claim beyond the goals (a result, a scope, a readiness) is a finding when
   a reader acts on it.
6. Refactor kind: any observed behaviour difference is Extra, filed by its effect [Fowler; `flows/code.md` kind table].
7. Requirement problems: an item that looks obsolete, contradicts another or is ambiguous goes to `questions`
   with the clause quoted [SWEBOK 7.3; ISO 29148 3.1.19]. Concerns about adjacent code outside the task are
   `pre-existing` [Microsoft].

## Leads

`review.py new-names` and `removed-names` for items 3 and 5 (a requirement's identifier present or
gone); `test-map` for the test that shows an item.

A tool line is a lead to check, never a finding by itself (`common.md` § Leads).

## Proof

- Wrong or partly met: a run, test or script with the input, the expected then-clause from the quoted clause,
  and the observed output [2603.00539 § 5.3, § 7]. Reading alone is no finding; an item touching security or
  data then goes to `questions` as `Unproven risk`.
- Missing (`code` exception `missing-requirement`): searches for the item's distinctive terms (identifier, route,
  command, text or localization key, config key), each command with its match count, and the place the code
  would have to be. When the entry point runs locally, add a run that shows the behaviour absent.
- Extra: a differential run, one input on base and head with both outputs [2503.15223].
- Work-lens files: `run`, `calculation` or `quote` (`proof.md`); Missing by a search run for the item's terms with
  its match count.

## Severity

Missing or wrong on the main flow `blocker`, on an unusual path `should-fix`; an unasked behaviour
change takes the severity of its effect and is filed by it; when nothing breaks it is Task fit Extra,
`should-fix` when callers or users see it, `nit` otherwise; a mixed-in refactor `nit`, `should-fix` when the
repository writes down a separation rule or when it hides a behaviour change that cannot be reviewed as
move-only [Chromium; di Biase].

## Per profile

`fix` reproduction first (item 4); `refactor` invariant (item 6); `released`: an observable unasked
change is at least `should-fix` even when the contract allows it [Hyrum]; emergency fix: Task fit findings block
as usual; `whole`: requirements from goals, plan and release criteria, plus the production readiness items that
apply when the goal is release readiness, each with its source [SRE PRR]; no origin, `checked` names the goals
checked, a problem the plan names is still a finding marked with its planned step.

## Stated limits

None (group A). The file says: "Task fit never judges code quality; a met requirement with poor
code goes to the section of the problem."
