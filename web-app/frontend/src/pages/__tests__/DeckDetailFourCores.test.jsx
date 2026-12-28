import { describe, it, expect, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Routes, Route } from 'react-router-dom'

const info = {
  success: true,
  seed: {
    deck_id: 'd1', deck_name: 'Wolves', avatar_name: 'Sorcerer', player_name: '', event_name: '',
    curiosa_url: '', fourcores_url: 'https://fourcores.gg/deck/d1', player_id: '123',
    record: { wins: 3, losses: 1, games: 4, win_rate: 75 },
  },
  seed_cards: [{ name: 'Fireball', qty: 2 }],
  seed_spellbook: [{ name: 'Fireball', qty: 2, type: 'Magic', threshold: 1 }],
  seed_sideboard: [],
}

vi.mock('@/api/fourCores', () => ({
  getProfileDeckInfo: vi.fn(() => Promise.resolve(info)),
  getProfileDeckRecommendations: vi.fn(() => Promise.resolve({ ...info, cluster_size: 0, similar_seeds: [] })),
}))
vi.mock('@/api/decks', () => ({
  getDeckInfo: vi.fn(() => Promise.reject(new Error('should not load a Deck Rec deck'))),
  getDeckRecommendations: vi.fn(() => Promise.reject(new Error('no'))),
  recordDeckRecView: vi.fn(() => Promise.resolve({})),
}))
vi.mock('@/api/cards', () => ({ getAvatarImageFiles: vi.fn(() => Promise.resolve([])) }))
vi.mock('@/context/AuthContext', () => ({ useAuth: () => ({ user: null, loading: false }), useOptionalAuth: () => null }))

import DeckDetail from '../DeckDetail'
import { recordDeckRecView } from '@/api/decks'

describe('DeckDetail for a profile Four Cores deck', () => {
  it('uses the new layout and loads the profile deck, its record and one Four Cores link to the deck itself', async () => {
    recordDeckRecView.mockClear()
    render(
      <MemoryRouter initialEntries={['/player/123/decks/d1']}>
        <Routes><Route path="/player/:playerId/decks/:fcDeckId" element={<DeckDetail />} /></Routes>
      </MemoryRouter>,
    )
    await waitFor(() => expect(screen.getByText('Wolves')).toBeTruthy())
    expect(screen.getByTestId('deck-hero')).toBeTruthy()
    expect(screen.queryByText('Deck Contents')).toBeNull()
    expect(screen.getByTestId('deck-record').textContent).toContain('75%')
    expect(screen.getByText(/Back to profile/).getAttribute('href')).toBe('/player/123?tab=decks')
    const fc = screen.getAllByText(/Four Cores/).filter((el) => el.tagName === 'A')
    expect(fc).toHaveLength(1)
    expect(fc[0].getAttribute('href')).toBe('https://fourcores.gg/deck/d1')
    expect(screen.queryByText(/View on Curiosa/)).toBeNull()
    expect(recordDeckRecView).not.toHaveBeenCalled()
  })
})
