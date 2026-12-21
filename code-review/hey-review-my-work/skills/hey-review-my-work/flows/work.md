# Other work

The steps that run only when the review has work-lens files (documents, content data, pictures). `SKILL.md` names
where each one runs.

## Triage

1. Name the fields the work belongs to (level design, game economy, localization, research report, ...) from file
   kinds, folders and project docs; one work may hold several, and plain project documents may belong to none.
2. Read `${CLAUDE_SKILL_DIR}/areas/criteria.md`. Run `criteria`: it lists the project's saved criteria files
   (`.claude/review-criteria/<name>.md`) with their field, `Approved:` date and problems. A field with a valid saved
   file reuses it; a field without one gets its criteria built after the answers (§ Criteria).
3. Decide the work areas: Robustness, Evidence, Fit with surroundings and Clarity always; Research adequacy only
   when the work is research or a decision record, else `areasSkipped` with the reason; Task fit and Reuse and
   simplicity, which judge both lenses; User experience when the work has localization files (`areas/common.md`
   § Lenses); one field area per field (`field-<name>`).
4. An office file is read through an installed converter, else it is excluded with that reason. A scan that needs
   a lot of memory (a whole game client, gigabytes of scenes) is named in the setup with its size and asked in the
   Checks question.
5. The session estimate `status` prints for groups of other work is labelled "provisional, from <n> runs" (earlier
   reviews of other work) or, before any are recorded, "provisional, from code reviews".

## Criteria

After the answers and before `mark triage`, per field without a saved file: build its criteria
(`criteria.md` § Build), ask their approval and save them (§ Approve and save), then add the file to
`criteriaFiles`. A saved file the work outgrows gets its additions the same way (§ Reuse and update). A field whose
criteria were dropped leaves `areas`; its section says `"applies": false` with the reason "Criteria for <field> not
approved."

## Reading

- Read every reading unit of the group's work-lens files once: a prose section around each change (the whole file
  in a whole review), a data record with ten lines of context, an image whole.
- Before counting anything in data, build its dictionary of field names (`areas/proof.md` § Data).
