import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, renderWithRouter, userEvent, waitFor, within } from '@/test/test-utils'

vi.mock('@/api/explorerApplications', () => ({
  getApplications: vi.fn(),
  getApplication: vi.fn(),
  voteOnApplication: vi.fn(),
  setApplicationStatus: vi.fn(),
  addApplicationComment: vi.fn(),
  getPublishPreview: vi.fn(),
  publishDecisions: vi.fn(),
  addCandidate: vi.fn(),
  deleteApplication: vi.fn(),
  regeocodeApplication: vi.fn(),
  getApplicationsOpen: vi.fn(() => Promise.resolve({ open: true })),
  setApplicationsOpen: vi.fn((open) => Promise.resolve({ open })),
  EXPORT_CSV_URL: '/api/explorer/applications/export.csv',
}))

// Leaflet needs a real DOM with layout; jsdom has neither.
vi.mock('@/components/explorer/ApplicationsMap', () => ({
  default: ({ applications }) => (
    <div data-testid="map">{applications.length} pins available</div>
  ),
}))

vi.mock('@/context/AuthContext', () => ({
  useAuth: vi.fn(() => ({ user: { id: 'admin_user_1', is_admin: true }, loading: false })),
}))

import {
  getApplications,
  getApplication,
  voteOnApplication,
  setApplicationStatus,
  addApplicationComment,
  getPublishPreview,
  publishDecisions,
  addCandidate,
  regeocodeApplication,
  setApplicationsOpen,
} from '@/api/explorerApplications'
import ExplorerApplications from '../ExplorerApplications'

const application = {
  id: 1,
  first_name: 'Ruben',
  last_name: 'Sanchez',
  discord_handle: 'Rubonic',
  city: 'Mechanicsville',
  state: 'Virginia',
  lgs_name: 'Waterloo Games',
  status: 'pending',
  source: 'application',
  latitude: 37.6,
  longitude: -77.4,
  vote_count: 1,
  comment_count: 0,
  average_score: 4,
}

const unmapped = {
  id: 2,
  first_name: 'Kevin',
  last_name: 'Rodriguez',
  discord_handle: 'Kevmo',
  city: '',
  state: 'PNW',
  status: 'pending',
  source: 'admin_added',
  created_by: 'AdminUser',
  latitude: null,
  longitude: null,
  vote_count: 0,
  comment_count: 0,
  average_score: null,
}

const detail = {
  application,
  votes: [
    {
      id: 10,
      voter_user_id: 'admin_user_1',
      voter_name: 'AdminUser',
      enthusiasm: 4,
      track_record: 4,
      local_activity: 4,
    },
  ],
  comments: [],
}

