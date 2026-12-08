# Naming standards

Every name written or changed meets these criteria, in any language. The repository's naming conventions (case,
prefixes and suffixes, file names, domain abbreviations) and lint win where they differ; consistency inside the
file and module counts most.

1. **Honest**: the name matches what the thing is and does. A `get` returns a value and changes nothing, an `is`
   or `has` returns a boolean, a function does no more than its name says, a plural names a collection and a
   singular one value. A change that alters behaviour renames what no longer fits.
2. **Precise**: the name says what the thing is or does. Vague words (`data`, `info`, `tmp`, `value`, `manager`,
   `handle`, `process`) fit only scopes of a few lines.
3. **Consistent**: one word per concept, the word the repository already uses for it (no `fetch` beside `get`);
   never one word for two meanings.
4. **Distinct**: names in one scope differ in meaning, not by a number or a letter (`data`, `data2`).
5. **Readable**: whole words. Abbreviations only when widely known or already used across the repository; no
   letters dropped inside a word. No articles (`a`, `an`, `the`) in a name: `skipsLockedTier`, not
   `skipsALockedTier`; words such as `its`, `that` and `every` are fine.
6. **Role, not type**: the name says the role, not the type or an encoding (`userList` for a set, `strName`).
7. **Units and bounds**: a quantity carries its unit when the type does not (`timeoutSeconds`, `sizeBytes`). A
   limit shows whether it is inclusive (`max`, `min`, `first`, `last`) or half-open (`begin`, `end`).
8. **Grammar of use**: functions with side effects are verb phrases, queries read as the value they return,
   booleans read as assertions (`isEmpty`, `hasAccess`) and are never negated (`notDisabled`).
9. **Length follows scope**: short names for locals used in a few lines, descriptive names for wide visibility;
   no one-letter or cryptic names beyond a short loop.
10. **One job**: a unit that resists a precise name has several jobs; split it instead of choosing a vague name.
