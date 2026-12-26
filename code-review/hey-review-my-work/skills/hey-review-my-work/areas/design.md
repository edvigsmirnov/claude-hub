# Design and architecture (`design`, D)

Group C; never optional; `depth` required (the stated-limits line below); `code` allowed.

## Owns

Modularity and modifiability [ISO 25010]: how the change is split into units and modules, where each
decision and each piece of state lives, the dependencies between modules, the size of each interface and what it
reveals, inheritance, and the recorded and implicit design decisions [SWEBOK 1.4]. Borders:

- Copied code or logic is Reuse and simplicity. One decision encoded in several modules without copied code (a
  format, field list, protocol, constant set or rule a change must edit in each place) is here, and the finding
  names the module that should own it [Ousterhout leakage; Fowler shotgun surgery].
- Code or members nothing reads, forwarding layers, middle men, speculative generality and one-user abstractions
  are Reuse and simplicity. A public member read only inside its own unit is here [Parnas].
- A missed parallel change whose behaviour is now wrong is Correctness; the leakage behind it is cited in that
  finding's `impact`, not filed twice. A design finding is filed only when the structure itself is the defect.
- Data representation is here: a domain concept passed as a raw string or number where the repository has a type
  for it (a duration, money or unit type: type first, so one finding per quantity; without such a type a quantity
  name without its unit is Naming), a sentinel where the repository's types state absence, values that always
  travel together.
- Core logic that builds its own I/O, clock or randomness where the repository injects them is here; the missing
  test is Tests.
- The assessment of folders, files and the overall approach is the overview (`structure.md`), which is no finding. A
  verdict `change-now` there has its finding here.

## Applies

Always, at two levels. Unit checks (scan 1-6) on every change that adds or changes code; a change with no
code gets one `checked` line naming the file classes and "no code structure changed". The architecture check (scan
7) when the kind is `feature`, when the footprint shows feature work (a new module, service, component, public API
or library, or a new edge between modules; the footprint wins over the description), or when the scope is `whole`.

## Model

One `checked` entry before any candidate [Parnas; SWEBOK 4.6; DesignLore]:

- the footprint: `structure` (new links between folders with base counts both ways, instability of both ends, new
  outside imports, new circles),
  `co-change` (partners, touched or untouched), and the class with its reason;
- the decision sources read and, per changed group, the decisions naming its modules, layers, libraries or
  patterns; the architecture checker configuration or "none configured";
- the module map: each touched module with its role or layer and its base dependencies;
- the decisions the change makes or relies on that are likely to change (formats, storage, protocols, libraries,
  platform calls, algorithms, and the task's or plan's named next steps), each with the modules that hold it.

## Scan

Violations first, then dependency, responsibility and interface symptoms [Li]:

1. Decisions: the architecture checker on base and head, new violations only, a frozen store counting as base
   [ArchUnit; import-linter]; a contradicted recorded decision (quote and contradicting line; a deliberate reversal
   supersedes the record in the same change); an implicit decision (a base pattern used N times with no
   exception); a new decision no source covers.
2. Dependencies: a new cycle between modules [Martin ADP]; a new edge where the base has edges only the other way;
   a reach into another module's internals where other callers use its entry point [import-linter]; an edge from
   a more stable module to a less stable, concrete one that an interface, event or move would invert [Martin SDP,
   DIP]; instability values are evidence, never a threshold.
3. Responsibilities: a unit that mixes I/O, domain rules, presentation and configuration where the repository
   keeps them apart, or that changes for several unrelated reasons [SWEBOK 1.4; Fowler divergent change; Li];
   logic in a layer that should not own it; a method working mostly on another unit's data, or modules trading
   internal data [Fowler]; special-case code for one caller inside a general unit.
