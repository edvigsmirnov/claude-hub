# Research and design

Read this before a research or design phase or step runs, and before a research step is written into the plan.

## What each kind does

- **research**: answer the question at the depth its plan line names (§ Research depth): read the code, measure where the question needs numbers, look up how the problem is normally solved, compare the options, and write the chosen approach with its references to the phase notes (`notes/<phase>.md`) in the layout of `templates/STEP.md § Research`. Read a large file by its outline first (with the `ast-grep-outline` skill when installed), then only the line ranges the question needs. A research step whose question covers a whole system (architecture, rework) reads every file of it, split over sessions. Every research report starts with its coverage. An approach that waits for approval is shown as § Approval of `SKILL.md` says. No source edits, no symptom probes.
- **design**: turn the research into the structure of the change: files, types, interfaces, data flow and the existing code each part attaches to, written to `notes/<phase>.md`. Its check is the user's approval. The approval report shows the whole design (§ Approval of `SKILL.md`) with one real example of the result as its user meets it (a screen, a command with its output, a file with real content; for code, a call with real input and its result) and lists the expensive decisions (§ Expensive decisions of `actions/plan.md`). The planning gate of the next build phase turns the structure into steps. § Comparing structures says when it first compares structures.

## Comparing structures

A structure is cheap to choose before code exists and expensive to change afterwards, and the first idea is rarely compared with anything. So the design of a new project, or of a part with its own folder or module of more than a few files, holds this comparison in `notes/<phase>.md`, and its approval shows it:

1. **Needs**: the three to five qualities the project needs most, from its goal, its platform, who works on it and the changes its plan names. The comparison is judged on these.
2. **Next changes**: three likely changes, from the plan or the goal, named as the work a person would do ("Add a wall finish"). One of them is of a kind the project will do often. When neither names any, they are guesses: say so, since the approval then settles them.
3. **Structures**: three or more that differ in kind, not in detail: by feature, by technical layer, by asset type, a mix, one package or several. Each comes as its folder tree with the job of each folder and the files that exist at the start, since the costs are counted from it. One is what the official guide of the platform recommends, with the guide opened and named. For a part of an existing project, one is the structure the project already uses for similar parts, chosen unless another one wins on the counts by more than the cost of two patterns side by side.
4. **Costs**: a table with a row per structure and a column per next change; each cell counts the files or folders the change touches in that tree, or names what is missing ("no home yet").
5. **Choice**: the structure with its reason in the needs and counts, what it costs against the best other one, and the event that would make another one better ("when a second platform comes").

The choice is an expensive decision (§ Expensive decisions of `actions/plan.md`). Any other design leaves the comparison out. When `<claude dir>/skills/hey-review-my-work/areas/structure.md` exists, its § Order says how to write each part in more detail; its parts about code that already exists do not apply to a new project.

## Research depth

Every research phase or step names its depth on its plan line, for example `research (depth: practice) — ...`. The label stays in the task files; replies (task start, planning gate) describe the depth in its plain words below, never by the label alone, and end with how to change it: "Say 'code only' or 'go deeper' to change." The user changes it in such words ("code only", "check online", "go deeper", "proper research").

Plain words: `code` "reads the code and measures; no web lookups"; `practice` "reads the code and checks official docs and known solutions online"; `deep` "also reads papers, talks and primary sources, and compares several approaches".

- `code`: the repository's code, run history and measurements. For a bug whose cause is proven, a port, contract parity, or a choice an existing repository pattern settles.
- `practice` (default for a feature, a rework, an architecture or library choice, and any question of how something is usually done): `code`, plus the official documentation of the engine, framework or language, plus at least two established sources such as well-known implementations or maintainers' guides. Needs web lookups.
- `deep`: `practice`, plus papers, talks and primary sources, with at least three approaches compared. For realism and visual fidelity, new algorithms, and reworks of a whole system.

The user's words "research", "google", "best practice", "how it is usually done" or "proper research" mean at least `practice`. A project's mapping of its areas to depths (`CLAUDE.md`, `.claude/workflow.md`) sets the depth for those areas; the defaults above cover the rest.

**Topics first:** `practice` and `deep` research first lists every topic the question covers, taken from an overview source (an official guide, a standard checklist, a taxonomy of the field) rather than from the current code, then goes deep topic by topic.

**Sources:** a reference counts only when it was opened during the task: a fetched page, local documentation, or package and framework source. Cite it with its link or path, the section, and what it sets. A source named from memory is marked "not opened" and never carries a decision alone. Order of trust: official documentation, specifications and framework source; maintainers' guidance and well-known implementations; papers and talks; blogs and forums only as pointers to one of these. For fast-moving technology the source matches the project's version.

**Coverage:** every research report starts with topics covered of the list, files and lines read of the total, and the count of sources opened and searches run.

**Stop:** research ends when every topic has a reference and § Decide by of `SKILL.md` settles the choice at its "Good enough when" bar. A topic needs no further source once two independent sources agree. Research beyond the plan's research steps goes through the planning gate as new steps.

**Without web access:** when web search or fetch is denied or unavailable, the coverage says so, the research runs at `code`, and the report names the topics left without an outside reference.

## Step research and design

Under `Approach: per-step`: before the step's first source edit, `notes/<step>.md` holds `## Research` and `## Design` in the layout of `templates/STEP.md`. Research names a reference for each topic of the step (link, documentation section or `file:line`) and its coverage, at the depth of the phase's research unless the step line names its own (§ Research depth); design names files, types, data flow and the existing code it attaches to. A step whose code was written before both sections fails its check. When the research shows work that the step's plan line does not name, that work goes through the planning gate as new steps, and the step goes on with what its line names. Step research and design add no halt of their own; the autonomy decides the halts.
