import { expect, mock, test } from 'claude-code/testing'

const START_MS = 1_800_000_000_000
const START_SECONDS = START_MS / 1000
const TICK_MS = 2000

const ROW = {
  plugin: 'hey-lets-work-plugin',
  component: 'AbovePrompt',
  requestId: 'above-prompt',
  props: {
    hasSurvey: false,
    isCollapsed: false,
    isWorking: false,
    maxRows: 20,
    bodyColumns: 120,
    scroll: { offset: 0, bodyRows: 20 },
    view: {},
  },
} as const

const TESTS_RUN = {
  title: 'suite',
  unit: 'tests',
  claudePid: '10',
  runPid: 20,
  startedAt: START_SECONDS - 100,
  updatedAt: START_SECONDS,
  done: 50,
  total: 200,
  failed: [] as string[],
}

const PLAY_RUN = {
  title: 'play',
  unit: 'missions',
  claudePid: '10',
  startedAt: START_SECONDS - 9000,
  updatedAt: START_SECONDS,
  items: [
    { name: 'm0', result: 'ok', seconds: 120 },
    { name: 'm1', result: 'ok', note: '2 problems', seconds: 120 },
    { name: 'm2', result: 'failed', seconds: 120 },
    { name: 'm3' },
    { name: 'm4' },
    { name: 'm5' },
    { name: 'm6' },
    { name: 'm7' },
  ],
  now: 'm3',
  steps: ['starting', 'playing'],
  step: 'playing',
}

// 20 missions, the fewest that get a bar and a time left; the first `finished.length` are done.
function makeLongPlay(finished: { result: string; seconds: number }[]) {
  const items = Array.from({ length: 20 }, (_, index) => ({ name: `m${index}`, ...finished[index] }))
  return { ...PLAY_RUN, items, now: `m${finished.length}` }
}

// Stands for the machine: progress files, the process list and the task's status. Tests change its fields.
function fakeMachine(on: any, files: Record<string, unknown>, storedShort?: boolean) {
  const machine = { files, livePids: ['20'], hasTask: true, step: 'step 2.1, the row (1 of 2)' }
  const clock = mock.clock(on, { now: START_MS })
  mock.store(on, storedShort === undefined ? {} : { isProgressShort: storedShort })
  mock.env(on, { HOME: '/home/user' })
  on('command.register', () => ({ value: { command: 'hey-lets-work-fresh-session' } }))
  on('session.start', (_: unknown, e: any) => ({ cwd: e.cwd }))
  on('session.root', () => ({ value: '/work' }))
  on('process.hookEnv', () => ({ value: { CLAUDE_PID: '10', CLAUDE_PLUGIN_ROOT: '/plugin' } }))
  on('process.run', (_: unknown, e: any) => {
    const isKill = e.argv[0] === 'kill'
    const status = machine.hasTask
      ? `Active task \`demo\`. Status:\nPhase: 2 of 3 — build, ${machine.step}\n`
      : 'No active task.\n'
    return {
      value: {
        exitCode: isKill && !machine.livePids.includes(e.argv[2]) ? 1 : 0,
        stdout: isKill ? '' : status,
        stderr: '',
      },
    }
  })
  on('fs.list', () => ({
    value: Object.keys(machine.files).map(name => ({ name, kind: 'file', size: 1, mtimeMs: 0, isLink: false })),
  }))
  on('fs.read', (_: unknown, e: any) => {
    const content = machine.files[e.path.split('/').pop()]
    return { value: typeof content === 'string' ? content : JSON.stringify(content) }
  })
  on('prompt.submit', (_: unknown, e: any) => ({ text: e.text }))
  on('ui.render', ($: any, e: any) => {
    const { Text } = $.ui.resolve(e)
    return <Text>engine row</Text>
  })
  return { machine, clock }
}

