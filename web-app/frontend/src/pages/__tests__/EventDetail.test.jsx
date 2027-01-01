import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithRouter } from '@/test/test-utils'
import EventDetail, { compareCardStats } from '../EventDetail'

vi.mock('@/api/client', () => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
  del: vi.fn(),
}))

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual('react-router-dom')
  return { ...actual, useParams: () => ({ folder: 'Test Event' }) }
})

import { get } from '@/api/client'

const EVENT = {
  event_name: 'Test Event',
  event_folder: 'Test Event',
  description: '',
  top8_decks: [
    { player: 'paladin_of_io', avatar: 'Druid', deck_name: 'Seeing Red', deck_id: 'deck-1', elements: ['Fire'] },
    { player: 'nohistory', avatar: 'Battlemage', deck_name: 'Other', deck_id: 'deck-9', elements: [] },
  ],
  all_decks: [],
  card_data: [],
  top8_card_data: [],
  element_stats: null,
  element_stats_by_group: null,
  is_admin: false,
}

const HISTORY = {
  available: true,
  event_url: 'https://sorcerytcg.com/events/abc123',
  fetched_at: '2026-09-12T18:00:00',
  by_username: { paladin_of_io: 'deck-1' },
  avatar_stats: [
    { name: 'Geomancer', wins: 5, losses: 1, draws: 0, players: 1, matches: 6, win_rate: 83.3 },
    { name: 'Druid', wins: 20, losses: 10, draws: 0, players: 6, matches: 30, win_rate: 66.7 },
    { name: 'Battlemage', wins: 10, losses: 20, draws: 1, players: 5, matches: 31, win_rate: 32.3 },
  ],
  by_deck_id: {
    'deck-1': {
      display_name: 'Christian V',
      deck_id: 'deck-1',
      avatar: 'Druid',
      profile_image: '',
      elements: ['Fire'],
      wins: 2,
      losses: 0,
      draws: 0,
      matches: [
        {
          round: 2,
          phase: 'SingleElimination',
          result: 'Win',
          is_bye: false,
          opponent: {
            display_name: 'Gideon M',
            deck_id: 'deck-2',
            avatar: 'Battlemage',
            elements: ['Water', 'Air'],
            profile_image: '',
          },
        },
        { round: 1, phase: 'Swiss', result: 'Win', is_bye: true, opponent: null },
      ],
    },
  },
}

function mockApi({ history = HISTORY, profiles = [] } = {}) {
  get.mockImplementation((url) => {
    if (url.includes('/paper-finishes/event/')) return Promise.resolve({ entries: profiles })
    if (url.includes('/match-history')) return Promise.resolve(history)
    if (url.includes('/avatars/image-files')) return Promise.resolve([])
    if (url.includes('/api/events/')) return Promise.resolve(EVENT)
    return Promise.resolve({})
  })
}

// Desktop by default; the phone layout has its own tests below.
const setViewport = (wide) => {
  window.matchMedia = vi.fn().mockImplementation((query) => ({
    matches: query.includes('min-width: 768px') ? wide : false,
    media: query,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }))
}

beforeEach(() => {
  vi.clearAllMocks()
  sessionStorage.clear()
  setViewport(true)
})

afterEach(() => {
  delete window.matchMedia
})

describe('EventDetail match history', () => {
  it('expands a player row into their rounds, newest first', async () => {
    mockApi()
    renderWithRouter(<EventDetail />)

    const toggle = await screen.findByRole('button', { name: /paladin_of_io/ })
    expect(screen.queryByText('Round 2')).not.toBeInTheDocument()

    await userEvent.click(toggle)

    const rounds = screen.getAllByText(/^Round \d+$/).map((el) => el.textContent)
    expect(rounds).toEqual(['Round 2', 'Round 1'])
    expect(screen.getByText('Opponent: Gideon M')).toBeInTheDocument()
    expect(screen.getByText('Top Cut')).toBeInTheDocument()
    expect(screen.getByText('Bye')).toBeInTheDocument()
  })

  it('shows element icons for the deck and for each opponent', async () => {
    mockApi()
    renderWithRouter(<EventDetail />)

    await userEvent.click(await screen.findByRole('button', { name: /paladin_of_io/ }))

    // One for the deck row, one for the opponent's deck
    expect(screen.getAllByAltText('Fire')).toHaveLength(1)
    expect(screen.getByAltText('Water')).toBeInTheDocument()
    expect(screen.getByAltText('Air')).toBeInTheDocument()
  })

  it('links each opponent to their deck rec page', async () => {
    mockApi()
    renderWithRouter(<EventDetail />)

    await userEvent.click(await screen.findByRole('button', { name: /paladin_of_io/ }))

    const links = screen.getAllByRole('link', { name: 'Deck List' })
    expect(links.some((a) => a.getAttribute('href') === '/deck-rec/deck-2')).toBe(true)
  })

  it('shows the record beside players we have pairings for', async () => {
    mockApi()
    renderWithRouter(<EventDetail />)

    expect(await screen.findByText(/2-0 · 2 rounds/)).toBeInTheDocument()
  })

  it('leaves players without pairings as plain rows', async () => {
    mockApi()
    renderWithRouter(<EventDetail />)

    await screen.findByRole('button', { name: /paladin_of_io/ })
    expect(screen.queryByRole('button', { name: /nohistory/ })).not.toBeInTheDocument()
    expect(screen.getByText('nohistory')).toBeInTheDocument()
  })

  it('renders the deck tables unchanged when no history was imported', async () => {
    mockApi({ history: { available: false, by_deck_id: {}, by_username: {}, avatar_stats: [] } })
    renderWithRouter(<EventDetail />)

    expect(await screen.findByText('paladin_of_io')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /paladin_of_io/ })).not.toBeInTheDocument()
  })
})

