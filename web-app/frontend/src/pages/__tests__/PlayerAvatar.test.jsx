import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Routes, Route } from 'react-router-dom'
import { renderWithRouter } from '@/test/test-utils'
import PlayerAvatar from '../PlayerAvatar'

vi.mock('@/api/client', () => ({
  get: vi.fn(() => Promise.resolve({
    events: [
      { event_id: 8, event_name: 'Season 8', is_active: true },
      { event_id: 7, event_name: 'Season 7', is_active: false },
    ],
  })),
}))

const profileData = (overrides = {}) => ({
  name: 'Hicham',
  is_owner: false,
  is_admin: false,
  avatar_url: null,
  profile_visibility: {},
  avatar_performance: [
    { name: 'Pathfinder', wins: 5, losses: 2, win_rate: 71, form: ['W', 'L', 'W'], last_played: '2026-11-30 10:00:00' },
    { name: 'Sparkmage', wins: 1, losses: 1, win_rate: 50 },
  ],
  avatar_event_elo: { elo_mode: 'player', entries: [] },
  matches: [
    {
      match_id: 11, result: 'Win', opponent: 'Zed', opponent_id: '9', player_avatar: 'Pathfinder',
      opponent_avatar: 'Sorcerer', date: '2026-11-30 10:00:00', match_type: 'ranked', elo_change: 12,
    },
  ],
  pagination: { current_page: 1, total_pages: 1, total_matches: 1, has_previous: false, has_next: false },
  match_filters: {
    options: { opponents: [{ id: '9', name: 'Zed', games: 1 }], avatars: ['Pathfinder'], opponent_avatars: ['Sorcerer'] },
    active: { avatar: 'Pathfinder' },
    ranked: { wins: 1, losses: 0 },
    casual: { wins: 0, losses: 0 },
  },
  external_matches: [],
  ...overrides,
})

vi.mock('@/api/players', async (importOriginal) => ({
  ...(await importOriginal()),
  getPlayerAvatarStats: vi.fn((id, name, { event } = {}) => Promise.resolve({
    player_name: 'Hicham',
    avatar: name,
    wins: event === '7' ? 1 : 5,
    losses: 2,
    total: event === '7' ? 3 : 7,
    win_rate: 50,
    matchups: [],
    matches: [],
  })),
  getPlayer: vi.fn(() => Promise.resolve(profileData())),
  getShowcase: vi.fn(() => Promise.resolve({})),
}))

vi.mock('@/api/cards', async (importOriginal) => ({
  ...(await importOriginal()),
  getAvatarImageFiles: vi.fn(() => Promise.resolve(['pathfinder.png'])),
  getAvatars: vi.fn(() => Promise.resolve([{ name: 'Pathfinder', win_rate: 48 }])),
}))

vi.mock('@/api/leaderboard', async (importOriginal) => ({
  ...(await importOriginal()),
  getPreconPlayer: vi.fn(() => Promise.reject(new Error('none'))),
}))

import { getPlayer, getPlayerAvatarStats } from '@/api/players'

function renderAt(path) {
  return renderWithRouter(
    <Routes>
      <Route path="/player/:playerId/avatar/:avatarName" element={<PlayerAvatar />} />
      <Route path="/player/:playerId" element={<p>Profile page</p>} />
    </Routes>,
    { route: path },
  )
}

beforeEach(() => vi.clearAllMocks())

describe('PlayerAvatar period picker', () => {
  it('opens on the period in the link and lists past events only', async () => {
    renderAt('/player/1/avatar/Pathfinder?event=current')
    const picker = await screen.findByLabelText('Period')
    expect(picker).toHaveValue('current')
    expect(getPlayerAvatarStats).toHaveBeenLastCalledWith('1', 'Pathfinder', { event: 'current' })
    expect(await screen.findByRole('option', { name: 'Season 7' })).toBeInTheDocument()
    expect(screen.queryByRole('option', { name: 'Season 8' })).not.toBeInTheDocument()
  })

  it('reloads the stats and the match history for the chosen event', async () => {
    renderAt('/player/1/avatar/Pathfinder?tab=overview')
    const picker = await screen.findByLabelText('Period')
    expect(picker).toHaveValue('lifetime')
    await screen.findByRole('option', { name: 'Season 7' })
    await userEvent.selectOptions(picker, '7')
    expect(getPlayerAvatarStats).toHaveBeenLastCalledWith('1', 'Pathfinder', { event: '7' })
    await waitFor(() => expect(getPlayer).toHaveBeenLastCalledWith('1', expect.objectContaining({ event: '7' })))
    const total = (await screen.findByText('Total Games')).parentElement
    await waitFor(() => expect(total).toHaveTextContent('3'))
  })
})

