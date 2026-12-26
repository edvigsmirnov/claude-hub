# User experience (`ux`, U)

Code lens, plus localization files and layout assets of the work lens (`common.md` § Lenses); group B; optional;
`depth` required; specialist (accessibility, internationalization); `code` refused except `shown-text`. Owner of
localization keys, placeholders and length limits, and of the terms in shown text; Clarity does not judge them.

## Owns

What users see, read and do [ISO 25010 interaction capability]: each surface's states and feedback, shown
texts and messages, layout per supported screen size, window and input method, internationalization, accessibility,
user control and error protection. A surface is anything a user sees or operates, command-line output and run-time
help included. Borders: a required behaviour's existence is Task fit, how it looks or reads is here, and a
requirement that names the text or layout makes a deviation Task fit Wrong; a wrongly computed value is Correctness,
its display (format, units, locale, plural, truncation) is here; a crash in a UI state and catching an error are
Correctness, what the user then sees is here; latency is Performance, missing feedback during it is here; message
codes a separately deployed client maps are Compatibility, server text shown verbatim is
here; repository documentation is Conventions and docs, run-time text and help output are here; names in code are
Naming, names shown to users are here; unasked visible changes are Task fit Extra.

## Applies

Screens, layouts and their assets (scenes, prefabs, UXML, XAML, HTML templates, widget code, styles,
themes, fonts, icons, sprites); shown text (localization files and keys, literals assigned to shown properties,
message and notification code, command-line output and help); input handling and navigation (controls, gestures,
bindings, focus, back and close paths, dialogs); display formatting of numbers, dates, times, currencies, units;
loading, progress, empty and error presentation and code that starts a long operation from a user action;
accessibility attributes and APIs. Skip reason names the kinds checked.

## Model

One `checked` entry before any candidate [Android UI layer; WCAG; platform guides]: touched surfaces with
their states (loading, empty, error, partial or offline, success, busy) and the transitions added; form factors and
input methods from the support matrix or build targets (smallest and largest screen or window, aspect ratios, safe
areas, touch, mouse, keyboard, controller); shipped languages counted from the language files, right-to-left and
CJK named, and the localization mechanism with its call count and what it supports (plurals, placeholders,
right-to-left); the accessibility baseline the repository states, else the platform guide (WCAG 2.2 AA for web,
the Android or Apple guide for mobile, Game Accessibility Guidelines Basic for games) for the changed elements only,
and the platform features already in use, counted; sibling surfaces of the same kind with components, placement
and terms.

## Scan

Frequency in the studies first, then the heuristic headings:

1. States and feedback [Nielsen 1; Android UI layer; Apple; NN/g response times]: every model state handled per
   touched surface; a busy indicator past 1 s, progress past about 10 s, no blank or frozen screen; input guarded
   while busy where a repeat would act twice (the double action is Correctness); empty: explanation or next
   action; error: message and action (retry, back); success: confirmation where the result is not visible, every
   heading, title and status updated; current data after an action, not a stale copy.
2. Shown texts and messages [Nielsen 2, 9; NN/g error messages; WCAG 3.3.1, 3.3.3; Apple alerts]: what happened
   in the user's words and what to do next; no internal identifiers, keys, class names, exception text or bare
   codes; near its cause; weight matches impact (modal only for severe or irreversible, not at start-up, not for
   common undoable actions); no blame; input kept after an error; terms match the product's counted terms
   (`grep -c` per term in the language file or sibling texts); spelling and grammar of new English text; no
   placeholder, `null`, `NaN`, raw key or `{0}` shown. With the rule `writing-standards` in context, new and
   changed shown text also meets its criteria, named by number and name (`common.md` § Lenses, owner table).
3. Layout per form factor [WCAG 1.4.4, 1.4.10; Apple text size; Owl Eyes]: each touched surface at the smallest
   and largest supported size and aspect ratio, inside safe and work areas (taskbars, notches), with the longest
   shipped text: nothing cut off, overlapping, covered or off-screen; no missing images; scrolling only where
   allowed; windows and dialogs placed like siblings.
4. Internationalization [Mozilla; Android pseudolocales; CLDR; Escobar-Velásquez]: new shown text through the
   localization mechanism; each new key in every shipped language, or a stated fallback the task allows; no
   sentence joined from translated pieces or with hard-coded separators; counts through plural support, else
   wording that needs none; a changed meaning gets a new key or every language updated; no key reused in two
   contexts; locale formats for numbers, dates, times, currencies; right-to-left through the repository's
   right-to-left path and mirrored layout where it mirrors; fonts cover the shipped scripts; keys removed with
   their last user.
5. Accessibility at the baseline, changed elements only, ordered by [Alshayban]: contrast 4.5:1 text, 3:1 large
   text and non-text; targets at the platform minimum (Android 48 dp, Apple 44 pt, WCAG 24 CSS px) [WCAG; Android;
   Apple]; label, role and state per new control where the repository exposes elements to screen readers [WCAG
   4.1.2]; never colour or sound alone [Apple; GAG]; every function by the platform's input methods with visible
   focus and meaningful order [WCAG 2.1.1, 2.4.3, 2.4.7; GAG]; text scaling where the platform offers it; no
   flashing or forced motion without reduce-motion; prompts not timed out unless extendable.
6. Control and error protection [Nielsen 3, 5; ISO 25010 user error protection; Apple alerts]: a working back,
   cancel or close per new dialog or screen; an uncommon irreversible destructive action asks first, a common
   undoable one does not; invalid input prevented where siblings do so; user settings kept [GAG].
