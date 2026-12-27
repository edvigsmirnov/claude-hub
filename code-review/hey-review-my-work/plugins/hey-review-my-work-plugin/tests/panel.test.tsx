import { expect, mock, test } from 'claude-code/testing'

const START_MS = 1_800_000_000_000
const START_SECONDS = START_MS / 1000
const TICK_MS = 3000
const WORK = '/repo/.git/hey-review-my-work/r1'
const COMMAND = 'hey-review-my-work-plan'

const PLAN = {
  work: WORK,
  root: 'shop',
  hasSeveralSessions: true,
  groupsDone: 1,
  groups: 4,
  findings: 7,
  findingsPerSection: [
    { name: 'Correctness', count: 5 },
    { name: 'Tests', count: 2 },
  ],
  steps: [
    { id: 'triage', state: 'done' },
    { id: 'baseline', state: 'done' },
    { id: 'overview', state: 'done' },
    { id: 'group-1', number: 1, name: 'Orders', state: 'done', candidates: 12 },
    { id: 'group-2', number: 2, name: 'Stock', state: 'begun', sessionsAhead: 0 },
    { id: 'group-3', number: 3, name: 'Prices', state: 'now', sessionsAhead: 0, activity: 'proving', since: START_SECONDS - 720, stepSince: START_SECONDS - 1800 },
    { id: 'group-4', number: 4, name: 'Invoices', state: 'ahead', sessionsAhead: 1 },
    { id: 'report', state: 'ahead' },
  ],
}

const FIXES_STEP = {
  id: 'fixes',
  state: 'now',
  activity: null,
  since: START_SECONDS - 240,
  stepSince: START_SECONDS - 1320,
  fixesReady: 3,
  fixesTotal: 8,
  finding: { id: 'B4', title: 'Refresh token is lost' },
}

const REPORTED = { ...PLAN, steps: [{ id: 'report', state: 'done' }] }

const PANE = {
  plugin: 'hey-review-my-work-plugin',
  component: 'Pane',
  requestId: 'review-plan',
  props: {
    title: 'Review plan',
    isFocused: false,
    bodyColumns: 50,
    placement: 'dock',
    scroll: { offset: 0, bodyRows: 40 },
    view: {},
  },
} as const

