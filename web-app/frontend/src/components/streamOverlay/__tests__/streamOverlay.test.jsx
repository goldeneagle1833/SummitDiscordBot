import { describe, it, expect, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'

vi.mock('@/api/cards', () => ({
  getCard: vi.fn(async (name) => ({
    name, type: 'Minion', rarity: 'Elite', cost: 3, image: 'bet-test-b-s.png',
    total_matches: 1234, win_rate: 54.2,
  })),
  getAvatarImageFiles: vi.fn(async () => ['pathfinder.png', 'druid.png']),
}))
vi.mock('@/api/players', () => ({
  getPlayer: vi.fn(async (id) => ({ displayed_elo: id === '1' ? 1812.4 : 1700, displayed_rank: 2, wins: 120, losses: 80, win_rate: 60 })),
  getPlayerAvatarStats: vi.fn(async () => ({
    wins: 50, losses: 30, total: 80, win_rate: 62.5,
    matchups: [{ opponent_avatar: 'Druid', wins: 7, losses: 3, total: 10, win_rate: 70 }],
  })),
}))

import { cardVisible } from '../useOverlay'
import OverlayCardPanel from '../OverlayCardPanel'
import OverlayPlayersBar from '../OverlayPlayersBar'

describe('cardVisible', () => {
  const state = (over = {}) => ({ card: { name: 'X', at: 100 }, hidden: false, settings: { hold_seconds: 8 }, ...over })
  it('shows a card for the hold time, then hides it', () => {
    expect(cardVisible(state(), 104)).toBe(true)
    expect(cardVisible(state(), 109)).toBe(false)
  })
  it('hold 0 keeps it until the next card', () => {
    expect(cardVisible(state({ settings: { hold_seconds: 0 } }), 99999)).toBe(true)
  })
  it('hidden or no card shows nothing', () => {
    expect(cardVisible(state({ hidden: true }), 101)).toBe(false)
    expect(cardVisible({ card: null }, 101)).toBe(false)
    expect(cardVisible(null, 101)).toBe(false)
  })
})

describe('OverlayCardPanel', () => {
  it('shows the card with Summit stats', async () => {
    render(<OverlayCardPanel name="Test Card" visible settings={{ show_stats: true }} />)
    expect(await screen.findByText('Test Card')).toBeInTheDocument()
    expect(screen.getByText('54.2%')).toBeInTheDocument()
    expect(screen.getByText('1,234')).toBeInTheDocument()
  })
  it('stats can be turned off', async () => {
    render(<OverlayCardPanel name="Quiet Card" visible settings={{ show_stats: false }} />)
    expect(await screen.findByText('Quiet Card')).toBeInTheDocument()
    expect(screen.queryByText('Summit win rate')).toBeNull()
  })
})

describe('OverlayPlayersBar', () => {
  it('shows both players with rating, record and the matchup', async () => {
    render(<OverlayPlayersBar state={{
      title: 'Season 8 Finals', period: '8', period_label: 'Season 8', players_hidden: false,
      players: [{ id: '1', name: 'Yellow Knight', avatar: 'Pathfinder' }, { id: '2', name: 'Sirmurrmurr', avatar: 'Druid' }],
    }} />)
    expect(screen.getByText('Season 8 Finals')).toBeInTheDocument()
    expect(screen.getByText('Yellow Knight')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByText('1812 · #2')).toBeInTheDocument())
    expect(screen.getAllByText('vs Druid').length).toBeGreaterThan(0)
  })
})

import OverlayScene from '../OverlayScene'

describe('OverlayScene', () => {
  it('shows the match box with game and series score, and a placeholder with no card', () => {
    render(<OverlayScene fixedScale={0.5} cardVisible={false} state={{
      title: 'Season 8 Finals', match: { game: 2, best_of: 3, score: [1, 0] },
      players: [{ id: '1', name: 'Yellow Knight' }, { id: '2', name: 'Sirmurrmurr' }], settings: {},
    }} />)
    expect(screen.getAllByText('Season 8 Finals').length).toBeGreaterThan(0)
    expect(screen.getByText('Game 2 · Best of 3')).toBeInTheDocument()
    expect(screen.getByText('Yellow Knight')).toBeInTheDocument()
    expect(screen.getByText('Sorcerers Summit')).toBeInTheDocument()
  })
})
