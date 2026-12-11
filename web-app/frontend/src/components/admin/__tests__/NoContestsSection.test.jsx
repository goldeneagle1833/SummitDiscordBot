import { describe, it, expect, vi } from 'vitest'
import { screen, waitFor, fireEvent } from '@testing-library/react'
import { renderWithRouter } from '@/test/test-utils'
import NoContestsSection from '../NoContestsSection'
import { get } from '@/api/client'

vi.mock('@/api/client', () => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() }))

const body = {
  success: true, days: 30, quick_requeue_minutes: 10, total: 1, quick_requeue_games: 1,
  games: [{
    id: 1, pairing_id: 5, queue_type: 'ranked', queue_label: 'Ranked', reported_at: '2026-12-11T20:00:00',
    paired_at: '2026-12-11T19:58:00', minutes_at_table: 2, reporter_known: true,
    players: [
      { id: '10', name: 'Dodger', avatar: 'Sparkmage', reported: true, requeue_minutes: 3, quick_requeue: true },
      { id: '20', name: 'Strong Player', avatar: 'Witch', reported: false, requeue_minutes: null, quick_requeue: false },
    ],
  }],
  players: [
    { id: '10', name: 'Dodger', no_contests: 1, reported: 1, quick_requeues: 1, opponents: 1 },
    { id: '20', name: 'Strong Player', no_contests: 1, reported: 0, quick_requeues: 0, opponents: 1 },
  ],
}

describe('NoContestsSection', () => {
  it('shows who reported and who queued again fast', async () => {
    get.mockResolvedValue(body)
    renderWithRouter(<NoContestsSection />)
    await waitFor(() => expect(screen.getByText('Reported it')).toBeInTheDocument())
    expect(screen.getByText('requeued in 3 min')).toHaveClass('text-accent-red')
    expect(screen.getByText('no requeue')).toBeInTheDocument()
    expect(screen.getByText('2 min after pairing')).toBeInTheDocument()
    expect(screen.getAllByText('Dodger')).toHaveLength(2)
  })

  it('changes range', async () => {
    get.mockResolvedValue({ ...body, total: 0, games: [], players: [] })
    renderWithRouter(<NoContestsSection />)
    await waitFor(() => expect(get).toHaveBeenCalledWith('/api/mod-tools/no-contests?days=30'))
    fireEvent.click(screen.getByText('All time'))
    await waitFor(() => expect(get).toHaveBeenCalledWith('/api/mod-tools/no-contests?days=0'))
    expect(await screen.findByText('No no contest games in this range.')).toBeInTheDocument()
  })
})
