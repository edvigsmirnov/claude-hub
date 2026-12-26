---
name: writing-standard
description: Criteria for every text Claude writes for people or models, and an output style that applies them to replies.
author: Edvig Smirnov
---

# writing-standard

## What it does

The rule `writing-standards` lists the criteria every text Claude writes meets: replies, reports, documents, code
comments, commit messages, merge request descriptions, tickets, text shown to users and instructions for models.
Each text is written for a named reader: result first, words the reader knows, natural full sentences, as long as
the reader needs.

The rule `documentation-standards` adds the criteria for technical documents: READMEs, manuals, how-to guides,
reference pages, architecture and design documents and decision records. It covers what a document holds, how steps,
examples, error help and reference entries are written, and how readers find them.

Claude Code loads both rules at the start of every session, about 1800 tokens of context together.

The output style `Writing standard` applies `writing-standards` to chat replies in place of a built-in style such as Concise.
It repeats the criteria on length, known terms, neutral labels, lists and closing lines, so that Claude gets them in
the system prompt of every request as well as in the rule.
It keeps Claude Code's coding instructions, keeps error reports, failing test output, security warnings and
confirmations of destructive actions whole, and answers in full when asked for detail.

Other items use the rules when they are installed: `code-review/hey-review-my-work` checks every text in its review
scope against `writing-standards` and technical documents also against `documentation-standards`, and
`task-management/hey-lets-work` asks at task setup who reads the task's texts.

## How to use

The rules need nothing: they apply in every session once installed. To pick the style, run
`/output-style Writing standard`, or set `"outputStyle": "Writing standard"` in `~/.claude/settings.json` for
every project.

## Sources of documentation-standards

| Criterion | Sources |
|---|---|
| 1 Opening | GitHub, [About the repository README file](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-readmes); Prana et al. 2019, [Categorizing the Content of GitHub README Files](https://arxiv.org/abs/1802.06997) |
| 2 Complete for the task | Aghajani et al. 2020, [Software Documentation: The Practitioners' Perspective](https://emadpres.github.io/pdfs/icse2020.pdf); [Make a README](https://www.makeareadme.com/) |
| 3 True | Aghajani et al. 2019, [Software Documentation Issues Unveiled](https://emadpres.github.io/pdfs/icse2019.pdf); Google, [Documentation Best Practices](https://google.github.io/styleguide/docguide/best_practices.html) |
| 4 Steps | Google, [Procedures](https://developers.google.com/style/procedures) and [Notices](https://developers.google.com/style/notices); Microsoft, [Writing step-by-step instructions](https://learn.microsoft.com/en-us/style-guide/procedures-instructions/writing-step-by-step-instructions) |
| 5 Examples | Uddin and Robillard 2015, [How API Documentation Fails](https://www.cs.mcgill.ca/~martin/papers/ieeesw2015.pdf); Google, [Creating sample code](https://developers.google.com/tech-writing/two/sample-code) and [Format placeholders](https://developers.google.com/style/placeholders) |
| 6 Problems | van der Meij and Lazonder 1994, [Het ontwerpen van 'minimal manuals'](https://dbnl.org/tekst/_tij009199401_01/_tij009199401_01_0018.php) (Dutch); GitLab, [Troubleshooting topic type](https://docs.gitlab.com/development/documentation/topic_types/troubleshooting/); Elastic, [Troubleshooting](https://www.elastic.co/docs/contribute-docs/content-types/troubleshooting) |
| 7 Findable | Aghajani et al. 2020; Google, [Headings and titles](https://developers.google.com/style/headings); [Diátaxis](https://diataxis.fr/start-here/) |
| 8 One place per fact | Google, Documentation Best Practices; Kubernetes, [Documentation Content Guide](https://kubernetes.io/docs/contribute/style/content-guide/); Write the Docs, [Documentation principles](https://www.writethedocs.org/guide/writing/docs-principles/) |
| 9 Reference | Diátaxis, [Reference](https://diataxis.fr/reference/); Uddin and Robillard 2015 |
| 10 Architecture and decisions | Kladov, [ARCHITECTURE.md](https://matklad.github.io/2021/02/06/ARCHITECTURE.md.html); Nygard, [Documenting Architecture Decisions](https://cognitect.com/blog/2011/11/15/documenting-architecture-decisions); Ubl, [Design Docs at Google](https://www.industrialempathy.com/posts/design-docs-at-google/) |
| 11 Pictures | Google, [Diagrams, figures, and other images](https://developers.google.com/style/images); C4 model, [Notation](https://c4model.com/diagrams/notation) |
