import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@/test/test-utils'
import QueueMatchWatcher from '../QueueMatchWatcher'

vi.mock('@/api/queue', () => ({ getQueueStatus: vi.fn() }))
vi.mock('@/context/AuthContext', () => ({
  useOptionalAuth: () => ({ user: { user_id: '111222333444555666', auth_provider: 'discord' }, loading: false }),
}))

import { getQueueStatus } from '@/api/queue'
import { startQueueWatch, queueWatch, prepareQueueAlerts, stopQueueWatch, PSO_HOME } from '@/utils/queueWatch'

const MATCH = { id: 'r1', game_url: 'https://playsorceryonline.com/?m=seat', opponent_name: 'Sky' }

beforeEach(() => {
  vi.clearAllMocks()
  vi.restoreAllMocks()
  localStorage.clear()
})

describe('QueueMatchWatcher', () => {
  it('does nothing when not watching a queue', async () => {
    render(<QueueMatchWatcher />)
    await new Promise((r) => setTimeout(r, 20))
    expect(getQueueStatus).not.toHaveBeenCalled()
  })

  it('opens the game when paired and stops watching', async () => {
    const open = vi.spyOn(window, 'open').mockReturnValue({ closed: false })
    getQueueStatus.mockResolvedValue({ membership: 'member', queues: [], result: MATCH })
    startQueueWatch(30)
    render(<QueueMatchWatcher />)
    await waitFor(() => expect(open).toHaveBeenCalledWith(MATCH.game_url, 'summit_match'))
    expect(queueWatch()).toBeNull()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('shows a banner with the game link when the tab was blocked', async () => {
    vi.spyOn(window, 'open').mockReturnValue(null)
    getQueueStatus.mockResolvedValue({ membership: 'member', queues: [], result: MATCH })
    startQueueWatch(30)
    render(<QueueMatchWatcher />)
    const link = await screen.findByRole('link', { name: /Open your game/i })
    expect(link).toHaveAttribute('href', MATCH.game_url)
    expect(screen.getByText(/vs Sky/)).toBeInTheDocument()
  })

  it('does not alert twice for the same match', async () => {
    const open = vi.spyOn(window, 'open').mockReturnValue({ closed: false })
    getQueueStatus.mockResolvedValue({ membership: 'member', queues: [], result: MATCH })
    localStorage.setItem('summit_queue_alerted', 'r1')
    startQueueWatch(30)
    render(<QueueMatchWatcher />)
    await waitFor(() => expect(getQueueStatus).toHaveBeenCalled())
    expect(open).not.toHaveBeenCalled()
  })

  it('stops watching once the player is no longer queued', async () => {
    getQueueStatus.mockResolvedValue({ membership: 'member', queues: [{ type: 'ranked', joined: false }], result: null })
    startQueueWatch(30)
    render(<QueueMatchWatcher />)
    await waitFor(() => expect(queueWatch()).toBeNull())
  })

  it('keeps watching while queued', async () => {
    getQueueStatus.mockResolvedValue({ membership: 'member', queues: [{ type: 'ranked', joined: true }], result: null })
    startQueueWatch(30)
    render(<QueueMatchWatcher />)
    await waitFor(() => expect(getQueueStatus).toHaveBeenCalled())
    expect(queueWatch()).not.toBeNull()
  })

  it('opens Play Sorcery Online at Join and sends that tab to the game when paired', async () => {
    const tab = { closed: false, location: { replace: vi.fn() }, focus: vi.fn(), close: vi.fn() }
    const open = vi.spyOn(window, 'open').mockReturnValue(tab)
    prepareQueueAlerts()
    expect(open).toHaveBeenCalledWith(PSO_HOME, 'summit_match')
    getQueueStatus.mockResolvedValue({ membership: 'member', queues: [], result: MATCH })
    startQueueWatch(30)
    render(<QueueMatchWatcher />)
    await waitFor(() => expect(tab.location.replace).toHaveBeenCalledWith(MATCH.game_url))
    expect(open).toHaveBeenCalledTimes(1)
  })

  it('closes the Play Sorcery Online tab when the player leaves', () => {
    const tab = { closed: false, location: { replace: vi.fn() }, close: vi.fn() }
    vi.spyOn(window, 'open').mockReturnValue(tab)
    prepareQueueAlerts()
    stopQueueWatch({ closeTab: true })
    expect(tab.close).toHaveBeenCalled()
  })
})
