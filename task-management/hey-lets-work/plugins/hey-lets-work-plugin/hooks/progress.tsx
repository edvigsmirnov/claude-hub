import type { EngineInterface, On } from 'claude-code'

import { isPlanShown } from './plan'

const PERIOD_MS = 2000
const TASK_PERIOD_MS = 30_000
const PROCESS_CHECK_AFTER_SECONDS = 10
const STALL_MIN_SECONDS = 300
const STALL_ITEM_COUNT = 3
// In a shorter run each item is a large, uneven part of the whole, so a bar and a time left would mislead.
const BAR_MIN_ITEMS = 20
const TIME_LEFT_AFTER_SECONDS = 15
const TIME_LEFT_AFTER_SHARE = 0.05
const TIME_LEFT_AFTER_ITEMS = 3
const UNUSUAL_ITEM_FACTOR = 3
const RECENT_COUNT = 3
const NEXT_COUNT = 3
const FAILED_COUNT = 5
const BAR_CELLS = 16
const NARROW_BAR_CELLS = 8
const NARROW_COLUMNS = 100
const NAME_WIDTH = 8
const SHORT_KEY = 'isProgressShort'
const BACKGROUND_ORIGINS = ['task-notification', 'scheduled-trigger', 'plugin']

type Item = { name: string; result?: string; note?: string; seconds?: number }

// The fields of a progress file; progress.py in the skill folder documents them.
type RunFields = {
  title: string
  unit?: string
  claudePid?: string | number | null
  runPid?: number
  startedAt: number
  updatedAt: number
  done?: number
  doneAt?: number
  total?: number | null
  failed?: string[]
  items?: Item[]
  now?: string
  itemStartedAt?: number
  steps?: string[]
  step?: string
}

type Run = RunFields & { file: string; isStopped: boolean }

let runs: Run[] = []
let nowSeconds = 0
let taskLine = ''
let taskReadAt = -TASK_PERIOD_MS
let isShort = false
let isReading = false
// Stopped runs the user has seen: they leave with the user's next prompt. A script may use one file for all its runs, so
// a run is known by its file and start.
const dismissedRuns = new Set<string>()

/** Starts reading the progress files of this chat's runs. Call it once, from `session.start`. */
export async function startProgress($: EngineInterface) {
  isShort = (await $.store.get(SHORT_KEY).catch(() => false)) === true
  $.clock.every(PERIOD_MS, () => void refresh($).catch(() => undefined))
}

async function refresh($: EngineInterface) {
  // A slow read must not overlap the next one and put older figures over newer ones.
  if (isReading) {
    return
  }
  isReading = true
  try {
    const hadRuns = runs.length > 0
    const now = await $.clock.now()
    nowSeconds = now / 1000
    runs = (await readRuns($)).filter(run => !dismissedRuns.has(getRunKey(run)))
    if (runs.length > 0 && now - taskReadAt >= TASK_PERIOD_MS) {
      taskReadAt = now
      taskLine = await readTaskLine($)
    }
    if (hadRuns || runs.length > 0) {
      $.ui.invalidate('ui.render')
    }
  } finally {
    isReading = false
  }
}

function getRunKey(run: Run): string {
  return `${run.file} ${run.startedAt}`
}

