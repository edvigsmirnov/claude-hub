# Security (`security`, X)

Group B; optional; `depth` required; specialist (privacy inside).

## Owns

What an actor gains on purpose against the system's rules: confidentiality (privacy included), integrity
against a deliberate actor, availability against deliberate abuse, elevation of privilege, accountability for
security events [ISO 25010 security; STRIDE]. Borders: deliberate concurrent requests for value are filed in
Correctness (concurrency) and cited here in one `checked` entry, `Concurrent requests for value: filed as
Correctness B<n> (<effect>)` or `... none; values <list> are guarded by <guard> per the Correctness concurrency
model`; a value the model missed is added to the model, not checked here. An error path that skips a security or
payment check (fail open) is here, other error handling Correctness. Unbounded work an outside actor drives is
here, slowness on ordinary input Performance. Security-event logging is here, operator logs Conventions and docs.
Secrets, credentials, personal data and internal hosts in comments, log lines, error messages and shown text, and
injection through log lines, are here (scan 6); Comments, Conventions and docs and User experience cite them.
A crash on hostile input is here only when the actor gains something (denial to others, memory corruption).

## Applies

The trigger list is not empty, each entry judged by data origin, not code kind. Sources: requests,
messages, files and uploads, environment, command line, platform callbacks, store receipts, and stored values a
user or client wrote, even when only read. Sinks: queries, commands, file paths, HTML, script and URL output,
outbound requests, logs, deserializers, memory copies, model prompts with tools [LLM01], stored state other users
read. Assets and boundaries: secrets, personal data, value data (currency, rewards, inventory, progress), admin and
debug functions; process, network, client-server and privilege boundaries. Always applies for kind `dependency`
and any change to authentication, sessions, authorization, cryptography, CI secrets or exposure settings. The skip
reason names the kinds checked and the origin of each value that decides behaviour ("reads `<field>`, written by
the client: source"); a claim that code is left out of release builds cites the build setting found by search.

## Model

One `checked` entry before any candidate [Manifesto; Cheat Sheet]: actors (anonymous caller, logged-in
user, another user, admin, operator, scheduled job, CI, third-party callbacks; in a client-server game the
player's client is an attacker [Unity; Roblox]); entry points added or changed, each with its authentication and
authorization guard named from the repository's code by search; assets and trust boundaries crossed; each source
value with its origin, ids taken from input marked for an object-level check.

Threat pass: per boundary crossing the six STRIDE questions; for personal data the LINDDUN questions; per input
the worst value a client can send, rate included [Roblox; Braz]. Each threat ends as a candidate, a `checked`
entry naming the guard, or the concurrency citation.

## Scan

The classes reviewers miss most first [Paul], then by CWE Top 25 2025; each item names its ASVS 5.0
chapter; a finding's `impact` starts with its CWE id [Charoenwet EMSE]:

1. Data authenticity [CWE-345; A08; ASVS V9, 8.3.1]: signatures, MACs, receipts, tokens verified on the server
   before use; values the server must own (prices, balances, rewards, scores, progress, roles, user ids) never
   from the client; a reported result checked against stored start state and valid ranges [Unity; Roblox].
2. Use after expiry or release [CWE-672; ASVS V7, 8.3.2]: sessions, tokens, cached permissions not honoured after
   logout, revocation or expiry; session id changed at login; handles and freed memory not used after release.
3. Type conversion [CWE-704; ASVS 15.3.3, 15.3.5, 15.3.6]: loose comparisons and implicit casts on security
   decisions; integer truncation, signedness, overflow in sizes and indexes; mass assignment; prototype pollution.
4. Input validation [CWE-20; ASVS 2.2]: type, range, length, format, structure where input enters; related values
   checked together (2.2.3).
5. Access control [CWE-284, 862, 863, 639, 306; A01; ASVS V8]: function level (8.2.1), object level for every
   record taken by an id from input (8.2.2), field level (8.2.3), on the server (8.3.1), the same way as sibling
   entry points; side effects authenticated; attempt limits on login, token and reset [A07; ASVS V6].
6. Exposure [CWE-668, 200; ASVS V14]: secrets and personal data out of code, client builds, logs, errors,
   analytics and responses; debug functions unreachable in release; generic errors to callers (16.5.1).
7. Fail closed [CWE-636; A10; ASVS 16.5.3]: an exception, timeout or missing value in a security or payment check
   denies; a partly applied transaction is rolled back.
8. Business logic [ASVS 2.3.1, 2.3.2, 2.4.1; A06]: step order, sign and limits of amounts, per-user and global
   limits on actions that grant value, send messages or cost money; concurrency cited (Owns).
9. Injection and output [CWE-79, 89, 352, 22, 78, 94, 77; A05; ASVS V1, V3]: parameterised queries and argument
   lists; output encoded for its context; CSRF where the framework expects it; redirects not from input; log
   injection (16.4.1); untrusted text into a model prompt with tools segregated and its output validated [LLM01].
10. Memory safety in C, C++, unsafe Rust or C#, native plugins [CWE-787, 416, 125, 120, 476, 121, 122].
11. Files, deserialization, outbound requests [CWE-434, 22, 502, 918; ASVS V5]: upload type checked and stored
    outside served or executable paths; permissions, predictable names, cleanup; no untrusted deserialization into
    types with behaviour; outbound URLs not built from input.
12. Resource exhaustion by an outside actor [CWE-770; ASVS 15.2.2]: input size, loop counts, allocations, page
    sizes limited; no catastrophic regular expression backtracking.
13. Configuration and communication [A02; ASVS V12, V13]: debug and verbose errors off outside development;
    CORS, cookie flags, TLS checks, bind addresses no more open than siblings; no default credentials; containers
    and CI not root without need, no printed secrets.
14. Cryptography and secrets [A04; ASVS V11]: standard libraries, current algorithms; cryptographic random for
    tokens, ids, keys; password hashes (Argon2, bcrypt, scrypt, PBKDF2).
15. Supply chain [A03; ASVS 15.2.4; OpenSSF]: new dependencies pinned, from the expected registry, allowed
    license, no known vulnerabilities; install scripts that download or run code; unused dependencies removed; CI
    secrets scoped.
16. Security logging [A09; ASVS 16.3.1-16.3.3, 16.2.5]: authentication results, failed authorization and bypass
    attempts logged like siblings, without credentials, payment data or data the repository's rules forbid.

## Leads

Configured SAST, taint and secret scanners and installed ones (Semgrep, CodeQL, Bandit, gosec, Brakeman,
Psalm, FindSecBugs) on base and head: a warning new in a changed function moves it first in the reading order
[Charoenwet ISSTA], a clean run is no evidence; the audit tool (repository's, else `osv-scanner`, `npm audit`,
`pip-audit`, `composer audit`); `new-warnings` once built. A reading verdict for or against a candidate is not
evidence [Ullah].

A tool line is a lead to check, never a finding by itself (`common.md` § Leads).

## Proof

Executed only (`exploit`, `test`, `script`, `run`) against local code, never a shared or production
system; `code` refused (the current `code` fallback is gone). Oracle: the action succeeds or data comes back for
an actor the rules deny; the rules from the documented policy or sibling guards, named [ASVS 8.1.1]. One line per
class: access control (two probe users, B's session on A's id or a call without the role); server-owned values and
business logic (the changed value changes stored state the honest flow would not); authenticity (tampered or
unsigned input accepted); fail closed (fault injection into the check lets the request through); expiry (token
works after logout, revocation or expiry); injection, output, path, SSRF, deserialization (payload reaches the
sink, shown by query log, rendered output, file touched, outbound request, object built); memory (sanitizer or
debug build); exhaustion (bounded run showing growth, short timeout, never a load test on a shared system);
secrets (scanner run or search with the line redacted; for a client build, the string in the artifact); supply
chain (advisory id, affected range, the project's call path when named). Needing missing infrastructure:
`questions` as `Unproven risk` with sink, missing check and what was not run. Every secret redacted.

## Severity

Reach in CVSS Attack Vector and Privileges Required words : normal path = any anonymous caller, or any
logged-in user acting against other users, server values or shared state; unusual path = needs a privileged role,
local access, an unusual setup or interaction the attacker cannot arrange; none shown = dropped, or `Unproven
risk` when the setup is unknown. A proven exploit of access control, authenticity, injection, memory safety,
secrets or personal-data exposure, or a client-owned value changing stored value data, is high impact. A
self-only effect on unshared state is medium at most, high when it touches value data, rankings or other players.
Missing hardening with no exploit is a finding only when the repository's rules or siblings require it
(`should-fix`). The `impact` names CWE id, actor, asset, effect (`CWE-639: any logged-in player reads another
player's inventory by id`).

## Per profile

`fix` of a vulnerability: the exploit succeeds on base, refused on head; every sink of the same
pattern (Correctness 10) and bypasses of the fix (encoding variants, other entry points); a fix touching a
security area keeps the full threat pass [Paul]. `feature`: full model and threat pass for a new entry point, job,
callback or stored value; server-ownership and object-level probes for an endpoint writing value data.
`refactor`: guards per touched entry point listed on base and head; one that disappears or moves after the action
is a candidate [Cheat Sheet]. `dependency`: always applies (audit base and head, reach to call sites, install
scripts, registry and look-alike names, changelog security fixes). `configuration`: exposure and secrets against
sibling environments; a more open value proven by a run with it. `released`: actors include the internet and real
users; emergency fixes keep security findings blocking. `unreleased`: actors the design states. `brownfield`: the
guard a new entry point needs is the one its siblings use, counted (`<n> of <m>`). `greenfield`: an unstated
authentication, authorization, secret or boundary model goes to `questions` as "record this decision". `whole`:
baseline review [Cheat Sheet]: every route (the route list, not a sample), boundaries, third-party inventory; sink
sweep over the code base (interpolated queries, shell calls, `unserialize`, raw output, input-taken ids); SAST and
audit on the full code; a diff review with a significant concern recommends a baseline review in the report.

## Stated limits

The `depth` line names threats proven by a run, threats only read, tools run; "a qualified reviewer
is advised" when an authentication, authorization, cryptography, payment or personal-data path was only read.
