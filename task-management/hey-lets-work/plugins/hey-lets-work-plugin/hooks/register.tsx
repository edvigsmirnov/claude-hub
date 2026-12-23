import type { EngineInterface, Register } from 'claude-code'

import { registerPlan, startPlan } from './plan'
import { registerProgress, startProgress } from './progress'

const COMMAND_NAME = 'hey-lets-work-fresh-session'
const RETRY_DELAY_MS = 300
const RETRY_COUNT = 20
const SAVING_SESSION_KEY = 'savingSession'
const FALLBACK_TEXT = `${COMMAND_NAME} failed; run /hey-lets-work-save, /clear and /hey-lets-work-pickup by hand.`

type TaskState = { state: string; isStale: boolean }

export const register: Register = on => {
  let isWaitingForSave = false

  // First, so that its line above the prompt adds to the display of long runs, which passes nothing on.
  registerPlan(on)
  registerProgress(on)

  on('session.start', async ($, e, next) => {
    await $.command.register({
      name: COMMAND_NAME,
      description: 'Save, clear the context, continue the task.',
    })
    await startPlan($)
    await startProgress($)
    // A plugin file replaced during a turn reloads the plugin at the turn end and ends the calls of the old version,
    // so the new version finishes what the old one left or had only begun.
    void takeHandoff($, 'reload', false)
    await remindOfSave($)
    return next(e)
  })

  on('command.run', { command: COMMAND_NAME }, async $ => {
    const taskState = await readTaskState($)
    if (taskState === undefined || taskState.isStale) {
      isWaitingForSave = true
      await $.store.set(SAVING_SESSION_KEY, await $.session.id())
      void runWhenIdle($, () => $.command.run({ command: 'hey-lets-work-save', args: '' }))
      return { text: 'Saving the task, then clearing the context and continuing.' }
    }
    void runWhenIdle($, () => clearAndContinue($, taskState.state))
    return { text: 'Clearing the context and continuing the task.' }
  }).catch(() => ({ text: FALLBACK_TEXT }))

  on('turn.complete', async ($, e, next) => {
    const result = await next(e)
    if (e.agentId !== undefined) {
      return result
    }
    if (isWaitingForSave) {
      isWaitingForSave = false
      if (e.reason === 'answer') {
        void runWhenIdle($, () => clearAndContinue($, 'halted'))
      } else {
        await $.store.set(SAVING_SESSION_KEY, '')
        $.ui.toast(`${COMMAND_NAME}: save turn ended (${e.reason}); context kept.`)
      }
    } else {
      void takeHandoff($, e.reason, e.answer === '')
    }
    return result
  })
}

// A plugin file replaced during the save turn ends the call that would clear the context. The version loaded then
// cannot see how the turn ended, so it leaves the clear to the user.
async function remindOfSave($: EngineInterface) {
  const savingSession = await $.store.get(SAVING_SESSION_KEY).catch(() => undefined)
  if (savingSession !== (await $.session.id())) {
    return
  }
  await $.store.set(SAVING_SESSION_KEY, '')
  $.ui.toast(`${COMMAND_NAME}: the plugin was updated during the save; run the command again to clear the context.`)
}

// `taskview.py handoff` leaves the marker when automatic sessions go on; `handoff take` decides at the turn end
// whether to clear and continue now, wait for running background work, or drop the marker.
async function takeHandoff($: EngineInterface, reason: string, isAnswerEmpty: boolean) {
  try {
    const hookEnv = await $.process.hookEnv()
    const sessionId = await $.session.id()
    // The same path as taskview.py get_handoff_path; checked first so a turn without a marker starts no process.
    const home = (await $.env.get('HOME')) ?? (await $.env.get('USERPROFILE'))
    const marker = `${home}/.cache/hey-lets-work/handoff/${sessionId}.json`
    if (home !== undefined && !(await $.fs.exists(marker))) {
      return
    }
    const script = `${hookEnv.CLAUDE_PLUGIN_ROOT}/../hey-lets-work/taskview.py`
    const command = ['python3', '-I', script, 'handoff', 'take', '--session', sessionId, '--reason', reason]
    if (isAnswerEmpty) {
      command.push('--empty-answer')
    }
    const { exitCode, stdout, stderr } = await $.process.run(command, { env: hookEnv })
    const verdict = stdout.trim()
    if (exitCode !== 0) {
      $.ui.toast(`${COMMAND_NAME}: automatic session failed: ${stderr.trim()}`)
    } else if (verdict === 'handoff: go') {
      await runWhenIdle($, () => clearAndContinue($, 'halted'))
    } else if (verdict !== 'handoff: none') {
      $.ui.toast(`${COMMAND_NAME}: ${verdict}`)
    }
  } catch (error) {
    $.ui.toast(`${COMMAND_NAME}: automatic session failed: ${String(error)}`)
  }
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
