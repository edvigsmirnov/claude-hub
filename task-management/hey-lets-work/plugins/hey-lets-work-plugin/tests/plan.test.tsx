import { expect, mock, test } from 'claude-code/testing'

const START_MS = 1_800_000_000_000
const START_SECONDS = START_MS / 1000
const TICK_MS = 3000
const FULL_READ_MS = 15_000
const PLAN_FILE = '/work/.claude/tasks/shop/PLAN.md'
const COMMAND = 'hey-lets-work-plan'

const TASK = {
  slug: 'shop',
  phases: [
    { id: '1', name: 'Research', state: 'done' },
    { id: '2', name: 'Old idea', state: 'dropped' },
    { id: '3', name: 'Orders', state: 'now' },
    { id: '4', name: 'Invoices', state: 'ahead' },
  ],
  steps: [
    { id: '3.1', name: 'Table', state: 'done' },
    { id: '3.2', name: 'Form', state: 'now' },
    { id: '3.3', name: 'Mail', state: 'ahead' },
  ],
  isWaitingForApproval: false,
  files: [PLAN_FILE],
}

const FINISHED = { ...TASK, phases: [{ id: '1', name: 'Research', state: 'done' }, { id: '2', name: 'Orders', state: 'done' }], steps: [] }

const LINT_RUN = {
  title: 'Lint',
  unit: 'files',
  claudePid: '10',
  startedAt: START_SECONDS - 60,
  updatedAt: START_SECONDS,
  total: 12,
}

const PANE = {
  plugin: 'hey-lets-work-plugin',
  component: 'Pane',
  requestId: 'task-plan',
  props: {
    title: 'Task plan',
    isFocused: false,
    bodyColumns: 50,
    placement: 'dock',
    scroll: { offset: 0, bodyRows: 40 },
    view: {},
  },
} as const

const ROW = {
  plugin: 'hey-lets-work-plugin',
  component: 'AbovePrompt',
  requestId: 'above-prompt',
  props: {
    hasSurvey: false,
    isCollapsed: false,
    isWorking: false,
    maxRows: 20,
    bodyColumns: 100,
    scroll: { offset: 0, bodyRows: 20 },
    view: {},
  },
} as const

type MachineOptions = { isWide?: boolean; dismissed?: string; run?: unknown }

// Stands for the machine: the task files, what taskview.py prints for them, a long run, and a window that places panes
// or not. Tests change its fields.
function fakeMachine(on: any, task: unknown, { isWide = true, dismissed, run }: MachineOptions = {}) {
  const machine = { task, version: 1, scriptRuns: 0, panes: [] as string[], duringRead: () => {} }
  const clock = mock.clock(on, { now: START_MS })
  mock.store(on, dismissed === undefined ? {} : { dismissedTasks: [dismissed] })
  mock.env(on, { HOME: '/user-home' })
  on('command.register', (_: unknown, e: any) => ({ value: { command: e.name } }))
  on('session.start', (_: unknown, e: any) => ({ cwd: e.cwd }))
  on('session.id', () => ({ value: 'session-a' }))
  on('session.root', () => ({ value: '/work' }))
  on('process.hookEnv', () => ({ value: { CLAUDE_PID: '10', CLAUDE_PLUGIN_ROOT: '/plugin' } }))
  on('process.run', (_: unknown, e: any) => {
    if (e.argv.includes('progress')) {
      machine.scriptRuns += 1
      const stdout = JSON.stringify(machine.task)
      machine.duringRead()
      return { value: { exitCode: 0, stdout, stderr: '' } }
    }
    const status = 'Active task `shop`. Status:\nPhase: 3 of 4 — Orders\n'
    return { value: { exitCode: 0, stdout: status, stderr: '' } }
  })
  on('fs.list', () => ({
    value: run === undefined ? [] : [{ name: 'run.json', kind: 'file', size: 1, mtimeMs: 0, isLink: false }],
  }))
  on('fs.read', () => ({ value: JSON.stringify(run) }))
  on('fs.stat', () => ({ value: { kind: 'file', size: 1, mtimeMs: machine.version, isLink: false } }))
  on('ui.panes', () => ({
    value: machine.panes.map(id => ({ id, title: id, isShown: true, isFocused: false, isPlaced: isWide })),
  }))
  on('ui.open', (_: unknown, e: any) => {
    machine.panes = [e.id]
    return { value: isWide ? { isPlaced: true } : { isPlaced: false, reason: 'narrow' } }
  })
  on('ui.close', () => {
    machine.panes = []
    return { value: undefined }
  })
  on('ui.render', ($: any, e: any) => {
    const { Text } = $.ui.resolve(e)
    return <Text>engine row</Text>
  })
  return { machine, clock }
}

