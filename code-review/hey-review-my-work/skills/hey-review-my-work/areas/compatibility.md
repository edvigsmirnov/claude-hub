# Compatibility (`compatibility`, K)

Code lens, plus stored data and configuration of the work lens that code reads across versions (`common.md`
§ Lenses); group B; optional; `depth` required; `code` refused except `persisted-rename` (at most `should-fix`).
Owner of version skew: old data on new code and the other way round. Keys, ids, units and value ranges the current
code reads are checked in the seam pass; people and non-code consumers are Fit with surroundings.

## Owns

Whether consumers built, deployed or written separately still work with the change [ISO 25010
compatibility, flexibility except scalability]: data written earlier (rows, save and config files, caches,
serialized assets, local stored state), other processes and versions exchanging messages (clients in the field,
services, jobs, other repositories), users' scripts and integrations of a published interface, platforms of the
support matrix. Borders: a caller built and deployed with the change is Correctness 9, dependency call sites
included; a user-visible unasked change is Task fit Extra, the same change failing a separately deployed consumer
is here and Task fit cites it; a value's own domain is Correctness 11, a renamed or removed key that deployed files
still set, or a changed default they rely on, is here; untrusted deserialization and supply chain are Security, a
format an old version cannot read is here; runtime cost is Performance, upgrade-time effects (locking migration,
past the deploy window, downtime) are here; screen sizes and input methods are User experience, building and
running on each platform and OS level is here; a version number not raised, a missing changelog or a doc still
naming a removed symbol, route, key or flag is Conventions and docs, the break it should announce is here and
Conventions cites it; a rename of a released or public name that breaks callers, serialized data, configuration or
routes is here, the new name's quality Naming; a doc comment change that changes a released contract is here, its
wording Comments; removing public code an outside consumer may use is here, unused public code with no outside
consumer Reuse and simplicity.

## Applies

Stored data (a persisted type, field, key, table, column, file layout, asset field or enum; serializer
or ORM settings; cache keys and shapes; local stored state); migrations and data fix scripts; interfaces consumed
outside the build unit (routes and request or response shapes, messages and events, files other programs read,
command-line flags and parsed output, a published library's public members, configuration keys and defaults);
version gates and identifiers; dependencies and versions; platform or install code (build targets, minimum and
target OS or SDK, runtime version, installers, platform `#if` blocks). Skip reason names the kinds checked.

## Model

One `checked` entry before any candidate [Kubernetes skew policy; Confluent]: each changed contract with
its consumers, found by search in the repository, in the sibling repositories its instructions name, and in stored
data it keeps (fixtures, seed data, assets); the versions that coexist with the head and how long (data of every
earlier version or only the last; clients the gate admits; old processes during deploy [GitLab]; with no signal,
the last released version [Zhang]); the upgrade order and so the direction per contract (backward, forward,
both); the repository's own mechanisms, counted (`down` methods `<n> of <m>`, version identifiers and gates,
rename attributes, a configured diff tool, contract tests).

## Scan

Zhang's failure shares first, then the API rule lists:

1. Old stored data on the new reader: every field, key, column or enum the head reads exists in base-written data
   or has a default matching the old behaviour [AIP-180]; removed or renamed persisted names stay readable
   (`FormerlySerializedAs`, Protobuf `reserved`, a column alias); unknown fields and enum values tolerated
   [Tolerant Reader; Protobuf]; missing values in old rows reach a defined path [Zhang].
2. Version identifiers: a format or protocol change bumps its identifier; every reader handles each version still
   stored or admitted; version comparison matches on both sides (string against numeric) [Zhang].
3. Migrations and upgrade: runs on base-produced data (nulls, duplicates, the largest realistic table); follows the
   repository's convention (`down` where siblings have one, irreversible steps named); destructive or renaming
   steps after the code that stops using the old shape is deployed, unless the deploy stops all old processes and
   the repository says so [GitLab; Sato]; NOT NULL and new defaults only after the code writes the value; large
   changes in batches; every reader and writer of a changed column or key updated, found by search [Qiu].
4. Wire and API contracts [AIP-180; Kubernetes; .NET breaking changes]: no new required input; nothing removed or
   renamed that a consumer uses; no type change of an existing field; every field filled before still filled; new
   enum or status values handled by old consumers that switch on them; list order and paging consumers rely on.
5. Semantic changes [AIP-180; .NET; Kubernetes; Hyrum]: a changed default; stricter or looser validation; wider
   returned values, new exceptions or error codes on existing paths; absent values now serialized or the reverse;
   added paging or a limit; changed units, time zones or formats of an existing field.
6. Configuration in deployed files [Tang]: a renamed or removed key still set by deployed or sibling-environment
   files; a changed default deployed configurations relied on by omission.
7. Platforms [Android uses-sdk; Unity conditional compilation; .NET platform support]: an API above the declared
   minimum without a runtime guard; code under a platform define changed without that platform built; a raised
   minimum, target or runtime with its behaviour-change list read for the project's uses; installer and
   permission changes.
