# Field criteria

Read at triage for every field the work belongs to. A field area holds the criteria of one field, built from the
field's own sources, approved by the user and saved in the project, so the next review of the field reuses them.
No list of fields is built in: any field gets its criteria the same way. Rules for all areas: `common.md`; proof:
`proof.md`; sources cited in brackets: `sources.md`.

## Saved criteria

One file per field in the reviewed project: `.claude/review-criteria/<name>.md`, where `<name>` is the field's area
id without `field-` (`level-design.md` for `field-level-design`). The project decides whether to commit the folder.

```markdown
# Review criteria: level design

Field: level design
Built: 2026-12-20
Approved: 2026-12-20
Topics from: Unity, "Level design basics", <https://unity.com/blog/level-design-basics>
Decisions applied: none
Sources: 9 opened, the last 3 added no criterion

## 1. Landmarks orient the player

- Check: each area has a landmark visible from its entries that tells the player where they are.
- Sources: Upton, GDC 2007,
  <https://gamedeveloper.com/game-platforms/post-gdc-i-rainbow-six-i-s-upton-talks-landscaping-game-worlds>
  § Lynch's elements; Unity, <https://unity.com/blog/level-design-basics> § Landmarks.
- Proof: capture of the level view with its position; quote of the level's layout data.
- Added: 2026-12-20
```

- Header: `Field:` the field's name as the review names it; `Built:` the date of the first build; `Approved:` the
  date of the newest approval; `Topics from:` the overview source of the topic list, with its link; `Decisions
  applied:` each project decision that dropped or changed a criterion, with its source, or `none`; `Sources:` the
  count of sources opened and whether the last three added a criterion.
- Criteria: one `##` heading each, numbered from 1 in the order they were added; a number is never reused. Under it
  `Check:` what to look for in the work, `Sources:` each opened source with its link and section, `Proof:` the proof
  kinds of `proof.md` that this project's files allow for it, `Added:` its date. A criterion whose sources name it
  without explaining how to judge it carries `Understood: named only`.
- A finding cites its criterion by name with the file and number as its source: `"criterion": {"name": "Landmarks
  orient the player", "source": ".claude/review-criteria/level-design.md § 1"}`.

## Build

When a field has no saved file, build its criteria after the triage answers and before `mark triage`
[PROMETHEUS; NN/g]. Keep the draft in `<work>/criteria/<name>.md`, in the saved format without `Approved:`, so a
new session goes on from it.

1. Start from the project: its docs (design docs, specs, team guides, `CLAUDE.md` facts) give the field's intent,
   local terms and decided exceptions. None of them is required.
2. Take the topic list from an overview source of the field (a standard, a curriculum, a canonical book or talk, a
   field guide by a maintainer of the field's main tool), never from the work under review.
3. Research the field in depth unless the request asks for less: per topic, open at least two independent sources,
   one from the field's canon and one from its failure reports where the field publishes them (postmortems,
   incident reports, named failure patterns) [Washburn]; across the field, also read papers, talks and primary
   sources, and compare at least three approaches to judging work of the field (for example a standard's
   checklist, a practitioner's heuristics and an empirical study) before choosing the criteria.
4. Write criteria in rounds, one round per source. Stop when three sources in a row add no criterion [Hennink]. When
   the session's context stops the build first, write `Sources:` with the count and `stopped before saturation`.
5. Drop or change a criterion that a project decision contradicts, and name the decision in `Decisions applied:`. A
   project rule always wins over field practice (`common.md` § Rule sources).
6. Only opened sources count: a page fetched, a document read or a file in the project. Without web access, build
   from the project's docs and say so in `Sources:`; a criterion with no opened source is not written.

## Approve and save

Check the draft with `review.py criteria <work>/criteria/<name>.md --draft` and fix what it names. Post the draft in
the chat before the question, so the user judges the criteria and not only their titles: per criterion its number and
name, its `Check:` text word for word and its sources by author or publisher, without links. Then ask one question
through the question dialog. The dialog hides the chat, so the question names the field and the count of criteria,
and each option description says the criteria are listed above the dialog: Approve (recommended), Change (the user
types what to change, by criterion number), or Drop the field (it is reviewed with the general areas only, its
section `"applies": false` with the reason "Criteria for <field> not approved.").
On approval, set `Approved:` to today, copy the draft to `.claude/review-criteria/<name>.md` and name the file in
`criteriaFiles` of the triage record. In a git repository the folder is in the main worktree, also when the review
runs in another worktree, so the saved file outlives a temporary one; `criteria` names that folder then.

## Reuse and update

- A saved file is loaded at triage and used as it is when it covers the work. Its criteria apply only with the
  user's approval of the review's Fields answer, which names the file and its date.
- When the work touches a topic the file has no criterion for, or the project made a decision since `Approved:`
  that touches a criterion, research only that topic or decision by § Build, add the new criteria at the end with
  today's `Added:`, and post and ask for the additions only, as § Approve and save says.
- A criterion is never dropped or rewritten without the user: a criterion that no longer fits goes to the questions
  with the reason.

## Applying

- The field area judges every file of every group against every criterion that fits the file's kind, and records
  the files in `groups[n-1].judged.<area>` (`common.md` § Coverage).
- The field's report section lists every criterion of the saved file in `criteria`, each with its `name` and
  `result`: met, the findings it gave, or why it did not fit the work.
- A criterion marked `Understood: named only` never carries a finding alone: what it points at goes to `judgement`.
- A criterion that asks for a convention, a consistent form or a repeated value is judged by a count per group of like
  items (addresses, names, ids or tags of one kind and folder): how many follow each form, with the search that
  counted them. Listing the items is not enough: without the count, the odd one among its siblings goes unseen.
- Before an absence becomes a finding, compare the criterion with the work's stage: what the work says it settles, and
  what it leaves to a named later part. A part the work leaves for later in its own words does not fit yet; record
  that as the criterion's `result` with the quoted line. An absence is a finding when a decision of this work
  depends on the missing part, or when the work neither has the part nor says where it comes.
- Field criteria rank after the task and the project's rules (`common.md` § Rule sources); a finding's `impact` ends
  with the criterion by its name as the basis.