describe('ExplorerApplications admin page', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    getApplications.mockResolvedValue({ applications: [application, unmapped] })
    getApplication.mockResolvedValue(detail)
    voteOnApplication.mockResolvedValue({ votes: detail.votes })
    setApplicationStatus.mockResolvedValue({ status: 'approved' })
    addApplicationComment.mockResolvedValue({ comments: [] })
    addCandidate.mockResolvedValue({ application_id: 3 })
    regeocodeApplication.mockResolvedValue({ latitude: 1, longitude: 2 })
    getPublishPreview.mockResolvedValue({
      pending: { approved: 2, rejected: 1, withdrawn: 0, no_account: 0, total: 3 },
    })
    publishDecisions.mockResolvedValue({
      published: {
        approved: 2, rejected: 1, withdrawn: 0, no_account: 0, total: 3,
        dms_queued: 3, web_notifications: 3,
      },
    })
  })

  it('shows a card per application with its score', async () => {
    renderWithRouter(<ExplorerApplications />)
    expect(await screen.findByText('Ruben Sanchez')).toBeInTheDocument()
    expect(screen.getByText('Kevin Rodriguez')).toBeInTheDocument()
    expect(screen.getByText('4 / 5')).toBeInTheDocument()
    expect(screen.getByText('Unscored')).toBeInTheDocument()
  })

  it('shows the applicant locations map above the metrics, whatever the filters', async () => {
    renderWithRouter(<ExplorerApplications />)
    await screen.findByText('Ruben Sanchez')
    expect(screen.getByRole('heading', { name: 'Applicant locations' })).toBeInTheDocument()
    expect(await screen.findByTestId('map')).toBeInTheDocument()
    expect(screen.queryByText('Not on the map')).not.toBeInTheDocument()
  })

  it('marks hand-added candidates', async () => {
    renderWithRouter(<ExplorerApplications />)
    expect(await screen.findByText('Added by AdminUser')).toBeInTheDocument()
  })

  it('filters by status', async () => {
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApplications />)
    await screen.findByText('Ruben Sanchez')

    await user.selectOptions(screen.getByLabelText('Filter by status'), 'pending')
    expect(screen.getByText('Ruben Sanchez')).toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText('Filter by status'), 'approved')
    expect(screen.queryByText('Ruben Sanchez')).not.toBeInTheDocument()
    expect(screen.getByText('No applications match these filters.')).toBeInTheDocument()
  })

  it('shows review metrics across every application', async () => {
    renderWithRouter(<ExplorerApplications />)
    const metrics = await screen.findByRole('region', { name: 'Application metrics' })
    expect(within(metrics).getByText('Applications received').nextSibling).toHaveTextContent('2')
    expect(within(metrics).getByText('includes 1 admin-added candidate')).toBeInTheDocument()
    expect(within(metrics).getByText('Fewer than 3 votes').nextSibling).toHaveTextContent('2')
    expect(within(metrics).getByRole('button', { name: 'Pending: 100%, 2 applications' })).toBeInTheDocument()
    expect(within(metrics).getByRole('button', { name: 'Approved: 0%, 0 applications' })).toBeInTheDocument()
  })

  it('filters to applications with fewer than 3 votes', async () => {
    getApplications.mockResolvedValue({
      applications: [application, unmapped, { ...application, id: 3, first_name: 'Voted', vote_count: 3 }],
    })
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApplications />)
    expect(await screen.findByText('Voted Sanchez')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Fewer than 3 votes/ }))
    expect(screen.queryByText('Voted Sanchez')).not.toBeInTheDocument()
    expect(screen.getByText('Ruben Sanchez')).toBeInTheDocument()
    expect(screen.getByText('Kevin Rodriguez')).toBeInTheDocument()
  })

  it('filters to applications the signed-in admin has not voted on', async () => {
    getApplications.mockResolvedValue({
      applications: [
        { ...application, my_vote: 1 },
        { ...unmapped, my_vote: 0 },
        { ...application, id: 3, first_name: 'Fresh', my_vote: 0 },
      ],
    })
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApplications />)
    const metrics = await screen.findByRole('region', { name: 'Application metrics' })
    expect(within(metrics).getByText('Need my vote').nextSibling).toHaveTextContent('2')

    await user.click(screen.getByRole('button', { name: /Need my vote/ }))
    expect(screen.queryByText('Ruben Sanchez')).not.toBeInTheDocument()
    expect(screen.getByText('Kevin Rodriguez')).toBeInTheDocument()
    expect(screen.getByText('Fresh Sanchez')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Applications received/ }))
    expect(screen.getByText('Ruben Sanchez')).toBeInTheDocument()
  })

  it('has a Needs my vote button in the filter bar', async () => {
    getApplications.mockResolvedValue({
      applications: [
        { ...application, my_vote: 1 },
        { ...unmapped, my_vote: 0 },
      ],
    })
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApplications />)
    const button = await screen.findByRole('button', { name: 'Needs my vote (1)' })
    await user.click(button)
    expect(button).toHaveAttribute('aria-pressed', 'true')
    expect(screen.queryByText('Ruben Sanchez')).not.toBeInTheDocument()
    expect(screen.getByText('Kevin Rodriguez')).toBeInTheDocument()
    await user.click(button)
    expect(screen.getByText('Ruben Sanchez')).toBeInTheDocument()
  })

  it('filters by region and tags each card with its region', async () => {
    getApplications.mockResolvedValue({
      applications: [
        { ...application, state: 'VA', country: 'USA' },
        { ...unmapped, state: 'MI', country: 'USA' },
      ],
    })
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApplications />)
    await screen.findByText('Ruben Sanchez')
    expect(screen.getAllByText('Midatlantic').length).toBeGreaterThan(0)
    await user.selectOptions(screen.getByLabelText('Filter by region'), 'great-lakes')
    expect(screen.queryByText('Ruben Sanchez')).not.toBeInTheDocument()
    expect(screen.getByText('Kevin Rodriguez')).toBeInTheDocument()
  })

  it('no longer shows the Community Series events map controls', async () => {
    renderWithRouter(<ExplorerApplications />)
    await screen.findByText('Ruben Sanchez')
    expect(screen.queryByText('Community Series events map')).not.toBeInTheDocument()
  })

  it('opens the detail dialog with the full application', async () => {
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApplications />)
    await user.click(await screen.findByText('Ruben Sanchez'))

    const dialog = await screen.findByRole('dialog', { name: 'Application detail' })
    expect(within(dialog).getByText('Waterloo Games')).toBeInTheDocument()
    expect(within(dialog).getByText('Mechanicsville, Virginia')).toBeInTheDocument()
  })

  it('prefills the reviewer’s existing scores', async () => {
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApplications />)
    await user.click(await screen.findByText('Ruben Sanchez'))

    const dialog = await screen.findByRole('dialog', { name: 'Application detail' })
    expect(within(dialog).getByLabelText('Enthusiasm')).toHaveValue('4')
  })

  it('saves scores for the open application', async () => {
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApplications />)
    await user.click(await screen.findByText('Ruben Sanchez'))

    const dialog = await screen.findByRole('dialog', { name: 'Application detail' })
    await user.selectOptions(within(dialog).getByLabelText('Enthusiasm'), '5')
    await user.click(within(dialog).getByRole('button', { name: 'Save scores' }))

    await waitFor(() =>
      expect(voteOnApplication).toHaveBeenCalledWith(1, {
        enthusiasm: 5,
        track_record: 4,
        local_activity: 4,
      })
    )
  })

  it('auto-fills Local activity from store attendance when not yet scored', async () => {
    getApplication.mockResolvedValue({
      ...detail,
      application: { ...application, lgs_activity_score: 3, lgs_median_players: 10 },
      votes: [],
    })
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApplications />)
    await user.click(await screen.findByText('Ruben Sanchez'))

    const dialog = await screen.findByRole('dialog', { name: 'Application detail' })
    expect(within(dialog).getByLabelText('Local activity')).toHaveValue('3')
    expect(within(dialog).getByText(/Auto-filled from store attendance/)).toBeInTheDocument()
    expect(within(dialog).getByText('3 / 5')).toBeInTheDocument()

    await user.selectOptions(within(dialog).getByLabelText('Enthusiasm'), '5')
    await user.click(within(dialog).getByRole('button', { name: 'Save scores' }))
    await waitFor(() =>
      expect(voteOnApplication).toHaveBeenCalledWith(1, {
        enthusiasm: 5,
        track_record: null,
        local_activity: 3,
      })
    )
  })

  it('keeps a reviewer’s own Local activity score over the suggestion', async () => {
    getApplication.mockResolvedValue({
      ...detail,
      application: { ...application, lgs_activity_score: 2 },
    })
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApplications />)
    await user.click(await screen.findByText('Ruben Sanchez'))

    const dialog = await screen.findByRole('dialog', { name: 'Application detail' })
    expect(within(dialog).getByLabelText('Local activity')).toHaveValue('4')
    expect(within(dialog).getByText('Store attendance suggests 2')).toBeInTheDocument()
  })

  it('changes the application status', async () => {
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApplications />)
    await user.click(await screen.findByText('Ruben Sanchez'))

    const dialog = await screen.findByRole('dialog', { name: 'Application detail' })
    await user.click(within(dialog).getByRole('button', { name: 'Approved' }))

    await waitFor(() => expect(setApplicationStatus).toHaveBeenCalledWith(1, 'approved'))
  })

  it('adds a note', async () => {
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApplications />)
    await user.click(await screen.findByText('Ruben Sanchez'))

    const dialog = await screen.findByRole('dialog', { name: 'Application detail' })
    await user.type(within(dialog).getByLabelText('Add a note'), 'Spoke with the owner')
    await user.click(within(dialog).getByRole('button', { name: 'Add note' }))

    await waitFor(() =>
      expect(addApplicationComment).toHaveBeenCalledWith(1, 'Spoke with the owner')
    )
  })

  it('offers a geocode retry only when the pin is missing', async () => {
    getApplication.mockResolvedValue({ ...detail, application: unmapped })
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApplications />)
    await user.click(await screen.findByText('Kevin Rodriguez'))

    const dialog = await screen.findByRole('dialog', { name: 'Application detail' })
    await user.click(within(dialog).getByRole('button', { name: 'Find on map' }))

    await waitFor(() => expect(regeocodeApplication).toHaveBeenCalledWith(2))
  })

  it('adds a candidate by Discord handle', async () => {
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApplications />)
    await screen.findByText('Ruben Sanchez')

    await user.click(screen.getByRole('button', { name: '+ Add Candidate' }))
    await user.type(screen.getByLabelText('Discord handle'), 'Kevmo')
    await user.click(screen.getByRole('button', { name: 'Add Candidate' }))

    await waitFor(() =>
      expect(addCandidate).toHaveBeenCalledWith(
        expect.objectContaining({ discord_handle: 'Kevmo' })
      )
    )
    expect(getApplications).toHaveBeenCalledTimes(2)
  })

  it('links to the CSV export', async () => {
    renderWithRouter(<ExplorerApplications />)
    const link = await screen.findByRole('link', { name: 'Export CSV' })
    expect(link).toHaveAttribute('href', '/api/explorer/applications/export.csv')
  })

  it('flags a decision that has not been published', async () => {
    getApplications.mockResolvedValue({
      applications: [{ ...application, status: 'approved', published_status: null }, unmapped],
    })
    renderWithRouter(<ExplorerApplications />)
    expect(await screen.findByText('Not published')).toBeInTheDocument()
  })

  it('shows how many decisions are waiting to publish', async () => {
    renderWithRouter(<ExplorerApplications />)
    expect(await screen.findByRole('button', { name: 'Publish (3)' })).toBeEnabled()
  })

  it('disables Publish when there is nothing new', async () => {
    getPublishPreview.mockResolvedValue({
      pending: { approved: 0, rejected: 0, withdrawn: 0, no_account: 0, total: 0 },
    })
    renderWithRouter(<ExplorerApplications />)
    await waitFor(() => expect(getPublishPreview).toHaveBeenCalled())
    expect(await screen.findByRole('button', { name: 'Publish' })).toBeDisabled()
  })

  it('only publishes once "publish" is typed', async () => {
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApplications />)
    await user.click(await screen.findByRole('button', { name: 'Publish (3)' }))

    const dialog = screen.getByRole('dialog', { name: 'Publish decisions' })
    const confirm = within(dialog).getByRole('button', { name: 'Publish' })
    expect(within(dialog).getByText(/3 applicants will be messaged/))
      .toBeInTheDocument()
    expect(confirm).toBeDisabled()

    await user.type(within(dialog).getByLabelText('Type publish to confirm'), 'publis')
    expect(confirm).toBeDisabled()
    await user.type(within(dialog).getByLabelText('Type publish to confirm'), 'h')
    expect(confirm).toBeEnabled()

    await user.click(confirm)
    await waitFor(() => expect(publishDecisions).toHaveBeenCalledWith('publish'))
    expect(await screen.findByText(/Published 3 decisions/)).toBeInTheDocument()
    expect(screen.queryByRole('dialog', { name: 'Publish decisions' })).toBeNull()
  })

  it('cancelling the publish sends nothing', async () => {
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApplications />)
    await user.click(await screen.findByRole('button', { name: 'Publish (3)' }))
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('dialog', { name: 'Publish decisions' })).toBeNull()
    expect(publishDecisions).not.toHaveBeenCalled()
  })

  it('shows an error if loading fails', async () => {
    getApplications.mockRejectedValue(new Error('nope'))
    renderWithRouter(<ExplorerApplications />)
    expect(await screen.findByText('nope')).toBeInTheDocument()
  })

  describe('board filters and calendar view', () => {
    const dated = {
      ...application,
      dates: [
        { choice_rank: 1, start_date: '2027-04-10', end_date: '2027-04-10', precision: 'day', confidence: 'high', raw_text: '4/10/27' },
        { choice_rank: 2, start_date: '2027-06-12', end_date: '2027-06-12', precision: 'day', confidence: 'high', raw_text: '6/12/27' },
      ],
    }
    const nearby = {
      ...unmapped,
      id: 3,
      first_name: 'Jamie',
      last_name: 'Lee',
      state: 'Maryland',
      lgs_name: 'Dice Hall',
      latitude: 37.7,
      longitude: -77.5,
      average_score: 2,
      dates: [{ choice_rank: 1, start_date: '2027-04-10', end_date: '2027-04-10', precision: 'day', confidence: 'high' }],
    }
    const rejected = {
      ...unmapped,
      id: 4,
      first_name: 'Rex',
      last_name: 'Jected',
      status: 'rejected',
      dates: [{ choice_rank: 1, start_date: '2027-04-17', end_date: '2027-04-17', precision: 'day', confidence: 'high' }],
    }

    beforeEach(() => {
      localStorage.clear()
      getApplications.mockResolvedValue({ applications: [dated, nearby, unmapped, rejected] })
    })

    it('searches and filters cards by state and score', async () => {
      const user = userEvent.setup()
      renderWithRouter(<ExplorerApplications />)
      await screen.findByText('Ruben Sanchez')
      await user.type(screen.getByLabelText('Search applications'), 'dice')
      expect(screen.getByText('Jamie Lee')).toBeInTheDocument()
      expect(screen.queryByText('Ruben Sanchez')).not.toBeInTheDocument()
      await user.click(screen.getByText('Clear'))
      await user.click(screen.getByLabelText('Filter by state'))
      await user.click(screen.getByRole('checkbox', { name: /Virginia/ }))
      expect(screen.getByText('Ruben Sanchez')).toBeInTheDocument()
      expect(screen.queryByText('Jamie Lee')).not.toBeInTheDocument()
      // Several states at once (e.g. OH + MI).
      await user.click(screen.getByRole('checkbox', { name: /Maryland/ }))
      expect(screen.getByText('Ruben Sanchez')).toBeInTheDocument()
      expect(screen.getByText('Jamie Lee')).toBeInTheDocument()
      expect(screen.queryByText('Kevin Rodriguez')).not.toBeInTheDocument()
      expect(screen.getByLabelText('Filter by state')).toHaveTextContent('Maryland, Virginia')
      await user.click(screen.getByText('All states (clear)'))
      expect(screen.getByText('Kevin Rodriguez')).toBeInTheDocument()
      await user.selectOptions(screen.getByLabelText('Filter by score'), '4')
      expect(screen.getByText('Ruben Sanchez')).toBeInTheDocument()
      expect(screen.queryByText('Kevin Rodriguez')).not.toBeInTheDocument()
    })

    it('shows requested dates on a month calendar and remembers the view', async () => {
      const user = userEvent.setup()
      renderWithRouter(<ExplorerApplications />)
      await screen.findByText('Ruben Sanchez')
      await user.click(screen.getByRole('button', { name: 'Calendar' }))
      expect(localStorage.getItem('explorerApplications.view')).toBe('calendar')
      const cal = screen.getByLabelText('Requested dates calendar')
      expect(within(cal).getByRole('heading', { name: 'April 2027' })).toBeInTheDocument()
      // Both April 10 requests are within 100 miles: competing.
      const day = within(cal).getByRole('button', { name: /April 10: 2 requested, competing/ })
      await user.click(day)
      const list = within(cal).getByLabelText('Selected day')
      expect(within(list).getByText('Waterloo Games')).toBeInTheDocument()
      expect(within(list).getByText('Dice Hall')).toBeInTheDocument()
      // Rejected applications stay off the calendar by default.
      expect(within(cal).queryByText(/Rex/)).not.toBeInTheDocument()
      expect(screen.getByText(/1 rejected hidden/)).toBeInTheDocument()
      // Kevin has no dates.
      expect(within(cal).getByText(/1 shown application has no dates/)).toBeInTheDocument()
    })

    it('calendar follows the filters and first-choice switch', async () => {
      const user = userEvent.setup()
      localStorage.setItem('explorerApplications.view', 'calendar')
      renderWithRouter(<ExplorerApplications />)
      const cal = await screen.findByLabelText('Requested dates calendar')
      await user.click(screen.getByLabelText('Filter by state'))
      await user.click(screen.getByRole('checkbox', { name: /Virginia/ }))
      expect(within(cal).getByRole('button', { name: /April 10: 1 requested/ })).toBeInTheDocument()
      await user.click(within(cal).getByRole('button', { name: /Jun/ }))
      expect(within(cal).getByRole('button', { name: /June 12: 1 requested/ })).toBeInTheDocument()
      await user.click(within(cal).getByLabelText('First choices only'))
      expect(within(cal).getByRole('button', { name: /June 12: 0 requested/ })).toBeInTheDocument()
    })

    it('shows a year view with a month-by-month trend', async () => {
      const user = userEvent.setup()
      localStorage.setItem('explorerApplications.view', 'calendar')
      renderWithRouter(<ExplorerApplications />)
      const cal = await screen.findByLabelText('Requested dates calendar')
      await user.click(within(cal).getByRole('button', { name: 'Year' }))
      expect(localStorage.getItem('explorerApplications.calendarMode')).toBe('year')
      const trend = within(cal).getByLabelText('Requests by month')
      // April: Ruben + Jamie (Rex is rejected, so hidden). June: Ruben's 2nd choice.
      expect(within(trend).getByRole('button', { name: /^April: 2 asking/ })).toBeInTheDocument()
      expect(within(trend).getByRole('button', { name: /^June: 1 asking/ })).toBeInTheDocument()
      expect(within(trend).getByRole('button', { name: /^January: 0 asking/ })).toBeInTheDocument()
      await user.click(within(cal).getByRole('button', { name: /April 10: 2 requested, competing/ }))
      expect(within(within(cal).getByLabelText('Selected day')).getByText('Dice Hall')).toBeInTheDocument()
      await user.click(within(trend).getByRole('button', { name: /^June/ }))
      expect(within(cal).getByRole('heading', { name: 'June 2027' })).toBeInTheDocument()
    })

    it('opens the application from a name on the calendar', async () => {
      const user = userEvent.setup()
      localStorage.setItem('explorerApplications.view', 'calendar')
      renderWithRouter(<ExplorerApplications />)
      const cal = await screen.findByLabelText('Requested dates calendar')
      await user.click(within(cal).getAllByTitle(/Waterloo Games/)[0])
      await waitFor(() => expect(getApplication).toHaveBeenCalledWith(1))
    })
  })
})

