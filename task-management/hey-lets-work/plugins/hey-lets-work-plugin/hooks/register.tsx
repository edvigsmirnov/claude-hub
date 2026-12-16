import type { EngineInterface, Register } from 'claude-code'

const COMMAND_NAME = 'hey-lets-work-fresh-session'
const RETRY_DELAY_MS = 300
const RETRY_COUNT = 20
const FALLBACK_TEXT = `${COMMAND_NAME} failed; run /hey-lets-work-save, /clear and /hey-lets-work-pickup by hand.`

type TaskState = { state: string; isStale: boolean }

export const register: Register = on => {
  let isWaitingForSave = false

  on('session.start', async ($, e, next) => {
    await $.command.register({
      name: COMMAND_NAME,
      description: 'Save, clear the context, continue the task.',
    })
    return next(e)
  })

  on('command.run', { command: COMMAND_NAME }, async $ => {
    const taskState = await readTaskState($)
    if (taskState === undefined || taskState.isStale) {
      isWaitingForSave = true
      void runWhenIdle($, () => $.command.run({ command: 'hey-lets-work-save', args: '' }))
      return { text: 'Saving the task, then clearing the context and continuing.' }
    }
    void runWhenIdle($, () => clearAndContinue($, taskState.state))
    return { text: 'Clearing the context and continuing the task.' }
  }).catch(() => ({ text: FALLBACK_TEXT }))

  on('turn.complete', async ($, e, next) => {
    const result = await next(e)
    if (isWaitingForSave && e.agentId === undefined) {
      isWaitingForSave = false
      if (e.reason === 'answer') {
        void runWhenIdle($, () => clearAndContinue($, 'halted'))
      } else {
        $.ui.toast(`${COMMAND_NAME}: save turn ended (${e.reason}); context kept.`)
      }
    }
    return result
  })
}

async function readTaskState($: EngineInterface): Promise<TaskState | undefined> {
  try {
    const hookEnv = await $.process.hookEnv()
    const script = `${hookEnv.CLAUDE_PLUGIN_ROOT}/../hey-lets-work/taskview.py`
    const projectRoot = await $.session.root()
    const { exitCode, stdout } = await $.process.run(['python3', '-I', script, 'state', '--dir', projectRoot], {
      env: hookEnv,
    })
    if (exitCode !== 0) {
      return undefined
    }
    const values = new Map(
      stdout.split('\n').filter(line => line.includes(': ')).map(line => line.split(': ', 2) as [string, string]),
    )
    const state = values.get('state')
    return state === undefined ? undefined : { state, isStale: values.get('stale') !== 'no' }
  } catch {
    return undefined
  }
}

async function clearAndContinue($: EngineInterface, state: string) {
  await clearContext($)
  const args = state === 'none' ? '' : 'continue'
  await $.command.run({ command: 'hey-lets-work', args })
}

// $.session.load refuses where a host such as the desktop app owns the conversation; there the built-in /clear
// runs instead, which such a host lists.
async function clearContext($: EngineInterface) {
  const surfaces = await $.session.surfaces()
  if (!surfaces.includes('terminal')) {
    await $.command.run({ command: 'clear' })
    return
  }
  const loaded = await $.session.load({ messages: [] })
  if (loaded.skip !== undefined) {
    $.ui.toast(`${COMMAND_NAME}: clear skipped: ${loaded.skip}`)
  }
}

// The engine refuses these calls while a turn or command still runs, so retry until it is idle.
async function runWhenIdle($: EngineInterface, work: () => Promise<unknown>) {
  let lastError: unknown
  for (let attempt = 0; attempt < RETRY_COUNT; attempt++) {
    await $.clock.sleep(RETRY_DELAY_MS)
    try {
      await work()
      return
    } catch (error) {
      lastError = error
    }
  }
  $.ui.toast(`${COMMAND_NAME}: gave up: ${String(lastError)}`)
}
