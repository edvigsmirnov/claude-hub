# General areas

The areas every work review applies, in report order, whatever the field. A finding id is the area letter and a
number (`C1`). Each field the work belongs to adds one area after these, `field-<name>` with letters from the field
name (`field-level-design`, `LD1`), holding the field's approved criteria. Rules for all areas: `common.md`; proof:
`proof.md`; sources cited in brackets: `sources.md`.

## Task fit (`task`, T)

Owns whether the work does what the task asks and nothing it does not ask.

- List the goals, the non-goals and the done definition before reading the work, each with its clause quoted
  [Scrum Guide, Definition of Done; Google design docs, Goals and non-goals].
- Per goal: where the work meets it, or that it does not. A non-goal the work pursues is Extra.
- A claim beyond the goals (a result, a scope, a readiness) that the work states but the task did not ask for is a
  finding when a reader acts on it.
- A goal that looks obsolete, contradicts another or is ambiguous goes to the judgement list with its clause.

## Research adequacy (`research`, Q)

Applies only when the work is research or a decision record; otherwise `"applies": false` with the reason. Owns
whether the research behind the work is enough to rely on.

- The question is stated; the method fits the question; how data were collected and analysed is described
  [ACM General, Essential].
- Alternatives were weighed and the trade-offs of the chosen one are stated [Google design docs, Alternatives
  considered; Nolan].
- Sources are opened, not named from memory, and the limits are disclosed; conclusions follow from the results
  [ACM General, Essential].
- Assumptions and how sensitive the results are to them are discussed [ACM General, Desirable].

## Robustness (`robustness`, R)

Owns how the work holds up in use: wrong input, changed assumptions, misuse.

- Premortem: assume the work failed in use, list every cause independently, then check the work against each
  [Klein].
- Assumptions built into the work (a data shape, a player count, a budget, an engine version) that may change, and
  what breaks when they do [Nolan, Robustness].
- How the work degrades when a part it depends on is missing or wrong, and how a user could break it by accident
  [Nolan, Robustness].
- Self-reinforcing loops: a value that feeds its own growth or decline [Nolan, Stickiness].

## Evidence (`evidence`, E)

Owns whether each claim of the work is shown, and under which conditions.

- Each claim names what shows it: a measurement, a run, a source. A claim with none is a finding when a reader
  acts on it [ACM General, Essential].
- A claim holds only for the conditions it was shown in; carried into a new environment it needs new evidence
  [NASA TA].
- The weakest part bounds the whole: a result built on an unshown part is no stronger than that part [NASA TA].

## Fit with surroundings (`fit`, F)

Owns how the work meets the people and systems around it.

- The people and teams affected are named, and the work answers what they need from it [Nolan, Who].
- The cross-cutting concerns of the field that apply (for example security, privacy, localization, performance
  budgets) are covered or named as out of scope [Google design docs, Cross-cutting concerns].
- Consumers of the work (code that reads the data, documents that cite it, tools that load it) still get what they
  expect; the check where code reads the work runs in the seam pass.

## Clarity (`clarity`, C)

Owns whether the work's audience can read it as meant.

- Jargon, acronyms and key concepts are defined for the audience [ACM General, Essential].
- Language, tables and visuals are not misleading [ACM General, Essential].
- One term per concept across the work, by counted consistency (`common.md` § Rule sources).

## Simplicity (`simplicity`, S)

Owns whether the work is as simple as its task allows.

- Each part has one clearly defined role and a clear interface to the others [Nolan, Complexity].
- Known building blocks of the project or the field are used before new ones [Nolan, Complexity].
- Detail beyond what the reader or consumer needs (a design document that is really an implementation manual) is a
  finding with its cost named [Google design docs].
