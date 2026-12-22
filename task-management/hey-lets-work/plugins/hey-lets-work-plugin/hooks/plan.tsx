import type { EngineInterface, On } from 'claude-code'

const COMMAND_NAME = 'hey-lets-work-plan'
const PANE = 'task-plan'
const PANE_COLUMNS = 50
const PERIOD_MS = 3000
// How often the script runs without a change in the task's files: it finds a task the session has just taken.
const FULL_READ_PERIOD_MS = 15_000
const MIN_PHASES = 2
const MAX_CLOSED_PHASES = 6
const RECENT_CLOSED_PHASES = 2
const MARK_WIDTH = 2
const DISMISSED_KEY = 'dismissedTasks'
const MAX_DISMISSED_TASKS = 20
const MARKS = { done: '✓', dropped: '–', now: '▶', ahead: '' } as const

// A phase of the plan or a step of the current phase.
type Entry = { id: string; name: string; state: keyof typeof MARKS }

// What `taskview.py progress` prints; describe_progress and build_progress there document the fields.
type Plan = {
  slug: string
  phases: Entry[]
  steps: Entry[]
  isWaitingForApproval: boolean
  files: [string, ...string[]]
}

let plan: Plan | undefined
let readVersion = ''
let readAt = -FULL_READ_PERIOD_MS
let isReading = false
let isPlaced = false
// The tasks whose panel the user closed: it stays closed until the user opens it again.
let dismissedTasks: string[] = []
// The user opened the panel with the command, so it also stays for a task of one phase.
let isAskedFor = false

/** Registers the plan command and starts following this session's task. Call it once, from `session.start`. */
export async function startPlan($: EngineInterface) {
  await $.command.register({ name: COMMAND_NAME, description: 'Show the plan of the task.' })
  dismissedTasks = await readDismissedTasks($)
  $.clock.every(PERIOD_MS, () => void refresh($).catch(() => undefined))
}

/** Whether the panel, or the line that stands for it, shows where the task stands. */
export function isPlanShown(): boolean {
  return plan !== undefined && isWanted(plan)
}