8. Dependency-driven: a serializer, ORM or framework version that writes a different format or changes a default
   stored data or consumers depend on, compared by output on base and head; a raised platform requirement.
9. Rollback [Kubernetes; GitLab; SRE]: the base still runs on head-written data, or the change names its rollback
   (down migration, flag, two-step release), written in `checked`.
After a break is found, every other contract the same change touches gets the same check.

## Leads

The repository's configured compatibility checker against the base (japicmp, revapi, ApiCompat, API
Extractor, cargo-semver-checks, `apidiff`, Roave BackwardCompatibilityCheck, `buf breaking --against <base>`,
`oasdiff`): a report is a candidate [Brito], a clean report proves nothing about behaviour [Xavier];
`removed-names` (symbols, routes, schema fields, config keys, flags removed or renamed); a search of fixtures, seed
data, assets and configuration files per removed or renamed persisted name.

A tool line is a lead to check, never a finding by itself (`common.md` § Leads).

## Proof

Executed (`run`, `script`, `test`, `build`) on base and head (`worktree create --base`). Old data on head
(base-written data read, loaded or migrated by the head, compared with what the base showed; one consecutive
version pair suffices [Zhang]); old consumer on head (base client's or tests' request against the head server, a
head response parsed by the base consumer's code, a consumer compiled against the base and run with the head
[AIP-180]); forward direction when the model needs it (head data read by base code); migrations up on base data,
then down and up where the repository writes down migrations [GitLab], base code run on the migrated schema when
old processes serve during deploy, local databases only; contract tests and checkers on head, a report confirmed by
a consumer; platforms built per support-matrix entry the change touches (Unity define set; Android at the minimum
level when an emulator or device exists). `persisted-rename` (`code` exception): when loading needs an environment
the review cannot start (a Unity Editor, a device), a removed or renamed persisted name is proven by `code` only
when a search finds stored data holding the old name (`git grep -c '<old name>:'` over `.prefab`, `.asset`,
`.unity`, fixtures or seed files, with counts) and the format's documentation says it matches by name [Unity
FormerlySerializedAs]; `should-fix` at most, proof states "load not run". Missing infrastructure (old app build,
device, production-size database, sibling service): `questions` as `Unproven risk` with contract, consumer and
what was not run.

## Severity

`blocker`: in `released` code on the normal path, base-written data fails to load, is lost or changes
meaning; a listed consumer (gated client version, sibling service, deployed configuration) fails or misreads a core
operation; a migration fails or destroys data on base-version data [Zhang]. `should-fix`: a break the task does not
allow on an interface whose consumers cannot be listed [Hyrum]; a destructive or renaming step released with its
expand step while old code runs [GitLab; Sato]; a missing rollback for a change the base cannot run against; a
changed default or stricter validation a listed consumer relies on without failing outright; a support-matrix
platform no longer building; a `persisted-rename` finding. `nit`: a compatible change that removes a safety
margin (a removed Protobuf field without `reserved`, a format change without a version bump that no stored data
holds yet, an undocumented new response enum value). Not a finding: a break of an element no consumer uses when
consumers can be listed [Xavier; Ochoa]; a break the task or version policy allows when its announcement exists;
`unreleased` breaks of its own earlier formats, except named consumers. The `impact` names contract, consumer and
direction (`Base-written save files: the head drops unitLevel (renamed level without FormerlySerializedAs), 14
prefabs hold the old name`).

## Per profile

`fix`: a fix changing a persisted value or response shape runs the old-data and old-consumer
proofs; a compatibility bug reproduces with base data or the old consumer [Zhang]; emergency fixes keep
Compatibility blocking. `feature`: new persisted or request fields optional with old-behaviour defaults [AIP-180];
new enum values checked against old consumers; a new stored format or message carries a version identifier where
the repository versions formats. `refactor`: preservation includes persisted and wire names (serialized fields,
stored type names, polymorphic JSON tags, class names in stored serialization, properties that set JSON keys)
[Xavier]. `dependency`: changelog for format and default changes and platform requirements; library output
(serialized data, generated SQL, response encoding) compared on base and head. `configuration`: renamed or removed
keys searched in every environment's files; changed defaults against configurations that omit the key.
`released`: applies whenever the trigger list is not empty; consumers include every gated client version and data
of every earlier version still stored; rollback named. `unreleased`: only named consumers [SemVer 4].
`brownfield`: the repository's own mechanisms are expected, counted. `greenfield`: a first stored format, message
or public interface with no version identifier or policy: `questions` "record a versioning policy for <format>".
`whole`: inventory of stored formats, outside-consumer interfaces, gates and the support matrix by search; each
format checked for a version identifier and a reader per stored version; migration chain run from empty and from
the oldest fixture; production readiness "change management" and "rollback".

## Stated limits

The `depth` line names the consumers and versions run against the head (old data, old client code,
migration round trip, platforms built) and those only searched or read.
