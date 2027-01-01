import { describe, it, expect, vi } from 'vitest'
import { screen } from '@testing-library/react'
import { renderWithRouter } from '@/test/test-utils'
import DeckRecommendations from '../DeckRecommendations'

vi.mock('@/api/decks', () => ({
  getDeckRecList: vi.fn(() =>
    Promise.resolve({
      decks: [
        { deck_id: 'a', deck_name: 'Pick A', avatar_name: 'Druid', is_admin_rec: true, admin_rank: 0, elements: [], cluster_size: 3 },
        { deck_id: 'b', deck_name: 'Pick B', avatar_name: 'Seer', is_admin_rec: true, admin_rank: 1, elements: [], cluster_size: 1 },
        { deck_id: 'c', deck_name: 'Event deck', avatar_name: 'Seer', event_name: 'Some Cup', elements: [], cluster_size: 5 },
      ],
    }),
  ),
  adminAddDeck: vi.fn(),
  adminUpdateDeck: vi.fn(),
  adminRemoveDeck: vi.fn(),
  adminHideDeck: vi.fn(),
  adminUnhideDeck: vi.fn(),
}))
vi.mock('@/context/AuthContext', () => ({
  useAuth: () => ({ user: null, isAdmin: false }),
  useOptionalAuth: () => ({ user: null, isAdmin: false }),
}))
vi.mock('@/api/cards', () => ({ getAvatarImageFiles: vi.fn(() => Promise.resolve([])) }))
vi.mock('@/api/admin', () => ({ getAvatarImageSettings: vi.fn(() => Promise.resolve({ settings: {} })) }))

describe('Deck Rec staff picks on phones', () => {
  it('lays staff picks in one swipeable row with a count hint', async () => {
    renderWithRouter(<DeckRecommendations />)
    expect(await screen.findByText('Pick A')).toBeInTheDocument()
    expect(screen.getByText(/Swipe for all 2 staff picks/)).toBeInTheDocument()
    const row = screen.getByTestId('staff-picks')
    expect(row.className).toContain('overflow-x-auto')
    expect(row.className).toContain('sm:grid')
    expect(row.textContent).toContain('Pick B')
    expect(row.textContent).not.toContain('Event deck')
  })
})