async function mountRow($: any, clock: any, surface = 'terminal', columns = 120) {
  await $.session.start({ cwd: '/work', surface, isInteractive: true })
  await clock.advance(TICK_MS)
  return $.ui.mount({ ...ROW, props: { ...ROW.props, bodyColumns: columns }, surface })
}

// The words on screen, one string per outermost Text.
async function readTexts(ui: any): Promise<string> {
  return (await ui.findAll({ type: 'Text' })).map((text: any) => text.text).join('\n')
}

async function readBorders(ui: any): Promise<string[]> {
  return (await ui.findAll({ type: 'Box' })).flatMap((box: any) => box.props?.borderStyle ?? [])
}

test('a counted run shows bar, count, running time and time left', async ($, on) => {
  const { clock } = fakeMachine(on, { 'run-20.json': TESTS_RUN })
  const texts = await readTexts(await mountRow($, clock))

  expect(texts).toContain('━━━━──────────── suite, 50 of 200 tests, running for 1 min 42 s, about 5 min left')
})

for (const [total, line] of [
  [19, 'suite, 10 of 19 tests, running for 1 min 42 s'],
  [20, '━━━━━━━━──────── suite, 10 of 20 tests, running for 1 min 42 s, about 2 min left'],
] as const) {
  test(`a run of ${total} items ${total < 20 ? 'has no bar and no time left' : 'has both'}`, async ($, on) => {
    const { clock } = fakeMachine(on, { 'run-20.json': { ...TESTS_RUN, done: 10, total } })
    const lines = (await readTexts(await mountRow($, clock))).split('\n')

    expect(lines).toContain(line)
  })
}

for (const surface of ['terminal', 'desktop']) {
  test(`a run whose finished items cannot be counted shows only how many it has, ${surface}`, async ($, on) => {
    const run = { ...TESTS_RUN, title: 'lint', unit: 'files', done: undefined, total: 25 }
    const { clock } = fakeMachine(on, { 'run-20.json': run })
    const lines = (await readTexts(await mountRow($, clock, surface))).split('\n')

    expect(lines).toContain('lint, 25 files, running for 1 min 42 s')
  })
}

for (const surface of ['terminal', 'desktop']) {
  test(`a counted run shows only its total until the first item is finished, ${surface}`, async ($, on) => {
    const run = { ...TESTS_RUN, title: 'lint', unit: 'files', done: 0, total: 25 }
    const { machine, clock } = fakeMachine(on, { 'run-20.json': run })
    const ui = await mountRow($, clock, surface)
    expect((await readTexts(ui)).split('\n')).toContain('lint, 25 files, running for 1 min 42 s')

    machine.files = { 'run-20.json': { ...run, done: 1 } }
    await clock.advance(TICK_MS)
    expect(await readTexts(ui)).toContain('1 of 25 files, running for 1 min 44 s')
  })
}

test('a run that counts nothing shows its running time', async ($, on) => {
  const { clock } = fakeMachine(on, { 'run-20.json': { ...TESTS_RUN, title: 'build', done: undefined, total: null } })
  const lines = (await readTexts(await mountRow($, clock))).split('\n')

  expect(lines).toContain('build, running for 1 min 42 s')
})

test('the time left does not rise while an item runs', async ($, on) => {
  const run = { ...TESTS_RUN, startedAt: START_SECONDS - 600, doneAt: START_SECONDS, done: 10, total: 20 }
  const { machine, clock } = fakeMachine(on, { 'run-20.json': run })
  const ui = await mountRow($, clock)
  expect(await readTexts(ui)).toContain('running for 10 min 02 s, about 10 min left')

  machine.files = { 'run-20.json': { ...run, updatedAt: START_SECONDS + 180 } }
  await clock.advance(180_000)
  expect(await readTexts(ui)).toContain('running for 13 min 02 s, about 9 min left')
})

test('a narrow terminal gets the short bar', async ($, on) => {
  const { clock } = fakeMachine(on, { 'run-20.json': TESTS_RUN })
  const texts = await readTexts(await mountRow($, clock, 'terminal', 75))

  expect(texts).toContain('━━────── suite')
})

