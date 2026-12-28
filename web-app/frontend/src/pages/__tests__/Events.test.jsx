import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithRouter } from '@/test/test-utils'
import Events from '../Events'

vi.mock('@/api/client', () => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
  del: vi.fn(),
}))

import { get } from '@/api/client'

const EVENTS = [
  { folder: 'gencon-2026', name: 'GenCon 2026', event_date: '2026-05-20', event_date_display: 'May 20, 2026', winner_username: 'alice', winner_avatar: 'Druid', player_count: 64, rating: 3 },
  { folder: 'scg-portland-2026', name: 'SCG Portland 2026', event_date: '2026-05-10', event_date_display: 'May 10, 2026', winner_username: 'bob', winner_avatar: 'Elementalist', player_count: 32, rating: 2 },
]

function mockApi() {
  get.mockImplementation((url) => {
    if (url === '/api/top-8-events') return Promise.resolve({ events: EVENTS, is_admin: false, featured_event: null })
    if (url === '/api/avatar-image-files') return Promise.resolve([])
    if (url.startsWith('/api/events/')) return Promise.resolve({ top8_decks: [], all_decks: [], element_stats: null })
    return Promise.resolve({})
  })
}

/** Make `window.matchMedia` report a phone or a desktop viewport. */
function setViewport({ desktop }) {
  window.matchMedia = vi.fn().mockImplementation((query) => ({
    matches: query.includes('min-width: 1024px') ? desktop : false,
    media: query,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    addListener: vi.fn(),
    removeListener: vi.fn(),
  }))
}

const rowFor = (name) => screen.getByRole('button', { name: new RegExp(name) })

describe('Events page — mobile accordion', () => {
  let scrollSpy
  beforeEach(() => {
    mockApi()
    setViewport({ desktop: false })
    scrollSpy = vi.fn()
    Element.prototype.scrollIntoView = scrollSpy
    vi.stubGlobal('requestAnimationFrame', (cb) => { cb(); return 1 })
    vi.stubGlobal('cancelAnimationFrame', () => {})
  })
  afterEach(() => vi.unstubAllGlobals())

  it('shows the preview tile inside the open accordion, right under the tapped row', async () => {
    renderWithRouter(<Events />)
    await screen.findByText('SCG Portland 2026')

    await userEvent.click(rowFor('SCG Portland 2026'))

    const row = rowFor('SCG Portland 2026')
    expect(row).toHaveAttribute('aria-expanded', 'true')
    const panel = document.getElementById(row.getAttribute('aria-controls'))
    expect(panel).not.toBeNull()
    expect(panel).toHaveAttribute('role', 'region')
    expect(panel).toHaveAttribute('aria-labelledby', row.id)
    // The panel sits immediately after its row in the DOM.
    expect(row.nextElementSibling).toBe(panel)
    // The hero tile (heading + View Decks) is the first thing in the panel.
    expect(within(panel).getByRole('heading', { level: 2, name: 'SCG Portland 2026' })).toBeInTheDocument()
    expect(within(panel).getByRole('link', { name: /View Decks/ })).toHaveAttribute('href', '/top-8/scg-portland-2026')
    expect(within(panel).getByText(/Winner:/)).toHaveTextContent('bob')
    // Only one accordion open at a time.
    expect(rowFor('GenCon 2026')).toHaveAttribute('aria-expanded', 'false')
  })

  it('keeps the tapped row in view and announces the selection', async () => {
    renderWithRouter(<Events />)
    await screen.findByText('SCG Portland 2026')
    const live = document.querySelector('[aria-live="polite"]')
    expect(live).toHaveTextContent('')

    await userEvent.click(rowFor('SCG Portland 2026'))

    await waitFor(() => expect(scrollSpy).toHaveBeenCalledWith(expect.objectContaining({ block: 'start' })))
    expect(live).toHaveTextContent('Showing SCG Portland 2026')
    expect(rowFor('SCG Portland 2026')).toHaveAttribute('aria-current', 'true')
  })

  it('uses an instant scroll when the user prefers reduced motion', async () => {
    window.matchMedia = vi.fn().mockImplementation((query) => ({
      matches: query.includes('reduced-motion'),
      media: query, addEventListener: vi.fn(), removeEventListener: vi.fn(),
    }))
    renderWithRouter(<Events />)
    await screen.findByText('SCG Portland 2026')
    await userEvent.click(rowFor('SCG Portland 2026'))
    await waitFor(() => expect(scrollSpy).toHaveBeenCalledWith(expect.objectContaining({ behavior: 'auto' })))
  })
})

