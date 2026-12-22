import { expect, test } from 'claude-code/testing'

import { registerPlan, startPlan } from '../hooks/plan'

const PANE = 'task-plan'
const FULL_READ_MS = 15_000

function makeTask(slug: string) {
  return {
    slug,
    phases: [
      { id: '1', name: 'Orders', state: 'now' },
      { id: '2', name: 'Invoices', state: 'ahead' },
    ],
    steps: [],
    isWaitingForApproval: false,
    files: [`/work/.claude/tasks/${slug}/PLAN.md`],
  }
}

// Stands for the engine: the test harness has no call that closes a panel as the user does.
async function startEngine() {
  const engine = { task: makeTask('shop'), nowMs: 1_800_000_000_000, panes: [] as string[], store: {} as Record<string, unknown> }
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
    session: { id: async () => 'session-a', root: async () => '/work' },
    fs: { stat: async () => ({ mtimeMs: 1 }) },
    process: {
      hookEnv: async () => ({ CLAUDE_PLUGIN_ROOT: '/plugin' }),
      run: async () => ({ exitCode: 0, stdout: JSON.stringify(engine.task) }),
    },
    ui: {
      panes: async () => engine.panes.map(id => ({ id, isPlaced: true })),
      open: async ({ id }: { id: string }) => {
        engine.panes = [id]
        return { isPlaced: true }
      },
      close: async () => void (engine.panes = []),
      // The panel redraws at the end of each look at the task.
      invalidate: () => finishLook(),
    },
  }
  registerPlan(((event: string, ...rest: any[]) => {
    hooks[event] = rest.at(-1)
    return { catch: () => undefined }
  }) as any)
  await startPlan($)

  const lookAgain = async () => {
    engine.nowMs += FULL_READ_MS
    await new Promise<void>(resolve => {
      finishLook = resolve
      look()
    })
  }
  return {
    engine,
    workOn: async (slug: string) => {
      engine.task = makeTask(slug)
      await lookAgain()
    },
    openWithCommand: () => hooks['command.run']?.($, {}),
    closeAsUser: async () => {
      await hooks['ui.close']?.($, { id: PANE, origin: { kind: 'person' } }, async () => void (engine.panes = []))
      await lookAgain()
    },
  }
}

test('a panel the user closed stays closed for its task, also after the panel of another task was closed', async () => {
  const { engine, workOn, closeAsUser } = await startEngine()
  await workOn('shop')
  await closeAsUser()
  await workOn('bank')
  const panesOfOtherTask = engine.panes
  await closeAsUser()

  await workOn('shop')

  expect(panesOfOtherTask).toEqual([PANE])
  expect(engine.panes).toEqual([])
})

test('the command lets the panel of the task open by itself again', async () => {
  const { engine, workOn, closeAsUser, openWithCommand } = await startEngine()
  await workOn('shop')
  await closeAsUser()

  await openWithCommand()

  // Only the store shows what a later session finds.
  expect(engine.store).toEqual({ dismissedTasks: [] })
})