describe('EventDetail avatar win rates', () => {
  it('ranks avatars by match win percentage', async () => {
    mockApi()
    renderWithRouter(<EventDetail />)

    expect(await screen.findByText('Avatar Match Win %')).toBeInTheDocument()
    expect(screen.getByText('66.7%')).toBeInTheDocument()
    expect(screen.getByText('20-10 in 30 matches')).toBeInTheDocument()
    expect(screen.getByText('6 players')).toBeInTheDocument()
  })

  it('keeps a single pilot out of the ranking until asked', async () => {
    mockApi()
    renderWithRouter(<EventDetail />)

    await screen.findByText('Avatar Match Win %')
    expect(screen.queryByText('Geomancer')).not.toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: /Show 1 more/ }))
    expect(screen.getByText('Geomancer')).toBeInTheDocument()
  })

  it('reorders when a different sort is picked', async () => {
    mockApi()
    renderWithRouter(<EventDetail />)

    await screen.findByText('Avatar Match Win %')
    const order = () =>
      screen.getAllByRole('link', { name: /MW%/ })
        .map((a) => a.getAttribute('href').replace('/avatar/', ''))

    // Battlemage played one more match than Druid but wins far less
    expect(order()).toEqual(['Druid', 'Battlemage'])

    await userEvent.selectOptions(screen.getByLabelText('Sort by:'), 'matches')
    expect(order()).toEqual(['Battlemage', 'Druid'])

    await userEvent.selectOptions(screen.getByLabelText('Sort by:'), 'wins')
    expect(order()).toEqual(['Druid', 'Battlemage'])
  })

  it('keeps the same avatars in the grid whichever sort is used', async () => {
    mockApi()
    renderWithRouter(<EventDetail />)

    await screen.findByText('Avatar Match Win %')
    await userEvent.selectOptions(screen.getByLabelText('Sort by:'), 'matches')

    // The single-pilot avatar stays behind the toggle regardless of sort
    expect(screen.queryByText('Geomancer')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Show 1 more/ })).toBeInTheDocument()
  })

  it('links each avatar to its own page', async () => {
    mockApi()
    renderWithRouter(<EventDetail />)

    const link = await screen.findByRole('link', { name: /Druid/ })
    expect(link.getAttribute('href')).toBe('/avatar/Druid')
  })

  it('is left out entirely when there is no match history', async () => {
    mockApi({ history: { available: false, by_deck_id: {}, by_username: {}, avatar_stats: [] } })
    renderWithRouter(<EventDetail />)

    await screen.findByText('paladin_of_io')
    expect(screen.queryByText('Avatar Match Win %')).not.toBeInTheDocument()
  })
})