describe('Events page — desktop', () => {
  beforeEach(() => {
    mockApi()
    setViewport({ desktop: true })
    Element.prototype.scrollIntoView = vi.fn()
  })

  it('does not expose accordion semantics and does not scroll', async () => {
    renderWithRouter(<Events />)
    await screen.findByText('SCG Portland 2026')
    await userEvent.click(rowFor('SCG Portland 2026'))
    const row = rowFor('SCG Portland 2026')
    expect(row).not.toHaveAttribute('aria-expanded')
    expect(row).toHaveAttribute('aria-current', 'true')
    expect(Element.prototype.scrollIntoView).not.toHaveBeenCalled()
    // Preview is in the left panel: exactly one h2 for the selected event.
    expect(screen.getAllByRole('heading', { level: 2, name: 'SCG Portland 2026' })).toHaveLength(1)
  })
})

describe('Events page — compact Year control', () => {
  beforeEach(() => {
    mockApi()
    setViewport({ desktop: true })
    Element.prototype.scrollIntoView = vi.fn()
  })

  it('keeps year filtering functional with the short default label', async () => {
    renderWithRouter(<Events />)
    await screen.findByText('SCG Portland 2026')
    const year = screen.getByLabelText('Year')
    expect(within(year).getByRole('option', { name: 'All' })).toHaveValue('')
    expect(year.parentElement).toHaveClass('w-[66px]')

    await userEvent.selectOptions(year, '2025')
    expect(screen.getByText('No events match your filters.')).toBeInTheDocument()
    await userEvent.selectOptions(year, '2026')
    expect(screen.getByText('2 events')).toBeInTheDocument()
  })
})

describe('Events page — event type tags', () => {
  const TAGGED = [
    { ...EVENTS[0], tag: 'Grand Contest' },
    { ...EVENTS[1], tag: 'Cornerstone' },
    { folder: 'local-night', name: 'Local Night', event_date: '2026-04-01', player_count: 12, rating: 1, tag: null },
  ]

  beforeEach(() => {
    setViewport({ desktop: true })
    get.mockImplementation((url) => {
      if (url === '/api/top-8-events') return Promise.resolve({ events: TAGGED, is_admin: false, featured_event: null, event_tags: ['Grand Contest', 'Cornerstone', 'Local'] })
      if (url === '/api/avatar-image-files') return Promise.resolve([])
      if (url.startsWith('/api/events/')) return Promise.resolve({ top8_decks: [], all_decks: [], element_stats: null })
      return Promise.resolve({})
    })
  })

  it('shows tag badges and filters the list by type', async () => {
    renderWithRouter(<Events />)
    // Older months start folded: open April to see Local Night.
    await userEvent.click(await screen.findByRole('button', { name: /^April \d+$/ }))
    await screen.findByText('Local Night')
    expect(within(rowFor('SCG Portland 2026')).getByText('Cornerstone')).toBeInTheDocument()

    const select = screen.getByLabelText('Type')
    // Untagged is admin-only
    expect(within(select).queryByRole('option', { name: 'Untagged' })).toBeNull()

    await userEvent.selectOptions(select, 'Cornerstone')
    expect(screen.queryByRole('button', { name: /Local Night/ })).toBeNull()
    expect(screen.queryByRole('button', { name: /GenCon 2026/ })).toBeNull()
    expect(rowFor('SCG Portland 2026')).toBeInTheDocument()
    expect(screen.getByText('1 event')).toBeInTheDocument()

    await userEvent.selectOptions(select, 'Local')
    expect(screen.getByText('No events match your filters.')).toBeInTheDocument()

    await userEvent.selectOptions(select, '')
    expect(screen.getByText('3 events')).toBeInTheDocument()
  })
})

