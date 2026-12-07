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
const pilots = { deck_page_layout: false }
vi.mock('@/api/pilots', () => ({ getPilots: vi.fn(() => Promise.resolve({ pilots })) }))
vi.mock('@/context/AuthContext', () => ({ useAuth: () => ({ user: null, loading: false }) }))

import DeckDetail from '../DeckDetail'
import { recordDeckRecView } from '@/api/decks'
import { resetPilotCache } from '@/hooks/usePilot'

describe.each([
  ['classic layout (pilot off)', false],
  ['new layout (pilot on)', true],
])('DeckDetail for a profile Four Cores deck, %s', (_label, on) => {
  it('loads the profile deck, shows its record and one Four Cores link to the deck itself', async () => {
    pilots.deck_page_layout = on
    resetPilotCache()
    recordDeckRecView.mockClear()
    render(
      <MemoryRouter initialEntries={['/player/123/decks/d1']}>
        <Routes><Route path="/player/:playerId/decks/:fcDeckId" element={<DeckDetail />} /></Routes>
      </MemoryRouter>,
    )
    await waitFor(() => expect(screen.getByText('Wolves')).toBeTruthy())
    expect(screen.getByTestId('deck-record').textContent).toContain('75%')
    expect(screen.getByText(/Back to profile/).getAttribute('href')).toBe('/player/123?tab=decks')
    const fc = screen.getAllByText(/Four Cores/).filter((el) => el.tagName === 'A')
    expect(fc).toHaveLength(1)
    expect(fc[0].getAttribute('href')).toBe('https://fourcores.gg/deck/d1')
    expect(screen.queryByText(/View on Curiosa/)).toBeNull()
    expect(recordDeckRecView).not.toHaveBeenCalled()
  })
})

describe('deck_page_layout pilot', () => {
  const renderDeck = () => render(
    <MemoryRouter initialEntries={['/player/123/decks/d1']}>
      <Routes><Route path="/player/:playerId/decks/:fcDeckId" element={<DeckDetail />} /></Routes>
    </MemoryRouter>,
  )

  it('shows the classic page while the pilot is off', async () => {
    pilots.deck_page_layout = false
    resetPilotCache()
    renderDeck()
    await waitFor(() => expect(screen.getByText('Wolves')).toBeTruthy())
    expect(screen.queryByTestId('deck-hero')).toBeNull()
    expect(screen.getByText('Deck Contents')).toBeTruthy()
  })

  it('shows the new layout when the pilot is on', async () => {
    pilots.deck_page_layout = true
    resetPilotCache()
    renderDeck()
    await waitFor(() => expect(screen.getByTestId('deck-hero')).toBeTruthy())
    expect(screen.queryByText('Deck Contents')).toBeNull()
  })
})