/** Hooks the row above the prompt that shows the running commands of this chat. */
export function registerProgress(on: On) {
  on('prompt.submit', ($, e, next) => {
    if (!BACKGROUND_ORIGINS.includes(e.origin.kind)) {
      for (const run of runs) {
        if (run.isStopped) {
          dismissedRuns.add(getRunKey(run))
        }
      }
    }
    return next(e)
  }).catch(($, e, next) => next(e))

  on('ui.render', { component: 'AbovePrompt' }, ($, e, next) => {
    if (runs.length === 0 || e.props.hasSurvey) {
      return next(e)
    }
    const { Box, Button, Progress, Text } = $.ui.resolve(e)
    const isTerminal = e.surface === 'terminal'
    const barCells = e.props.bodyColumns < NARROW_COLUMNS ? NARROW_BAR_CELLS : BAR_CELLS

    const drawName = (name: string) => (
      <Box width={NAME_WIDTH} flexShrink={0}>
        <Text dimColor>{name}</Text>
      </Box>
    )

    const drawLine = (name: string, text: string, color?: 'error') => (
      <Box>
        {drawName(name)}
        <Text wrap="truncate-end" color={color}>
          {text}
        </Text>
      </Box>
    )

    const drawHead = (run: Run, view: RunView) => {
      const failedText = view.failed.length > 0 ? `, ${view.failed.length} failed` : ''
      if (view.bar !== undefined && !isTerminal) {
        return (
          <Box flexGrow={1} flexDirection="column">
            <Progress
              label={run.title}
              value={view.bar.done}
              max={view.bar.total}
              valueText={`${view.count}${failedText}, ${view.time}`}
            />
          </Box>
        )
      }
      const filledCells = view.bar === undefined ? 0 : Math.floor((view.bar.done / view.bar.total) * barCells)
      return (
        <Text wrap="truncate-end">
          {'━'.repeat(filledCells)}
          <Text dimColor>{view.bar === undefined ? '' : `${'─'.repeat(barCells - filledCells)} `}</Text>
          <Text bold>{run.title}</Text>
          {view.count === '' ? '' : `, ${view.count}`}
          <Text color="error">{failedText}</Text>, <Text color={view.isQuiet ? 'warning' : undefined}>{view.time}</Text>
        </Text>
      )
    }

    const drawNow = (run: Run) => {
      const itemSeconds = getItemSeconds(run)
      return (
        <Box>
          {drawName('now')}
          <Text wrap="truncate-end">
            {run.now}
            {(run.steps ?? []).map((step, index) => (
              <Text dimColor={step !== run.step} bold={step === run.step}>
                {index === 0 ? '  ' : ' > '}
                {step}
              </Text>
            ))}
          </Text>
          {itemSeconds !== undefined && (
            <Box flexShrink={0} marginLeft={1}>
              <Text dimColor>{formatRunningTime(itemSeconds)}</Text>
            </Box>
          )}
        </Box>
      )
    }

    const toggleLength = async () => {
      isShort = !isShort
      $.ui.invalidate('ui.render')
      await $.store.set(SHORT_KEY, isShort)
    }

    // The terminal draws the row right under the chat, so an empty line and a frame set it apart.
    const layout = isTerminal
      ? ({ marginTop: 1, borderStyle: 'round', borderDimColor: true, paddingX: 1 } as const)
      : ({ gap: 'sm' } as const)
    const shownRuns = runs.map(run => ({ run, view: describeRun(run) }))
    const isTaskKnown = taskLine !== '' && !isPlanShown()
    const hasDetails = isTaskKnown || shownRuns.some(({ run, view }) => hasRunDetails(run, view))

    return (
      <Box flexDirection="column" {...layout}>
        {shownRuns.map(({ run, view }, index) => (
          <Box flexDirection="column">
            <Box gap={1}>
              {drawHead(run, view)}
              {index === 0 && hasDetails && <Button key="length" label={isShort ? 'More' : 'Less'} onPress={toggleLength} />}
            </Box>
            {!isShort && run.now !== undefined && drawNow(run)}
            {!isShort && view.failed.length > 0 && drawLine('failed', view.failed.slice(-FAILED_COUNT).join(', '), 'error')}
            {!isShort && view.recent.length > 0 && drawLine('done', view.recent.map(formatItem).join('  |  '))}
            {!isShort && view.ahead.length > 0 && drawLine('next', formatAhead(view.ahead))}
          </Box>
        ))}
        {!isShort && isTaskKnown && drawLine('task', taskLine)}
      </Box>
    )
  })
}

type RunView = {
  count: string
  time: string
  bar: { done: number; total: number } | undefined
  failed: string[]
  recent: Item[]
  ahead: Item[]
  isQuiet: boolean
}