test('a run of items shows the current one, results and what is ahead', async ($, on) => {
  const { clock } = fakeMachine(on, { 'play.json': PLAY_RUN })
  const texts = await readTexts(await mountRow($, clock))

  expect(texts.split('\n')).toContain('play, 3 of 8 missions, 1 failed, running for 2 h 30 min')
  expect(texts).toContain('m3  starting > playing')
  expect(texts).toContain('m2 failed  |  m1 ok, 2 problems')
  expect(texts).toContain('m4, m5, m6 and 1 more')
  expect(texts).toContain('demo, phase 2 of 3: build, step 2.1, the row (1 of 2)')
})

test('the desktop app gets a filled bar under the same figures', async ($, on) => {
  const { clock } = fakeMachine(on, { 'run-20.json': { ...TESTS_RUN, failed: ['test_a'] } })
  const ui = await mountRow($, clock, 'desktop')
  const boxes = await ui.findAll({ type: 'Box' })

  expect(await readTexts(ui)).toContain('suite 50 of 200 tests, 1 failed, running for 1 min 42 s, about 5 min left')
  expect(boxes.map((box: any) => box.props?.width)).toContain('25%')
})

test('a long item shows its running time, which moves on, and no time left from the short ones', async ($, on) => {
  const play = makeLongPlay(Array(3).fill({ result: 'ok', seconds: 1 }))
  const { clock } = fakeMachine(on, {
    'run-20.json': { ...play, startedAt: START_SECONDS - 121, itemStartedAt: START_SECONDS - 118 },
  })
  const ui = await mountRow($, clock)
  expect(await readTexts(ui)).toContain('play, 3 of 20 missions, running for 2 min 03 s')
  expect(await readTexts(ui)).not.toContain('left')
  expect(await readTexts(ui)).toContain('2 min 00 s')

  await clock.advance(TICK_MS)
  expect(await readTexts(ui)).toContain('2 min 02 s')
})

test('one finished item gives no time left', async ($, on) => {
  const play = makeLongPlay([{ result: 'ok', seconds: 90 }])
  const { clock } = fakeMachine(on, { 'play.json': { ...play, startedAt: START_SECONDS - 98 } })
  const texts = await readTexts(await mountRow($, clock))

  expect(texts).toContain('play, 1 of 20 missions, running for 1 min 40 s')
  expect(texts).not.toContain('left')
})

test('a run that counts inside its items takes figures from the count and lists the items', async ($, on) => {
  const { clock } = fakeMachine(on, { 'play.json': { ...PLAY_RUN, ...TESTS_RUN, failed: ['test_a'] } })
  const texts = await readTexts(await mountRow($, clock))

  expect(texts).toContain('suite, 50 of 200 tests, 1 failed, running for 1 min 42 s, about 5 min left')
  expect(texts).toContain('test_a')
  expect(texts).toContain('m4, m5, m6 and 1 more')
})

test('a planned count below the finished one drops bar and time left', async ($, on) => {
  const { clock } = fakeMachine(on, { 'run-20.json': { ...TESTS_RUN, done: 208, total: 128 } })
  const texts = await readTexts(await mountRow($, clock))

  expect(texts).toContain('suite, 208 tests, running for 1 min 42 s')
  expect(texts).not.toContain('━')
})

for (const [name, claudePid] of [['another chat', '11'], ['no chat', null]] as const) {
  test(`a run of ${name} is not shown`, async ($, on) => {
    const { clock } = fakeMachine(on, { 'run-20.json': { ...TESTS_RUN, claudePid } })
    expect(await readTexts(await mountRow($, clock))).toBe('engine row')
  })
}

