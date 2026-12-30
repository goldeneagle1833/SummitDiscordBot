import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

vi.mock('@/components/player/EventAvatarBadges', () => ({ useAvatarImage: () => '/avatar-images/druid.png' }))

const { GuildCard } = await import('../Guilds')

describe('guild list tile', () => {
  it('shows the most played Avatar, stats, hot tag and latest news', () => {
    render(
      <MemoryRouter>
        <GuildCard rank={1} guild={{
          id: 3, name: 'Frog Squad', tag: 'FROG', member_count: 7, week_wins: 4,
          season: { wins: 10, losses: 5, games: 15, win_rate: 66.7 },
          top_avatar: 'Druid', top_avatar_games: 12, hot: 'Kestrel is on a 5 win run',
          news: { name: 'Kestrel', text: 'beat Marrow in Ranked', at: '2020-01-01 00:00:00' },
          achievements: [],
        }} />
      </MemoryRouter>,
    )
    expect(screen.getByText('Druid')).toBeTruthy()
    expect(screen.getByText('67%')).toBeTruthy()
    expect(screen.getByText('Kestrel is on a 5 win run')).toBeTruthy()
    expect(screen.getByText(/beat Marrow in Ranked/)).toBeTruthy()
    expect(document.querySelector('img').getAttribute('src')).toContain('druid')
  })
})
