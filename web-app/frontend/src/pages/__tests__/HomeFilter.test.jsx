import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, fireEvent, within } from '@testing-library/react'
import { renderWithRouter } from '@/test/test-utils'

vi.mock('@/context/AuthContext', () => ({ useAuth: () => ({ user: null }), useOptionalAuth: () => ({ user: null }) }))
vi.mock('@/api/client', () => ({ get: vi.fn(() => Promise.resolve({})) }))
vi.mock('@/api/cards', () => ({
  getAvatarImageFiles: vi.fn(() => Promise.resolve([])),
  getSeasonAvatarBadges: vi.fn(() => Promise.resolve({ badges: [] })),
}))
vi.mock('@/api/leaderboard', () => ({
  getDragonlordLeaderboard: vi.fn(() => Promise.resolve({
    queue_open: true,
    min_ranked_games: 8,
    standings: [
      { id: '1', entry_id: '1:Ignis Rex', name: 'Alice', avatar: 'Ignis Rex', event_elo: 1588,
        provisional: false, provisional_games: 9, champion: 'Ignis Rex', champion_image: 'bet-ignis_rex-b-s.webp' },
      { id: '2', entry_id: '2:Ignis Rex', name: 'Bob', avatar: 'Ignis Rex', event_elo: 1520,
        provisional: false, provisional_games: 8, champion: 'Ignis Rex' },
      { id: '1', entry_id: '1:Talamh Dreig', name: 'Alice', avatar: 'Talamh Dreig', event_elo: null,
        provisional: true, provisional_games: 3, champion: 'Talamh Dreig' },
    ],
    stats: { games: 20, players: 2, entries: 3, champions: 2 },
  })),
  getLimitedLeaderboard: vi.fn(() => Promise.resolve({ leaderboard: [] })),
  getPreconStandings: vi.fn(() => Promise.resolve({
    season: {
      season_id: 1, name: 'LM vs FM 1', starts_at: '2026-11-12T18:00:00',
      ends_at: '2099-12-10T18:00:00', last_day: '2099-12-10T18:00:00', is_open: true,
    },
    seasons: [],
    min_ranked_games: 5,
    standings: [
      { user_id: '1', name: 'Alice', rating: 1612, games: 9, wins: 7, losses: 2,
        lm_wins: 5, lm_losses: 1, fm_wins: 2, fm_losses: 1, ranked: true, rank: 1 },
      { user_id: '2', name: 'Bob', rating: 1530, games: 2, wins: 1, losses: 1,
        lm_wins: 0, lm_losses: 0, fm_wins: 1, fm_losses: 1, ranked: false, rank: null },
    ],
    stats: { players: 2, games: 11, lm_vs_fm: { lm_wins: 6, fm_wins: 3 } },
    recent: [],
  })),
  getEventLeaderboard: vi.fn(() => Promise.resolve({
    event: { event_name: 'Gothic Season 8', elo_mode: 'avatar' },
    leaderboard: [
      { id: '1', entry_id: '1:Pathfinder', name: 'Alice', avatar: 'Pathfinder', event_elo: 1700 },
      { id: '2', entry_id: '2:Sorcerer', name: 'Bob', avatar: 'Sorcerer', event_elo: 1650 },
      { id: '1', entry_id: '1:Seer', name: 'Alice', avatar: 'Seer', event_elo: 1600 },
      { id: '3', entry_id: '3:Pathfinder', name: 'Cara', avatar: 'Pathfinder', event_elo: 1550 },
    ],
  })),
}))

vi.mock('@/api/brackets', async (importOriginal) => ({
  ...(await importOriginal()),
  getUnderdogLeaderboard: vi.fn(() => Promise.resolve({
    success: true,
    event: { event_id: 9, event_name: 'Gothic Season 9' },
    min_games: 10,
    size: 2,
    left_out: ['Frostmage'],
    avatars: [
      { avatar: 'Duplicator', games: 214, avatar_score: 583, excluded: false, note: null,
        player: { user_id: '5', display_name: 'Hank', wins: 11, losses: 17, games: 28, avatar_score: 554, seed: 2 } },
      { avatar: 'Pathfinder', games: 50, avatar_score: 600, excluded: false, note: 'Nobody has 10 games', player: null },
      { avatar: 'Templar', games: 243, avatar_score: 869, excluded: false, note: null,
        player: { user_id: '6', display_name: 'Ira', wins: 17, losses: 10, games: 27, avatar_score: 772, seed: 1 } },
      { avatar: 'Frostmage', games: 99, avatar_score: 870, excluded: true, note: 'Left out', player: null },
      { avatar: 'Magician', games: 613, avatar_score: 879, excluded: false, note: 'Outside the 8', player: null },
    ],
  })),
}))

