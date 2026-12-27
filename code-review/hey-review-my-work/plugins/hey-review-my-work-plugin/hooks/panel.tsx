import type { EngineInterface, On } from 'claude-code'

const COMMAND_NAME = 'hey-review-my-work-plan'
const PANE = 'review-plan'
const PANE_COLUMNS = 50
const PERIOD_MS = 3000
const MARK_WIDTH = 2
const DISMISSED_KEY = 'dismissedReviews'
const MAX_DISMISSED_REVIEWS = 20

const STEP_NAMES: Record<string, string> = {
  triage: 'Setup',
  baseline: 'Starting checks',
  overview: 'How the project is built',
  seams: 'Check between parts',
  tests: 'Test check',
  fixes: 'Fixes',
  report: 'Report',
}
const ACTIVITY_NAMES: Record<string, string> = {
  reading: 'first reading',
  'second-reading': 'second reading',
  proving: 'proving',
}
const MARKS = { done: '✓', begun: '◦', now: '▶', ahead: '' } as const

type Step = {
  id: string
  state: keyof typeof MARKS
  number?: number
  name?: string
  candidates?: number | null
  sessionsAhead?: number
  activity?: string | null
  since?: number
  stepSince?: number
  fixesReady?: number
  fixesTotal?: number
  finding?: { id: string; title: string }
}

// What `review.py progress` prints; describe_progress in the skill's review_tool/progress.py documents the fields.
type Progress = {
  work: string
  root: string
  hasSeveralSessions: boolean
  groupsDone: number
  groups: number
  findings: number
  findingsPerSection: { name: string; count: number }[]
  steps: Step[]
}

let progress: Progress | undefined
// The review files' last change; the script runs again only after a new one.
let readVersion = ''
let nowSeconds = 0
let isReading = false
let isPlaced = false
// The work folders of the reviews whose panel the user closed: it stays closed until the user opens it again.
let dismissedWorks: string[] = []
// The user opened the panel with the command, so it also stays for a review of one session.
let isAskedFor = false

/** Registers the plan command and starts following this session's review. Call it once, from `session.start`. */
export async function startPanel($: EngineInterface) {
  await $.command.register({ name: COMMAND_NAME, description: 'Show the plan of the open review.' })
  dismissedWorks = await readDismissedWorks($)
  $.clock.every(PERIOD_MS, () => void refresh($).catch(() => undefined))
}

