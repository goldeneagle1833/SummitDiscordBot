import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import MoreFromEvent from '../MoreFromEvent'

const deck = (place) => ({ deck_id: `d${place}`, avatar_name: 'Sorcerer', player_name: `p${place}`, place })
const decks = [1, 2, 3, 4, 5, 6].map(deck)
const show = (props) => render(
  <MemoryRouter><MoreFromEvent decks={decks} eventName="Milano" imageFiles={[]} {...props} /></MemoryRouter>,
)
const nextLink = () => screen.getByRole('link', { name: /Next deck/ })

describe('MoreFromEvent', () => {
  it('goes on to the next finisher', () => {
    show({ currentId: 'd2' })
    expect(nextLink()).toHaveAttribute('href', '/deck-rec/d3')
  })

  it('wraps from last place back to the winner', () => {
    show({ currentId: 'd6' })
    expect(nextLink()).toHaveAttribute('href', '/deck-rec/d1')
  })

  it('starts at the winner for a deck outside the Top 8', () => {
    show({ currentId: 'other' })
    expect(nextLink()).toHaveAttribute('href', '/deck-rec/d1')
  })

  it('shows nothing when the deck is not from an event', () => {
    const { container } = show({ decks: [], currentId: 'd1' })
    expect(container).toBeEmptyDOMElement()
  })
})