// Whether the run has lines below its first one, which the short form leaves out.
function hasRunDetails(run: Run, view: RunView): boolean {
  return run.now !== undefined || view.failed.length > 0 || view.recent.length > 0 || view.ahead.length > 0
}

function describeRun(run: Run): RunView {
  const items = run.items ?? []
  const finished = items.filter(item => item.result !== undefined)
  const isCountedByItems = run.done === undefined && items.length > 0
  // A count that stands at 0, as in a linter that loads the whole project first, would look like a stuck run.
  const done = (isCountedByItems ? finished.length : run.done) || undefined
  const planned = isCountedByItems ? items.length : (run.total ?? undefined)
  // A planned count below the finished one is out of date: no bar and no time left from it.
  const total = planned !== undefined && planned >= (done ?? 0) ? planned : undefined
  const bar = done !== undefined && total !== undefined && total >= BAR_MIN_ITEMS ? { done, total } : undefined
  const elapsedSeconds = nowSeconds - run.startedAt
  const quietSeconds = nowSeconds - run.updatedAt
  const itemTimes = finished.flatMap(item => (item.seconds === undefined ? [] : [item.seconds]))
  const secondsPerItem = itemTimes.length > 0 ? itemTimes.reduce((sum, seconds) => sum + seconds, 0) / itemTimes.length : 0
  const isQuiet = run.isStopped || quietSeconds > Math.max(STALL_MIN_SECONDS, STALL_ITEM_COUNT * secondsPerItem)

  let secondsLeft: number | undefined
  if (bar !== undefined && elapsedSeconds > TIME_LEFT_AFTER_SECONDS && bar.done / bar.total >= TIME_LEFT_AFTER_SHARE) {
    secondsLeft =
      isCountedByItems && itemTimes.length > 0
        ? estimateFromItems(itemTimes.length, secondsPerItem, bar.total - bar.done, getItemSeconds(run) ?? 0)
        : estimateFromCount(run, bar.done, bar.total - bar.done)
  }

  let time = `running for ${formatRunningTime(elapsedSeconds)}`
  if (run.isStopped) {
    time = 'stopped before its end'
  } else if (isQuiet) {
    time += `, no news for ${formatDuration(quietSeconds)}`
  } else if (secondsLeft !== undefined) {
    time += secondsLeft < 60 ? ', under 1 min left' : `, about ${formatDuration(secondsLeft)} left`
  }

  return {
    count: formatCount(done, total, run.unit ?? 'items'),
    time,
    bar,
    failed: run.failed ?? finished.filter(item => item.result === 'failed').map(item => item.name),
    recent: finished.slice(-RECENT_COUNT).reverse(),
    ahead: items.filter(item => item.result === undefined && item.name !== run.now),
    isQuiet,
  }
}

// The time left from the average of finished items, which leaves out pauses between sessions. Undefined while the items
// do not predict each other: too few are finished, or the current one already takes far longer than they did.
function estimateFromItems(
  finishedCount: number,
  averageSeconds: number,
  openCount: number,
  currentSeconds: number,
): number | undefined {
  if (finishedCount < TIME_LEFT_AFTER_ITEMS || currentSeconds > UNUSUAL_ITEM_FACTOR * averageSeconds) {
    return undefined
  }
  return averageSeconds * openCount - Math.min(currentSeconds, averageSeconds)
}

// The time left from the average up to the last finished item. Measured up to the present instead, it would rise while an
// item runs.
function estimateFromCount(run: Run, done: number, openCount: number): number {
  const doneAt = run.doneAt ?? run.updatedAt
  const averageSeconds = (doneAt - run.startedAt) / done
  return averageSeconds * openCount - Math.min(nowSeconds - doneAt, averageSeconds)
}

// '' for a run that counts nothing.
function formatCount(done: number | undefined, total: number | undefined, unit: string): string {
  const figures = [done, total].filter(figure => figure !== undefined)
  return figures.length === 0 ? '' : `${figures.join(' of ')} ${unit}`
}

