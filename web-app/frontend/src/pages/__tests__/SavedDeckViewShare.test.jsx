import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'

const getPublicDeck = vi.fn()
vi.mock('@/api/deckBuilder', () => ({ getPublicDeck: (...a) => getPublicDeck(...a) }))
vi.mock('@/api/cards', () => ({ getAvatarImageFiles: vi.fn(() => Promise.resolve([])) }))
vi.mock('@/hooks/useDeckBuilderPilot', () => ({ default: () => true }))
vi.mock('@/components/deck/DeckDisplay', () => ({ default: () => <div data-testid="deck-display" /> }))

import SavedDeckView from '../SavedDeckView'

const deck = { id: 'abc123', name: 'Wolf Pack', avatar: { name: 'Dragonlord' }, mainboard: [], sideboard: [], owner_id: '7' }
const show = () => render(
  <MemoryRouter initialEntries={['/decks/abc123']}>
    <Routes><Route path="/decks/:deckId" element={<SavedDeckView />} /></Routes>
  </MemoryRouter>,
)

describe('SavedDeckView share button', () => {
  beforeEach(() => getPublicDeck.mockReset())

  it('a Public deck has a Share button for everyone', async () => {
    getPublicDeck.mockResolvedValue({ ...deck, is_public: true, is_owner: false })
    show()
    expect(await screen.findByRole('button', { name: 'Share' })).toBeTruthy()
  })

  it('a Private deck tells its owner to make it Public instead', async () => {
    getPublicDeck.mockResolvedValue({ ...deck, is_public: false, is_owner: true })
    show()
    expect(await screen.findByTestId('private-share-note')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Share' })).toBeNull()
  })
})
