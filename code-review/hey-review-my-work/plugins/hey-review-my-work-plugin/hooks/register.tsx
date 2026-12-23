import type { EngineInterface, Register } from 'claude-code'

import { registerPanel, startPanel } from './panel'

const COMMAND_NAME = 'hey-review-my-work-fresh-session'
const RETRY_DELAY_MS = 300
const RETRY_COUNT = 20
const FALLBACK_TEXT = `${COMMAND_NAME} failed; run /clear and /hey-review-my-work by hand.`

export const register: Register = on => {
  registerPanel(on)

  on('session.start', async ($, e, next) => {
    await $.command.register({
      name: COMMAND_NAME,
      description: 'Clear the context, continue the review.',
    })
    await startPanel($)
    // A plugin file replaced during a turn reloads the plugin at the turn end and ends the calls of the old version,
    // so the new version finishes what the old one left or had only begun.
    void takeHandoff($, 'reload', false)
    return next(e)
  })

  on('command.run', { command: COMMAND_NAME }, async $ => {
    void runWhenIdle($, () => clearAndContinue($))
    return { text: 'Clearing the context and continuing the review.' }
  }).catch(() => ({ text: FALLBACK_TEXT }))

  on('turn.complete', async ($, e, next) => {
    const result = await next(e)
    if (e.agentId === undefined) {
      void takeHandoff($, e.reason, e.answer === '')
    }
    return result
  })
}

// `review.py handoff` leaves the marker when automatic sessions go on; `handoff take` decides at the turn end
// whether to clear and continue now, wait for running background work, or drop the marker.
async function takeHandoff($: EngineInterface, reason: string, isAnswerEmpty: boolean) {
  try {
    const hookEnv = await $.process.hookEnv()
    const sessionId = await $.session.id()
    // The same path as review.py get_handoff_path; checked first so a turn without a marker starts no process.
    const home = (await $.env.get('HOME')) ?? (await $.env.get('USERPROFILE'))
    const marker = `${home}/.cache/hey-review-my-work/handoff/${sessionId}.json`
    if (home !== undefined && !(await $.fs.exists(marker))) {
      return
    }
    const script = `${hookEnv.CLAUDE_PLUGIN_ROOT}/../hey-review-my-work/review.py`
    const command = ['python3', '-I', script, 'handoff', 'take', '--session', sessionId, '--reason', reason]
    if (isAnswerEmpty) {
      command.push('--empty-answer')
    }
    const { exitCode, stdout, stderr } = await $.process.run(command, { env: hookEnv })
    const verdict = stdout.trim()
    if (exitCode !== 0) {
      $.ui.toast(`${COMMAND_NAME}: automatic session failed: ${stderr.trim()}`)
    } else if (verdict === 'handoff: go') {
      await runWhenIdle($, () => clearAndContinue($))
    } else if (verdict !== 'handoff: none') {
      $.ui.toast(`${COMMAND_NAME}: ${verdict}`)
    }
  } catch (error) {
    $.ui.toast(`${COMMAND_NAME}: automatic session failed: ${String(error)}`)
  }
}

async function clearAndContinue($: EngineInterface) {
  await clearContext($)
  await $.command.run({ command: 'hey-review-my-work', args: 'continue' })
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
