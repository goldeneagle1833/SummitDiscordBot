import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'

vi.mock('@/api/cards', () => ({ getAvatarImageFiles: vi.fn(() => Promise.resolve([])) }))
vi.mock('@/components/deck/DeckCardStats', () => ({
  default: ({ cards, avatarName }) => <div data-testid="card-stats">{avatarName}: {cards.map((c) => c.name).join(', ')}</div>,
}))

import DeckDisplay, { deckSections, deckTotals } from '../DeckDisplay'

const saved = {
  spellbook: [{ name: 'Vile Imp', quantity: 3, type: 'Minion' }, { name: 'Blink', quantity: 2, type: 'Magic' }],
  atlas: [{ name: 'Oasis', quantity: 4 }], // no type on old saved copies
  sideboard: [{ name: 'Pathfinder', quantity: 1, type: 'Avatar' }],
}

describe('deckSections', () => {
  it('turns a saved deck into main cards (atlas as sites) + collection with qty', () => {
    const { cards, sideboard } = deckSections(saved)
    expect(cards.map((c) => [c.name, c.qty, c.type])).toEqual([
      ['Vile Imp', 3, 'Minion'], ['Blink', 2, 'Magic'], ['Oasis', 4, 'Site'],
    ])
    expect(sideboard[0].qty).toBe(1)
    expect(deckTotals(cards, sideboard)).toEqual({ spellbook: 5, atlas: 4, collection: 1 })
  })
})

describe('DeckDisplay', () => {
  it('shows Visual / List / Card stats tabs, Visual first, and the avatar panel', () => {
    render(<DeckDisplay {...deckSections(saved)} avatarName="Imposter" />)
    const tabs = screen.getAllByRole('tab')
    expect(tabs.map((t) => t.textContent)).toEqual(['Visual', 'List9', 'Card stats'])
    expect(tabs[0].getAttribute('aria-selected')).toBe('true')
    expect(screen.getByText('Imposter')).toBeTruthy()
    expect(screen.getByText('spellbook').parentElement.textContent).toContain('5')
  })

  it('List tab lists the cards and shows the list note; Card stats gets the main deck', () => {
    render(<DeckDisplay {...deckSections(saved)} avatarName="Imposter" listNote={<p>credit note</p>} />)
    expect(screen.queryByText('credit note')).toBeNull()
    fireEvent.click(screen.getByRole('tab', { name: /^List/ }))
    expect(screen.getByText('Vile Imp')).toBeTruthy()
    expect(screen.getByText('Oasis')).toBeTruthy()
    expect(screen.getByText('credit note')).toBeTruthy()
    fireEvent.click(screen.getByRole('tab', { name: 'Card stats' }))
    expect(screen.getByTestId('card-stats').textContent).toBe('Imposter: Vile Imp, Blink, Oasis')
  })

  it('shows nothing for an empty deck', () => {
    const { container } = render(<DeckDisplay cards={[]} sideboard={[]} />)
    expect(container.innerHTML).toBe('')
  })
})
