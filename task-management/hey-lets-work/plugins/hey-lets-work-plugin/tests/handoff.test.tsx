import { expect, mock, test } from 'claude-code/testing'

const MARKER = '/user-home/.cache/hey-lets-work/handoff/session-a.json'
const IDLE_WAIT_MS = 300

// Stands for the machine: the marker file of an automatic session and what taskview.py decides about it.
function fakeMachine(on: any, { hasMarker, verdict = '' }: { hasMarker: boolean; verdict?: string }) {
  const machine = { takes: [] as string[][], actions: [] as string[] }
  const clock = mock.clock(on, { now: 1_800_000_000_000 })
  mock.store(on, {})
  mock.env(on, { HOME: '/user-home' })
  on('command.register', (_: unknown, e: any) => ({ value: { command: e.name } }))
  on('command.run', (_: unknown, e: any) => {
    machine.actions.push(`/${e.command} ${e.args ?? ''}`.trim())
    return { value: {} }
  })
  on('session.start', (_: unknown, e: any) => ({ cwd: e.cwd }))
  on('session.id', () => ({ value: 'session-a' }))
  on('session.root', () => ({ value: '/work' }))
  // A background chat of the desktop app: the test engine cannot clear a conversation as the terminal does.
  on('session.surfaces', () => ({ value: [] }))
  on('process.hookEnv', () => ({ value: { CLAUDE_PID: '10', CLAUDE_PLUGIN_ROOT: '/plugin' } }))
  on('process.run', (_: unknown, e: any) => {
    if (e.argv.includes('handoff')) {
      machine.takes.push(e.argv.slice(e.argv.indexOf('handoff')))
      return { value: { exitCode: 0, stdout: `${verdict}\n`, stderr: '' } }
    }
    return { value: { exitCode: 0, stdout: 'null', stderr: '' } }
  })
  on('fs.exists', (_: unknown, e: any) => ({ value: hasMarker && e.path === MARKER }))
  on('ui.toast', (_: unknown, e: any) => {
    machine.actions.push(`toast: ${e.text ?? e.message}`)
    return { value: undefined }
  })
  return { machine, clock }
}

async function loadPlugin($: any, clock: any) {
  await $.session.start({ cwd: '/work', surface: 'terminal', isInteractive: true })
  await clock.advance(IDLE_WAIT_MS)
}

test('a plugin loaded with a marker of its session clears the context and continues', async ($, on) => {
  const { machine, clock } = fakeMachine(on, { hasMarker: true, verdict: 'handoff: go' })
  await loadPlugin($, clock)

  expect(machine.takes).toEqual([['handoff', 'take', '--session', 'session-a', '--reason', 'reload']])
  expect(machine.actions).toEqual(['/clear', '/hey-lets-work continue'])
})

test('a plugin loaded with a marker that waits for a background run keeps the context', async ($, on) => {
  const { machine, clock } = fakeMachine(on, { hasMarker: true, verdict: 'handoff: none' })
  await loadPlugin($, clock)

  expect(machine.takes.length).toBe(1)
  expect(machine.actions).toEqual([])
})

test('a plugin loaded at the end of a save turn asks once for the command again', async ($, on) => {
  const { machine, clock } = fakeMachine(on, { hasMarker: false })
  await loadPlugin($, clock)
  await $.command.run({ command: 'hey-lets-work-fresh-session', args: '' })
  await clock.advance(IDLE_WAIT_MS)

  await loadPlugin($, clock)
  await loadPlugin($, clock)

  expect(machine.actions).toEqual([
    '/hey-lets-work-save',
    'toast: hey-lets-work-fresh-session: the plugin was updated during the save; run the command again to clear the context.',
  ])
})

test('a plugin loaded without a marker asks for no decision', async ($, on) => {
  const { machine, clock } = fakeMachine(on, { hasMarker: false })
  await loadPlugin($, clock)

  expect(machine.takes).toEqual([])
  expect(machine.actions).toEqual([])
})
