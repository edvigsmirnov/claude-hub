# Sources

Every short name the area files cite in brackets, with the source it names, its link, the parts cited and the files
that cite it. What a source sets is the criterion written beside its bracket. For people tracing a criterion; the
review flow never loads this file. Entries marked "shared" are also cited by hey-review-my-code's area files.

- **ACM General**: ACM SIGSOFT Empirical Standards, General Standard,
  <https://raw.githubusercontent.com/acmsigsoft/EmpiricalStandards/master/docs/standards/GeneralStandard.md>.
  Parts: Essential and Desirable attributes, Instructions to reviewers. Cited by `common.md`, `general.md`
  (Research adequacy, Evidence, Clarity), `proof.md`.
- **Beller** (shared): Beller, Bacchelli, Zaidman, Juergens, "Modern Code Reviews in Open-Source Projects: Which
  Problems Do They Fix?", 2014, <https://repository.tudelft.nl/file/File_9eb1b79b-a0f2-4631-9e2c-d71d4081a138>.
  Part: the defect type order. Cited by `common.md` (Filing).
- **Clean as You Code** (shared): SonarQube, Clean as You Code,
  <https://docs.sonarsource.com/sonarqube-server/10.6/user-guide/clean-as-you-code>. Part: new code against old
  issues. Cited by `common.md` (Origin).
- **Conventional Comments** (shared): Conventional Comments, <https://conventionalcomments.org/>. Part: blocking and
  non-blocking labels. Cited by `common.md` (Severity).
- **Google** (shared): Google eng-practices, The Standard of Code Review,
  <https://google.github.io/eng-practices/review/reviewer/standard.html>, part: "Nit:" for a point of polish; and
  Handling pushback, <https://google.github.io/eng-practices/review/reviewer/pushback.html>, part: Cleaning It Up
  Later (a clean-up left for later rarely happens, so problems of the change are fixed now). Cited by `common.md`
  (Severity, Origin).
- **Google design docs**: Malte Ubl, "Design Docs at Google",
  <https://www.industrialempathy.com/posts/design-docs-at-google/>. Parts: Goals and non-goals, Alternatives
  considered, Cross-cutting concerns, the implementation manual warning. Cited by `common.md`, `general.md` (Task
  fit, Research adequacy, Fit with surroundings, Simplicity).
- **Hennink**: Hennink, Kaiser, Marconi, "Code Saturation Versus Meaning Saturation", Qualitative Health Research
  2017, <https://pmc.ncbi.nlm.nih.gov/articles/PMC9359070>. Parts: code saturation against meaning saturation; the
  stopping rule of Francis et al. 2010 it cites (stop after three interviews in a row with no new concept). Cited by
  `criteria.md` (Build).
- **IEEE 1028**: Wikipedia, "Software review", § IEEE 1028 generic process for formal reviews,
  <https://en.wikipedia.org/wiki/Software_review>, summarising IEEE Std 1028-2008
  (<https://standards.ieee.org/ieee/1028/4402>, paywalled, not opened). Part: individual preparation before the
  examination. Cited by `common.md` (Reading).
- **IEEE 1044** (shared): IEEE Std 1044-2009, Classification for Software Anomalies,
  <https://standards.ieee.org/ieee/1044/4607>, paywalled; read through ODC, which builds on it. Part: the Effect
  attribute. Cited by `common.md` (Filing).
- **Klein**: Gary Klein, "Performing a Project Premortem", Harvard Business Review, September 2007,
  <https://comprobo24.github.io/assignments/performing_a_project_premortem.pdf>. Part: the premortem steps. Cited by
  `general.md` (Robustness).
- **NASA TA**: NASA Systems Engineering Handbook, Appendix G, Technology Assessment and Insertion,
  <https://www.nasa.gov/reference/appendix-g-technology-assessment-insertion/>. Parts: readiness as what was
  demonstrated under which conditions, the lowest readiness bounding the system. Cited by `general.md` (Evidence),
  `proof.md`.
- **NN/g**: Nielsen Norman Group, "How to Conduct a Heuristic Evaluation",
  <https://www.nngroup.com/articles/how-to-conduct-a-heuristic-evaluation/>. Parts: "heuristics are guidelines, not
  laws"; general heuristics with domain-specific ones in addition. Cited by `proof.md`, `criteria.md` (Build).
- **Nolan**: Laura Nolan, "SRE Design Review Checklist", USENIX ;login: Fall 2019,
  <https://usenix.org/sites/default/files/fall19_sre_checklist.pdf>. Parts: Who, Robustness, Stickiness,
  Complexity sub-checklists. Cited by `general.md` (Research adequacy, Robustness, Fit with surroundings,
  Simplicity).
- **ODC** (shared): Orthogonal Defect Classification, as described in Lopes et al., "Automating Orthogonal Defect
  Classification using Machine Learning Algorithms", 2020,
  <https://eden.dei.uc.pt/~cnl/papers/2020-fgcs-odc-fabio-submitted.pdf>. Part: the Impact attribute. Cited by
  `common.md` (Filing).
- **PROMETHEUS**: Jimenez, Allende-Cid, Figueroa, "PROMETHEUS: PROcedural METhodology for developing HEuristics of
  USability", 2018, <https://arxiv.org/abs/1802.10121> (abstract). Part: domain heuristics built in stages and
  refined by use. Cited by `criteria.md` (Build).
- **Scrum Guide**: Schwaber and Sutherland, The Scrum Guide 2020, <https://scrumguides.org/scrum-guide.html>. Part:
  Definition of Done. Cited by `common.md`, `general.md` (Task fit).
- **Washburn**: Washburn, Sathiyanarayanan, Nagappan, Zimmermann, Bird, "What Went Right and What Went Wrong: An
  Analysis of 155 Postmortems from Game Development", ICSE 2016 SEIP,
  <https://thomas-zimmermann.com/publications/files/washburn-icse-2016.pdf>. Parts: categories added in rounds of
  postmortems until a round added none; failure reports as a source of criteria. Cited by `criteria.md` (Build).