const ROW = {
  plugin: 'hey-review-my-work-plugin',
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

// Stands for the machine: the review on disk, what review.py prints for it, and a window that places panes or not.
function fakeMachine(on: any, plan: unknown, options: { isWide?: boolean; dismissed?: string } = {}) {
  const machine = { plan, version: 1, fixesVersion: 1, isHeld: true, scriptRuns: 0, isWide: options.isWide ?? true, panes: [] as string[] }
  const clock = mock.clock(on, { now: START_MS })
  mock.store(on, options.dismissed === undefined ? {} : { dismissedReviews: [options.dismissed] })
  mock.env(on, { HOME: '/user-home' })
  on('command.register', (_: unknown, e: any) => ({ value: { command: e.name } }))
  on('session.start', (_: unknown, e: any) => ({ cwd: e.cwd }))
  on('session.id', () => ({ value: 'session-a' }))
  on('process.hookEnv', () => ({ value: { CLAUDE_PID: '10', CLAUDE_PLUGIN_ROOT: '/plugin' } }))
  on('process.run', () => {
    machine.scriptRuns += 1
    return { value: { exitCode: 0, stdout: JSON.stringify(machine.plan), stderr: '' } }
  })
  on('fs.read', (_: unknown, e: any) => {
    if (!machine.isHeld || e.path !== '/user-home/.cache/hey-review-my-work/held/10.json') {
      throw new Error('ENOENT')
    }
    return { value: JSON.stringify({ work: WORK, start: '1' }) }
  })
  on('fs.stat', (_: unknown, e: any) => {
    const mtimeMs = e.path === `${WORK}/fixes` ? machine.fixesVersion : machine.version
    return { value: { kind: 'file', size: 1, mtimeMs, isLink: false } }
  })
  on('ui.panes', () => ({
    value: machine.panes.map(id => ({ id, title: id, isShown: true, isFocused: false, isPlaced: machine.isWide })),
  }))
  on('ui.open', (_: unknown, e: any) => {
    machine.panes = [e.id]
    return { value: machine.isWide ? { isPlaced: true } : { isPlaced: false, reason: 'narrow' } }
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
  await $.session.start({ cwd: '/repo', surface: 'terminal', isInteractive: true })
  await clock.advance(TICK_MS)
}

async function readTexts($: any, site: any, surface = 'terminal'): Promise<string[]> {
  const ui = await $.ui.mount({ ...site, surface })
  return (await ui.findAll({ type: 'Text' })).map((text: any) => text.text)
}

for (const surface of ['terminal', 'desktop']) {
  test(`the panel lists every step with its state, ${surface}`, async ($, on) => {
    const { machine, clock } = fakeMachine(on, PLAN)
    await startSession($, clock)

    expect(machine.panes).toEqual(['review-plan'])
    expect((await readTexts($, PANE, surface)).filter(text => text !== '')).toEqual([
      'Review of shop',
      '1 of 4 parts done, 7 findings',
      'Correctness 5, Tests 2',
      '✓',
      'Setup',
      '✓',
      'Starting checks',
      '✓',
      'How the project is built',
      '✓',
      '1 Orders',
      '12 checked',
      '◦',
      '2 Stock',
      'begun',
      '▶',
      '3 Prices',
      'this session',
      'proving 12 min, 30 min in total',
      '4 Invoices',
      'next session',
      'Report',
    ])
  })
}

test('a review without findings has no line between its totals and its steps', async ($, on) => {
  const { clock } = fakeMachine(on, { ...PLAN, findings: 0, findingsPerSection: [] })
  await startSession($, clock)

  expect((await readTexts($, PANE)).slice(0, 3)).toEqual(['Review of shop', '1 of 4 parts done, 0 findings', '✓'])
})

for (const [name, change, expected] of [
  ['without a recorded activity shows only its session', { sessionsAhead: 0 }, ['this session']],
  ['forecast for the next session shows that', { sessionsAhead: 1 }, ['next session']],
  [
    'in work belongs to this session whatever the forecast',
    { sessionsAhead: 1, activity: 'reading', since: START_SECONDS - 60, stepSince: START_SECONDS - 60 },
    ['this session', 'first reading 1 min'],
  ],
  [
    'without activities shows its time alone',
    { sessionsAhead: 0, activity: null, since: START_SECONDS - 60, stepSince: START_SECONDS - 60 },
    ['this session', '1 min'],
  ],
] as const) {
  test(`a current part ${name}`, async ($, on) => {
    const step = { id: 'group-1', number: 1, name: 'Orders', state: 'now', ...change }
    const { clock } = fakeMachine(on, { ...PLAN, steps: [step] })
    await startSession($, clock)
    const texts = await readTexts($, PANE)

    expect(texts.slice(texts.indexOf('1 Orders') + 1)).toEqual([...expected])
  })
}

for (const [name, change, expected] of [
  ['in work shows the ready fixes and the finding', {}, ['3 of 8 ready', 'B4 Refresh token is lost', 'this fix 4 min, 22 min in total']],
  [
    'between two fixes shows the ready fixes and the time',
    { finding: undefined, since: START_SECONDS - 1320 },
    ['3 of 8 ready', '22 min'],
  ],
  ['without findings shows no count', { finding: undefined, since: undefined, fixesReady: 0, fixesTotal: 0 }, ['']],
  ['done keeps its count', { state: 'done', finding: undefined, since: undefined, fixesReady: 8 }, ['8 of 8 ready']],
  ['ahead shows no count', { state: 'ahead', finding: undefined, since: undefined }, ['']],
] as const) {
  test(`the fixes step ${name}`, async ($, on) => {
    const { clock } = fakeMachine(on, { ...PLAN, steps: [{ ...FIXES_STEP, ...change }] })
    await startSession($, clock)
    const texts = await readTexts($, PANE)

    expect(texts.slice(texts.indexOf('Fixes') + 1)).toEqual([...expected])
  })
}

test('a saved fix updates the count although the review files stay the same', async ($, on) => {
  const { machine, clock } = fakeMachine(on, { ...PLAN, steps: [FIXES_STEP] })
  await startSession($, clock)
  machine.fixesVersion = 2
  machine.plan = { ...PLAN, steps: [{ ...FIXES_STEP, fixesReady: 4 }] }
  await clock.advance(TICK_MS)

  expect(await readTexts($, PANE)).toContain('4 of 8 ready')
})

test('a narrow terminal gets one line with the ready fixes and the finding', async ($, on) => {
  const { clock } = fakeMachine(on, { ...PLAN, steps: [FIXES_STEP] }, { isWide: false })
  await startSession($, clock)

  expect(await readTexts($, ROW)).toContain('Review: Fixes, 3 of 8 ready, now B4')
})

for (const [name, plan] of [
  ['of one session', { ...PLAN, hasSeveralSessions: false }],
  ['whose report is done', REPORTED],
  ['without a plan yet', null],
] as const) {
  test(`a review ${name} opens no panel and shows no line`, async ($, on) => {
    const { machine, clock } = fakeMachine(on, plan)
    await startSession($, clock)

    expect(machine.panes).toEqual([])
    expect(await readTexts($, ROW)).toEqual(['engine row'])
  })
}

test('a session without a review runs no script', async ($, on) => {
  const { machine, clock } = fakeMachine(on, PLAN)
  machine.isHeld = false
  await startSession($, clock)

  expect(machine.scriptRuns).toBe(0)
  expect(machine.panes).toEqual([])
})

test('the script runs again only after the review changed', async ($, on) => {
  const { machine, clock } = fakeMachine(on, PLAN)
  await startSession($, clock)
  await clock.advance(TICK_MS * 3)
  expect(machine.scriptRuns).toBe(1)

  machine.version = 2
  machine.plan = { ...PLAN, findings: 8 }
  await clock.advance(TICK_MS)
  expect(machine.scriptRuns).toBe(2)
  expect(await readTexts($, PANE)).toContain('1 of 4 parts done, 8 findings')
})

test('the panel closes when the report is done', async ($, on) => {
  const { machine, clock } = fakeMachine(on, PLAN)
  await startSession($, clock)
  machine.version = 2
  machine.plan = REPORTED
  await clock.advance(TICK_MS)

  expect(machine.panes).toEqual([])
})

test('a narrow terminal gets one line that names the part and the activity', async ($, on) => {
  const { clock } = fakeMachine(on, PLAN, { isWide: false })
  await startSession($, clock)
  const texts = await readTexts($, ROW)

  expect(texts).toContain('engine row')
  expect(texts).toContain('Review: part 3 of 4, Prices, proving')
})

test('the line stays away while the panel is drawn', async ($, on) => {
  const { clock } = fakeMachine(on, PLAN)
  await startSession($, clock)

  expect(await readTexts($, ROW)).toEqual(['engine row'])
})

test('a panel closed for this review stays closed until the command opens it', async ($, on) => {
  const { machine, clock } = fakeMachine(on, PLAN, { dismissed: WORK })
  await startSession($, clock)
  expect(machine.panes).toEqual([])

  await $.command.run({ command: COMMAND, args: '' })
  await clock.advance(TICK_MS)
  expect(machine.panes).toEqual(['review-plan'])
})

test('a panel closed for an earlier review opens for the next one', async ($, on) => {
  const { machine, clock } = fakeMachine(on, PLAN, { dismissed: '/repo/.git/hey-review-my-work/r0' })
  await startSession($, clock)

  expect(machine.panes).toEqual(['review-plan'])
})

test('the command keeps the panel open for a review of one session', async ($, on) => {
  const { machine, clock } = fakeMachine(on, { ...PLAN, hasSeveralSessions: false })
  await startSession($, clock)
  await $.command.run({ command: COMMAND, args: '' })
  await clock.advance(TICK_MS)

  expect(machine.panes).toEqual(['review-plan'])
})

test('the command says when the review is finished and opens no panel', async ($, on) => {
  const { machine, clock } = fakeMachine(on, REPORTED)
  await startSession($, clock)

  const result = await $.command.run({ command: COMMAND, args: '' })

  expect(result.text).toBe('The review is finished.')
  expect(machine.panes).toEqual([])
})

test('the command says when there is no review to show', async ($, on) => {
  const { machine, clock } = fakeMachine(on, null)
  machine.isHeld = false
  await startSession($, clock)

  const result = await $.command.run({ command: COMMAND, args: '' })
  expect(result.text).toBe('This session has no open review with a plan.')
})
