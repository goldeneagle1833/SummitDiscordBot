import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, waitFor, fireEvent } from '@testing-library/react'
import { renderWithRouter } from '@/test/test-utils'
import NoContestGames from '../NoContestGames'
import { get } from '@/api/client'

vi.mock('@/api/client', () => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn(), getBlob: vi.fn(), ApiError: class extends Error {} }))

const page = (games, extra = {}) => ({
  games,
  pagination: { current_page: 1, per_page: 10, total: games.length, total_pages: 1, has_previous: false, has_next: false, ...extra },
})

describe('NoContestGames', () => {
  beforeEach(() => get.mockReset())

  it('shows nothing when the player has none', async () => {
    get.mockResolvedValue(page([]))
    const { container } = renderWithRouter(<NoContestGames playerId="10" />)
    await waitFor(() => expect(get).toHaveBeenCalledWith('/api/player/10/no-contests?page=1&per_page=10'))
    expect(container.querySelector('[data-testid="no-contest-games"]')).toBeNull()
  })

  it('lists no contest games with opponent, queue and reporter', async () => {
    get.mockResolvedValue(page([
      { id: 1, opponent_id: '20', opponent_name: 'Strong Player', queue_label: 'Ranked', reported_at: '2026-12-11T20:00:00',
        reported_by: 'you', avatar: 'Sparkmage', opponent_avatar: 'Witch' },
      { id: 2, opponent_id: '30', opponent_name: 'Third', queue_label: 'Casual', reported_at: '2026-12-10T20:00:00' },
    ]))
    renderWithRouter(<NoContestGames playerId="10" />)
    await waitFor(() => expect(screen.getByText('No Contest Games')).toBeInTheDocument())
    expect(screen.getAllByText('No Contest')).toHaveLength(2)
    expect(screen.getByText('Strong Player').closest('a')).toHaveAttribute('href', '/player/20')
    expect(screen.getByText('Reported by you')).toBeInTheDocument()
    expect(screen.getByText('Sparkmage vs Witch')).toBeInTheDocument()
    expect(screen.getByText('Casual')).toBeInTheDocument()
  })

  it('pages', async () => {
    get.mockResolvedValue(page([
      { id: 1, opponent_id: '20', opponent_name: 'A', queue_label: 'Ranked', reported_at: '2026-12-11T20:00:00' },
    ], { total: 11, total_pages: 2, has_next: true }))
    renderWithRouter(<NoContestGames playerId="10" />)
    await waitFor(() => expect(screen.getByText('Page 1 of 2')).toBeInTheDocument())
    fireEvent.click(screen.getByText(/Next/))
    await waitFor(() => expect(get).toHaveBeenCalledWith('/api/player/10/no-contests?page=2&per_page=10'))
  })
})