import Home, { bestEntryPerPlayer } from '../Home'
import { getEventLeaderboard } from '@/api/leaderboard'

const bodyRows = () => within(screen.getByRole('table')).getAllByRole('row').slice(1)

describe('bestEntryPerPlayer', () => {
  it('keeps each player once, on their first (best) entry', () => {
    const rows = [
      { player: { id: '1', avatar: 'Pathfinder' } },
      { player: { id: 3, avatar: 'Seer' } },
      { player: { id: '1', avatar: 'Avatar of Earth' } },
      { player: { id: '3', avatar: 'Witch' } },
    ]
    expect(bestEntryPerPlayer(rows).map(({ player }) => player.avatar)).toEqual(['Pathfinder', 'Seer'])
  })
})

describe('Home leaderboard Filtered toggle', () => {
  beforeEach(() => localStorage.clear())

  it('shows each player once on their best avatar, with ranks renumbered', async () => {
    renderWithRouter(<Home />)
    const button = await screen.findByRole('button', { name: 'Filtered' })
    // Ranks 1-3 sit on the podium, the table starts at #4
    const podiumNames = () => [1, 2, 3].map((n) => screen.getByTestId(`season-podium-${n}`).textContent)
    expect(podiumNames()).toEqual([
      expect.stringMatching(/1st.*Alice.*Pathfinder.*1700/),
      expect.stringMatching(/2nd.*Bob.*Sorcerer.*1650/),
      expect.stringMatching(/3rd.*Alice.*Seer.*1600/),
    ])
    expect(bodyRows().map((r) => r.textContent)).toEqual([expect.stringMatching(/^4.*Cara.*Pathfinder.*1550/)])

    fireEvent.click(button)
    expect(button).toHaveAttribute('aria-pressed', 'true')
    expect(podiumNames()).toEqual([
      expect.stringMatching(/Alice.*Pathfinder.*1700/),
      expect.stringMatching(/Bob.*Sorcerer.*1650/),
      expect.stringMatching(/3rd.*Cara.*Pathfinder.*1550/),
    ])
    expect(bodyRows()).toHaveLength(0)
    expect(localStorage.getItem('home_leaderboard_best_only')).toBe('1')
  })

  it('shows only ticket holders when Filtered is on, with an Everyone switch', async () => {
    getEventLeaderboard.mockResolvedValueOnce({
      event: { event_name: 'Gothic Season 9', elo_mode: 'avatar' },
      ticket_roster: true,
      leaderboard: [
        { id: '1', entry_id: '1:Pathfinder', name: 'Alice', avatar: 'Pathfinder', event_elo: 1700, is_ticket_holder: true },
        { id: '2', entry_id: '2:Sorcerer', name: 'Bob', avatar: 'Sorcerer', event_elo: 1650, is_ticket_holder: false },
        { id: '1', entry_id: '1:Seer', name: 'Alice', avatar: 'Seer', event_elo: 1600, is_ticket_holder: true },
        { id: '3', entry_id: '3:Pathfinder', name: 'Cara', avatar: 'Pathfinder', event_elo: 1550, is_ticket_holder: true },
        { id: '4', entry_id: '4:Witch', name: 'Dan', avatar: 'Witch', event_elo: 1500, is_ticket_holder: true },
      ],
    })
    renderWithRouter(<Home />)
    const podiumNames = () => [1, 2, 3].map((n) => screen.getByTestId(`season-podium-${n}`).textContent)
    fireEvent.click(await screen.findByRole('button', { name: 'Filtered' }))
    const tickets = screen.getByRole('button', { name: 'Ticket holders' })
    expect(tickets).toHaveAttribute('aria-pressed', 'true')
    expect(podiumNames()).toEqual([
      expect.stringMatching(/Alice.*Pathfinder.*1700/),
      expect.stringMatching(/Cara.*Pathfinder.*1550/),
      expect.stringMatching(/Dan.*Witch.*1500/),
    ])
    expect(screen.getByText(/ticket holders only/)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Everyone' }))
    expect(podiumNames()).toEqual([
      expect.stringMatching(/Alice.*Pathfinder.*1700/),
      expect.stringMatching(/Bob.*Sorcerer.*1650/),
      expect.stringMatching(/Cara.*Pathfinder.*1550/),
    ])
    expect(localStorage.getItem('home_leaderboard_filter_who')).toBe('everyone')

    // Turning Filtered off hides the switch
    fireEvent.click(screen.getByRole('button', { name: 'Filtered' }))
    expect(screen.queryByRole('button', { name: 'Ticket holders' })).not.toBeInTheDocument()
  })

  it('shows record bars and win % in the table and switches how many entries show', async () => {
    renderWithRouter(<Home />)
    await screen.findByTestId('season-podium')
    expect(screen.getByRole('columnheader', { name: 'Record' })).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Win %' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Top 50' })).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(screen.getByRole('button', { name: 'All' }))
    expect(screen.getByRole('button', { name: 'All' })).toHaveAttribute('aria-pressed', 'true')
    expect(bodyRows()).toHaveLength(1)
  })
})

