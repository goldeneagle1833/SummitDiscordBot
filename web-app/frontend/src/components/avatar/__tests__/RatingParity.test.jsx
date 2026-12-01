import { describe, it, expect } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { useState } from 'react'
import { ParitySummary, ParityTable } from '@/components/avatar/RatingParity'

const color = () => '#fff'
const stat = (wins, losses, overall) => ({
  wins, losses, total: wins + losses,
  win_rate: wins + losses ? Math.round((wins / (wins + losses)) * 1000) / 10 : null,
  share: overall ? Math.round(((wins + losses) / overall) * 1000) / 10 : null,
})
const parity = (name, even, lower, higher, sample) => {
  const total = [...even, ...lower, ...higher].reduce((a, b) => a + b, 0)
  const o = stat(even[0] + lower[0] + higher[0], even[1] + lower[1] + higher[1], total)
  const e = stat(...even, total)
  return {
    name, overall: o, even: e, lower: stat(...lower, total), higher: stat(...higher, total),
    sample, margin: 10, even_gap: 100, gap_boost: Math.round((o.win_rate - e.win_rate) * 10) / 10,
  }
}

describe('ParitySummary', () => {
  it('shows the evenly matched rate and warns when it farms lower rated players', () => {
    // Avatar of Air, Season 9: 46-42 even, 184-46 vs lower, 24-36 vs higher
    render(<ParitySummary parity={parity('Avatar of Air', [46, 42], [184, 46], [24, 36], 'rough')} getWinRateColor={color} />)
    expect(screen.getByText('52.3%', { selector: '.text-2xl' })).toBeTruthy()
    expect(screen.getByText('67.2%')).toBeTruthy()
    expect(screen.getByText(/runs about 15 points above/)).toBeTruthy()
    expect(screen.getByText('Rough')).toBeTruthy()
  })

  it('shows no warning when the rates agree', () => {
    render(<ParitySummary parity={parity('X', [50, 50], [10, 10], [10, 10], 'thin')} getWinRateColor={color} />)
    expect(screen.queryByText(/points above/)).toBeNull()
    expect(screen.queryByText(/points below/)).toBeNull()
  })

  it('renders nothing without games', () => {
    const { container } = render(<ParitySummary parity={null} getWinRateColor={color} />)
    expect(container.innerHTML).toBe('')
  })
})

describe('ParityTable', () => {
  function Wrapper({ avatars }) {
    const [sort, setSort] = useState({ col: 'even', asc: false })
    return (
      <MemoryRouter>
        <ParityTable avatars={avatars} getWinRateColor={color} sort={sort}
          onSort={(col) => setSort((s) => (s.col === col ? { col, asc: !s.asc } : { col, asc: false }))} />
      </MemoryRouter>
    )
  }
  const avatars = [
    parity('Thin', [30, 10], [20, 0], [0, 0], 'thin'),
    parity('Strong', [170, 110], [100, 30], [20, 20], 'solid'),
    parity('Farmer', [46, 42], [184, 46], [24, 36], 'rough'),
  ]
  const names = () => screen.getAllByRole('link').map((a) => a.textContent)

  it('sorts by evenly matched with too-few samples last', () => {
    render(<Wrapper avatars={avatars} />)
    expect(names()).toEqual(['Strong', 'Farmer', 'Thin'])
  })

  it('re-sorts by gap boost', () => {
    render(<Wrapper avatars={avatars} />)
    fireEvent.click(screen.getByText('Gap boost'))
    expect(names()).toEqual(['Farmer', 'Thin', 'Strong'])
  })
})
