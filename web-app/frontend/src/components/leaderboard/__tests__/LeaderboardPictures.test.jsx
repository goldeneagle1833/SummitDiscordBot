import { describe, it, expect } from 'vitest'
import { screen, renderWithRouter } from '@/test/test-utils'

import LeaderboardTable from '@/components/leaderboard/LeaderboardTable'
import { resetProfileLooks } from '@/components/player/RingedPicture'

describe('leaderboard pictures', () => {
  it('rings each picture gold, or in the player\'s elements', async () => {
    resetProfileLooks({
      1: { picture: 'https://example.test/a.png', elements: ['Fire', 'Water'] },
      2: { picture: null, elements: [] },
    })
    renderWithRouter(
      <LeaderboardTable data={[{ id: '1', name: 'Alice', elo: 1600 }, { id: '2', name: 'Bob', elo: 1500 }]} />,
    )
    const pics = screen.getAllByTestId('ringed-picture')
    expect(pics).toHaveLength(2)
    expect(pics[0].dataset.elements).toBe('Fire Water')
    expect(pics[1].dataset.elements).toBeUndefined()
    expect(screen.getByText('BO')).toBeInTheDocument()
    resetProfileLooks()
  })

  it('colors each avatar row by what the player played with that avatar', async () => {
    resetProfileLooks({
      1: { picture: null, elements: ['Air'], avatars: { sparkmage: ['Fire'], seer: ['Water', 'Air'] } },
    })
    renderWithRouter(
      <LeaderboardTable
        columns="event"
        data={[
          { id: '1', name: 'Alice', avatar: 'Sparkmage', event_elo: 1600 },
          { id: '1', name: 'Alice', avatar: 'Seer', event_elo: 1550 },
          { id: '1', name: 'Alice', avatar: 'Druid', event_elo: 1500 },
        ]}
      />,
    )
    const pics = screen.getAllByTestId('ringed-picture')
    expect(pics.map((p) => p.dataset.elements)).toEqual(['Fire', 'Water Air', 'Air'])
    resetProfileLooks()
  })
})