async function startSession($: any, clock: any) {
  await $.session.start({ cwd: '/work', surface: 'terminal', isInteractive: true })
  await clock.advance(TICK_MS)
}

async function readTexts($: any, site: any, surface = 'terminal'): Promise<string[]> {
  const ui = await $.ui.mount({ ...site, surface })
  return (await ui.findAll({ type: 'Text' })).map((text: any) => text.text).filter((text: string) => text !== '')
}

for (const surface of ['terminal', 'desktop']) {
  test(`the panel lists the phases and the steps of the current one, ${surface}`, async ($, on) => {
    const { machine, clock } = fakeMachine(on, TASK)
    await startSession($, clock)

    expect(machine.panes).toEqual(['task-plan'])
    expect(await readTexts($, PANE, surface)).toEqual([
      'Task shop',
      '1 of 3 phases done, 1 of 3 steps in this one',
      ...['✓', '1', 'Research'],
      ...['–', '2', 'Old idea'],
      ...['▶', '3', 'Orders'],
      ...['✓', '3.1', 'Table'],
      ...['▶', '3.2', 'Form'],
      ...['3.3', 'Mail'],
      ...['4', 'Invoices'],
    ])
  })
}

for (const [name, change, expected] of [
  ['a phase without steps', { steps: [] }, 'not planned yet'],
  ['a phase whose steps are done', { steps: [{ id: '3.1', name: 'Table', state: 'done' }] }, 'steps done'],
  ['a task that waits', { isWaitingForApproval: true }, 'waits for your approval'],
] as const) {
  test(`the panel says "${expected}" for ${name}`, async ($, on) => {
    const { clock } = fakeMachine(on, { ...TASK, ...change })
    await startSession($, clock)

    expect(await readTexts($, PANE)).toContain(expected)
  })
}

test('the wait for approval stands between the phase and its steps', async ($, on) => {
  const { clock } = fakeMachine(on, { ...TASK, isWaitingForApproval: true })
  await startSession($, clock)
  const texts = await readTexts($, PANE)
  const phaseIndex = texts.indexOf('Orders')

  expect(texts.slice(phaseIndex, phaseIndex + 4)).toEqual(['Orders', 'waits for your approval', '✓', '3.1'])
})

for (const [closedCount, expected] of [
  [6, ['1', '2', '3', '4', '5', '6', '7']],
  [7, ['1 to 5', '6', '7', '8']],
] as const) {
  test(`a plan with ${closedCount} closed phases lists the phases ${expected.join(', ')}`, async ($, on) => {
    const closed = Array.from({ length: closedCount }, (_, index) => ({ id: `${index + 1}`, name: `P${index + 1}`, state: 'done' }))
    const phases = [...closed, { id: `${closedCount + 1}`, name: 'Current', state: 'now' }]
    const { clock } = fakeMachine(on, { ...TASK, phases, steps: [] })
    await startSession($, clock)
    const texts = await readTexts($, PANE)

    expect(texts.filter(text => /^\d+( to \d+)?$/.test(text))).toEqual([...expected])
  })
}

for (const [name, task] of [
  ['without a task', null],
  ['with a task of one phase', { ...TASK, phases: [TASK.phases[2]] }],
  ['with a finished task', FINISHED],
] as const) {
  test(`a session ${name} opens no panel and shows no line`, async ($, on) => {
    const { machine, clock } = fakeMachine(on, task)
    await startSession($, clock)

    expect(machine.panes).toEqual([])
    expect(await readTexts($, ROW)).toEqual(['engine row'])
  })
}

test('a folded entry says that some of its phases were dropped', async ($, on) => {
  const closed = Array.from({ length: 7 }, (_, index) => ({ id: `${index + 1}`, name: `P${index + 1}`, state: index === 1 ? 'dropped' : 'done' }))
  const phases = [...closed, { id: '8', name: 'Current', state: 'now' }]
  const { clock } = fakeMachine(on, { ...TASK, phases, steps: [] })
  await startSession($, clock)
  const texts = await readTexts($, PANE)

  expect(texts.slice(texts.indexOf('1 to 5'), texts.indexOf('1 to 5') + 2)).toEqual(['1 to 5', 'done or dropped'])
})

