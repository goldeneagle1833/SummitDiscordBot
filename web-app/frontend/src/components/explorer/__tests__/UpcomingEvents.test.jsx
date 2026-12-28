import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, renderWithRouter, userEvent, waitFor } from '@/test/test-utils'

vi.mock('@/api/explorerApplications', () => ({
  getUpcomingEvents: vi.fn(),
  setMyEventLink: vi.fn(),
}))

import { getUpcomingEvents, setMyEventLink } from '@/api/explorerApplications'
import UpcomingEvents from '../UpcomingEvents'
import EventLinkForm from '../EventLinkForm'

const EVENTS = [
  { id: 1, store: 'Waterloo Games', city: 'Waterloo', state: 'IA', event_url: 'https://sorcerytcg.com/events/a', confirmed_date: '2099-04-10' },
  { id: 2, store: 'Dragon Den', city: 'Columbus', state: 'OH', event_url: 'https://sorcerytcg.com/events/b', confirmed_date: '2099-05-02' },
]

describe('UpcomingEvents', () => {
  beforeEach(() => vi.clearAllMocks())

  it('shows nothing when no events are linked', async () => {
    getUpcomingEvents.mockResolvedValue({ events: [] })
    const { container } = renderWithRouter(<UpcomingEvents showMap={false} />)
    await waitFor(() => expect(getUpcomingEvents).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
  })

  it('opens on the first month with events and links each event page', async () => {
    getUpcomingEvents.mockResolvedValue({ events: EVENTS })
    renderWithRouter(<UpcomingEvents showMap={false} />)
    expect((await screen.findAllByRole('heading', { name: 'April 2099', level: 3 })).length).toBe(2)
    const links = screen.getAllByRole('link', { name: /Waterloo Games|Event page/ })
    expect(links.every((l) => l.getAttribute('href') === 'https://sorcerytcg.com/events/a')).toBe(true)
    expect(screen.queryByText('Dragon Den')).not.toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Next month with events' }))
    expect(screen.getAllByRole('heading', { name: 'May 2099', level: 3 }).length).toBe(2)
    expect(screen.getAllByText('Dragon Den').length).toBeGreaterThan(0)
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
