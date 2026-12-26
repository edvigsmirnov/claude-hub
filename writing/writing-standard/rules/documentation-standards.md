# Documentation standards

Every technical document written or changed meets these criteria and those of `writing-standards`: READMEs, manuals,
how-to guides, reference pages, architecture and design documents, decision records. Code comments, changelogs and
instructions for models are outside them. A criterion applies when the document has the content it is about or its
reader needs that content: a reference page needs no steps, but a manual without a word on errors misses criterion 6.
The repository's own document templates and required headings win where they differ.

1. **Opening**: the first lines say what the thing is, who it is for and what it does for them, and its status when it
   is not in normal use (a test version, an experiment, no longer maintained).
2. **Complete for the task**: the document and what it links take the reader from the start to a working result:
   requirements, installation, first use, settings, where to get help. What it leaves out on purpose is named.
3. **True**: every command, path, option, label and example matches the product and was run or looked up; tell the
   person who asked what could not be checked. A change to the product changes its documents in the same commit.
4. **Steps**: one action a step, the place and the goal before the action, the result named where the reader needs it to
   go on. Requirements, choices between ways and warnings about what cannot be undone stand before the step they
   concern, since readers act while they read.
5. **Examples**: real values, complete enough to run, with the result shown. Each placeholder says what replaces it.
6. **Problems**: the errors a reader is likely to meet stand near the step or in a section of their own, under the
   words the reader sees, each with its cause and fix.
7. **Findable**: a heading names the task or topic in the reader's words; what most readers need comes first. A section
   does one job: steps, facts to look up, or explanation. Every document is linked from where its reader starts.
8. **One place per fact**: other places link to it; a fact is repeated only where the reader needs it at that point,
   since copies drift apart. Text about removed things is deleted.
9. **Reference**: entries of one kind have the same parts: meaning, type or unit, default, limits, and what happens
   when the value is missing or wrong. Their order follows the structure of the product.
10. **Architecture and decisions**: an architecture document names the parts, how they relate, their borders and the
    rules the code does not show, and leaves out how a module works inside. A decision record gives the context, the
    decision, the options that lost, the consequences and its status; a replaced one stays and says what replaced it.
11. **Pictures**: only where a picture explains more than words, with alt text that says what it shows. A diagram has a
    title, a key and a label on each line.