function getItemSeconds(run: Run): number | undefined {
  return run.now === undefined || run.itemStartedAt === undefined ? undefined : nowSeconds - run.itemStartedAt
}

// With seconds, so that the display moves while a long item runs.
function formatRunningTime(seconds: number): string {
  if (seconds >= 3600) {
    return formatDuration(seconds)
  }
  const wholeSeconds = Math.max(0, Math.floor(seconds))
  const minutes = Math.floor(wholeSeconds / 60)
  return minutes === 0 ? `${wholeSeconds} s` : `${minutes} min ${String(wholeSeconds % 60).padStart(2, '0')} s`
}

function formatDuration(seconds: number): string {
  const minutes = Math.round(seconds / 60)
  if (minutes < 1) {
    return 'under 1 min'
  }
  if (minutes < 60) {
    return `${minutes} min`
  }
  return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, '0')} min`
}

function formatItem(item: Item): string {
  return item.note ? `${item.name} ${item.result}, ${item.note}` : `${item.name} ${item.result}`
}

function formatAhead(ahead: Item[]): string {
  const names = ahead.slice(0, NEXT_COUNT).map(item => item.name).join(', ')
  return ahead.length > NEXT_COUNT ? `${names} and ${ahead.length - NEXT_COUNT} more` : names
}

// The runs of this session's Claude Code process, oldest first.
async function readRuns($: EngineInterface): Promise<Run[]> {
  const home = (await $.env.get('HOME')) ?? (await $.env.get('USERPROFILE'))
  const folder = `${home}/.cache/hey-lets-work/progress`
  const entries = await $.fs.list(folder).catch(() => [])
  const files = entries.map(entry => entry.name).filter(name => name.endsWith('.json'))
  if (files.length === 0) {
    return []
  }
  const claudePid = (await $.process.hookEnv()).CLAUDE_PID
  const runs: Run[] = []
  for (const file of files) {
    const fields = await readFields($, `${folder}/${file}`)
    if (fields !== undefined && String(fields.claudePid) === claudePid) {
      const isStopped = nowSeconds - fields.updatedAt > PROCESS_CHECK_AFTER_SECONDS && (await isProcessGone($, fields.runPid))
      runs.push({ ...fields, file, isStopped })
    }
  }
  return runs.sort((a, b) => a.startedAt - b.startedAt)
}

// Undefined for a file that was deleted since the listing, or that is no progress file.
async function readFields($: EngineInterface, path: string): Promise<RunFields | undefined> {
  try {
    const fields = JSON.parse(await $.fs.read(path)) as RunFields
    const isValid =
      typeof fields.title === 'string' && Number.isFinite(fields.startedAt) && Number.isFinite(fields.updatedAt)
    return isValid ? fields : undefined
  } catch {
    return undefined
  }
}

async function isProcessGone($: EngineInterface, pid: number | undefined): Promise<boolean> {
  if (pid === undefined) {
    return false
  }
  try {
    return (await $.process.run(['kill', '-0', String(pid)])).exitCode !== 0
  } catch {
    // Without a `kill` command, as on Windows, the run counts as running and later as quiet.
    return false
  }
}

// "<task>, phase 3 of 4: build, step 3.2, the row" from the STATUS.md the skill keeps, or '' without a task.
async function readTaskLine($: EngineInterface): Promise<string> {
  try {
    const hookEnv = await $.process.hookEnv()
    const script = `${hookEnv.CLAUDE_PLUGIN_ROOT}/../hey-lets-work/taskview.py`
    const { exitCode, stdout } = await $.process.run(
      ['python3', '-I', script, 'status', '--dir', await $.session.root()],
      { env: hookEnv },
    )
    const task = /^Active task `([^`]+)`/m.exec(stdout)?.[1]
    const phase = /^Phase:\s*(.+)$/m.exec(stdout)?.[1]
    if (exitCode !== 0 || task === undefined) {
      return ''
    }
    return phase === undefined ? task : `${task}, phase ${phase.replace(' — ', ': ')}`
  } catch {
    return ''
  }
}
