import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'

vi.mock('@/api/cards', () => ({ getAvatarImageFiles: vi.fn(() => Promise.resolve([])) }))
const pilots = { deck_builder_layout: false }
vi.mock('@/api/pilots', () => ({ getPilots: vi.fn(() => Promise.resolve({ pilots })) }))
vi.mock('@/components/deck/DeckCardStats', () => ({
  default: ({ cards, avatarName }) => <div data-testid="card-stats">{avatarName}: {cards.map((c) => c.name).join(', ')}</div>,
}))

import DeckDisplay, { deckSections, deckTotals } from '../DeckDisplay'
import { resetPilotCache } from '@/hooks/usePilot'
import { waitFor, within } from '@testing-library/react'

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
    expect(tabs.map((t) => t.textContent)).toEqual(['Visual', 'List10', 'Card stats'])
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

describe('deck builder pilot', () => {
  it('hides Copy to deck builder while deck_builder_layout is off', async () => {
    pilots.deck_builder_layout = false
    resetPilotCache()
    render(<DeckDisplay {...deckSections(saved)} avatarName="Imposter" deckName="Dust" />)
    await new Promise((r) => setTimeout(r, 0))
    expect(screen.queryByText(/Copy to deck builder/)).toBeNull()
  })

  it('shows Copy to deck builder when the pilot is on', async () => {
    pilots.deck_builder_layout = true
    resetPilotCache()
    render(<DeckDisplay {...deckSections(saved)} avatarName="Imposter" deckName="Dust" />)
    await waitFor(() => expect(screen.getByText(/Copy to deck builder/)).toBeTruthy())
  })
})

describe('edit mode', () => {
  it('puts the card count between round − and + on each List row and adds the Add cards tab', () => {
    const onAdd = vi.fn()
    const onRemove = vi.fn()
    render(<DeckDisplay {...deckSections(saved)} avatarName="Imposter" edit={{ onAdd, onRemove, allCards: [], loadingCards: false }} />)
    fireEvent.click(screen.getByRole('tab', { name: /^List/ }))
    const row = screen.getByText('Vile Imp').closest('li')
    const minus = within(row).getByRole('button', { name: 'Remove one Vile Imp' })
    const plus = within(row).getByRole('button', { name: 'Add one Vile Imp' })
    expect(within(row).getByTestId('qty').textContent).toBe('3')
    expect(minus.className).toContain('rounded-full')
    expect(minus.compareDocumentPosition(within(row).getByTestId('qty')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(within(row).getByTestId('qty').compareDocumentPosition(plus) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    fireEvent.click(plus)
    expect(onAdd).toHaveBeenCalledWith(expect.objectContaining({ name: 'Vile Imp' }), 'main')
    fireEvent.click(minus)
    expect(onRemove).toHaveBeenCalled()
    expect(screen.getByRole('tab', { name: /Add cards/ })).toBeTruthy()
  })
})
