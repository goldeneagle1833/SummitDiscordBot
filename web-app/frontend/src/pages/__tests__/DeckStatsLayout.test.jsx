import { describe, it, expect, vi } from 'vitest'
import { render, screen, waitFor, fireEvent } from '@testing-library/react'
import { MemoryRouter, Routes, Route } from 'react-router-dom'

const stats = {
  deck_name: 'Bearslam',
  avatar: 'Elementalist',
  url: 'https://curiosa.io/decks/abc',
  wins: 3, losses: 1, total: 4, win_rate: 75,
  on_play: { wins: 2, losses: 0, total: 2, win_rate: 100 },
  on_draw: { wins: 1, losses: 1, total: 2, win_rate: 50 },
  matchups: [
    { opponent_avatar: 'Sorcerer', wins: 2, losses: 1, total: 3, win_rate: 66.7 },
    { opponent_avatar: 'Druid', wins: 1, losses: 0, total: 1, win_rate: 100 },
  ],
  matches: [
    { match_id: 1, date: '2026-12-01 10:00:00', result: 'Loss', opponent: 'Olli', opponent_id: '9', opponent_avatar: 'Sorcerer', elo_change: -12 },
    { match_id: 2, date: '2026-12-03 10:00:00', result: 'Win', opponent: 'Kim', opponent_id: '8', opponent_avatar: 'Druid', elo_change: 10 },
  ],
  deck: { spellbook: [{ name: 'Gift of the Wolf', quantity: 3, type: 'Magic', cost: 2 }], atlas: [], sideboard: [] },
}

vi.mock('@/api/client', () => ({ get: vi.fn(() => Promise.resolve(stats)) }))
vi.mock('@/api/cards', () => ({
  getAvatarImageFiles: vi.fn(() => Promise.resolve([])),
  getAvatars: vi.fn(() => Promise.resolve([])),
}))
const pilots = { deck_stats_layout: false }
vi.mock('@/api/pilots', () => ({ getPilots: vi.fn(() => Promise.resolve({ pilots })) }))
vi.mock('@/context/AuthContext', () => ({ useAuth: () => ({ user: null, loading: false }) }))
vi.mock('@/components/deck/PsoDeckBuilderLink', () => ({ default: () => <a href="#pso">Open in Four Cores</a> }))
vi.mock('@/components/deck/DeckVisualizer', () => ({ default: () => <div>visualizer</div> }))
vi.mock('@/components/deck/DeckCardStats', () => ({ default: () => <div>card stats</div> }))

import DeckStats from '../DeckStats'
import { resetPilotCache } from '@/hooks/usePilot'

const renderPage = () => render(
  <MemoryRouter initialEntries={['/deck-stats/123?url=https%3A%2F%2Fcuriosa.io%2Fdecks%2Fabc']}>
    <Routes><Route path="/deck-stats/:playerId" element={<DeckStats />} /></Routes>
  </MemoryRouter>,
)

describe('deck_stats_layout pilot', () => {
  it('shows the classic page while the pilot is off', async () => {
    pilots.deck_stats_layout = false
    resetPilotCache()
    renderPage()
    await waitFor(() => expect(screen.getByText('Bearslam')).toBeTruthy())
    expect(screen.getByText('Matchups vs Avatars')).toBeTruthy()
    expect(screen.queryByRole('tablist')).toBeNull()
  })

  it('shows the new layout with everything the classic page has', async () => {
    pilots.deck_stats_layout = true
    resetPilotCache()
    renderPage()
    await waitFor(() => expect(screen.getByRole('tablist')).toBeTruthy())
    expect(screen.getByText('Bearslam')).toBeTruthy()
    expect(screen.getByText(/Back to Profile/).getAttribute('href')).toBe('/player/123')
    expect(screen.getByText(/View on Curiosa/)).toBeTruthy()
    expect(screen.getByText(/Open in Four Cores/)).toBeTruthy()
    expect(screen.getByText(/Buy on TCGPlayer/)).toBeTruthy()
    for (const label of ['Wins', 'Losses', 'Win Rate', 'Total Games', 'On the Play', 'On the Draw']) {
      expect(screen.getAllByText(label).length).toBeGreaterThan(0)
    }
    // Form squares are newest first
    expect(screen.getByLabelText(/Last 2 games, newest first: W L/)).toBeTruthy()
    // Matchups tab (default) uses the avatar art tiles
    expect(screen.getByText('vs Sorcerer')).toBeTruthy()

    fireEvent.click(screen.getByRole('tab', { name: 'Deck' }))
    expect(screen.getByText('Gift of the Wolf')).toBeTruthy()
    fireEvent.click(screen.getByText('Visual'))
    expect(screen.getByText('visualizer')).toBeTruthy()
    fireEvent.click(screen.getByText('Card stats'))
    expect(screen.getByText('card stats')).toBeTruthy()

    fireEvent.click(screen.getByRole('tab', { name: /Matches/ }))
    expect(screen.getByText('Kim').getAttribute('href')).toBe('/player/8')
    expect(screen.getByText('-12')).toBeTruthy()
  })
})
