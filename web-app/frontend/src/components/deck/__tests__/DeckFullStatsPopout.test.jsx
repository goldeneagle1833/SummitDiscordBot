import { describe, it, expect } from 'vitest'
import { fireEvent } from '@testing-library/react'
import { screen, renderWithRouter } from '@/test/test-utils'
import DeckDisplay from '../DeckDisplay'
import DeckFullStats from '../DeckFullStats'

const cards = [
  { name: 'Pit Vipers', type: 'Minion', cost: 2, rarity: 'Ordinary', elements: 'Fire', attack: 2, defence: 2, quantity: 4, thresholds: { fire: 1 } },
  { name: 'Fireball', type: 'Magic', cost: 3, rarity: 'Exceptional', elements: 'Fire', quantity: 2, thresholds: { fire: 1 } },
  { name: 'Arid Desert', type: 'Site', rarity: 'Ordinary', elements: 'Fire', quantity: 10 },
]

describe('Full stats pop-out', () => {
  it('opens the full stats in a window from the deck page and closes it', () => {
    renderWithRouter(<DeckDisplay cards={cards} avatarName="Sparkmage" />)
    expect(screen.queryByTestId('full-stats-window')).toBeNull()
    fireEvent.click(screen.getByTestId('more-stats'))
    const win = screen.getByTestId('full-stats-window')
    expect(win).toHaveTextContent('Mana Curve')
    expect(win).toHaveTextContent('Threshold Demand')
    fireEvent.click(screen.getByRole('button', { name: 'Close' }))
    expect(screen.queryByTestId('full-stats-window')).toBeNull()
    // Clicking the Deck Stats box itself opens the same window
    fireEvent.click(screen.getByTestId('deck-stats'))
    expect(screen.getByTestId('full-stats-window')).toBeInTheDocument()
  })

  it('bare hides the number row and the Hide Details toggle', () => {
    renderWithRouter(<DeckFullStats cards={cards} bare />)
    expect(screen.queryByText('Hide Details')).toBeNull()
    expect(screen.getByText('Power Curve')).toBeInTheDocument()
  })
})
