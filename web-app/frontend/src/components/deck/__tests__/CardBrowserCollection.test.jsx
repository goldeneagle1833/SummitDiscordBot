import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, within } from '@testing-library/react'
import CardBrowser, { outlineKind } from '../CardBrowser'

const cards = [
  { name: 'Pit Vipers', type: 'Minion', image: 'pit.png' },
  { name: 'Lone Wolf', type: 'Minion', image: 'wolf.png' },
  { name: 'Twin Deck', type: 'Minion', image: 'twin.png' },
  { name: 'Plain Card', type: 'Minion', image: 'plain.png' },
]
const deck = { 'Pit Vipers': 2, 'Twin Deck': 1 }
const coll = { 'Lone Wolf': 1, 'Twin Deck': 1 }
const props = (over = {}) => ({
  allCards: cards,
  countOf: (c) => deck[c.name] || 0,
  collectionCountOf: (c) => coll[c.name] || 0,
  onAdd: vi.fn(),
  onRemove: vi.fn(),
  ...over,
})

describe('outlineKind', () => {
  it('gold for deck, blue for collection, split for both', () => {
    expect(outlineKind(2, 0)).toBe('deck')
    expect(outlineKind(0, 1)).toBe('collection')
    expect(outlineKind(1, 1)).toBe('both')
    expect(outlineKind(0, 0)).toBe('none')
  })
})

describe('CardBrowser Collection adds', () => {
  it('outlines each card by where it is, whatever the switch says', () => {
    render(<CardBrowser {...props()} />)
    const kindOf = (name) => screen.getByAltText(name).closest('[data-testid="card-outline"]').dataset.outline
    const read = () => cards.map((c) => kindOf(c.name))
    expect(read()).toEqual(['deck', 'collection', 'both', 'none'])
    fireEvent.click(screen.getByRole('radio', { name: /Collection/ }))
    expect(read()).toEqual(['deck', 'collection', 'both', 'none'])
  })

  it('switch sends − / + to the Collection', () => {
    const p = props()
    render(<CardBrowser {...p} />)
    fireEvent.click(screen.getByRole('button', { name: 'Add one Plain Card' }))
    expect(p.onAdd).toHaveBeenLastCalledWith(cards[3], 'main')
    fireEvent.click(screen.getByRole('radio', { name: /Collection/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Add one Plain Card' }))
    expect(p.onAdd).toHaveBeenLastCalledWith(cards[3], 'collection')
  })

  it('tapping a card opens a panel with Deck and Collection steppers', () => {
    const p = props()
    render(<CardBrowser {...p} />)
    fireEvent.click(screen.getByRole('button', { name: 'Details for Twin Deck' }))
    const sheet = screen.getByTestId('card-sheet')
    const adds = within(sheet).getAllByRole('button', { name: 'Add one Twin Deck' })
    expect(adds).toHaveLength(2)
    fireEvent.click(adds[1])
    expect(p.onAdd).toHaveBeenLastCalledWith(cards[2], 'collection')
    fireEvent.click(within(sheet).getByRole('button', { name: 'Close' }))
    expect(screen.queryByTestId('card-sheet')).toBeNull()
  })
})
