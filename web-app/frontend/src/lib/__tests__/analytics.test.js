import { describe, it, expect, vi, beforeEach } from 'vitest'

const init = vi.fn()
const startSessionRecording = vi.fn()
const stopSessionRecording = vi.fn()
let recording = false
vi.mock('posthog-js', () => ({
  default: {
    init,
    startSessionRecording: () => { recording = true; startSessionRecording() },
    stopSessionRecording: () => { recording = false; stopSessionRecording() },
    sessionRecordingStarted: () => recording,
  },
}))
const get = vi.fn()
vi.mock('../../api/client', () => ({ get: (...a) => get(...a) }))

describe('startAnalytics', () => {
  beforeEach(() => {
    vi.resetModules()
    init.mockReset()
    get.mockReset()
    startSessionRecording.mockReset()
    stopSessionRecording.mockReset()
    recording = false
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
    expect(opts.session_recording).toMatchObject({ maskAllInputs: true, recordBody: false })
    expect(opts.session_recording.blockSelector).toContain('.ph-no-capture')
  })

  it('records public pages only after the login check, and stops on private pages', async () => {
    get.mockResolvedValue({ posthog_token: 'phc_x', posthog_host: 'https://us.i.posthog.com' })
    const { startAnalytics, updateReplay } = await import('../analytics')
    updateReplay('/meta-report', undefined) // login check still running
    await startAnalytics()
    expect(startSessionRecording).not.toHaveBeenCalled()
    updateReplay('/meta-report', null)
    expect(startSessionRecording).toHaveBeenCalledTimes(1)
    updateReplay('/store/checkout', null)
    expect(stopSessionRecording).toHaveBeenCalledTimes(1)
    updateReplay('/top-8', null)
    expect(startSessionRecording).toHaveBeenCalledTimes(2)
    updateReplay('/top-8', { is_admin: true })
    expect(stopSessionRecording).toHaveBeenCalledTimes(2)
  })

  it('never throws when the config call fails', async () => {
    get.mockRejectedValue(new Error('down'))
    const { startAnalytics } = await import('../analytics')
    await expect(startAnalytics()).resolves.toBeUndefined()
    expect(init).not.toHaveBeenCalled()
  })
})

describe('replayAllowed', () => {
  it('skips private pages and staff', async () => {
    const { replayAllowed } = await import('../analytics')
    for (const p of ['/admin', '/admin/store', '/mod-tools/player/1', '/me', '/me/settings', '/store/checkout',
      '/store/orders', '/feedback', '/find/abc', '/articles/5/edit', '/explorer-series/admin/content', '/login']) {
      expect(replayAllowed(p, null), p).toBe(false)
    }
    for (const p of ['/', '/meta-report', '/player/123', '/store', '/top-8/foo', '/articles/some-slug', '/mesa']) {
      expect(replayAllowed(p, null), p).toBe(true)
    }
    expect(replayAllowed('/meta-report', { is_moderator: true })).toBe(false)
    expect(replayAllowed('/meta-report', { is_admin: false })).toBe(true)
  })
})
