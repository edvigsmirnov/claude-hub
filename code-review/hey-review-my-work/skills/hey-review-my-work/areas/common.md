# Rules for every area

Read by triage and every group session. `general.md` holds the general areas, `proof.md` the proof rule, and each
field area the field's approved criteria. These rules hold for all of them; an area adds to them and never
contradicts them. Sources cited in brackets are listed in `sources.md`.

## Rule sources

Every judgement takes its rule from the first source that has one:

1. The task: its goal, its non-goals and its done definition [Scrum Guide; Google design docs].
2. The project's written rules and recorded decisions, each within the scope it states.
3. The field criteria approved for this review, each with its opened source.
4. Counted consistency inside the work and its siblings, nearest scope first (the file, the folder, the project),
   proven by counting, never by taste. A mixed count is no convention.
5. The field's canon, only with a concrete effect on the work's use.
6. Preference is no finding: rejecting work because the reviewer would have used another method is invalid
   [ACM General, Instructions to reviewers].

A finding's `impact` opens with its basis: `Task (<clause>): ...`, `Project rule (<source>): ...`,
`Field criterion (<name>): ...`, `Work consistency (<n> of <m> <units>): ...` or `Field practice (<source>): ...`.
A project rule that conflicts with field practice gets a judgement entry, not a finding.

## Reading

- Read every reading unit of a group before judging it: preparation comes before the examination [IEEE 1028].
- Before counting anything in data, build the dictionary of its field names from the data's schemas or the project's
  docs (`proof.md` § Data).

## Coverage

Every applied area judges every file of every group and records them per group, for group n in
`groups[n-1].judged.<area>`. Every applied area has at least one `checked` entry naming what was found sound. Only
`research` and field areas may record `"applies": false`, with the reason. Excluded files and parts not judged are
named with their reason, so the report shows what the review did not cover [ACM General, Instructions to reviewers].

## Filing

1. A finding goes to the area of its effect: what the work's user, reader or consumer loses when the defect acts
   [IEEE 1044; ODC]. The way it was found never decides the area.
2. Several effects: the most severe effect decides; on equal severity the earlier area in `general.md` wins, and
   field areas come after the general ones [Beller]. The `impact` names the other effects in one clause.
3. One defect, one finding. Further places with the same defect, found by a sweep for the pattern, go into `also`.
4. Code inside the work goes to hey-review-my-code. A defect where the work and code meet (a value the code reads, a
   key the code looks up) goes to the area of its effect, with the code location in `also`.

## Severity

Impact times reach; `blocker` and `should-fix` block `ship`, `nit` never does [Google; Conventional Comments].

| Impact, the worst proven effect | Normal use (main flow, usual reader) | Unusual but possible use | No reach shown |
|---|---|---|---|
| High: fails the task, misleads a decision, loses or corrupts data, breaks a consumer (a build, a client, a document that depends on it) | `blocker` | `should-fix` | no finding |
| Medium: degrades use (extra work, slower reading, a wrong value with a small effect), or breaks a written rule or counted consistency | `should-fix` | `should-fix` | no finding |
| Low: no effect on use, polish | `nit` | `nit` | `nit` |

Necessary changes (`blocker`, `should-fix`) and suggestions (`nit`) stay apart in the report [ACM General,
Instructions to reviewers].

## Origin

- `change`: a problem in new or changed parts of the work. It is fixed now [Google].
- `pre-existing`: a problem in untouched parts, even of a touched file. It never blocks, whatever its severity, and
  the report recommends a ticket [Google; Clean as You Code].
- A whole review uses no origin: every finding counts against the goal.

## Verdict

`ship` when no open `blocker` or `should-fix` of origin `change` is left; `fix-first` when each of them has a local
fix; `rework` when one needs another approach, not a local fix.
