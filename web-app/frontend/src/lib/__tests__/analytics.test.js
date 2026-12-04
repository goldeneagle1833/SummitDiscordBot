import { describe, it, expect, vi, beforeEach } from 'vitest'

const init = vi.fn()
vi.mock('posthog-js', () => ({ default: { init } }))
const get = vi.fn()
vi.mock('../../api/client', () => ({ get: (...a) => get(...a) }))

describe('startAnalytics', () => {
  beforeEach(() => {
    vi.resetModules()
    init.mockReset()
    get.mockReset()
  })

  it('does nothing when the server has no token', async () => {
    get.mockResolvedValue({ posthog_token: null })
    const { startAnalytics } = await import('../analytics')
    await startAnalytics()
    expect(init).not.toHaveBeenCalled()
  })

  it('starts anonymous, cookie-free tracking with the server token', async () => {
    get.mockResolvedValue({ posthog_token: 'phc_x', posthog_host: 'https://us.i.posthog.com' })
    const { startAnalytics } = await import('../analytics')
    await startAnalytics()
    await startAnalytics() // second call is ignored
    expect(init).toHaveBeenCalledTimes(1)
    const [token, opts] = init.mock.calls[0]
    expect(token).toBe('phc_x')
    expect(opts).toMatchObject({
      api_host: 'https://us.i.posthog.com',
      persistence: 'memory',
      person_profiles: 'never',
      disable_session_recording: true,
      capture_pageview: 'history_change',
    })
  })

  it('never throws when the config call fails', async () => {
    get.mockRejectedValue(new Error('down'))
    const { startAnalytics } = await import('../analytics')
    await expect(startAnalytics()).resolves.toBeUndefined()
    expect(init).not.toHaveBeenCalled()
  })
})