describe('Home LM / FM tab (turned off)', () => {
  beforeEach(() => localStorage.clear())

  it('has no Lifetime tab (it lives on the Rating Leaderboards page), even when it was the saved pick', async () => {
    localStorage.setItem('home_elo_source_preference', 'lifetime')
    try {
      renderWithRouter(<Home />)
      expect(await screen.findByRole('button', { name: 'Online' })).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'Lifetime' })).not.toBeInTheDocument()
    } finally {
      localStorage.removeItem('home_elo_source_preference')
    }
  })

  it('has no LM / FM button', async () => {
    renderWithRouter(<Home />)
    expect(await screen.findByRole('button', { name: 'Online' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Limited' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'LM / FM' })).not.toBeInTheDocument()
  })

  it('opens the Online board for an old saved LM / FM choice or ?ladder=precon link', async () => {
    localStorage.setItem('home_elo_source_preference', 'precon')
    window.history.pushState({}, '', '/?ladder=precon')
    try {
      renderWithRouter(<Home />)
      expect(await screen.findByRole('button', { name: 'Online' })).toHaveClass('bg-brand-blue')
      expect(screen.queryByRole('button', { name: 'LM / FM' })).not.toBeInTheDocument()
    } finally {
      window.history.pushState({}, '', '/')
    }
  })
})

describe('Home Underdog tab', () => {
  beforeEach(() => localStorage.clear())

  it('lists the weakest avatars and who each sends, weakest first', async () => {
    renderWithRouter(<Home />)
    fireEvent.click(await screen.findByRole('button', { name: 'Underdog' }))
    expect(await screen.findByRole('heading', { level: 2, name: 'Underdog Leaderboard' })).toBeInTheDocument()
    const rows = bodyRows()
    expect(rows.map((r) => r.textContent)).toEqual([
      expect.stringMatching(/^1Duplicator214 games583Hank11-17 · score 554/),
      expect.stringMatching(/^2Templar243 games869Ira17-10 · score 772/),
    ])
    expect(screen.getByText(/Pathfinder \(nobody with 10 games/)).toBeInTheDocument()
    expect(screen.getByText('Magician (879)')).toBeInTheDocument()
    expect(screen.getByText('Frostmage')).toBeInTheDocument()
    expect(localStorage.getItem('home_elo_source_preference')).toBe('underdog')
  })
})

describe('Home Dragonlord tab', () => {
  beforeEach(() => localStorage.clear())

  it('uses the main board layout: player name, then the champion dragon', async () => {
    renderWithRouter(<Home />)
    fireEvent.click(await screen.findByRole('button', { name: 'Dragonlord' }))
    expect(await screen.findByRole('heading', { level: 2, name: 'Dragonlord Ladder' })).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Dragon' })).toBeInTheDocument()
    const rows = bodyRows()
    expect(rows[0]).toHaveTextContent('Alice')
    expect(within(rows[0]).getByTestId('champion-cell')).toHaveTextContent('Ignis Rex#1 of 2 Ignis Rex players')
    expect(rows[0]).toHaveTextContent('1588')
    expect(within(rows[0]).getByTestId('champion-card-image')).toHaveAttribute('src', '/card-images/bet-ignis_rex-b-s.webp')
    expect(within(rows[0]).getByTestId('champion-cell')).toHaveAttribute('href', '/card/Ignis%20Rex')
    expect(within(rows[2]).getByTestId('champion-cell')).toHaveTextContent('Talamh Dreig')
    expect(rows[2]).toHaveTextContent('Provisional (3/8)')
    expect(screen.getByText('Champion Entries')).toBeInTheDocument()
    expect(localStorage.getItem('home_elo_source_preference')).toBe('dragonlord')
  })
})