7. Consistency with siblings [Nielsen 4]: components, placement, button order, styles and terms of siblings,
   counted; a deviation is a finding only with its count.
After a finding, the same check runs on every other touched surface.

## Results

`sections.ux.results`, in a whole review:

- `realUse`: use the product as its user does, to find what no checklist asks for. It runs when the user chose it in the
  setup; else the entry is "Not checked: the user left it out." For each main task of the goal, first write a charter:
  one sentence with the task and what to try [Bach]. Then do the task in the running product and choose each next step
  from what the last one showed. Vary what users vary: window size, a slow or missing network, a missing file, tool or
  device, empty and large data, the other input method, cancelling halfway. End a charter when two changes in a row show
  nothing new. An entry names the task, what was varied and what happened. What goes wrong is repeated from its start,
  gets a picture or the output, and is filed by its effect. Look at the picture first: a script that clicks can hit the
  wrong place, and that is no fault of the product. Work on a copy of the user's data, never on a live service.

## Leads

The localization file diff (keys new, changed, removed, per language with counts); a search for literals
assigned to shown properties and string joins building shown text; configured accessibility or UI checkers
(Android Lint accessibility, Accessibility Scanner, axe-core, Unity Accessibility Hierarchy Viewer) on base and
head, a clean report proving nothing it cannot see [Deque]; screenshots of touched surfaces on base and head;
colour and size values in the diff.

A tool line is a lead to check, never a finding by itself (`common.md` § Leads).

## Proof

Executed where the surface starts in the review environment (`worktree create --base` for the base).
Screenshot or captured output in the state at issue, head and base for a changed surface, with size, language,
input method and settings named; a geometry probe (widget bounds against screen, work area or parent) proves
cut-off, overlap and off-screen without judging a picture. Forced states by faking the boundary (delayed or failing
response, empty list, offline), a timer for the 1 s and 10 s limits. Longest text: the longest shipped translation
per touched key or a pseudo-locale. Thresholds by script: contrast by the WCAG formula, target size from layout
values and scale, key presence per language file, each with the values read. Checkers or UI tests on head (and base
for a new violation). `shown-text` (`code` exception): a wrong or unclear shown text may be proven by `code` when
the text is quoted exactly, a search shows the path that displays it (callers with counts), and data shows the rule
it breaks (an internal identifier, a term differing from the counted term, a key missing per language file, a
concatenation of translated pieces, a hard-coded literal in a localized product, a placeholder never filled);
layout, states, contrast in context and how a text fits never use it. A run the review cannot start (device,
Editor or app build, screen reader) goes to `questions` as a manual check with steps, size or language and expected
view, not a finding; the same for visual judgement without a rule.

## Severity

Impact on the user first [Alshayban]: `blocker`: on a core flow at a supported size, language or input
method the user cannot finish (a required control cut off or covered with no alternative, a dialog with no way out,
a raw key, blank or placeholder in place of the text needed to act, a state with no feedback and no way on), or a
Level A barrier on a core flow where the repository states an accessibility target. `should-fix`: a proven layout
break at a supported size or shipped language; a missing loading, empty or error state on an operation that can
exceed 1 s or fail; a message naming no problem or next step, or only an internal identifier or code; a missing
translation in a shipped language; a hard-coded literal or concatenated sentence in a localized product; a changed
meaning under an old key; plural choices in code for languages with more categories; an AA threshold missed by a
new element where a target is stated or the platform guide sets it; an irreversible uncommon destructive action
without confirmation. `nit`: an inconsistent term or internal name where meaning stays clear; placement differing
from siblings without hiding anything; a stale heading after success; a missing localization note where the format
carries notes; an unused key left behind. Not a finding: taste without a rule or count; a platform accessibility
feature the product provides nowhere, on a diff review (`questions` in `whole`); developer-only surfaces unless
localized; languages not shipped. The `impact` names surface, condition and effect (`Remove dialog at 1366x768:
Remove button below the taskbar, removal cannot be confirmed`).

## Per profile

`fix`: reproduction by screenshot or probe at the reported size, language and input, then the other
end of the size range and the longest text [Escobar-Velásquez]. `feature`: every new surface gets the full state
list, both size extremes, the longest text, all shipped languages or the stated fallback, and the baseline for new
controls. `refactor`: preservation includes what users see, compared by screenshot or geometry at one size and one
language; any visible difference is Task fit Extra. `dependency`: a UI framework, text renderer or font update runs
the touched or most used surfaces on base and head; changelog for layout, rendering and default style changes.
`configuration`: changed UI values run on the surface that reads them. `released`: a changed shown text follows the
changed-meaning rule. `unreleased`: missing translations for languages the plan does not ship yet are no findings.
`brownfield`: siblings set components, placement, terms and accessibility features, counted. `greenfield`: a first
surface with no localization mechanism or baseline: `questions` "record the shipped languages and the accessibility
target for <product>", unless the task names them. `whole`: inventory of surfaces and states, key completeness per
language file by script, literals outside the mechanism, baseline and features in use; main flows at size extremes
with the longest language or a pseudo-locale; configured checker over the product; a missing baseline to
`questions`.

## Stated limits

The `depth` line names surfaces run, sizes, languages and input methods, states forced,
accessibility checks computed or run and those only read; "a qualified reviewer is advised" when accessibility or
internationalization was only read; learnability, engagement and appropriateness recognizability are never judged,
said when the task is a new flow.
