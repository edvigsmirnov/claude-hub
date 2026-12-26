# How the project is built

The structure overview: an assessment of the folders, the files and the overall approach, shown at the top of the
report (`structure` in `review.json`, `report.md`). It is no area: it has no findings, no letter and no verdict of its
own, since a sound structure with a better alternative is no defect. A difference with a counted cost also becomes a
finding of Design (`design.md`); any other difference stays here as a trade-off and never blocks.

## When it runs

- Scope `whole` with code-lens files, a new project (`greenfield`), and a change that adds its own folder or module of
  more than a few files. Any other review leaves it out, so a small review stays quick.
- On the words "review the structure" or "is this well built": this part alone (`SKILL.md` § 1, Structure only).
- A whole review of a few files that form one unit records `{"applies": false, "reason": "..."}`.
- For a feature, the overview judges the feature's folder and how it joins the project, not the whole project.

## Order

The order matters: a reader who has seen the project's own reasons first repeats them [Ousterhout ch. 11]. So the
design notes, decision records and architecture docs stay unread until step 3 is written. When this session knows the
structure already, because it wrote the code or read it in an earlier review, `fromScratch` ends with a sentence that
says so.

1. **Needs** (`needs`): the three to five qualities this project needs most, from its goal, its platform, who works on
   it and the changes its plan names, each with where it stands [LASR; MADR]. All later steps compare on these.
2. **Next changes** (`options.changes`): three likely changes, from the plan, the open issues or the history
   (`git log`), named as the work a person would do ("Add a wall finish"). One of them is of a kind the project does
   often.
3. **From scratch** (`fromScratch`): the structure you would choose today for these needs, written from the goal and
   the official guide of the platform. Open the guide and name it. Guides differ, by feature, by layer and by asset
   type, so a guide is a driver and not a rule [Flutter; Unity; Angular; Python guide; FSD].
4. **As it is** (`asItIs`): now read the design notes, then run `structure`. The main folders with the job of each, who
   uses whom, what must never use what and what enforces it, the largest files with their share of the code. A map of
   the coarse parts, not an atlas of every file [matklad; BTH 2026].
5. **Options** (`options.rows`): the present structure first, then two or three that differ in kind, not in detail:
   by feature, by technical layer, by asset type, a mix, one package or several [Ousterhout ch. 11]. For each next
   change, count the files or folders it touches, or write what is missing ("no home yet"). Count from the tree and
   a past change of the same kind, and leave out the new asset or file itself.
6. **Names** (`names`): each entry names a path and what is wrong or right with it. Does the name tell the job? Does a
   path repeat a name (`Game/Game`)? Does one kind of file stand in two places? Is there a catch-all folder (`util`,
   `common`, `helpers`)? Does each level group by one rule [Go best practices; Angular; FSD]? A file has one topic that
   a maintainer can guess from its name, and is neither thousands of lines long nor one of a swarm of tiny ones [Go best
   practices].
7. **Verdicts** (`verdicts`), one per part of step 4 and per difference to step 3.

## Verdicts

| Verdict | When | Also |
|---|---|---|
| `keep` | the part serves the needs, or no option beats it on the counts | the reason answers the complaint a reader would expect |
| `change-now` | a counted cost today: a step people forget, a check that does not reach the code, a change in several places | first step, files to move or edit; a Design finding |
| `change-when` | the cost comes with a named event: the second room type, the first other platform | the event, first step, files |
| `trade-off` | another structure is better on one need and worse on another | what each side costs |

A structure that works stays, unless the counted gain is larger than the cost of the move: a move costs history, open
work of others and new faults [FSD; SmellBench].

## Links between files

`structure` finds a link where a file holds the path, the import or the unique type name of another one. Its lines are
leads, not the truth:

- Before using the list, read about ten central files yourself (the largest, the most used, an entry point) and compare
  their links with it.
- Links it cannot see: events and messages, wiring in scenes, prefabs or configuration, reflection, dependency
  injection, names put together at run time. Look for them in the central files, then search for each kind you found.
- Open both ends of every link of a circle, and of every pair of folders you name, before you report it.
- "not checked" for a language, or an empty list, never supports "no problem". Say in `asItIs` what the search could not
  read and what you read instead.

## Proof

Every entry holds a count, a path or an opened source. A sentence with none of them starts with "Opinion:". The words of
a smell are no reason: in one study 63 % of the structure problems a tool reported were false alarms [SmellBench], and
in another about 27 % of the design arguments written by a model matched those of experts [2504.20781].

## Saved overview

After the report, ask whether to save the overview as the yardstick of later reviews. On yes, write
`.claude/review-criteria/structure.md` in the reviewed project: the date, the needs, the parts with their verdicts and
events, the structure to keep to, and the kinds of links the search misses with the command that finds them. The project
decides whether to commit it.

A later review with this file reads it after step 3 and checks only what moved: new parts and links against the
structure to keep to, events that have come, steps that were done, needs that changed. Unchanged parts are named in one
sentence. It writes the options again only when a need or a next change is new, and otherwise takes them over with
their date.