describe('EventDetail deck list layout', () => {
  it('stacks each deck as a card on phones', async () => {
    setViewport(false)
    mockApi()
    renderWithRouter(<EventDetail />)

    await userEvent.click(await screen.findByRole('button', { name: /Top 8 decks, rounds and players/ }))
    expect(screen.getByText('Seeing Red')).toBeInTheDocument()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
    const links = screen.getAllByRole('link', { name: 'Deck List' })
    expect(links.map((a) => a.getAttribute('href'))).toEqual(['/deck-rec/deck-1', '/deck-rec/deck-9'])
  })

  it('links the Top 8 player to their Summit profile on phones', async () => {
    setViewport(false)
    mockApi({ profiles: [{ deck_id: 'deck-1', place: 1, status: 'matched', player: { user_id: '42', name: 'Christian V' } }] })
    renderWithRouter(<EventDetail />)
    await userEvent.click(await screen.findByRole('button', { name: /Top 8 decks, rounds and players/ }))

    const link = await screen.findByRole('link', { name: /Christian V/ })
    expect(link.getAttribute('href')).toBe('/player/42')
  })

  it('keeps the table on wider screens', async () => {
    setViewport(true)
    mockApi()
    renderWithRouter(<EventDetail />)

    expect(await screen.findByRole('table')).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Player' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /paladin_of_io/ }))
    expect(screen.getByText('Opponent: Gideon M')).toBeInTheDocument()
  })
})

describe('EventDetail Curiosa event link', () => {
  it('links the event on Curiosa when its page was saved', async () => {
    mockApi()
    renderWithRouter(<EventDetail />)

    const link = await screen.findByRole('link', { name: 'Event on Curiosa ↗' })
    expect(link).toHaveAttribute('href', 'https://sorcerytcg.com/events/abc123')
    expect(link).toHaveAttribute('target', '_blank')
  })

  it('shows no link without a saved sorcerytcg.com event page', async () => {
    mockApi({ history: { ...HISTORY, event_url: 'https://example.com/events/abc' } })
    renderWithRouter(<EventDetail />)

    await screen.findByRole('button', { name: /paladin_of_io/ })
    expect(screen.queryByRole('link', { name: 'Event on Curiosa ↗' })).toBeNull()
  })
})

describe('EventDetail phone layout', () => {
  const PHONE_EVENT = {
    ...EVENT,
    all_decks: [
      { player: 'paladin_of_io', avatar: 'Druid', deck_name: 'Seeing Red', deck_id: 'deck-1', elements: ['Fire'] },
      { player: 'other', avatar: 'Sorcerer', deck_name: 'Blue', deck_id: 'deck-3', elements: ['Water'] },
    ],
    card_data: [
      { name: 'Toolbox', type: 'Artifact', element: 'None', rarity: 'Exceptional', total: 10, deck_percent: '84' },
      { name: 'Vile Imp', type: 'Minion', element: 'Fire', rarity: 'Ordinary', total: 4, deck_percent: '33' },
    ],
    element_stats: { total_decks: 2, dominant_element: [{ name: 'Water', percent: 20, count: 1 }, { name: 'Fire', percent: 34.5, count: 1 }], element_presence: [] },
  }

  const mockPhoneApi = () => {
    get.mockImplementation((url) => {
      if (url.includes('/paper-finishes/event/')) return Promise.resolve({ entries: [] })
      if (url.includes('/match-history')) return Promise.resolve(HISTORY)
      if (url.includes('/avatars/image-files')) return Promise.resolve([])
      if (url.includes('/api/events/')) return Promise.resolve(PHONE_EVENT)
      return Promise.resolve({})
    })
  }

  beforeEach(() => setViewport(false))

  it('shows the Top 8 as a grid of tiles that open each deck', async () => {
    mockPhoneApi()
    renderWithRouter(<EventDetail />)

    const grid = await screen.findByTestId('top8-grid')
    const links = [...grid.querySelectorAll('a')]
    expect(links.map((a) => a.getAttribute('href'))).toEqual(['/deck-rec/deck-1', '/deck-rec/deck-9'])
    expect(grid).toHaveTextContent('#1')
    expect(grid).toHaveTextContent('Druid')
    expect(grid).toHaveTextContent('2-0')
  })

  it('shows each Avatar\'s art behind its tile', async () => {
    mockPhoneApi()
    get.mockImplementation((url) => {
      if (url.includes('/avatars/image-files')) return Promise.resolve(['Druid.png'])
      if (url.includes('/paper-finishes/event/')) return Promise.resolve({ entries: [] })
      if (url.includes('/match-history')) return Promise.resolve(HISTORY)
      if (url.includes('/api/events/')) return Promise.resolve(PHONE_EVENT)
      return Promise.resolve({})
    })
    renderWithRouter(<EventDetail />)

    const grid = await screen.findByTestId('top8-grid')
    await waitFor(() => expect(grid.querySelectorAll('[data-testid="top8-tile-art"]').length).toBe(1))
    expect(grid.querySelector('[data-testid="top8-tile-art"]').style.backgroundImage).toContain('Druid.png')
  })

  it('folds the other sections under a one-line summary', async () => {
    mockPhoneApi()
    renderWithRouter(<EventDetail />)

    const decks = await screen.findByRole('button', { name: /All 2 decks/ })
    expect(decks).toHaveAttribute('aria-expanded', 'false')
    expect(screen.getByRole('button', { name: /Avatar win rates/ })).toHaveTextContent('3 Avatars · best: Druid 67%')
    expect(screen.getByRole('button', { name: /Fire leads/ })).toHaveTextContent('Elements')
    expect(screen.getByRole('button', { name: /Card usage/ })).toHaveTextContent('2 cards · Toolbox in 84% of decks')
    expect(screen.queryByText('Search player or deck')).toBeNull()
    expect(screen.queryByText('Card Usage Statistics')).toBeNull()
  })

  it('opens a section when its summary is tapped and remembers it for the visit', async () => {
    mockPhoneApi()
    const { unmount } = renderWithRouter(<EventDetail />)

    await userEvent.click(await screen.findByRole('button', { name: /Avatar win rates/ }))
    expect(document.querySelector('a[href="/avatar/Druid"]')).not.toBeNull()
    expect(screen.getByRole('button', { name: /Avatar win rates/ })).toHaveAttribute('aria-expanded', 'true')

    unmount()
    renderWithRouter(<EventDetail />)
    expect(await screen.findByRole('button', { name: /Avatar win rates/ })).toHaveAttribute('aria-expanded', 'true')
  })

  it('jumps to a section from the pill row, opening it', async () => {
    window.scrollTo = vi.fn()
    mockPhoneApi()
    renderWithRouter(<EventDetail />)

    const pills = await screen.findByRole('navigation', { name: 'Event sections' })
    expect([...pills.querySelectorAll('button')].map((b) => b.textContent)).toEqual(['Top 8', 'Decks', 'Avatars', 'Elements', 'Cards'])
    await userEvent.click(screen.getByRole('button', { name: 'Cards' }))
    expect(screen.getByRole('button', { name: /Card usage/ })).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByRole('button', { name: 'Cards' })).toHaveAttribute('aria-current', 'true')
  })

  it('keeps every section open on desktop', async () => {
    setViewport(true)
    mockPhoneApi()
    renderWithRouter(<EventDetail />)

    expect(await screen.findByText('Card Usage Statistics')).toBeInTheDocument()
    expect(screen.queryByTestId('top8-grid')).toBeNull()
    expect(screen.queryByRole('button', { name: /Card usage/ })).toBeNull()
    expect(screen.queryByRole('navigation', { name: 'Event sections' })).toBeNull()
  })
})

