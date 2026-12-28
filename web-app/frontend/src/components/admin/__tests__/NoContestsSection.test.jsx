import { describe, it, expect, vi } from 'vitest'
import { screen, waitFor, fireEvent } from '@testing-library/react'
import { renderWithRouter } from '@/test/test-utils'
import NoContestsSection from '../NoContestsSection'
import { get, post } from '@/api/client'

vi.mock('@/api/client', () => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() }))

const body = {
  success: true, days: 30, quick_requeue_minutes: 10, total: 1, quick_requeue_games: 1,
  games: [{
    id: 1, pairing_id: 5, queue_type: 'ranked', queue_label: 'Ranked', reported_at: '2026-12-11T20:00:00',
    paired_at: '2026-12-11T19:58:00', minutes_at_table: 2, reporter_known: true, replay_url: 'https://example.test/replay/5',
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
    expect(screen.getByText('Pairing #5')).toBeInTheDocument()
    expect(screen.getByText(/Watch replay/).closest('a')).toHaveAttribute('href', 'https://example.test/replay/5')
    // By player starts folded
    expect(screen.getByTestId('by-player')).not.toHaveAttribute('open')
    fireEvent.click(screen.getByText('By player'))
    expect(screen.getByTestId('by-player')).toHaveAttribute('open')
  })

  it('changes range', async () => {
    get.mockResolvedValue({ ...body, total: 0, games: [], players: [] })
    renderWithRouter(<NoContestsSection />)
    await waitFor(() => expect(get).toHaveBeenCalledWith('/api/mod-tools/no-contests?days=30'))
    fireEvent.click(screen.getByText('All time'))
    await waitFor(() => expect(get).toHaveBeenCalledWith('/api/mod-tools/no-contests?days=0'))
    expect(await screen.findByText('No no contest games in this range.')).toBeInTheDocument()
  })

  it('hides Pick winner from moderators', async () => {
    get.mockResolvedValue({ ...body, can_pick_winner: false })
    renderWithRouter(<NoContestsSection />)
    await screen.findByText('Reported it')
    expect(screen.queryByText('Pick winner')).not.toBeInTheDocument()
  })

  it('lets an admin pick the winner', async () => {
    get.mockResolvedValue({ ...body, can_pick_winner: true })
    post.mockResolvedValue({
      success: true,
      winner_pick: { status: 'pending', winner_id: '20', winner_name: 'Strong Player', match_id: null },
    })
    renderWithRouter(<NoContestsSection />)
    fireEvent.click(await screen.findByText('Pick winner'))
    expect(screen.getByText('Record result')).toBeDisabled()
    fireEvent.click(screen.getAllByText('Strong Player').at(-1))
    expect(screen.getByText(/counts and is rated like any other/)).toBeInTheDocument()
    fireEvent.click(screen.getByText('Record result'))
    await waitFor(() => expect(post).toHaveBeenCalledWith(
      '/api/mod-tools/no-contests/1/winner', { winner_id: '20', confirm: true },
    ))
    expect(await screen.findByTestId('winner-pending')).toHaveTextContent('Recording Strong Player as the winner')
  })

  it('shows a recorded pick', async () => {
    const game = { ...body.games[0], winner_pick: { status: 'done', winner_id: '20', winner_name: 'Strong Player', match_id: 77, picked_by: 'Bruce' } }
    get.mockResolvedValue({ ...body, can_pick_winner: true, games: [game] })
    renderWithRouter(<NoContestsSection />)
    expect(await screen.findByTestId('winner-picked')).toHaveTextContent('Winner: Strong Player · Match #77')
    expect(screen.queryByText('Pick winner')).not.toBeInTheDocument()
  })

  it('shows the reason for each game and a count per reason', async () => {
    get.mockResolvedValue({
      ...body,
      games: [{ ...body.games[0], reason: 'other', reason_label: 'Other', reason_note: 'power cut' }],
      reasons: [{ label: 'Other', count: 1 }],
    })
    renderWithRouter(<NoContestsSection />)
    await screen.findByText('Reason: Other')
    expect(screen.getByText(/power cut/)).toBeInTheDocument()
    expect(screen.getByTestId('by-reason')).toHaveTextContent('Other 1')
  })

  it('says when no reason was given', async () => {
    get.mockResolvedValue(body)
    renderWithRouter(<NoContestsSection />)
    expect(await screen.findByText('Reason: No reason given')).toBeInTheDocument()
  })
})
