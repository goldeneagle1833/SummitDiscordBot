import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'

const CARDS = [
  { name: 'Sparkmage', type: 'Avatar', rarity: 'Unique', elements: 'Air', image: 'spark.webp' },
  { name: 'Blaze', type: 'Magic', rarity: 'Ordinary', cost: 2, elements: 'Fire', image: 'blaze.webp' },
  { name: 'Arid Desert', type: 'Site', rarity: 'Ordinary', elements: 'Fire', image: 'arid.webp' },
  { name: 'Lone Unique', type: 'Minion', rarity: 'Unique', cost: 5, elements: 'Water' },
]

vi.mock('@/api/deckBuilder', () => ({ fetchAllCards: () => Promise.resolve(CARDS) }))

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
    const blazeDeckPlus = screen.getAllByRole('button', { name: 'Add one to Deck' })[0]
    expect(blazeDeckPlus.disabled).toBe(true)
  })
})
