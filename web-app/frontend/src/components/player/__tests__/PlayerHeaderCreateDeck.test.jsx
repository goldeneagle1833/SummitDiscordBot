import { describe, it, expect } from 'vitest'
import { screen, renderWithRouter } from '@/test/test-utils'
import PlayerHeader from '../PlayerHeader'

const base = {
  data: { name: 'Alice' },
  playerId: '1',
  eventFilter: 'lifetime',
  pastEvents: [],
  onEventChange: () => {},
  canSeeLifetime: true,
  headline: { elo: 1500, eloLabel: 'Lifetime Rating', rank: 1 },
  onReport: () => {},
}

describe('PlayerHeader Create deck button', () => {
  it('shows Create deck beside Report a game when given a link', () => {
    renderWithRouter(<PlayerHeader {...base} createDeckHref="/deck-builder/new" />)
    expect(screen.getByRole('button', { name: 'Report a game' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '+ Create deck' })).toHaveAttribute('href', '/deck-builder/new')
  })

  it('hides it otherwise (visitors, pilot off)', () => {
    renderWithRouter(<PlayerHeader {...base} />)
    expect(screen.queryByRole('link', { name: '+ Create deck' })).toBeNull()
  })
})