test('a ticked step moves the panel on at the next look', async ($, on) => {
  const { machine, clock } = fakeMachine(on, TASK)
  await startSession($, clock)
  machine.version = 2
  machine.task = { ...TASK, steps: TASK.steps.map(step => ({ ...step, state: 'done' })) }
  await clock.advance(TICK_MS)

  expect(await readTexts($, PANE)).toContain('1 of 3 phases done, 3 of 3 steps in this one')
})

test('a step ticked while the script reads shows at the next look', async ($, on) => {
  const { machine, clock } = fakeMachine(on, TASK)
  await startSession($, clock)
  machine.version = 2
  machine.duringRead = () => {
    machine.duringRead = () => {}
    machine.version = 3
    machine.task = { ...TASK, steps: TASK.steps.map(step => ({ ...step, state: 'done' })) }
  }
  await clock.advance(TICK_MS)
  await clock.advance(TICK_MS)

  expect(await readTexts($, PANE)).toContain('1 of 3 phases done, 3 of 3 steps in this one')
})

test('without a change the script runs only for a full read', async ($, on) => {
  const { machine, clock } = fakeMachine(on, TASK)
  await startSession($, clock)
  // The first look finds the task, the second one reads it with the times of its files.
  await clock.advance(TICK_MS)
  await clock.advance(FULL_READ_MS - TICK_MS)
  expect(machine.scriptRuns).toBe(2)

  await clock.advance(TICK_MS)
  expect(machine.scriptRuns).toBe(3)
})

test('the panel closes when the last phase is done', async ($, on) => {
  const { machine, clock } = fakeMachine(on, TASK)
  await startSession($, clock)
  machine.version = 2
  machine.task = FINISHED
  await clock.advance(TICK_MS)

  expect(machine.panes).toEqual([])
})

test('a narrow terminal gets one line with phase and step', async ($, on) => {
  const { clock } = fakeMachine(on, TASK, { isWide: false })
  await startSession($, clock)
  const texts = await readTexts($, ROW)

  expect(texts).toContain('engine row')
  expect(texts).toContain('Task: phase 3 of 4, Orders, step 3.2, Form (2 of 3)')
})

test('a long run stays above the prompt beside the panel, without its own task line', async ($, on) => {
  const { clock } = fakeMachine(on, TASK, { run: LINT_RUN })
  await startSession($, clock)
  const texts = await readTexts($, ROW)

  expect(texts).toContain('Lint, 12 files, running for 1 min 02 s')
  expect(texts).not.toContain('task')
})

test('a long run and the line of a narrow terminal stand together', async ($, on) => {
  const { clock } = fakeMachine(on, TASK, { isWide: false, run: LINT_RUN })
  await startSession($, clock)
  const texts = await readTexts($, ROW)

  expect(texts).toContain('Lint, 12 files, running for 1 min 02 s')
  expect(texts).toContain('Task: phase 3 of 4, Orders, step 3.2, Form (2 of 3)')
  expect(texts).not.toContain('task')
})

test('a long run names the task again once the user closed the panel', async ($, on) => {
  const { clock } = fakeMachine(on, TASK, { dismissed: PLAN_FILE, run: LINT_RUN })
  await startSession($, clock)

  expect(await readTexts($, ROW)).toContain('shop, phase 3 of 4: Orders')
})

test('a panel closed for this task stays closed until the command opens it', async ($, on) => {
  const { machine, clock } = fakeMachine(on, TASK, { dismissed: PLAN_FILE })
  await startSession($, clock)
  expect(machine.panes).toEqual([])

  await $.command.run({ command: COMMAND, args: '' })
  await clock.advance(TICK_MS)
  expect(machine.panes).toEqual(['task-plan'])
})

test('the command says when all phases are done and opens no panel', async ($, on) => {
  const { machine, clock } = fakeMachine(on, FINISHED)
  await startSession($, clock)

  const result = await $.command.run({ command: COMMAND, args: '' })

  expect(result.text).toBe('All phases of the task are done.')
  expect(machine.panes).toEqual([])
})

test('the command says when the session has no task', async ($, on) => {
  const { clock } = fakeMachine(on, null)
  await startSession($, clock)

  const result = await $.command.run({ command: COMMAND, args: '' })
  expect(result.text).toBe('This session has no task with phases.')
})
