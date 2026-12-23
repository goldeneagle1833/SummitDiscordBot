import { describe, it, expect, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

vi.mock('@/api/events', () => ({
  searchTop8Card: vi.fn((card) => Promise.resolve({ card, matches: card === 'Craterize' ? { A: [0, 3], B: [1] } : {} })),
}))

import CardDecksLink from '../CardDecksLink'
import { searchTop8Card } from '@/api/events'

const show = (cardName) => render(<MemoryRouter><CardDecksLink cardName={cardName} /></MemoryRouter>)

describe('CardDecksLink', () => {
  it('links to the Top 8 page filtered to the card, with the counts', async () => {
    show('Craterize')
    const link = await screen.findByRole('link', { name: /Decks that run this card/ })
    expect(link).toHaveAttribute('href', '/top-8?card=Craterize')
    expect(screen.getByText('3 tournament decks across 2 events')).toBeInTheDocument()
  })

  it('stays hidden when no event deck runs the card', async () => {
    const { container } = show('Nothing')
    await waitFor(() => expect(searchTop8Card).toHaveBeenCalledWith('Nothing'))
    expect(container).toBeEmptyDOMElement()
  })
})