describe('Events page — month drop downs', () => {
  const SPREAD = [
    { ...EVENTS[0] },
    { ...EVENTS[1] },
    { folder: 'local-night', name: 'Local Night', event_date: '2026-04-01', player_count: 12, rating: 1, tag: 'Local' },
    { folder: 'winter-open-2025', name: 'Winter Open 2025', event_date: '2025-12-06', player_count: 40, rating: 1 },
    { folder: 'mystery-2025', name: 'Mystery Cup 2025', player_count: 20, rating: 1 },
  ]

  beforeEach(() => {
    setViewport({ desktop: true })
    get.mockImplementation((url) => {
      if (url === '/api/top-8-events') return Promise.resolve({ events: SPREAD, is_admin: false, featured_event: null, event_tags: ['Grand Contest', 'Cornerstone', 'Local'] })
      if (url === '/api/avatar-image-files') return Promise.resolve([])
      if (url.startsWith('/api/events/')) return Promise.resolve({ top8_decks: [], all_decks: [], element_stats: null })
      return Promise.resolve({})
    })
  })

  it('groups by month inside each year with only the newest month open', async () => {
    renderWithRouter(<Events />)
    const may = await screen.findByRole('button', { name: /^May \d+$/ })
    expect(may).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByRole('button', { name: /^April \d+$/ })).toHaveAttribute('aria-expanded', 'false')
    expect(screen.getByRole('button', { name: /^December \d+$/ })).toHaveAttribute('aria-expanded', 'false')
    expect(screen.getByRole('button', { name: /^Date unknown \d+$/ })).toHaveAttribute('aria-expanded', 'false')
    expect(rowFor('GenCon 2026')).toBeInTheDocument()
    expect(rowFor('SCG Portland 2026')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Local Night/ })).toBeNull()
    expect(screen.queryByRole('button', { name: /Winter Open 2025/ })).toBeNull()

    // Tap a month to open it, tap the newest month to fold it.
    await userEvent.click(screen.getByRole('button', { name: /^December \d+$/ }))
    expect(rowFor('Winter Open 2025')).toBeInTheDocument()
    await userEvent.click(may)
    expect(may).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('button', { name: /SCG Portland 2026/ })).toBeNull()
  })

  it('opens every month while a filter is on', async () => {
    renderWithRouter(<Events />)
    await screen.findByRole('button', { name: /^May \d+$/ })
    await userEvent.selectOptions(screen.getByLabelText('Type'), 'Local')
    expect(rowFor('Local Night')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^April \d+$/ })).toHaveAttribute('aria-expanded', 'true')
  })
})

describe('Events page — format filtering', () => {
  const FORMATTED = [
    { ...EVENTS[0], format: 'Constructed' },
    { ...EVENTS[1], format: 'Draft' },
    { folder: 'legacy-event', name: 'Legacy Event', event_date: '2026-02-10', rating: 2, format: 'Sealed' },
  ]

  beforeEach(() => {
    setViewport({ desktop: true })
    get.mockImplementation((url) => {
      if (url === '/api/top-8-events') return Promise.resolve({ events: FORMATTED, is_admin: false, featured_event: null })
      if (url === '/api/avatar-image-files') return Promise.resolve([])
      if (url.startsWith('/api/events/')) return Promise.resolve({ top8_decks: [], all_decks: [], element_stats: null })
      return Promise.resolve({})
    })
  })

  it('uses compact Sort and Stars labels while preserving values', async () => {
    renderWithRouter(<Events />)
    await screen.findByText('SCG Portland 2026')
    const sortSelect = screen.getByLabelText('Sort')
    const starSelect = screen.getByLabelText('Stars')
    expect(within(sortSelect).getByRole('option', { name: 'Newest' })).toHaveValue('date-desc')
    expect(within(sortSelect).getByRole('option', { name: 'Oldest' })).toHaveValue('date-asc')
    expect(within(starSelect).getByRole('option', { name: 'Any' })).toHaveValue('')
    expect(within(starSelect).getByRole('option', { name: '★★+' })).toHaveValue('2')
    expect(within(starSelect).getByRole('option', { name: '★★★' })).toHaveValue('3')
    const typeSelect = screen.getByLabelText('Type')
    const formatSelect = screen.getByLabelText('Format')
    expect(typeSelect.compareDocumentPosition(formatSelect) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(formatSelect.compareDocumentPosition(starSelect) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('uses the Sorcery element symbols with accessible names', async () => {
    renderWithRouter(<Events />)
    await screen.findByText('SCG Portland 2026')
    for (const element of ['Fire', 'Water', 'Earth', 'Air']) {
      const button = screen.getByRole('button', { name: element, pressed: false })
      expect(button).toHaveAttribute('title', element)
      expect(button.querySelector('img')).toHaveAttribute('src', `/static/images/elements/${element === 'Air' ? 'wind' : element.toLowerCase()}.png`)
    }
  })

  it('offers Peasant as a format instead of Limited', async () => {
    renderWithRouter(<Events />)
    await screen.findByText('SCG Portland 2026')
    const formatSelect = screen.getByLabelText('Format')
    expect(within(formatSelect).getByRole('option', { name: 'Peasant' })).toHaveValue('peasant')
    expect(within(formatSelect).queryByRole('option', { name: 'Limited' })).toBeNull()
  })

  it('filters by event format, including Sealed events', async () => {
    renderWithRouter(<Events />)
    await screen.findByText('SCG Portland 2026')
    const select = screen.getByLabelText('Format')
    await userEvent.selectOptions(select, 'constructed')
    expect(rowFor('GenCon 2026')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /SCG Portland 2026/ })).toBeNull()
    await userEvent.selectOptions(select, 'sealed')
    expect(rowFor('Legacy Event')).toBeInTheDocument()
    expect(within(rowFor('Legacy Event')).getByText('Sealed')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /GenCon 2026/ })).toBeNull()
    await userEvent.selectOptions(select, '')
    expect(screen.getByText('3 events')).toBeInTheDocument()
  })
})

