import { expect, test } from 'claude-code/testing'

import { registerPanel, startPanel } from '../hooks/panel'

const PANE = 'review-plan'
const TICK_MS = 3000

function makeReview(name: string) {
  return {
    work: `/work/.git/hey-review-my-work/${name}`,
    root: 'shop',
    hasSeveralSessions: true,
    groupsDone: 0,
    groups: 2,
    findings: 0,
    steps: [{ id: 'triage', state: 'done' }, { id: 'group-1', number: 1, name: 'Orders', state: 'now', sessionsAhead: 0 }],
  }
}

// Stands for the engine: the test harness has no call that closes a panel as the user does.
async function startEngine() {
  const engine = { review: makeReview('first'), nowMs: 1_800_000_000_000, panes: [] as string[], store: {} as Record<string, unknown> }
  const hooks: Record<string, (...args: any[]) => Promise<unknown>> = {}
  let look: () => void = () => undefined
  let finishLook: () => void = () => undefined
  const $: any = {
    command: { register: async () => undefined },
    clock: { now: async () => engine.nowMs, every: (_: number, callback: () => void) => (look = callback) },
    store: {
      get: async (key: string) => engine.store[key],
      set: async (key: string, value: unknown) => void (engine.store[key] = value),
    },
    session: { id: async () => 'session-a' },
    env: { get: async () => '/user-home' },
    fs: { stat: async () => ({ mtimeMs: 1 }), read: async () => JSON.stringify({ work: engine.review.work }) },
    process: {
      hookEnv: async () => ({ CLAUDE_PID: '10', CLAUDE_PLUGIN_ROOT: '/plugin' }),
      run: async () => ({ exitCode: 0, stdout: JSON.stringify(engine.review) }),
    },
    ui: {
      panes: async () => engine.panes.map(id => ({ id, isPlaced: true })),
      open: async ({ id }: { id: string }) => {
        engine.panes = [id]
        return { isPlaced: true }
      },
      close: async () => void (engine.panes = []),
      // The panel redraws at the end of each look at the review.
      invalidate: () => finishLook(),
    },
  }
  registerPanel(((event: string, ...rest: any[]) => {
    hooks[event] = rest.at(-1)
    return { catch: () => undefined }
  }) as any)
  await startPanel($)

  const lookAgain = async () => {
    engine.nowMs += TICK_MS
    await new Promise<void>(resolve => {
      finishLook = resolve
      look()
    })
  }
  return {
    engine,
    workOn: async (name: string) => {
      engine.review = makeReview(name)
      await lookAgain()
    },
    openWithCommand: () => hooks['command.run']?.($, {}),
    closeAsUser: async () => {
      await hooks['ui.close']?.($, { id: PANE, origin: { kind: 'person' } }, async () => void (engine.panes = []))
      await lookAgain()
    },
  }
}

test('a panel the user closed stays closed for its review, also after the panel of another review was closed', async () => {
  const { engine, workOn, closeAsUser } = await startEngine()
  await workOn('first')
  await closeAsUser()
  await workOn('second')
  const panesOfOtherReview = engine.panes
  await closeAsUser()

  await workOn('first')

  expect(panesOfOtherReview).toEqual([PANE])
  expect(engine.panes).toEqual([])
})

test('the command lets the panel of the review open by itself again', async () => {
  const { engine, workOn, closeAsUser, openWithCommand } = await startEngine()
  await workOn('first')
  await closeAsUser()

  await openWithCommand()

  // Only the store shows what a later session finds.
  expect(engine.store).toEqual({ dismissedReviews: [] })
})
