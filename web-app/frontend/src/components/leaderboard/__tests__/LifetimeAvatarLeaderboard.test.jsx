import { describe, it, expect } from 'vitest'
import { fireEvent } from '@testing-library/react'
import { screen, renderWithRouter } from '@/test/test-utils'
import LifetimeAvatarLeaderboard from '../LifetimeAvatarLeaderboard'

const data = {
  avatars: [
    {
      avatar: 'Pathfinder',
      entries: [
        { user_id: '2', display_name: 'Bo', elo: 1650, games: 20, rank: 1, provisional: false },
        { user_id: '3', display_name: 'Cy', elo: null, games: 3, rank: null, provisional: true },
      ],
    },
    {
      avatar: 'Witch',
      entries: [
        { user_id: '1', display_name: 'Ann', elo: 1720, games: 40, rank: 1, provisional: false },
        { user_id: '2', display_name: 'Bo', elo: 1590, games: 12, rank: 2, provisional: false },
      ],
    },
    { avatar: 'Seer', entries: [{ user_id: '4', display_name: 'Di', elo: null, games: 2, rank: null, provisional: true }] },
  ],
}

describe('LifetimeAvatarLeaderboard', () => {
  it('lists each avatar with a settled #1, best first', () => {
    renderWithRouter(<LifetimeAvatarLeaderboard data={data} />)
    const rows = screen.getAllByRole('row').slice(1)
    expect(rows).toHaveLength(2) // Seer has no settled entry
    expect(rows[0]).toHaveTextContent('Witch')
    expect(rows[0]).toHaveTextContent('Ann')
    expect(rows[1]).toHaveTextContent('Pathfinder')
  })

  it("shows one avatar's ladder when picked, settled only", () => {
    renderWithRouter(<LifetimeAvatarLeaderboard data={data} />)
    fireEvent.change(screen.getByLabelText('Pick an avatar'), { target: { value: 'Pathfinder' } })
    expect(screen.getByText('Bo')).toBeInTheDocument()
    expect(screen.queryByText('Cy')).toBeNull()
    expect(screen.getByText(/Full Pathfinder lifetime ladder/)).toBeInTheDocument()
  })

  it('says so when nobody is settled yet', () => {
    renderWithRouter(<LifetimeAvatarLeaderboard data={{ avatars: [] }} />)
    expect(screen.getByText(/No lifetime avatar ratings yet/)).toBeInTheDocument()
  })
})
