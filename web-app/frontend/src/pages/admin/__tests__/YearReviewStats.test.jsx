import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithRouter } from '@/test/test-utils'

vi.mock('@/api/client', () => ({ get: vi.fn(), post: vi.fn() }))
import { get } from '@/api/client'
import YearReviewStats from '../YearReviewStats'

const DATA = {
  success: true,
  year: 2026,
  years: [2026, 2025],
  live_year: 2026,
  include_admins: false,
  players_opened: 40,
  players_with_games: 200,
  views: 95,
  sharers: 9,
  shares: 12,
  share_actions: [
    { key: 'share', label: 'Shared from the share sheet', count: 8, players: 6 },
    { key: 'download', label: 'Downloaded the image', count: 4, players: 3 },
    { key: 'preview', label: 'Opened the image preview', count: 10, players: 7 },
    { key: 'share_cancel', label: 'Opened the share sheet, then closed it', count: 2, players: 2 },
  ],
  notice: { dismissed: 5, clicks: 22, click_players: 20 },
  daily: [{ day: '2026-12-10', players: 30, views: 70, shares: 9 }, { day: '2026-12-11', players: 10, views: 25, shares: 3 }],
  events_since: null,
}

describe('YearReviewStats', () => {
  beforeEach(() => { get.mockReset().mockResolvedValue(DATA) })

  it('shows opens, shares and notice numbers', async () => {
    renderWithRouter(<YearReviewStats />)
    expect(await screen.findByText('Players opened it')).toBeInTheDocument()
    expect(screen.getByText(/20% of 200 with games in 2026/)).toBeInTheDocument()
    expect(screen.getByText('Shared from the share sheet')).toBeInTheDocument()
    expect(screen.getByText('Tapped See it')).toBeInTheDocument()
    expect(screen.getByText(/start counting once this update is live/)).toBeInTheDocument()
    expect(get).toHaveBeenCalledWith('/api/admin/year-review-stats')
  })

  it('reloads for another year and with admins', async () => {
    renderWithRouter(<YearReviewStats />)
    await screen.findByText('Players opened it')
    await userEvent.selectOptions(screen.getByLabelText('Year'), '2025')
    await waitFor(() => expect(get).toHaveBeenLastCalledWith('/api/admin/year-review-stats?year=2025'))
    await screen.findByText('Players opened it')
    await userEvent.click(screen.getByLabelText('Count admins too'))
    await waitFor(() => expect(get).toHaveBeenLastCalledWith('/api/admin/year-review-stats?year=2025&admins=1'))
  })
})
