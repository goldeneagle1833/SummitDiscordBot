import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import CardBrowser from '../CardBrowser'

const cards = [
  { name: 'Algae Bloom', type: 'Site', rarity: 'Ordinary', image: 'algae.png' },
  { name: 'Arid Desert', type: 'Site', rarity: 'Ordinary', image: 'arid.png' },
  { name: 'Pit Vipers', type: 'Minion', rarity: 'Ordinary', image: 'pit.png' },
]
const props = { allCards: cards, countOf: () => 0, collectionCountOf: () => 0, onAdd: vi.fn(), onRemove: vi.fn() }

describe('CardBrowser sites', () => {
  it('keeps sites upright when other cards show too', () => {
    render(<CardBrowser {...props} />)
    expect(screen.queryAllByTestId('site-landscape')).toHaveLength(0)
  })

  it('turns sites landscape when only sites are showing', () => {
    render(<CardBrowser {...props} />)
    fireEvent.click(screen.getByRole('button', { name: 'Site', exact: true }))
    expect(screen.getAllByTestId('site-landscape')).toHaveLength(2)
    expect(screen.getByAltText('Algae Bloom').style.transform).toContain('rotate(90deg)')
  })

  it('the card panel always shows a site turned', () => {
    render(<CardBrowser {...props} />)
    fireEvent.click(screen.getByRole('button', { name: 'Details for Algae Bloom' }))
    const sheet = screen.getByTestId('card-sheet')
    expect(sheet.querySelector('[data-testid="site-landscape"]')).not.toBeNull()
  })
})
