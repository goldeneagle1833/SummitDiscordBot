import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { fireEvent } from '@testing-library/react'
import { screen, within, renderWithRouter } from '@/test/test-utils'

vi.mock('@/api/cards', async (orig) => ({ ...(await orig()), getAvatarImageFiles: vi.fn(() => Promise.resolve(['Sparkmage.png'])) }))

import { LimitedLeaderboardTable, LimitedStats, TrophyRuns, runArtUrl } from '@/components/leaderboard/LimitedLeaderboardContent'
import { resetProfileLooks } from '@/components/player/RingedPicture'

const row = (id, name, elo, wins, losses, extra = {}) => ({ id, name, elo, wins, losses, trophies: 0, last_trophy: null, ...extra })

const DATA = [
  row('1', 'Petrus', 1735, 70, 31, { trophies: 9, last_trophy: { avatar: 'Sparkmage', art_card: null, art_image: null, elements: ['Fire'] } }),
  row('2', 'Frogimago', 1672, 183, 65, { trophies: 22 }),
  row('3', 'Don_Ham', 1652, 143, 64),
  row('4', 'Tunkio', 1616, 21, 8, { last_trophy: { avatar: 'Spellslinger', art_card: 'Mountain Giant', art_image: 'giant.webp', elements: ['Air', 'Fire'] } }),
  row('5', 'crnki', 1598, 8, 1),
]

describe('Limited leaderboard', () => {
  beforeEach(() => resetProfileLooks({ 1: { picture: 'https://cdn.discordapp.com/avatars/1/abc.png?size=64', elements: [] } }))
  afterEach(() => resetProfileLooks())

  it('puts the top 3 on the podium with their pictures and the rest in the table', async () => {
    renderWithRouter(<LimitedLeaderboardTable data={DATA} />)
    const first = screen.getByTestId('podium-1')
    expect(within(first).getByText('Petrus')).toBeInTheDocument()
    expect(within(first).getByText('1st')).toBeInTheDocument()
    const pic = first.querySelector('[data-testid="ringed-picture"] img')
    expect(pic.getAttribute('src')).toBe('https://cdn.discordapp.com/avatars/1/abc.png?size=256')
    expect(pic.getAttribute('loading')).toBe('eager')
    const rows = screen.getAllByRole('row').slice(1)
    expect(rows).toHaveLength(2)
    expect(within(rows[0]).getByText('4')).toBeInTheDocument()
    expect(within(rows[0]).getByText('Tunkio')).toBeInTheDocument()
  })

  it('tags and can hide provisional players', () => {
    renderWithRouter(<LimitedLeaderboardTable data={DATA} />)
    expect(screen.getByText('Provisional')).toBeInTheDocument()
    fireEvent.click(screen.getByLabelText('Hide provisional'))
    expect(screen.queryByText('crnki')).toBeNull()
  })

  it('uses avatar art, or the costliest card for Spellslinger', () => {
    expect(runArtUrl({ avatar: 'Sparkmage' }, ['Sparkmage.png'])).toBe('/img/800/avatar/Sparkmage.png')
    expect(runArtUrl({ avatar: 'Spellslinger', art_image: 'giant.webp' }, [])).toContain('/card-images/giant.webp')
    expect(runArtUrl(null, [])).toBeNull()
    expect(runArtUrl({ avatar: 'Lavamancer', avatar_image: 'pre-lavamancer-b-s.webp' }, ['Sparkmage.png'])).toContain('/card-images/pre-lavamancer-b-s.webp')
  })

  it('shows the totals in one strip', () => {
    renderWithRouter(<LimitedStats stats={{ unique_players: 382, total_runs: 1151, total_matches: 1754, trophy_runs: 172 }} />)
    expect(screen.getByText('1,151')).toBeInTheDocument()
    expect(screen.getByText('Trophy runs')).toBeInTheDocument()
  })

  it('lists trophy runs as cards and filters by record', () => {
    const runs = [
      { run_id: 1, user_id: '1', user_display_name: 'kingceltus', wins: 4, losses: 1, starting_elo: 1524, completed_at: '2026-12-26', deck_url: 'https://curiosa.io/decks/a', avatar: 'Sparkmage', elements: ['Fire'] },
      { run_id: 2, user_id: '2', user_display_name: 'duckworthy_', wins: 4, losses: 0, starting_elo: 1408, completed_at: '2026-12-25', deck_url: 'https://curiosa.io/decks/b', avatar: 'Spellslinger', art_card: 'Mountain Giant', art_image: 'giant.webp', elements: [] },
    ]
    renderWithRouter(<TrophyRuns runs={runs} />)
    expect(screen.getAllByTestId('trophy-run')).toHaveLength(2)
    expect(screen.getByText('Perfect')).toBeInTheDocument()
    expect(screen.getByText(/Mountain Giant/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Perfect 4-0' }))
    expect(screen.getAllByTestId('trophy-run')).toHaveLength(1)
    expect(screen.getByText('duckworthy_')).toBeInTheDocument()
  })
})
