import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithRouter } from '@/test/test-utils'

vi.mock('@/api/client', () => ({ get: vi.fn(), post: vi.fn() }))
import { get } from '@/api/client'
import DeckBuilderUsage from '../DeckBuilderUsage'

const DATA = {
  days: 7,
  include_admins: false,
  actions_since: null,
  visits: {
    people: 12, logged_in: 8, builder_visits: 20,
    pages: [
      { key: 'build', label: 'Deck builder', path: '/deck-builder/build', visits: 14, people: 9 },
      { key: 'visualizer', label: 'Deck Visualizer', path: '/deck-builder', visits: 6, people: 4 },
      { key: 'create', label: 'Create deck', path: '/deck-builder/new', visits: 0, people: 0 },
      { key: 'saved', label: 'Saved deck pages', path: '/decks/', visits: 3, people: 2 },
    ],
  },
  decks: { saved_total: 40, public_total: 5, builders_total: 11, created: 6, builders: 4, edited: 3, empty: 1,
    avatars: [{ name: 'Sparkmage', count: 3 }] },
  actions: [
    { key: 'copy_to_builder', label: 'Copy to deck builder', count: 7, people: 5, details: [{ key: 'top-8', label: 'Top 8 event', count: 7 }] },
  ],
  daily: [{ day: '2026-12-09', people: 5, visits: 8, decks: 2 }, { day: '2026-12-10', people: 7, visits: 12, decks: 4 }],
}

describe('DeckBuilderUsage', () => {
  beforeEach(() => { get.mockReset().mockResolvedValue(DATA) })

  it('shows visits, saved decks and actions', async () => {
    renderWithRouter(<DeckBuilderUsage />)
    expect(await screen.findByText('Copy to deck builder')).toBeInTheDocument()
    expect(screen.getByText('Sparkmage')).toBeInTheDocument()
    expect(screen.getByText(/5 people · Top 8 event 7/)).toBeInTheDocument()
    expect(screen.getByText(/Starts counting once this update is live/)).toBeInTheDocument()
    expect(get).toHaveBeenCalledWith('/api/admin/deck-builder-usage?days=7')
  })

  it('reloads with admins counted', async () => {
    renderWithRouter(<DeckBuilderUsage />)
    await screen.findByText('Copy to deck builder')
    await userEvent.click(screen.getByLabelText('Count admins too'))
    await waitFor(() => expect(get).toHaveBeenLastCalledWith('/api/admin/deck-builder-usage?days=7&admins=1'))
  })
})