test('a file that is no progress file is left out', async ($, on) => {
  const { clock } = fakeMachine(on, { 'a.json': '{"title": "half', 'b.json': { claudePid: '10' }, 'run-20.json': TESTS_RUN })
  const texts = await readTexts(await mountRow($, clock))

  expect(texts).toContain('suite, 50 of 200 tests')
})

test('the row goes away when the file is deleted', async ($, on) => {
  const { machine, clock } = fakeMachine(on, { 'run-20.json': TESTS_RUN })
  const ui = await mountRow($, clock)
  machine.files = {}
  await clock.advance(TICK_MS)

  expect(await readTexts(ui)).toBe('engine row')
})

test('a long item is not called quiet before three times the average item time', async ($, on) => {
  const { machine, clock } = fakeMachine(on, { 'play.json': { ...PLAY_RUN, updatedAt: START_SECONDS - 350 } })
  const ui = await mountRow($, clock)
  expect(await readTexts(ui)).not.toContain('no news')

  machine.files = { 'play.json': { ...PLAY_RUN, updatedAt: START_SECONDS - 600 } }
  await clock.advance(TICK_MS)
  expect(await readTexts(ui)).toContain('running for 2 h 30 min, no news for 10 min')
})

test('a run whose process is gone shows as stopped until the next prompt of the user', async ($, on) => {
  const { machine, clock } = fakeMachine(on, { 'run-20.json': { ...TESTS_RUN, updatedAt: START_SECONDS - 60 } })
  machine.livePids = []
  const ui = await mountRow($, clock)
  expect(await readTexts(ui)).toContain('suite, 50 of 200 tests, stopped before its end')

  await $.prompt.submit({ text: 'done', origin: { kind: 'task-notification' } } as any)
  await clock.advance(TICK_MS)
  expect(await readTexts(ui)).toContain('stopped before its end')

  await $.prompt.submit({ text: 'next', origin: { kind: 'composer' } } as any)
  await clock.advance(TICK_MS)
  expect(await readTexts(ui)).toBe('engine row')
})

test('a later run in the file of a dismissed one is shown', async ($, on) => {
  const { machine, clock } = fakeMachine(on, { 'sweep.json': { ...TESTS_RUN, updatedAt: START_SECONDS - 60 } })
  machine.livePids = []
  const ui = await mountRow($, clock)
  await $.prompt.submit({ text: 'next', origin: { kind: 'composer' } } as any)
  await clock.advance(TICK_MS)

  machine.files = { 'sweep.json': { ...TESTS_RUN, title: 'later', startedAt: START_SECONDS, updatedAt: START_SECONDS } }
  await clock.advance(TICK_MS)
  expect(await readTexts(ui)).toContain('later, 50 of 200 tests')
})

test('Less leaves one line per run and More brings the details back', async ($, on) => {
  const { clock } = fakeMachine(on, { 'play.json': PLAY_RUN })
  const ui = await mountRow($, clock)
  await ui.press({ key: 'length' })
  const short = await readTexts(ui)
  expect(short).toContain('play, 3 of 8 missions')
  expect(short).not.toContain('m4')

  await ui.press({ key: 'length' })
  expect(await readTexts(ui)).toContain('m4, m5, m6 and 1 more')
})

test('the terminal frames the details and the short form', async ($, on) => {
  const { clock } = fakeMachine(on, { 'play.json': PLAY_RUN })
  const ui = await mountRow($, clock)
  expect(await readBorders(ui)).toEqual(['round'])

  await ui.press({ key: 'length' })
  expect(await readBorders(ui)).toEqual(['round'])
})

for (const isStoredShort of [false, true]) {
  test(`a single line has a frame and no button, ${isStoredShort ? 'short' : 'long'} form`, async ($, on) => {
    const { machine, clock } = fakeMachine(on, { 'run-20.json': TESTS_RUN }, isStoredShort)
    machine.hasTask = false
    const ui = await mountRow($, clock)

    expect(await readTexts(ui)).toContain('suite, 50 of 200 tests')
    expect(await readBorders(ui)).toEqual(['round'])
    expect(await ui.findAll({ key: 'length' })).toEqual([])
  })
}