describe('Events page — deck filters', () => {
  const INDEX = {
    events: {
      'gencon-2026': [
        [1, 'alice', 'Druid', ['Earth', 'Water'], 'd1'],
        [2, 'carol', 'Sparkmage', ['Fire', 'Air'], 'd2'],
        [null, 'dave', 'Sparkmage', ['Fire'], 'd3'],
      ],
      'scg-portland-2026': [
        [1, 'bob', 'Elementalist', ['Fire', 'Water'], 'd4'],
        [5, 'alice', 'Sparkmage', ['Air', 'Fire'], 'd5'],
      ],
    },
    avatars: ['Druid', 'Elementalist', 'Sparkmage'],
    cards: ['Askelon Phoenix', 'Blink'],
  }

  beforeEach(() => {
    setViewport({ desktop: true })
    Element.prototype.scrollIntoView = vi.fn()
    get.mockImplementation((url) => {
      if (url === '/api/top-8-events') return Promise.resolve({ events: EVENTS, is_admin: false, featured_event: null })
      if (url === '/api/avatar-image-files') return Promise.resolve([])
      if (url === '/api/top-8-events/deck-index') return Promise.resolve(INDEX)
      if (url.startsWith('/api/top-8-events/card-search')) {
        return Promise.resolve({ matches: url.includes('Blink') ? { 'scg-portland-2026': [0] } : {} })
      }
      if (url.startsWith('/api/events/')) return Promise.resolve({ top8_decks: [], all_decks: [], element_stats: null })
      return Promise.resolve({})
    })
  })

  it('filters by avatar and lists the matching decks with their finish', async () => {
    renderWithRouter(<Events />)
    await screen.findByText('SCG Portland 2026')
    const avatar = screen.getByLabelText('Avatar')
    await waitFor(() => expect(within(avatar).getByRole('option', { name: 'Druid' })).toBeInTheDocument())

    await userEvent.selectOptions(avatar, 'Druid')
    expect(screen.queryByRole('button', { name: /SCG Portland 2026/ })).toBeNull()
    expect(rowFor('GenCon 2026')).toBeInTheDocument()
    expect(screen.getByText('1 matching deck')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /1st\s*alice\s*Druid/ })).toHaveAttribute('href', '/deck-rec/d1')

    // Sparkmage: both events; Finish = Top 4 leaves only Gen Con's finalist
    await userEvent.selectOptions(avatar, 'Sparkmage')
    expect(screen.getByText(/2 events · 3 matching decks/)).toBeInTheDocument()
    await userEvent.selectOptions(screen.getByLabelText('Finish'), '4')
    expect(screen.getByText(/1 event · 1 matching deck/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /2nd\s*carol/ })).toBeInTheDocument()
  })

  it('searches player names and needs every picked element', async () => {
    renderWithRouter(<Events />)
    await screen.findByText('SCG Portland 2026')
    await userEvent.type(screen.getByLabelText('Search player or event'), 'bob')
    await waitFor(() => expect(screen.queryByRole('button', { name: /GenCon 2026/ })).toBeNull())
    expect(screen.getByRole('link', { name: /1st\s*bob/ })).toBeInTheDocument()

    await userEvent.clear(screen.getByLabelText('Search player or event'))
    await userEvent.click(screen.getByRole('button', { name: 'Fire', pressed: false }))
    await userEvent.click(screen.getByRole('button', { name: 'Air', pressed: false }))
    expect(screen.getByText(/2 events · 2 matching decks/)).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Clear filters' }))
    expect(screen.getByText('2 events')).toBeInTheDocument()
  })

  it('filters by a card once a real card name is typed', async () => {
    renderWithRouter(<Events />)
    await screen.findByText('SCG Portland 2026')
    await waitFor(() => expect(within(screen.getByLabelText('Avatar')).getByRole('option', { name: 'Druid' })).toBeInTheDocument())
    await userEvent.type(screen.getByLabelText('Deck runs card'), 'blink')
    await waitFor(() => expect(screen.queryByRole('button', { name: /GenCon 2026/ })).toBeNull())
    expect(get).toHaveBeenCalledWith('/api/top-8-events/card-search?card=Blink')
    expect(screen.getByRole('link', { name: /1st\s*bob/ })).toBeInTheDocument()
  })

  it('reads filters from the link', async () => {
    renderWithRouter(<Events />, { route: '/top-8?avatar=Elementalist' })
    // Wait for the events to load first: before they do, GenCon is "missing" too.
    await waitFor(() => expect(rowFor('SCG Portland 2026')).toBeInTheDocument())
    expect(screen.queryByRole('button', { name: /GenCon 2026/ })).toBeNull()
    expect(screen.getByLabelText('Avatar')).toHaveValue('Elementalist')
  })
})