/** Hooks the side panel with the plan of a review, and the line that stands for it in a narrow terminal. */
export function registerPanel(on: On) {
  on('command.run', { command: COMMAND_NAME }, async $ => {
    await readProgress($)
    if (progress === undefined) {
      return { text: 'This session has no open review with a plan.' }
    }
    if (isReported(progress)) {
      return { text: 'The review is finished.' }
    }
    isAskedFor = true
    await setDismissed($, progress.work, false)
    await openPane($)
    return { text: 'The review plan is open.' }
  }).catch(() => ({ text: `${COMMAND_NAME} failed.` }))

  on('ui.close', async ($, e, next) => {
    const result = await next(e)
    if (e.id === PANE && e.origin.kind === 'person') {
      isAskedFor = false
      isPlaced = false
      if (progress !== undefined) {
        await setDismissed($, progress.work, true)
      }
    }
    return result
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, ($, e) => {
    const { Box, Text } = $.ui.resolve(e)
    if (progress === undefined) {
      return <Text dimColor>No open review.</Text>
    }

    const drawStep = (step: Step) => (
      <Box gap={1}>
        <Box width={MARK_WIDTH} flexShrink={0}>
          <Text color={step.state === 'done' ? 'success' : undefined}>{MARKS[step.state]}</Text>
        </Box>
        <Box flexGrow={1} flexShrink={1} flexDirection="column">
          <Box gap={1}>
            <Box flexGrow={1} flexShrink={1}>
              <Text wrap="truncate-end" bold={step.state === 'now'} dimColor={step.state === 'done'}>
                {getStepName(step)}
              </Text>
            </Box>
            <Box flexShrink={0}>
              <Text dimColor>{describeStep(step)}</Text>
            </Box>
          </Box>
          {step.finding !== undefined && (
            <Text wrap="truncate-end">
              {step.finding.id} {step.finding.title}
            </Text>
          )}
          {step.state === 'now' && step.since !== undefined && (
            <Text>{describeActivity(step, step.since, step.stepSince ?? step.since)}</Text>
          )}
        </Box>
      </Box>
    )

    return (
      <Box flexDirection="column">
        <Text bold wrap="truncate-end">
          Review of {progress.root}
        </Text>
        <Text>{describeTotals(progress)}</Text>
        {progress.findingsPerSection.length > 0 && <Text dimColor>{describeSections(progress)}</Text>}
        <Box flexDirection="column" marginTop={1}>
          {progress.steps.map(drawStep)}
        </Box>
      </Box>
    )
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const below = await next(e)
    const step = progress?.steps.find(one => one.state === 'now')
    if (progress === undefined || step === undefined || isPlaced || !isWanted(progress) || e.props.hasSurvey) {
      return below
    }
    const { Box, Text } = $.ui.resolve(e)
    const position = step.number === undefined ? getStepName(step) : `part ${step.number} of ${progress.groups}, ${step.name}`
    const details = [
      step.activity ? ACTIVITY_NAMES[step.activity] : '',
      describeFixCount(step),
      step.finding === undefined ? '' : `now ${step.finding.id}`,
    ].filter(detail => detail !== '')
    return (
      <Box flexDirection="column">
        {below}
        <Text wrap="truncate-end">
          <Text bold>Review</Text>: {[position, ...details].join(', ')}
        </Text>
      </Box>
    )
  })
}

function isReported(review: Progress): boolean {
  return review.steps.some(step => step.id === 'report' && step.state === 'done')
}

function isWanted(review: Progress): boolean {
  const isDismissed = dismissedWorks.includes(review.work)
  return !isReported(review) && (isAskedFor || (review.hasSeveralSessions && !isDismissed))
}

async function readDismissedWorks($: EngineInterface): Promise<string[]> {
  const stored = await $.store.get(DISMISSED_KEY).catch(() => undefined)
  return Array.isArray(stored) ? stored.map(String) : []
}

async function setDismissed($: EngineInterface, work: string, isDismissed: boolean) {
  // Read again, since other sessions keep their closed panels in the same store.
  const others = (await readDismissedWorks($)).filter(one => one !== work)
  dismissedWorks = isDismissed ? [...others, work].slice(-MAX_DISMISSED_REVIEWS) : others
  await $.store.set(DISMISSED_KEY, dismissedWorks)
}

async function openPane($: EngineInterface) {
  const opened = await $.ui.open({ id: PANE, title: 'Review plan', columns: PANE_COLUMNS })
  isPlaced = opened.isPlaced
}

async function refresh($: EngineInterface) {
  // A slow read must not overlap the next one and put an older plan over a newer one.
  if (isReading) {
    return
  }
  isReading = true
  try {
    const hadProgress = progress !== undefined
    await readProgress($)
    const pane = (await $.ui.panes()).find(one => one.id === PANE)
    if (progress !== undefined && isWanted(progress)) {
      if (pane === undefined) {
        await openPane($)
      } else {
        isPlaced = pane.isPlaced
      }
    } else if (pane !== undefined) {
      isAskedFor = false
      isPlaced = false
      await $.ui.close({ id: PANE })
    }
    if (hadProgress || progress !== undefined) {
      $.ui.invalidate('ui.render')
    }
  } finally {
    isReading = false
  }
}

async function readProgress($: EngineInterface) {
  nowSeconds = (await $.clock.now()) / 1000
  const hookEnv = await $.process.hookEnv()
  const version = await readReviewVersion($, hookEnv.CLAUDE_PID)
  if (version === readVersion) {
    return
  }
  if (version === '') {
    progress = undefined
    readVersion = version
    return
  }
  const script = `${hookEnv.CLAUDE_PLUGIN_ROOT}/../hey-review-my-work/review.py`
  const env = { ...hookEnv, CLAUDE_CODE_SESSION_ID: await $.session.id() }
  const { exitCode, stdout } = await $.process.run(['python3', '-I', script, 'progress'], { env })
  // A failed read, as during a write of the review, keeps the last plan and is tried again.
  if (exitCode === 0) {
    progress = (JSON.parse(stdout) as Progress | null) ?? undefined
    readVersion = version
  }
}

// Changes with every write of the review this process holds; '' without one. The pointer file is the one
// get_held_pointer_path in the skill's review_tool/work_folder.py names.
async function readReviewVersion($: EngineInterface, claudePid: string | undefined): Promise<string> {
  try {
    const home = (await $.env.get('HOME')) ?? (await $.env.get('USERPROFILE'))
    const pointer = await $.fs.read(`${home}/.cache/hey-review-my-work/held/${claudePid}.json`)
    const { work } = JSON.parse(pointer) as { work: string }
    const times = []
    // The time of the fixes folder changes with each fix saved into it.
    for (const name of ['state.json', 'review.json', 'fixes']) {
      times.push(await $.fs.stat(`${work}/${name}`).then(stat => stat.mtimeMs, () => 0))
    }
    return times[0] === 0 ? '' : [pointer, ...times].join(' ')
  } catch {
    return ''
  }
}

function getStepName(step: Step): string {
  return step.number === undefined ? (STEP_NAMES[step.id] ?? step.id) : `${step.number} ${step.name}`
}

function describeStep(step: Step): string {
  if (step.fixesTotal !== undefined) {
    return step.state === 'ahead' ? '' : describeFixCount(step)
  }
  if (step.state === 'done') {
    return step.candidates ? `${step.candidates} checked` : ''
  }
  if (step.state === 'begun') {
    return 'begun'
  }
  if (step.sessionsAhead === undefined) {
    return ''
  }
  // The forecast can place a part in a later session although work on it has begun.
  if (step.sessionsAhead <= 0 || step.since !== undefined) {
    return 'this session'
  }
  return step.sessionsAhead === 1 ? 'next session' : `in ${step.sessionsAhead} sessions`
}

function describeFixCount(step: Step): string {
  return step.fixesTotal ? `${step.fixesReady} of ${step.fixesTotal} ready` : ''
}

function describeActivity(step: Step, since: number, stepSince: number): string {
  const total = formatDuration(nowSeconds - stepSince)
  const name = step.finding === undefined ? step.activity && ACTIVITY_NAMES[step.activity] : 'this fix'
  if (!name) {
    return total
  }
  const activity = `${name} ${formatDuration(nowSeconds - since)}`
  return since === stepSince ? activity : `${activity}, ${total} in total`
}

function describeTotals(review: Progress): string {
  const findings = review.findings === 1 ? '1 finding' : `${review.findings} findings`
  return `${review.groupsDone} of ${review.groups} parts done, ${findings}`
}

function describeSections(review: Progress): string {
  return review.findingsPerSection.map(({ name, count }) => `${name} ${count}`).join(', ')
}

function formatDuration(seconds: number): string {
  const minutes = Math.max(0, Math.floor(seconds / 60))
  if (minutes < 60) {
    return `${minutes} min`
  }
  return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, '0')} min`
}
