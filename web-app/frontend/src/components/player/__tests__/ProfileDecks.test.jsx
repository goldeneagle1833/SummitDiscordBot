import { describe, it, expect, vi } from 'vitest'
import { render as rtlRender, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

const render = (ui) => rtlRender(ui.type === MemoryRouter ? ui : <MemoryRouter>{ui}</MemoryRouter>)

vi.mock('@/api/fourCores', () => ({
  getProfileFourCoresDecks: vi.fn(),
  setFourCoresDeckShown: vi.fn(() => Promise.resolve({ success: true })),
  fourCoresLinkHref: (p) => `/auth/fourcores/start?next=${encodeURIComponent(p)}`,
}))

import { setFourCoresDeckShown } from '@/api/fourCores'
import ProfileDecks, { hasProfileDecksTab } from '../ProfileDecks'

const deck = (id, extra = {}) => ({
  id, name: `Deck ${id}`, avatar: 'Sorcerer', elements: ['FIRE'], format: 'constructed',
  is_private: false, shown: false, url: null, spellbook: [{ name: 'Fireball', quantity: 2 }],
  atlas: [{ name: 'Spire', quantity: 3 }], collection: [], ...extra,
})

describe('ProfileDecks', () => {
  it('owner can turn Show on profile on; private decks cannot be shown', async () => {
    render(<ProfileDecks playerId="123" data={{ is_owner: true, linked: true, decks: [deck('a'), deck('b', { is_private: true })] }} />)
    const boxes = screen.getAllByRole('checkbox')
    expect(boxes[1]).toBeDisabled()
    expect(screen.getByText('Private')).toBeTruthy()
    fireEvent.click(boxes[0])
    await waitFor(() => expect(setFourCoresDeckShown).toHaveBeenCalledWith('a', true))
  })

  it('visitors see the shared decks with no switches', () => {
    render(<ProfileDecks playerId="123" data={{ is_owner: false, linked: true, decks: [deck('a', { shown: true })] }} />)
    expect(screen.getByText('Deck a')).toBeTruthy()
    expect(screen.queryByRole('checkbox')).toBeNull()
  })

  it('shows the game record on decks that have games, nothing on the rest', () => {
    const record = { wins: 3, losses: 1, games: 4, win_rate: 75 }
    render(<ProfileDecks playerId="123" data={{ is_owner: false, linked: true, decks: [deck('a', { record }), deck('b', { record: null })] }} />)
    const rows = screen.getAllByTestId('deck-record')
    expect(rows).toHaveLength(1)
    expect(rows[0].textContent).toBe('75%3W · 1L')
    expect(screen.getByText('No games yet')).toBeTruthy()
  })

  it('owner who has not linked gets a Link button back to the Decks tab', () => {
    render(<ProfileDecks playerId="123" data={{ is_owner: true, linked: false, enabled: true, decks: [] }} />)
    expect(screen.getByText('Link Four Cores').closest('a').getAttribute('href')).toContain('tab%3Ddecks')
  })

  it('tab shows for the owner once linking is on, and for visitors only with shared decks', () => {
    expect(hasProfileDecksTab({ is_owner: true, enabled: true, decks: [] })).toBe(true)
    expect(hasProfileDecksTab({ is_owner: false, linked: true, decks: [] })).toBe(false)
    expect(hasProfileDecksTab({ is_owner: false, linked: true, decks: [deck('a')] })).toBe(true)
  })
})

describe('ProfileDecks deck tiles', () => {
  it('each tile links to the deck page', () => {
    render(<MemoryRouter><ProfileDecks playerId="123" data={{ is_owner: false, linked: true, decks: [deck('a', { shown: true })] }} /></MemoryRouter>)
    expect(screen.getByLabelText('Show the cards in Deck a').getAttribute('href')).toBe('/player/123/decks/a')
  })
})

describe('ProfileDecks leftover markup', () => {
  it('renders no stray JSX text', () => {
    const { container } = render(<ProfileDecks playerId="123" data={{ is_owner: true, linked: true, decks: [deck('a')] }} />)
    expect(container.textContent).not.toMatch(/\/>|\)\}/)
  })
})
