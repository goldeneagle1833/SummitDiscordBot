import { describe, it, expect } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import PhoneElementChart from '../PhoneElementChart'

const group = (dom, pres, total) => ({
  total_decks: total,
  dominant_element: Object.entries(dom).map(([name, percent]) => ({ name, percent, count: 0 })),
  element_presence: Object.entries(pres).map(([name, percent]) => ({ name, percent, count: 0 })),
})
const BY_GROUP = {
  top8: group({ Earth: 75, Fire: 12.5, Water: 12.5, Air: 0 }, { Earth: 100, Fire: 50, Water: 25, Air: 10 }, 8),
  all: group({ Earth: 28.1, Fire: 24, Water: 33.9, Air: 14 }, { Earth: 60, Fire: 55, Water: 40, Air: 30 }, 121),
}

describe('PhoneElementChart', () => {
  it('prints Top 8 and all-deck numbers beside the bars, with the gap', () => {
    render(<PhoneElementChart stats={BY_GROUP.all} byGroup={BY_GROUP} />)
    const earth = screen.getByTestId('element-row-Earth')
    expect(earth).toHaveTextContent('75% Top 8 · 28% all')
    expect(earth).toHaveTextContent('+47')
    expect(screen.getByTestId('element-row-Water')).toHaveTextContent('-21')
    // Sorted by Top 8 share, biggest first
    const rows = screen.getAllByTestId(/element-row-/).map((r) => r.dataset.testid.replace('element-row-', ''))
    expect(rows[0]).toBe('Earth')
  })

  it('switches to the "any cards" measure', async () => {
    render(<PhoneElementChart stats={BY_GROUP.all} byGroup={BY_GROUP} />)
    await userEvent.click(screen.getByRole('tab', { name: 'Any cards' }))
    expect(screen.getByTestId('element-row-Earth')).toHaveTextContent('100% Top 8 · 60% all')
    expect(screen.getByRole('tab', { name: 'Any cards' })).toHaveAttribute('aria-selected', 'true')
  })

  it('shows one bar and deck counts when there is no Top 8 split', () => {
    const stats = { total_decks: 10, dominant_element: [{ name: 'Fire', percent: 60, count: 6 }], element_presence: [] }
    render(<PhoneElementChart stats={stats} byGroup={null} />)
    expect(within(screen.getByTestId('element-row-Fire')).getByText(/6\/10 decks/)).toBeInTheDocument()
  })
})