/** Hooks the side panel with the plan of the task, and the line that stands for it in a narrow terminal. */
export function registerPlan(on: On) {
  on('command.run', { command: COMMAND_NAME }, async $ => {
    await readPlan($, true)
    if (plan === undefined) {
      return { text: 'This session has no task with phases.' }
    }
    if (!isOpen(plan)) {
      return { text: 'All phases of the task are done.' }
    }
    isAskedFor = true
    await setDismissed($, plan, false)
    await openPane($)
    return { text: 'The task plan is open.' }
  }).catch(() => ({ text: `${COMMAND_NAME} failed.` }))

  on('ui.close', async ($, e, next) => {
    const result = await next(e)
    if (e.id === PANE && e.origin.kind === 'person') {
      isAskedFor = false
      isPlaced = false
      if (plan !== undefined) {
        await setDismissed($, plan, true)
      }
    }
    return result
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, ($, e) => {
    const { Box, Text } = $.ui.resolve(e)
    if (plan === undefined) {
      return <Text dimColor>No task.</Text>
    }
    const { steps, isWaitingForApproval } = plan
    const { folded, shown } = foldPhases(plan.phases)

    const drawEntry = (entry: Entry, detail: string) => {
      const isCurrent = entry.state === 'now'
      const isClosed = entry.state === 'done' || entry.state === 'dropped'
      return (
        <Box gap={1}>
          <Box width={MARK_WIDTH} flexShrink={0}>
            <Text color={entry.state === 'done' ? 'success' : undefined}>{MARKS[entry.state]}</Text>
          </Box>
          <Box flexShrink={0}>
            <Text bold={isCurrent} dimColor={isClosed}>
              {entry.id}
            </Text>
          </Box>
          {/* A box of its own keeps the further lines of a long name under its first one. */}
          <Box flexGrow={1} flexShrink={1}>
            <Text wrap="wrap" bold={isCurrent} dimColor={isClosed}>
              {entry.name}
            </Text>
          </Box>
          <Box flexShrink={0}>
            <Text dimColor>{detail}</Text>
          </Box>
        </Box>
      )
    }

    const drawPhase = (phase: Entry) => {
      if (phase.state !== 'now') {
        return drawEntry(phase, '')
      }
      return (
        <Box flexDirection="column">
          {drawEntry(phase, describeSteps(steps))}
          {isWaitingForApproval && (
            <Box marginLeft={MARK_WIDTH + 1}>
              <Text color="warning">waits for your approval</Text>
            </Box>
          )}
          <Box flexDirection="column" marginLeft={MARK_WIDTH + 1}>
            {steps.map(step => drawEntry(step, ''))}
          </Box>
        </Box>
      )
    }

    return (
      <Box flexDirection="column">
        <Text bold wrap="truncate-end">
          Task {plan.slug}
        </Text>
        <Text>{describeTotals(plan)}</Text>
        <Box flexDirection="column" marginTop={1}>
          {folded !== undefined && drawEntry(folded, '')}
          {shown.map(drawPhase)}
        </Box>
      </Box>
    )
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const below = await next(e)
    if (plan === undefined || isPlaced || !isWanted(plan) || e.props.hasSurvey) {
      return below
    }
    const { Box, Text } = $.ui.resolve(e)
    return (
      <Box flexDirection="column">
        {below}
        <Text wrap="truncate-end">
          <Text bold>Task</Text>: {describePosition(plan)}
        </Text>
      </Box>
    )
  })
}

function getTaskKey(task: Plan): string {
  return task.files[0]
}

function isOpen(task: Plan): boolean {
  return task.phases.some(phase => phase.state === 'now')
}

function isWanted(task: Plan): boolean {
  const isDismissed = dismissedTasks.includes(getTaskKey(task))
  return isOpen(task) && (isAskedFor || (task.phases.length >= MIN_PHASES && !isDismissed))
}

async function readDismissedTasks($: EngineInterface): Promise<string[]> {
  const stored = await $.store.get(DISMISSED_KEY).catch(() => undefined)
  return Array.isArray(stored) ? stored.map(String) : []
}

async function setDismissed($: EngineInterface, task: Plan, isDismissed: boolean) {
  const key = getTaskKey(task)
  // Read again, since other sessions keep their closed panels in the same store.
  const others = (await readDismissedTasks($)).filter(one => one !== key)
  dismissedTasks = isDismissed ? [...others, key].slice(-MAX_DISMISSED_TASKS) : others
  await $.store.set(DISMISSED_KEY, dismissedTasks)
}

async function openPane($: EngineInterface) {
  const opened = await $.ui.open({ id: PANE, title: 'Task plan', columns: PANE_COLUMNS })
  isPlaced = opened.isPlaced
}

async function refresh($: EngineInterface) {
  // A slow read must not overlap the next one and put an older plan over a newer one.
  if (isReading) {
    return
  }
  isReading = true
  try {
    const hadPlan = plan !== undefined
    await readPlan($, false)
    const pane = (await $.ui.panes()).find(one => one.id === PANE)
    if (plan !== undefined && isWanted(plan)) {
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
    if (hadPlan || plan !== undefined) {
      $.ui.invalidate('ui.render')
    }
  } finally {
    isReading = false
  }
}

async function readPlan($: EngineInterface, isForced: boolean) {
  const now = await $.clock.now()
  const version = await readFilesVersion($, plan?.files ?? [])
  if (!isForced && version === readVersion && now - readAt < FULL_READ_PERIOD_MS) {
    return
  }
  readAt = now
  const hookEnv = await $.process.hookEnv()
  const script = `${hookEnv.CLAUDE_PLUGIN_ROOT}/../hey-lets-work/taskview.py`
  const env = { ...hookEnv, CLAUDE_CODE_SESSION_ID: await $.session.id() }
  const command = ['python3', '-I', script, 'progress', '--dir', await $.session.root()]
  const { exitCode, stdout } = await $.process.run(command, { env })
  // A failed read, as during a write of the plan, keeps the last one and is tried again.
  if (exitCode === 0) {
    plan = (JSON.parse(stdout) as Plan | null) ?? undefined
    // The version from before the read: a change during it differs at the next look.
    readVersion = version
  }
}

async function readFilesVersion($: EngineInterface, files: string[]): Promise<string> {
  const times = []
  for (const file of files) {
    times.push(await $.fs.stat(file).then(stat => stat.mtimeMs, () => 0))
  }
  return times.join(' ')
}

// A long plan keeps its current phase in view: the older closed phases become one entry.
function foldPhases(phases: Entry[]): { folded: Entry | undefined; shown: Entry[] } {
  const currentIndex = phases.findIndex(phase => phase.state === 'now')
  const closedCount = currentIndex === -1 ? phases.length : currentIndex
  if (closedCount <= MAX_CLOSED_PHASES) {
    return { folded: undefined, shown: phases }
  }
  const foldedCount = closedCount - RECENT_CLOSED_PHASES
  const hasDropped = phases.slice(0, foldedCount).some(phase => phase.state === 'dropped')
  const folded = {
    id: `${phases[0]?.id} to ${phases[foldedCount - 1]?.id}`,
    name: hasDropped ? 'done or dropped' : 'done',
    state: 'done',
  } as const
  return { folded, shown: phases.slice(foldedCount) }
}

// What the current phase says beside its name when no step of it is in work.
function describeSteps(steps: Entry[]): string {
  if (steps.length === 0) {
    return 'not planned yet'
  }
  return steps.some(step => step.state === 'now') ? '' : 'steps done'
}

function countDone(entries: Entry[]): string {
  const kept = entries.filter(entry => entry.state !== 'dropped')
  return `${kept.filter(entry => entry.state === 'done').length} of ${kept.length}`
}

function describeTotals(task: Plan): string {
  const phases = `${countDone(task.phases)} phases done`
  return task.steps.length === 0 ? phases : `${phases}, ${countDone(task.steps)} steps in this one`
}

function describePosition(task: Plan): string {
  const phase = task.phases.find(one => one.state === 'now')
  const stepIndex = task.steps.findIndex(one => one.state === 'now')
  const step = task.steps[stepIndex]
  const parts = [`phase ${phase?.id} of ${task.phases.at(-1)?.id}`, phase?.name]
  if (step !== undefined) {
    parts.push(`step ${step.id}`, `${step.name} (${stepIndex + 1} of ${task.steps.length})`)
  }
  if (task.isWaitingForApproval) {
    parts.push('waits for your approval')
  }
  return parts.join(', ')
}