for (const [detail, run, hasTask] of [
  ['a current item', { ...TESTS_RUN, now: 'test_b' }, false],
  ['a failure', { ...TESTS_RUN, failed: ['test_a'] }, false],
  ['finished items', { ...TESTS_RUN, items: [{ name: 'm0', result: 'ok' }] }, false],
  ['items ahead', { ...TESTS_RUN, items: [{ name: 'm0' }] }, false],
  ['a task', TESTS_RUN, true],
] as const) {
  test(`a run with ${detail} has the button in both forms`, async ($, on) => {
    const { machine, clock } = fakeMachine(on, { 'run-20.json': run })
    machine.hasTask = hasTask
    const ui = await mountRow($, clock)
    expect(await ui.findAll({ key: 'length' })).toHaveLength(1)

    await ui.press({ key: 'length' })
    expect(await ui.findAll({ key: 'length' })).toHaveLength(1)
  })
}

test('the desktop app gets no frame', async ($, on) => {
  const { clock } = fakeMachine(on, { 'play.json': PLAY_RUN })
  const ui = await mountRow($, clock, 'desktop')
  expect(await readTexts(ui)).toContain('m4, m5, m6 and 1 more')
  expect(await readBorders(ui)).toEqual([])
})

test('the short form is kept for the next session', async ($, on) => {
  const { clock } = fakeMachine(on, { 'play.json': PLAY_RUN }, true)
  expect(await readTexts(await mountRow($, clock))).not.toContain('m4')
})

test('a session that starts after Less shows the short form', async ($, on) => {
  const { clock } = fakeMachine(on, { 'play.json': PLAY_RUN })
  const ui = await mountRow($, clock)
  await ui.press({ key: 'length' })

  await $.session.start({ cwd: '/work', surface: 'terminal', isInteractive: true })
  await clock.advance(TICK_MS)
  expect(await readTexts(ui)).not.toContain('m4')
})

test('a survey keeps the band', async ($, on) => {
  const { clock } = fakeMachine(on, { 'play.json': PLAY_RUN })
  await mountRow($, clock)
  const props = { ...ROW.props, hasSurvey: true }
  const ui = await $.ui.mount({ ...ROW, requestId: 'with-survey', props, surface: 'terminal' })
  expect(await readTexts(ui)).toBe('engine row')
})

test('two runs stand in the order they started', async ($, on) => {
  const { clock } = fakeMachine(on, {
    'a.json': { ...TESTS_RUN, title: 'later' },
    'b.json': { ...TESTS_RUN, title: 'earlier', startedAt: START_SECONDS - 200 },
  })
  const texts = await readTexts(await mountRow($, clock))
  expect([...new Set(texts.match(/earlier|later/g))]).toEqual(['earlier', 'later'])
})

test('a run is not called stopped while its last sign of progress is recent', async ($, on) => {
  const { machine, clock } = fakeMachine(on, { 'run-20.json': TESTS_RUN })
  machine.livePids = []
  expect(await readTexts(await mountRow($, clock))).toContain('about 5 min left')
})

test('the time the current item has run is taken off the time left', async ($, on) => {
  const play = makeLongPlay(Array(3).fill({ result: 'ok', seconds: 120 }))
  const { clock } = fakeMachine(on, { 'play.json': { ...play, itemStartedAt: START_SECONDS - 118 } })
  expect(await readTexts(await mountRow($, clock))).toContain('about 32 min left')
})

test('the task line follows the task', async ($, on) => {
  const { machine, clock } = fakeMachine(on, { 'play.json': PLAY_RUN })
  const ui = await mountRow($, clock)
  machine.step = 'step 2.2, the rule (2 of 2)'
  await clock.advance(30_000)
  expect(await readTexts(ui)).toContain('demo, phase 2 of 3: build, step 2.2, the rule (2 of 2)')
})
