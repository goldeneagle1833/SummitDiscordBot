import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

const del = vi.fn(() => Promise.resolve({}))
vi.mock('@/api/deckBuilder', () => ({ listMyDecks: vi.fn(() => Promise.resolve([])), deleteSavedDeck: (...a) => del(...a) }))
vi.mock('@/hooks/useDeckBuilderPilot', () => ({ default: () => true }))
vi.mock('../ProfileDecks', () => ({ useAvatarImageFiles: () => [] }))
vi.mock('../AvatarArtCard', () => ({ default: ({ children }) => <div>{children}</div> }))

import MyBuilderDecks from '../MyBuilderDecks'

const DECK = { id: 7, name: 'Tempo Zoo', avatar: 'Elementalist', spellbook_count: 59, atlas_count: 30, collection_count: 0, updated_at: '2026-12-08 00:00:00' }

describe('MyBuilderDecks', () => {
  it('lists saved decks with counts and a builder link', () => {
    render(<MemoryRouter><MyBuilderDecks decks={[DECK]} /></MemoryRouter>)
    expect(screen.getByText('My decks')).toBeInTheDocument()
    expect(screen.getByText('Tempo Zoo')).toBeInTheDocument()
    expect(screen.getByText(/59 spells, 30 sites/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Open Tempo Zoo/ })).toHaveAttribute('href', '/deck-builder/build?deck=7')
  })

  it('deletes only after a second tap', async () => {
    const onChanged = vi.fn()
    render(<MemoryRouter><MyBuilderDecks decks={[DECK]} onChanged={onChanged} /></MemoryRouter>)
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
    expect(del).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Tap again to delete' }))
    await waitFor(() => expect(onChanged).toHaveBeenCalled())
    expect(del).toHaveBeenCalledWith(7)
  })
})