describe('Needs event link filter', () => {
  it('shows only approved, published applications without an event link', async () => {
    localStorage.clear()
    getApplications.mockResolvedValue({
      applications: [
        { id: 1, first_name: 'Has', last_name: 'Link', status: 'approved', published_status: 'approved', event_url: 'https://sorcerytcg.com/events/a', event_date: '2027-04-10' },
        { id: 2, first_name: 'No', last_name: 'Link', status: 'approved', published_status: 'approved' },
        { id: 3, first_name: 'Still', last_name: 'Pending', status: 'pending' },
      ],
    })
    getPublishPreview.mockResolvedValue({ pending: { approved: 0, rejected: 0, withdrawn: 0, no_account: 0, total: 0 } })
    renderWithRouter(<ExplorerApplications />)
    expect(await screen.findByText('Has Link')).toBeInTheDocument()
    expect(screen.getByText(/Event linked/)).toBeInTheDocument()
    expect(screen.getByText('No event link yet')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Needs event link (1)' }))
    expect(screen.queryByText('Has Link')).not.toBeInTheDocument()
    expect(screen.queryByText('Still Pending')).not.toBeInTheDocument()
    expect(screen.getByText('No Link')).toBeInTheDocument()
  })
})

describe('Accepting new applications switch', () => {
  it('turns new applications off', async () => {
    localStorage.clear()
    getApplications.mockResolvedValue({ applications: [] })
    getPublishPreview.mockResolvedValue({ pending: { approved: 0, rejected: 0, withdrawn: 0, no_account: 0, total: 0 } })
    renderWithRouter(<ExplorerApplications />)
    const toggle = await screen.findByRole('switch', { name: 'Accepting new applications' })
    expect(toggle).toHaveAttribute('aria-checked', 'true')
    await userEvent.click(toggle)
    expect(setApplicationsOpen).toHaveBeenCalledWith(false)
    await waitFor(() => expect(toggle).toHaveAttribute('aria-checked', 'false'))
    expect(screen.getByText('Accepting new applications: Off')).toBeInTheDocument()
  })
})