4. Information hiding and interfaces: one decision in several modules (from the model's decision list and
   untouched `co-change` partners) [Ousterhout]; a shallow new module (interface about as large as its
   implementation), a module split by execution order whose callers pass state between steps, or one that leaks
   its internal format [Ousterhout]; a public member with no reader outside its unit; an interface promising more
   than its callers need [Parnas]; data clumps (the delete-one test), primitive or sentinel values for a domain
   concept, a new magic value used in more than one place [Fowler]; a call chain through several objects only when
   the middle objects then cannot change without breaking the caller [Demeter, with Fowler's caveat].
5. Hierarchy: an override that does nothing, throws or ignores the base contract where base callers would break
   [Liskov; Martin]; inheritance used only for reuse where the repository composes. A subclass that merely leaves
   inherited members unused is no finding [Fowler].
6. State and dependencies: new global, static or singleton mutable state, or shared mutable state reached from
   more than one unit, unless the repository's pattern for the concern is a singleton (count) [Fowler]; domain
   logic building its own I/O, clock or randomness where siblings receive them [SWEBOK].
7. Architecture, when it applies: the feature sits where the repository keeps similar features (count); state has
   one owner and one source of truth; extension points match known requirements and no more; a structure the
   task's or plan's next steps must undo or work around (name the step) [Google design].
8. Alternatives: the simplest implementation and, for a change across modules, one structural alternative, compared
   on concrete costs (lines and new concepts, call levels, files a named next change touches, places holding the
   same knowledge, dependencies needed to test); reported only when the alternative wins on these counts without
   losing behaviour.

## Results

Every review that reads code records four results in `sections.design.results`, also when nothing was found, so that a
reader sees what was looked at. Each entry names the unit and its counts.

- `largeClasses`: open the largest files the review reads (`structure` lists them in a whole review; in a diff, the
  largest changed files by `wc -l`) and their classes, or the file itself where the language has no classes. Write down
  the jobs of each large one. Two or more unrelated jobs are a finding that names the new units, which members go where
  and the first step; one job is an entry that says why it stays whole [Schumacher; Fowler]. Size only decides what is
  opened. A class that was large before the change is `pre-existing`.
- `misplacedMethods`: in the same files, the methods that read or change another unit's data more than their own, with
  both access counts. It is the sign people agree on most for an overloaded class [Schumacher § 6.1].
- `circles`: each circle between folders and between files is a finding with the link to cut, or an entry that says why
  it stays; none is left out. Open the lines of every link first, since the search also matches names that mean
  something else [Mo; Martin ADP].
- `coupling`: files with many users that change together with them (`co-change`), files that many use and that use many,
  and pairs of folders that use each other; these cost most in later changes [Mo]. Read whether one side relies on the
  inner details of the other, and name what to pass or hide instead.

A change without code records "No code structure changed." for each. `structure.md` § Links between files says what the
search cannot see.

## Leads

`structure`, `co-change`, the architecture checker, the decision sources, outlines of the touched modules
(member counts against implementation size), the plan's next steps. Metric values and smell names are leads and
evidence; a value or a smell alone is never a finding [Fowler; Martin; Ousterhout].

A tool line is a lead to check, never a finding by itself (`common.md` § Leads).

## Proof

`code` allowed : the command, its match counts and `path:line` quotes, with the count each kind needs: the
quoted decision and the contradicting line; N of M uses of the base pattern; the cycle path; the base edge counts
both ways; the places holding the same decision and the change that would edit them (a `co-change` line or a named
next step); member count against implementation lines and the callers repeating a call order; zero readers outside
the unit; foreign against own member accesses; the override and the base callers it breaks; the writers of shared
state. `build` with the checker's new violation. Every finding names the target structure and the first step
toward it [El Zanaty; Uchôa]; a fix over many files gives the layout and key signatures and, when cheap, a skeleton
built in the worktree (`test`), else `verified` starts with `Not run:`. A rule the tests can express may come as a
fitness-function test [ThoughtWorks]; Tests does not ask for it separately.

## Severity

`blocker` when the repository's configured architecture checker or fitness test passes on the base and
fails on the head; `should-fix` for a written rule broken (recorded decision, placement rule in the instructions)
or a counted cost (new module cycle, new edge against the base direction, a decision leaked into two or more
modules that a named next change must edit, a base pattern broken with its count, a shallow module whose callers
repeat its call order, a substitutability break with the callers it breaks); `nit` for a new decision with no
record (the fix is the record text) and a placement or data-representation finding whose only cost is one more
place to read. No finding: a metric value, size or smell name alone; a preference with neither count nor rule.

## Per profile

`feature`: scan 7 runs first; each new library, module, layer or public interface is checked against
the decision sources. `fix`: unit checks on the changed units; a structural cause the fix leaves in place is a
follow-up finding that blocks only when the fix itself adds the problem [Google small CLs]. `refactor`: compare the
footprint before and after (edges added and removed, cycles, member counts, places holding a decision) against the
stated goal; a refactor adding a cycle or a leak is `should-fix`. `dependency`: a new library is a new decision
(record, or `questions` in greenfield); library calls spread over many modules where the repository wraps that kind
of library (count) are leakage [Parnas]. `configuration`: the one-line `checked` entry. `released`: no change of
weight; a broken consumer stays Compatibility. `brownfield`: every implicit-decision and placement finding carries
its count. `greenfield`: principles judged against the task and recorded decisions; a structural choice later code
will copy that no source records goes to `questions`; cycles, leakage and mixed concerns stay findings with their
counted cost. `whole`: scan 7 first against the project's quality goals; `structure --edges` lists all edges, so every
cycle and every edge against the documented direction counts; `co-change` over the history finds leakage; each bug
or quality finding caused by a design finding names it; a structural problem the plan names is still a finding
marked with its planned step.

## Stated limits

The `checked` list ends with one line naming the decision sources read (or "none recorded"), the
architecture checker run (or "none configured"), the `co-change` history used (commits and period, or "no
history"), and which modules were read in full and which only from outlines [DesignLore].
