import { describe, it, expect } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import MetaMap from '@/components/meta/MetaMap'

const older = [
  { avatar: 'Sorcerer', share: 10, winRate: 50, games: 250, tier: 'A' },
  { avatar: 'Seer', share: 3, winRate: 47, games: 50, tier: 'C' },
  { avatar: 'Pathfinder', share: 4, winRate: 51, games: 60, tier: 'B' },
]
const now = [
  { avatar: 'Sorcerer', share: 12, winRate: 52, games: 300, tier: 'S' },
  { avatar: 'Seer', share: 2, winRate: 48, games: 40, tier: 'B' },
  { avatar: 'Pathfinder', share: 2.3, winRate: 49, games: 44, tier: 'B' },
]
const history = [
  { slug: 'a', label: 'Nov 1–14, 2026', publishLabel: 'Nov 15', archetypes: older },
  { slug: 'b', label: 'Nov 15–30, 2026', publishLabel: 'Dec 1', archetypes: now },
]

const trailNames = (c) => [...c.querySelectorAll('[data-trail]')].map((g) => g.getAttribute('data-trail')).sort()

describe('meta map trail filter', () => {
  it('filters trails by tier and by Avatar, and Show all clears it', () => {
    const { container } = render(<MemoryRouter><MetaMap archetypes={now} history={history} /></MemoryRouter>)
    // Trails start Off; picking a tier turns them on for just that tier.
    expect(trailNames(container)).toEqual([])
    fireEvent.click(screen.getByLabelText('S tier'))
    expect(screen.getByRole('button', { name: 'All reports' })).toHaveAttribute('aria-pressed', 'true')
    expect(trailNames(container)).toEqual(['Sorcerer'])

    // Add one Avatar on top of the tier.
    fireEvent.click(screen.getByRole('button', { name: /Avatars/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Seer' }))
    expect(trailNames(container)).toEqual(['Seer', 'Sorcerer'])
    expect(screen.getByText(/Trails for S tier \+ Seer/)).toBeInTheDocument()

    // Tier off leaves just the Avatar.
    fireEvent.click(screen.getByLabelText('S tier'))
    expect(trailNames(container)).toEqual(['Seer'])

    fireEvent.click(screen.getByText('Show all'))
    expect(trailNames(container)).toEqual(['Pathfinder', 'Seer', 'Sorcerer'])
  })

  it('only offers tiers that are on the map', () => {
    render(<MemoryRouter><MetaMap archetypes={now} history={history} /></MemoryRouter>)
    expect(screen.getByLabelText('S tier')).toBeInTheDocument()
    expect(screen.getByLabelText('B tier')).toBeInTheDocument()
    expect(screen.queryByLabelText('C tier')).toBeNull()
  })
})