describe('Card Usage Statistics sorting', () => {
  const cards = [
    { name: 'Wild Fanatic', type: 'Minion', count: '30', avg_played: '3', deck_percent: '9', top8_deck_percent: '25', conversion_rate: '12' },
    { name: 'Toolbox', type: 'Artifact', count: '100', avg_played: '1', deck_percent: '84', top8_deck_percent: '88', conversion_rate: '2' },
    { name: 'Lone Spell', type: 'Magic', count: '5', avg_played: '2', deck_percent: '10', top8_deck_percent: '0', conversion_rate: null },
  ]
  const order = (col, dir) => [...cards].sort((a, b) => compareCardStats(a, b, col, dir)).map((c) => c.name)

  it('sorts All % by number, so 84% ranks above 9%', () => {
    expect(order('deck_percent', 'desc')).toEqual(['Toolbox', 'Lone Spell', 'Wild Fanatic'])
    expect(order('deck_percent', 'asc')).toEqual(['Wild Fanatic', 'Lone Spell', 'Toolbox'])
  })

  it('sorts the other number columns by number too', () => {
    expect(order('count', 'desc')).toEqual(['Toolbox', 'Wild Fanatic', 'Lone Spell'])
    expect(order('avg_played', 'desc')).toEqual(['Wild Fanatic', 'Lone Spell', 'Toolbox'])
    expect(order('top8_deck_percent', 'desc')).toEqual(['Toolbox', 'Wild Fanatic', 'Lone Spell'])
    expect(order('conversion_rate', 'desc')).toEqual(['Wild Fanatic', 'Toolbox', 'Lone Spell'])
    expect(order('diff', 'desc')).toEqual(['Wild Fanatic', 'Toolbox', 'Lone Spell'])
  })

  it('still sorts words alphabetically', () => {
    expect(order('name', 'asc')).toEqual(['Lone Spell', 'Toolbox', 'Wild Fanatic'])
    expect(order('type', 'asc')).toEqual(['Toolbox', 'Lone Spell', 'Wild Fanatic'])
  })
})
