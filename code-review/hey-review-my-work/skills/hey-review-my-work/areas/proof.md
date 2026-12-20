# Proof

A finding holds two things: the criterion it applies with the source opened for it (`criterion`: `name`,
`source`), and a proof taken from the work itself (`proof`: `method`, `command`, `output`). A criterion alone proves
nothing: heuristics are guidelines, not laws, and a violation counts only in its context [NN/g]. Sources cited in
brackets are listed in `sources.md`.

## Proof kinds

| `method` | `command` | `output` |
|---|---|---|
| `run`: a command run on the work (a script, a schema validation, a simulation, an Editor or play run) | the command as run | its output, cut to the lines that show the defect |
| `calculation`: numbers taken from the work | each number with its file and position | the arithmetic and its result |
| `quote`: a quote or capture of the work (a passage, a data record, a scene object path, a screenshot or recording) | file and position, or the capture's path and the position it shows | the quoted text, or what the capture shows |

- A claim the proof makes holds for the conditions it ran in; the `output` names them when they differ from use
  [NASA TA].
- A candidate the proof does not confirm is dropped.
- A fix is verified by running the finding's proof again on the fixed copy of the work.

## Judgement list

A point with an opened criterion but no proof from the work (feel, look, tone, pacing, fun) goes to `judgement`:
`title`, `location`, `criterion`. The report lists it under "Needs your judgement", never as a finding, and it
never changes the verdict. Evidence the user can check (a shot, a play record, a quoted line) turns it into a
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
- Texts and localization: missing keys, placeholder parity and length limits (`run`); a quoted line for tone, terms
  and errors (`quote`).
- Documents and research: a fetched source for each claim, with the quoted passage (`quote`); a claim traced to the
  measurement and command behind it (`run`); a passage with its location for a clarity fault (`quote`).
