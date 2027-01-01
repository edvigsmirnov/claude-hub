# General areas

The five areas that judge work-lens files (documents, content data, pictures), whatever the field; Clarity also
judges the texts its trigger adds (`common.md` § Lenses). Their place in report order is in the area
list of `review_tool/record.py`. A finding id is the area letter and a number (`L1`). Task fit
(`task.md`) and Reuse and simplicity (`simplicity.md`) judge both lenses and have their own files. Each field the
work belongs to adds one area after all others, `field-<name>` with two or three letters from the field name
(`field-level-design`, `LD1`), holding the field's approved criteria (`criteria.md`). Rules for all areas:
`common.md`; proof: `proof.md`; sources cited in brackets: `sources.md`.

## Research adequacy (`research`, A)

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

Owns whether each claim of the work about results, quality and readiness is shown, and under which conditions. A
documented command, path, option or name checked against the code belongs to Conventions and docs.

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
- Non-code consumers of the work (documents that cite it, tools that load it) still get what they expect. Code that
  reads the work is checked in the seam pass; old versions of the code reading new data belong to Compatibility
  (`common.md` § Lenses).

## Clarity (`clarity`, L)

Owns whether the readers can read a text as meant: documents and data labels of the work, and by its trigger
(`common.md` § Lenses) also the commit messages and merge request description of the reviewed change and model
instructions written as strings in code. Comments belong to Comments, shown text to User experience, identifiers
to Naming.

With the rule `writing-standards` in context, check each text against its criteria for the readers the setup
names (`flows/setup.md` step 3), and name the criterion by number and name (`writing-standards` 3, Result first). Without
the rule, check the first two items below. The third applies in both cases.

With the rule `documentation-standards` in context, also check each technical document in its scope against its
criteria, and name the criterion the same way (`documentation-standards` 4, Steps). In a diff review, something a
document already lacked before the change is `pre-existing` (`common.md` § Origin). Whether a command, path, option, name
or default is right belongs to Conventions and docs (`documentation-standards` 3, True).

- Jargon, acronyms and key concepts are defined for the audience [ACM General, Essential].
- Language, tables and visuals are not misleading [ACM General, Essential].
- One term per concept across the documents and data labels of the work, by counted consistency (`common.md`
  § Rule sources). Terms in shown text and localization files belong to User experience, terms in identifiers to
  Naming.

A commit message is quoted with its commit id, the merge request description with its line, a string in code with
its `path:line`.