describe('PlayerAvatar lifetime avatar rating', () => {
  const base = { player_name: 'Hicham', avatar: 'Pathfinder', wins: 5, losses: 2, total: 7, win_rate: 71, matchups: [], matches: [] }

  it('shows the rating and its rank on this avatar', async () => {
    getPlayerAvatarStats.mockResolvedValueOnce({
      ...base,
      lifetime_avatar_elo: { avatar: 'Pathfinder', elo: 1612, games: 14, rank: 3, provisional: false, provisional_games: 14 },
    })
    renderAt('/player/1/avatar/Pathfinder?tab=overview')
    const card = (await screen.findByText('Lifetime avatar rating', { selector: '.text-xs' })).parentElement
    expect(card).toHaveTextContent('1612 · #3')
    // The hero card shows it too
    expect(screen.getByText('Lifetime avatar rating · #3')).toBeInTheDocument()
  })

  it('shows Provisional (n/8) until the entry settles', async () => {
    getPlayerAvatarStats.mockResolvedValueOnce({
      ...base,
      lifetime_avatar_elo: { avatar: 'Pathfinder', elo: null, games: 4, rank: null, provisional: true, provisional_games: 4 },
    })
    renderAt('/player/1/avatar/Pathfinder?tab=overview')
    expect((await screen.findAllByText('Provisional (4/8)')).length).toBeGreaterThan(0)
  })

  it('has no lifetime card before Season 9', async () => {
    getPlayerAvatarStats.mockResolvedValueOnce({ ...base, lifetime_avatar_elo: null })
    renderAt('/player/1/avatar/Pathfinder?tab=overview')
    await screen.findByText('Total Games')
    expect(screen.queryByText(/Lifetime avatar rating/)).not.toBeInTheDocument()
  })
})

describe('PlayerAvatar profile design', () => {
  it('shows the player and the avatar art in the hero card', async () => {
    renderAt('/player/1/avatar/Pathfinder')
    const hero = await screen.findByRole('region', { name: 'Player avatar' })
    expect(within(hero).getByRole('heading', { name: 'Pathfinder' })).toBeInTheDocument()
    expect(await within(hero).findByText('Hicham', { selector: 'a' })).toBeInTheDocument()
    await waitFor(() => expect(screen.getByTestId('avatar-hero-art').style.backgroundImage).toContain('pathfinder.png'))
  })

  it('switches to another avatar the player has played', async () => {
    renderAt('/player/1/avatar/Pathfinder')
    const picker = await screen.findByLabelText('Avatar')
    await userEvent.selectOptions(picker, 'Sparkmage')
    await waitFor(() => expect(getPlayerAvatarStats).toHaveBeenLastCalledWith('1', 'Sparkmage', { event: 'lifetime' }))
  })

  it('compares the win rate with everyone on the Overview tab', async () => {
    renderAt('/player/1/avatar/Pathfinder?tab=overview')
    expect(await screen.findByText('Everyone on Pathfinder')).toBeInTheDocument()
  })
})

describe('PlayerAvatar match history', () => {
  it('uses the profile match history, always filtered to this avatar', async () => {
    renderAt('/player/1/avatar/Pathfinder')
    expect(await screen.findByText('Match History on Pathfinder')).toBeInTheDocument()
    expect(getPlayer).toHaveBeenCalledWith('1', expect.objectContaining({ filters: { avatar: 'Pathfinder' } }))
    // The profile's filters, minus the avatar one (it is locked to this page)
    expect(screen.getByLabelText('Opponent')).toBeInTheDocument()
    expect(screen.getByLabelText('Play/Draw')).toBeInTheDocument()
    const filterBox = screen.getByLabelText('Opponent').closest('div.grid')
    expect(within(filterBox).queryByText('Avatar')).not.toBeInTheDocument()
    expect(screen.queryByText('Clear filters')).not.toBeInTheDocument()
  })

  it('keeps the avatar when another filter is picked and cleared', async () => {
    renderAt('/player/1/avatar/Pathfinder')
    const result = await screen.findByLabelText('Result')
    await userEvent.selectOptions(result, 'loss')
    await waitFor(() => expect(getPlayer).toHaveBeenLastCalledWith('1', expect.objectContaining({
      filters: { avatar: 'Pathfinder', result: 'loss' },
    })))
    await userEvent.click(await screen.findByText('Clear filters'))
    await waitFor(() => expect(getPlayer).toHaveBeenLastCalledWith('1', expect.objectContaining({
      filters: { avatar: 'Pathfinder' },
    })))
  })
})
