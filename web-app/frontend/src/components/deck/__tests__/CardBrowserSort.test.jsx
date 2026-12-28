import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import CardBrowser, { sortCards } from '../CardBrowser'

const cards = [
  { name: 'Pit Vipers', type: 'Minion', rarity: 'Ordinary', cost: 2, image: 'pit.png' },
  { name: 'Dragon Lord', type: 'Minion', rarity: 'Unique', cost: 7, image: 'dl.png' },
  { name: 'Apprentice Wizard', type: 'Minion', rarity: 'Exceptional', cost: 1, image: 'aw.png' },
  { name: 'Mix Aer', type: 'Magic', rarity: 'Elite', cost: 3, image: 'ma.png' },
  { name: 'Ruler', type: 'Avatar', image: 'ruler.png' },
]
const names = (list) => list.map((c) => c.name)
const props = { allCards: cards, countOf: () => 0, collectionCountOf: () => 0, onAdd: vi.fn(), onRemove: vi.fn() }

describe('CardBrowser rarity sort', () => {
  it('sorts Unique first, then Elite, Exceptional, Ordinary, no rarity last', () => {
    expect(names(sortCards(cards, 'rarity-high'))).toEqual(['Dragon Lord', 'Mix Aer', 'Apprentice Wizard', 'Pit Vipers', 'Ruler'])
  })

  it('sorts Ordinary first, no rarity still last', () => {
    expect(names(sortCards(cards, 'rarity-low'))).toEqual(['Pit Vipers', 'Apprentice Wizard', 'Mix Aer', 'Dragon Lord', 'Ruler'])
  })

  it('same rarity falls back to cost then name', () => {
    const same = [
      { name: 'B', rarity: 'Elite', cost: 3 }, { name: 'A', rarity: 'Elite', cost: 3 }, { name: 'C', rarity: 'Elite', cost: 1 },
    ]
    expect(names(sortCards(same, 'rarity-high'))).toEqual(['C', 'A', 'B'])
  })

  it('the Sort menu reorders the card grid', () => {
    render(<CardBrowser {...props} />)
    fireEvent.change(screen.getByTestId('card-sort'), { target: { value: 'rarity-high' } })
    const alts = [...document.querySelectorAll('img[src^="/card-images/"]')].map((i) => i.getAttribute('alt'))
    expect(alts.slice(0, 4)).toEqual(['Dragon Lord', 'Mix Aer', 'Apprentice Wizard', 'Pit Vipers'])
  })
})
