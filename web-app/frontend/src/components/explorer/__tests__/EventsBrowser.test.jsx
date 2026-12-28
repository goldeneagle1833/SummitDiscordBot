import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, renderWithRouter, userEvent, waitFor } from '@/test/test-utils'

vi.mock('@/api/explorerApplications', () => ({
  getUpcomingEvents: vi.fn(),
  setMyEventLink: vi.fn(),
  locatePlace: vi.fn(),
}))
vi.mock('../SeriesMap', () => ({
  default: ({ points, onSelect }) => (
    <div data-testid="series-map">
      {points.map((p) => <button key={p.id} type="button" onClick={() => onSelect(p)}>pin {p.title}</button>)}
    </div>
  ),
}))

import { getUpcomingEvents, setMyEventLink, locatePlace } from '@/api/explorerApplications'
import EventsBrowser from '../EventsBrowser'
import EventLinkForm from '../EventLinkForm'

const EVENTS = [
  { id: 1, store: 'Waterloo Games', address: '123 Main St, Waterloo, IA 50701', city: 'Waterloo', state: 'IA', latitude: 42.49, longitude: -92.34, event_url: 'https://sorcerytcg.com/events/a', confirmed_date: '2099-04-10' },
  { id: 2, store: 'Dragon Den', address: '', city: 'Columbus', state: 'OH', latitude: 39.96, longitude: -83.0, event_url: null, confirmed_date: '2099-05-02' },
  { id: 3, store: 'Unconfirmed Cards', address: '', city: 'Ames', state: 'IA', latitude: 42.03, longitude: -93.62, event_url: null, confirmed_date: null },
]

describe('EventsBrowser', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
  })

  it('says so when there are no events', async () => {
    getUpcomingEvents.mockResolvedValue({ events: [] })
    renderWithRouter(<EventsBrowser emptyText="Nothing yet." />)
    expect(await screen.findByText('Nothing yet.')).toBeInTheDocument()
  })

  it('opens the details box from a map pin with date, address, Google Maps and Register', async () => {
    getUpcomingEvents.mockResolvedValue({ events: EVENTS })
    renderWithRouter(<EventsBrowser />)
    await userEvent.click(await screen.findByRole('button', { name: 'pin Waterloo Games' }))
    const dialog = screen.getByRole('dialog')
    expect(dialog).toHaveTextContent('April 10, 2099')
    expect(dialog).toHaveTextContent('123 Main St, Waterloo, IA 50701')
    expect(screen.getByRole('link', { name: /Google Maps/ }).getAttribute('href')).toContain('123%20Main%20St')
    expect(screen.getByRole('link', { name: /Register now/ })).toHaveAttribute('href', 'https://sorcerytcg.com/events/a')
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('filters the map by state', async () => {
    getUpcomingEvents.mockResolvedValue({ events: EVENTS })
    renderWithRouter(<EventsBrowser />)
    await screen.findByRole('button', { name: 'pin Dragon Den' })
    await userEvent.selectOptions(screen.getByLabelText('State'), 'OH')
    expect(screen.queryByRole('button', { name: 'pin Waterloo Games' })).toBeNull()
    expect(screen.getByRole('button', { name: 'pin Dragon Den' })).toBeInTheDocument()
  })

  it('keeps events within the chosen miles of a ZIP code', async () => {
    getUpcomingEvents.mockResolvedValue({ events: EVENTS })
    locatePlace.mockResolvedValue({ latitude: 39.96, longitude: -83.0, label: 'Columbus, OH 43215' })
    renderWithRouter(<EventsBrowser />)
    await screen.findByRole('button', { name: 'pin Dragon Den' })
    await userEvent.type(screen.getByLabelText('ZIP code or City, State'), '43215')
    await userEvent.click(screen.getByRole('button', { name: 'Search' }))
    expect(locatePlace).toHaveBeenCalledWith('43215')
    expect(await screen.findByText('Columbus, OH 43215')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'pin Waterloo Games' })).toBeNull()
    expect(screen.getByRole('button', { name: 'pin Dragon Den' })).toBeInTheDocument()
  })

  it('calendar opens on the first month with confirmed events, shows Town, State and moves month', async () => {
    getUpcomingEvents.mockResolvedValue({ events: EVENTS })
    renderWithRouter(<EventsBrowser />)
    await userEvent.click(await screen.findByRole('tab', { name: 'Calendar' }))
    expect(screen.getByRole('heading', { name: 'April 2099' })).toBeInTheDocument()
    expect(screen.getAllByText('Waterloo, IA').length).toBeGreaterThan(0)
    expect(screen.queryByText('Dragon Den')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Next month' }))
    expect(screen.getByRole('heading', { name: 'May 2099' })).toBeInTheDocument()
    await userEvent.click(screen.getAllByRole('button', { name: /Dragon Den/ })[0])
    expect(screen.getByRole('dialog')).toHaveTextContent('Registration opens once')
  })

  it('month filter jumps the calendar; list shows unconfirmed events last', async () => {
    getUpcomingEvents.mockResolvedValue({ events: EVENTS })
    renderWithRouter(<EventsBrowser />)
    await userEvent.click(await screen.findByRole('tab', { name: 'Calendar' }))
    await userEvent.selectOptions(screen.getByLabelText('Month'), '2099-05')
    expect(screen.getByRole('heading', { name: 'May 2099' })).toBeInTheDocument()
    await userEvent.selectOptions(screen.getByLabelText('Month'), '')
    await userEvent.click(screen.getByRole('tab', { name: 'List' }))
    const headings = screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent)
    expect(headings).toEqual(['April 2099', 'May 2099', 'Date to be confirmed'])
  })
})

describe('EventLinkForm', () => {
  it('refuses a link that is not a sorcerytcg.com event', async () => {
    const save = vi.fn()
    renderWithRouter(<EventLinkForm application={{ id: 1, proposed_date_list: ['2099-04-10'] }} save={save} />)
    await userEvent.type(screen.getByLabelText('Event page link'), 'https://example.com/x')
    await userEvent.click(screen.getByRole('button', { name: 'Add event link' }))
    expect(save).not.toHaveBeenCalled()
    expect(screen.getByText(/Paste the event page link/)).toBeInTheDocument()
  })

  it('saves the link with the first-choice date prefilled', async () => {
    setMyEventLink.mockResolvedValue({ event: { event_url: 'https://sorcerytcg.com/events/a', confirmed_date: '2099-04-10' } })
    const save = (url, date) => setMyEventLink(1, url, date)
    renderWithRouter(<EventLinkForm application={{ id: 1, proposed_date_list: ['2099-04-10'] }} save={save} />)
    expect(screen.getByLabelText('Event date')).toHaveValue('2099-04-10')
    await userEvent.type(screen.getByLabelText('Event page link'), 'https://sorcerytcg.com/events/a')
    await userEvent.click(screen.getByRole('button', { name: 'Add event link' }))
    await waitFor(() => expect(setMyEventLink).toHaveBeenCalledWith(1, 'https://sorcerytcg.com/events/a', '2099-04-10'))
    expect(await screen.findByText('Saved.')).toBeInTheDocument()
  })
})
