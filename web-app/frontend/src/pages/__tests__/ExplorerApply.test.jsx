import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, renderWithRouter, userEvent, waitFor } from '@/test/test-utils'

vi.mock('@/api/explorerApplications', () => ({
  submitApplication: vi.fn(),
  getMyApplication: vi.fn(),
  updateMyApplication: vi.fn(),
  setMyEventLink: vi.fn(),
  getApplicationsOpen: vi.fn(() => Promise.resolve({ open: true })),
  getMyFee: vi.fn(() => Promise.resolve({ fee: { due: false } })),
  payMyFee: vi.fn(),
}))

vi.mock('@/context/AuthContext', () => ({ useAuth: vi.fn() }))

import {
  submitApplication,
  getMyApplication,
  updateMyApplication,
  getApplicationsOpen,
} from '@/api/explorerApplications'
import { useAuth } from '@/context/AuthContext'
import ExplorerApply from '../ExplorerApply'

const discordUser = { id: '555', username: 'Rubonic', auth_provider: 'discord' }

async function fillRequiredFields(user) {
  await user.type(screen.getByLabelText(/First name/), 'Ruben')
  await user.type(screen.getByLabelText(/Last name/), 'Sanchez')
  await user.type(screen.getByLabelText(/Email address/), 'rubonic@example.com')
  await user.type(screen.getByLabelText(/City or town/), 'Mechanicsville')
  await user.type(screen.getByLabelText(/State or province/), 'Virginia')
  await user.type(screen.getByLabelText(/Name of the LGS/), 'Waterloo Games')
  await user.type(
    screen.getByLabelText(/store's page on sorcerytcg.com/),
    'https://sorcerytcg.com/stores/abc123',
  )
  await user.click(screen.getByRole('checkbox', { name: /I have read the summary/ }))
}

describe('ExplorerApply page', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useAuth.mockReturnValue({ user: discordUser, loading: false })
    getMyApplication.mockResolvedValue({ application: null })
    submitApplication.mockResolvedValue({ application_id: 1 })
    updateMyApplication.mockResolvedValue({ application: { id: 1, status: 'pending' } })
  })

  it('asks for the store page on sorcerytcg.com and links the directory', async () => {
    renderWithRouter(<ExplorerApply />)
    expect(await screen.findByLabelText(/store's page on sorcerytcg.com/)).toBeRequired()
    expect(screen.getByRole('link', { name: /store directory/ }))
      .toHaveAttribute('href', 'https://sorcerytcg.com/stores')
  })

  it('refuses a store link that is not a sorcerytcg.com store page', async () => {
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApply />)
    await screen.findByLabelText(/First name/)
    await fillRequiredFields(user)
    const link = screen.getByLabelText(/store's page on sorcerytcg.com/)
    await user.clear(link)
    await user.type(link, 'https://www.facebook.com/waterloogames')

    expect(screen.getByText(/doesn’t look like a sorcerytcg.com store page/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Submit Application/ }))
    expect(submitApplication).not.toHaveBeenCalled()
  })

  it('lets them say the store is not listed instead', async () => {
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApply />)
    await screen.findByLabelText(/First name/)
    await fillRequiredFields(user)
    await user.click(screen.getByRole('checkbox', { name: /isn't listed on sorcerytcg.com/ }))

    const link = screen.getByLabelText(/store's page on sorcerytcg.com/)
    expect(link).toBeDisabled()
    expect(link).not.toBeRequired()

    await user.click(screen.getByRole('button', { name: /Submit Application/ }))
    await waitFor(() => expect(submitApplication).toHaveBeenCalled())
    expect(submitApplication.mock.calls[0][0].lgs_url).toBe('not registered')
  })

  it('asks anonymous visitors to log in with Discord', async () => {
    useAuth.mockReturnValue({ user: false, loading: false })
    renderWithRouter(<ExplorerApply />)
    expect(
      await screen.findByRole('link', { name: 'Log in with Discord' })
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Submit Application/ })).toBeNull()
  })

  it('lets Google users apply too', async () => {
    useAuth.mockReturnValue({
      user: { id: 'google_1', username: 'Some Googler', auth_provider: 'google' },
      loading: false,
    })
    renderWithRouter(<ExplorerApply />)
    expect(await screen.findByLabelText(/First name/)).toBeInTheDocument()
  })

  it('does not guess a Discord handle for a Google user', async () => {
    useAuth.mockReturnValue({
      user: { id: 'google_1', username: 'Some Googler', auth_provider: 'google' },
      loading: false,
    })
    renderWithRouter(<ExplorerApply />)
    // Their Google display name is not their Discord handle, so leave it blank.
    expect(await screen.findByLabelText(/Discord handle/)).toHaveValue('')
  })

  it('prefills the Discord handle from the session', async () => {
    renderWithRouter(<ExplorerApply />)
    await waitFor(() =>
      expect(screen.getByLabelText(/Discord handle/)).toHaveValue('Rubonic')
    )
  })

  it('submits the application and confirms', async () => {
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApply />)
    await screen.findByLabelText(/First name/)

    await fillRequiredFields(user)
    await user.click(screen.getByRole('button', { name: /Submit Application/ }))

    await waitFor(() => expect(submitApplication).toHaveBeenCalled())
    const payload = submitApplication.mock.calls[0][0]
    expect(payload).toMatchObject({
      first_name: 'Ruben',
      last_name: 'Sanchez',
      email: 'rubonic@example.com',
      city: 'Mechanicsville',
      state: 'Virginia',
      lgs_name: 'Waterloo Games',
      read_navigator_role: true,
    })
    expect(await screen.findByText(/your application is in/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Submit another application' })).toBeInTheDocument()
  })

  it('lists their applications with a button to submit another', async () => {
    getMyApplication.mockResolvedValue({
      applications: [
        { id: 2, status: 'pending', editable: true, lgs_name: 'Second Store', first_name: 'Ruben',
          last_name: 'Sanchez', email: 'r@example.com', city: 'Richmond' },
        { id: 1, status: 'approved', editable: false, lgs_name: 'Waterloo Games' },
      ],
    })
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApply />)

    expect(await screen.findByText('Your applications')).toBeInTheDocument()
    expect(screen.getByText('Second Store')).toBeInTheDocument()
    expect(screen.getByText('Waterloo Games')).toBeInTheDocument()
    expect(screen.getByText('Approved')).toBeInTheDocument()
    // Only the undecided one can still be edited.
    expect(screen.getAllByRole('button', { name: 'Edit' })).toHaveLength(1)

    await user.click(screen.getByRole('button', { name: 'Submit another application' }))
    // A blank application, with their contact details carried over.
    expect(await screen.findByLabelText(/First name/)).toHaveValue('Ruben')
    expect(screen.getByLabelText(/Email address/)).toHaveValue('r@example.com')
    expect(screen.getByLabelText(/City or town/)).toHaveValue('')
    expect(screen.getByLabelText(/Name of the LGS/)).toHaveValue('')
    expect(screen.getByRole('button', { name: /Submit Application/ })).toBeInTheDocument()
  })

  it('submits a second application as a new one', async () => {
    getMyApplication.mockResolvedValue({
      applications: [{ id: 1, status: 'pending', editable: true, lgs_name: 'Waterloo Games' }],
    })
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApply />)

    await user.click(await screen.findByRole('button', { name: 'Submit another application' }))
    await fillRequiredFields(user)
    await user.click(screen.getByRole('button', { name: /Submit Application/ }))

    await waitFor(() => expect(submitApplication).toHaveBeenCalled())
    expect(updateMyApplication).not.toHaveBeenCalled()
  })

  it('reopens the answers for editing when an application is still open', async () => {
    getMyApplication.mockResolvedValue({
      application: {
        id: 1, status: 'pending', editable: true, first_name: 'Ruben', city: 'Mechanicsville',
      },
    })
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApply />)

    await user.click(await screen.findByRole('button', { name: 'Edit' }))
    expect(await screen.findByText(/You have already applied/)).toBeInTheDocument()
    // Prefilled from what they sent, not a blank form.
    await waitFor(() => expect(screen.getByLabelText(/First name/)).toHaveValue('Ruben'))
    expect(screen.getByLabelText(/City or town/)).toHaveValue('Mechanicsville')
    expect(screen.getByRole('button', { name: /Update Application/ })).toBeInTheDocument()
  })

  it('explains when an admin already started their application', async () => {
    getMyApplication.mockResolvedValue({
      application: {
        id: 7, status: 'pending', editable: true, source: 'admin_added', first_name: 'Kiel',
      },
    })
    renderWithRouter(<ExplorerApply />)

    expect(
      await screen.findByText(/An Explorer admin has already started an application for you/)
    ).toBeInTheDocument()
    expect(screen.queryByText(/You have already applied/)).not.toBeInTheDocument()
    await waitFor(() => expect(screen.getByLabelText(/First name/)).toHaveValue('Kiel'))
    expect(screen.getByRole('button', { name: /Update Application/ })).toBeInTheDocument()
  })

  it('saves an edit through the update endpoint', async () => {
    getMyApplication.mockResolvedValue({
      application: {
        id: 1, status: 'pending', first_name: 'Ruben', last_name: 'Sanchez',
        email: 'r@example.com', city: 'Mechanicsville', state: 'Virginia',
        lgs_name: 'Waterloo Games', lgs_url: 'https://sorcerytcg.com/stores/abc123',
        read_navigator_role: true,
      },
    })
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApply />)

    await user.click(await screen.findByRole('button', { name: 'Edit' }))
    const city = await screen.findByLabelText(/City or town/)
    // Wait for the prefill to land before editing, or it overwrites the change.
    await waitFor(() => expect(city).toHaveValue('Mechanicsville'))
    await user.clear(city)
    await user.type(city, 'Richmond')
    await user.click(screen.getByRole('button', { name: /Update Application/ }))

    await waitFor(() => expect(updateMyApplication).toHaveBeenCalled())
    expect(updateMyApplication.mock.calls[0][0]).toBe(1)
    expect(updateMyApplication.mock.calls[0][1].city).toBe('Richmond')
    expect(submitApplication).not.toHaveBeenCalled()
    expect(await screen.findByText(/application has been updated/)).toBeInTheDocument()
  })

  it('shows a published decision read-only', async () => {
    getMyApplication.mockResolvedValue({
      application: { id: 1, status: 'approved', editable: false, first_name: 'Ruben' },
    })
    renderWithRouter(<ExplorerApply />)

    expect(await screen.findByText(/has made its decision/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Submit another application' })).toBeInTheDocument()
    expect(screen.getByText('Approved')).toBeInTheDocument()
    expect(screen.getByText(/Congratulations/)).toBeInTheDocument()
    expect(screen.queryByLabelText(/First name/)).toBeNull()
  })

  it('shows a rejection kindly', async () => {
    getMyApplication.mockResolvedValue({
      application: { id: 1, status: 'rejected', editable: false, first_name: 'Ruben' },
    })
    renderWithRouter(<ExplorerApply />)

    expect(await screen.findByText('Not accepted')).toBeInTheDocument()
    expect(screen.getByText(/weren't able to accept/)).toBeInTheDocument()
  })

  it('surfaces a submission error', async () => {
    submitApplication.mockRejectedValue(new Error('Missing required field(s): city'))
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApply />)
    await screen.findByLabelText(/First name/)

    await fillRequiredFields(user)
    await user.click(screen.getByRole('button', { name: /Submit Application/ }))

    expect(
      await screen.findByText('Missing required field(s): city')
    ).toBeInTheDocument()
  })

  it('sends the picked dates and timing notes', async () => {
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApply />)
    await screen.findByLabelText(/First name/)

    await fillRequiredFields(user)
    await user.type(screen.getByLabelText('First choice'), '2027-04-10')
    await user.type(screen.getByLabelText('Third choice'), '2027-09-18')
    await user.type(screen.getByLabelText(/Anything else about timing/), 'June works too')
    await user.click(screen.getByRole('button', { name: /Submit Application/ }))

    await waitFor(() => expect(submitApplication).toHaveBeenCalled())
    const payload = submitApplication.mock.calls[0][0]
    expect(payload.proposed_date_list).toEqual(['2027-04-10', '', '2027-09-18'])
    expect(payload.proposed_dates_notes).toBe('June works too')
  })

  it('fills the date pickers when editing an application', async () => {
    getMyApplication.mockResolvedValue({
      applications: [{
        id: 7, status: 'pending', editable: true, source: 'application',
        read_navigator_role: 1, first_name: 'Ruben', lgs_url: 'not registered',
        proposed_date_list: ['2027-06-12'], proposed_dates_notes: 'or mid-July',
      }],
    })
    const user = userEvent.setup()
    renderWithRouter(<ExplorerApply />)
    await user.click(await screen.findByRole('button', { name: /Edit/ }))

    expect(screen.getByLabelText('First choice')).toHaveValue('2027-06-12')
    expect(screen.getByLabelText('Second choice')).toHaveValue('')
    expect(screen.getByLabelText(/Anything else about timing/)).toHaveValue('or mid-July')
  })
})

describe('ExplorerApply when new applications are closed', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    getApplicationsOpen.mockResolvedValueOnce({ open: false })
  })

  it('shows the closed notice instead of the form', async () => {
    useAuth.mockReturnValue({ user: discordUser, loading: false })
    getMyApplication.mockResolvedValue({ application: null })
    renderWithRouter(<ExplorerApply />)
    expect(await screen.findByText(/not taking new applications right now/)).toBeInTheDocument()
    expect(screen.queryByLabelText(/First name/)).not.toBeInTheDocument()
  })

  it('still lists an existing application without a Submit another button', async () => {
    useAuth.mockReturnValue({ user: discordUser, loading: false })
    const app = { id: 4, status: 'pending', editable: true, lgs_name: 'Waterloo Games', first_name: 'Ruben', read_navigator_role: true }
    getMyApplication.mockResolvedValue({ application: app, applications: [app] })
    renderWithRouter(<ExplorerApply />)
    expect(await screen.findByText('Waterloo Games')).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Submit another application' })).not.toBeInTheDocument())
    expect(screen.getByRole('button', { name: 'Edit' })).toBeInTheDocument()
  })
})