describe('Events page — required format on event creation', () => {
  beforeEach(() => {
    mockApi()
    const originalGet = get.getMockImplementation()
    get.mockImplementation((url) => url === '/api/top-8-events'
      ? Promise.resolve({ events: EVENTS, is_admin: true, event_formats: ['Constructed', 'Sealed', 'Draft', 'Peasant', 'Unknown'] })
      : originalGet(url))
    setViewport({ desktop: true })
    Element.prototype.scrollIntoView = vi.fn()
  })

  it('requires an explicit choice for both creation modes', async () => {
    renderWithRouter(<Events />)
    await screen.findByText('SCG Portland 2026')
    await userEvent.click(screen.getByRole('button', { name: /Add Event/ }))

    const format = screen.getByLabelText('Format (required)')
    expect(format).toHaveValue('')
    expect(screen.getByRole('button', { name: 'Create Event' })).toBeDisabled()

    await userEvent.selectOptions(format, 'Sealed')
    expect(format).toHaveValue('Sealed')

    await userEvent.click(screen.getByRole('button', { name: 'Manual URLs' }))
    expect(screen.getByLabelText('Format (required)')).toHaveValue('Sealed')
  })
})

describe('Events page — Rainbow Foil Winners tab', () => {
  beforeEach(() => {
    get.mockImplementation((url) => {
      if (url === '/api/top-8-events') return Promise.resolve({ events: EVENTS, is_admin: false, featured_event: null })
      if (url === '/api/avatar-image-files') return Promise.resolve([])
      if (url === '/api/rainbow-foils') {
        return Promise.resolve({
          success: true,
          total_foils: 3,
          events: [
            {
              key: 'vegas', name: 'SGCCON Las Vegas Crossroads 2025', folder: 'vegas-2025', foils: 2, source: 'sheet',
              winners: [
                { avatar: 'Battlemage', player: null, user_id: null },
                { avatar: 'Sorcerer', player: 'Pete', user_id: '42', profile_name: 'Pete' },
              ],
              extra_players: [{ player: 'FBB-Beast (Mike V)', user_id: null }],
            },
            {
              key: 'realm', name: 'Avatar of the Realm 2026 (Boston)', folder: null, foils: 1, source: 'sheet',
              winners: [{ avatar: 'Witch', player: 'Trouthammer (Nicholas M)', user_id: null }],
              extra_players: [],
            },
          ],
        })
      }
      if (url.startsWith('/api/events/')) return Promise.resolve({ top8_decks: [], all_decks: [], element_stats: null })
      return Promise.resolve({})
    })
    setViewport({ desktop: true })
  })

  it('switches to the foil list and links known profiles', async () => {
    renderWithRouter(<Events />)
    await screen.findByText('SCG Portland 2026')

    await userEvent.click(screen.getByRole('tab', { name: 'Rainbow Foil Winners' }))

    expect(await screen.findByText('Trouthammer (Nicholas M)')).toBeInTheDocument()
    expect(screen.queryByText('SCG Portland 2026')).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Pete' })).toHaveAttribute('href', '/player/42')
    expect(screen.getByText('Winner not recorded')).toBeInTheDocument()
    expect(screen.getByText('FBB-Beast (Mike V)')).toBeInTheDocument()
    // Newest event first
    const headings = screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)
    expect(headings.indexOf('Avatar of the Realm 2026 (Boston)')).toBeLessThan(headings.indexOf('SGCCON Las Vegas Crossroads 2025'))

    await userEvent.click(screen.getByRole('button', { name: 'By avatar' }))
    expect(screen.getByRole('heading', { name: 'Sorcerer' })).toBeInTheDocument()

    await userEvent.type(screen.getByLabelText('Search rainbow foil winners'), 'zzz')
    expect(screen.getByText('No foils match that search.')).toBeInTheDocument()
  })
})
