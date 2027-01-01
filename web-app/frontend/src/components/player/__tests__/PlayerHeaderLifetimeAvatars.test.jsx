import { describe, it, expect } from 'vitest'
import { fireEvent } from '@testing-library/react'
import { screen, renderWithRouter } from '@/test/test-utils'
import PlayerHeader from '../PlayerHeader'

const base = {
  data: { name: 'Alice' },
  playerId: '1',
  eventFilter: 'current',
  pastEvents: [],
  onEventChange: () => {},
  canSeeLifetime: false,
}
const season = [{ avatar: 'Witch', event_elo: 1610, rank: 3 }]
const lifetime = [
  { avatar: 'Witch', elo: 1702, rank: 1, games: 30, provisional: false },
  { avatar: 'Pathfinder', elo: null, rank: null, games: 4, provisional: true, provisional_games: 4 },
]

describe('PlayerHeader lifetime avatar ratings', () => {
  it('opens on Season and switches to Lifetime', () => {
    renderWithRouter(<PlayerHeader {...base} avatarEntries={season} lifetimeAvatarEntries={lifetime} />)
    expect(screen.getByLabelText('Event Rating per avatar')).toBeInTheDocument()
    expect(screen.getByText('1610')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Lifetime' }))
    expect(screen.getByLabelText('Lifetime rating per avatar')).toBeInTheDocument()
    expect(screen.getByText('1702')).toBeInTheDocument()
    expect(screen.getByText('4/8')).toBeInTheDocument()
    const link = screen.getByText('1702').closest('a')
    expect(link.getAttribute('href')).toContain('ladder=lifetime')
  })

  it('shows lifetime with no switch when there is no season entry', () => {
    renderWithRouter(<PlayerHeader {...base} avatarEntries={[]} lifetimeAvatarEntries={lifetime} />)
    expect(screen.getByText('1702')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Season' })).toBeNull()
  })

  it('shows no switch without lifetime entries', () => {
    renderWithRouter(<PlayerHeader {...base} avatarEntries={season} />)
    expect(screen.queryByRole('button', { name: 'Lifetime' })).toBeNull()
  })
})
