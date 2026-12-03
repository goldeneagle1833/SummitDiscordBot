import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'

const CARDS = [
  { name: 'Sparkmage', type: 'Avatar', rarity: 'Unique', elements: 'Air', image: 'spark.webp' },
  { name: 'Blaze', type: 'Magic', rarity: 'Ordinary', cost: 2, elements: 'Fire', image: 'blaze.webp' },
  { name: 'Arid Desert', type: 'Site', rarity: 'Ordinary', elements: 'Fire', image: 'arid.webp' },
  { name: 'Lone Unique', type: 'Minion', rarity: 'Unique', cost: 5, elements: 'Water' },
]

const fetchSuggestions = vi.fn(() => Promise.resolve({
  decks_considered: 120,
  same_avatar_decks: 9,
  suggestions: [{ name: 'Arid Desert', share: 61.4, decks: 40, win_rate: 53.6 }, { name: 'Blaze', share: 40, decks: 20 }],
}))
vi.mock('@/api/deckBuilder', () => ({ fetchAllCards: () => Promise.resolve(CARDS), fetchSuggestions: (...a) => fetchSuggestions(...a) }))

import BuilderWorkspace from '../BuilderWorkspace'

function setup(props = {}) {
  const handlers = { onAdd: vi.fn(), onRemove: vi.fn(), onSetAvatar: vi.fn(), onCardClick: vi.fn() }
  render(<BuilderWorkspace avatar={null} mainboard={[]} sideboard={[]} {...handlers} {...props} />)
  return handlers
}

describe('BuilderWorkspace', () => {
  beforeEach(() => { globalThis.IntersectionObserver = undefined })

  it('shows every card with small images and quick +/- buttons', async () => {
    const h = setup()
    expect(await screen.findByRole('button', { name: 'Set Avatar' })).toBeTruthy()
    expect(screen.getByAltText('Blaze').getAttribute('src')).toBe('/img/200/cards/blaze.webp')
    fireEvent.click(screen.getAllByRole('button', { name: 'Add one to Deck' })[0])
    expect(h.onAdd).toHaveBeenCalledWith(expect.objectContaining({ name: 'Blaze' }), 'mainboard')
    fireEvent.click(screen.getAllByRole('button', { name: 'Add one to Coll.' })[0])
    expect(h.onAdd).toHaveBeenLastCalledWith(expect.objectContaining({ name: 'Blaze' }), 'sideboard')
    // Sites go to the Atlas
    expect(screen.getByRole('button', { name: 'Add one to Atlas' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Set Avatar' }))
    expect(h.onSetAvatar).toHaveBeenCalledWith(expect.objectContaining({ name: 'Sparkmage' }))
  })

  it('filters by type and search', async () => {
    setup()
    await screen.findByText('4 cards')
    fireEvent.click(screen.getByRole('button', { name: 'Site' }))
    expect(screen.getByText('1 cards')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Clear' }))
    fireEvent.change(screen.getByPlaceholderText(/Search name/), { target: { value: 'blaze' } })
    expect(await screen.findByText('1 cards')).toBeTruthy()
  })

  it('groups the deck list and stops adding past the copy limit', async () => {
    setup({
      avatar: CARDS[0],
      mainboard: [{ ...CARDS[1], quantity: 4 }, { ...CARDS[2], quantity: 2 }],
      sideboard: [{ ...CARDS[3], quantity: 1 }],
    })
    const headings = (await screen.findAllByRole('heading', { level: 4 })).map((h) => h.textContent)
    expect(headings).toEqual(['Spellbook4', 'Magic4', 'Atlas2', 'Collection1'])
    // Blaze has 4 (Ordinary limit) so both + buttons on its tile are off
    // The deck list shows at once; wait for the card grid to load
    const blazeDeckPlus = (await screen.findAllByRole('button', { name: 'Add one to Deck' }))[0]
    expect(blazeDeckPlus.disabled).toBe(true)
  })

  it('shows suggestions for the deck, best first, with why', async () => {
    setup({ avatar: CARDS[0], mainboard: [{ ...CARDS[3], quantity: 1 }] })
    await screen.findByText('4 cards')
    fireEvent.click(screen.getByRole('button', { name: /Suggested/ }))
    expect(await screen.findByText('In 61% of similar decks · 54% win')).toBeTruthy()
    expect(screen.getByText('In 40% of similar decks')).toBeTruthy()
    expect(fetchSuggestions).toHaveBeenCalledWith({ avatar: 'Sparkmage', cards: ['Lone Unique'], limit: 48 })
    expect(screen.getByText(/2 cards/)).toBeTruthy()
    expect(screen.getByText(/9 with your Avatar/)).toBeTruthy()
  })
})
