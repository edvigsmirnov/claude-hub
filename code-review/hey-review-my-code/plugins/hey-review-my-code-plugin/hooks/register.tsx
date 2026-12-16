import type { EngineInterface, Register } from 'claude-code'

const COMMAND_NAME = 'hey-review-my-code-fresh-session'
const RETRY_DELAY_MS = 300
const RETRY_COUNT = 20
const FALLBACK_TEXT = `${COMMAND_NAME} failed; run /clear and /hey-review-my-code by hand.`

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({
      name: COMMAND_NAME,
      description: 'Clear the context, continue the review.',
    })
    return next(e)
  })

  on('command.run', { command: COMMAND_NAME }, async $ => {
    void runWhenIdle($, () => clearAndContinue($))
    return { text: 'Clearing the context and continuing the review.' }
  }).catch(() => ({ text: FALLBACK_TEXT }))
}

async function clearAndContinue($: EngineInterface) {
  await clearContext($)
  await $.command.run({ command: 'hey-review-my-code', args: 'continue' })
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
