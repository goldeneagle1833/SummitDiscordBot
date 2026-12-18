import { describe, it, expect, vi, beforeEach } from 'vitest'
import userEvent from '@testing-library/user-event'
import { screen, renderWithRouter } from '@/test/test-utils'

vi.mock('@/api/coaching', async () => {
  const actual = await vi.importActual('@/api/coaching')
  return {
    ...actual,
    getMyCoachApplication: vi.fn(),
    submitCoachApplication: vi.fn(),
    withdrawCoachApplication: vi.fn(),
  }
})
vi.mock('@/api/paperFinishes', () => ({ getPlayerPaperEvents: vi.fn().mockResolvedValue({ events: [] }) }))

import { getMyCoachApplication, submitCoachApplication } from '@/api/coaching'
import CoachApplication from '../CoachApplication'

const META = {
  is_coach: false,
  questions: [
    { key: 'about', label: 'Who are you?', max: 1500, required: true },
    { key: 'finishes', label: 'Tournament finishes', max: 2000, required: true },
    { key: 'feedback_focus', label: 'What feedback would you give players?', max: 2000, required: true },
    { key: 'scenario', label: 'A player sends you a replay of a game they lost. What do you do?', max: 2000, required: true },
  ],
  formats: ['Constructed', 'Limited'],
  delivery: ['written', 'replay', 'live'],
}
const USER = { user_id: '444', username: 'Bea' }

describe('CoachApplication', () => {
  beforeEach(() => vi.clearAllMocks())

  it('asks logged-out visitors to log in', () => {
    renderWithRouter(<CoachApplication user={null} />)
    expect(screen.getByText('Become a Summit coach')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Log in with Discord to apply' })).toBeInTheDocument()
  })

  it('sends the answers, formats and coaching ways', async () => {
    getMyCoachApplication.mockResolvedValueOnce({ ...META, application: null })
      .mockResolvedValueOnce({ ...META, application: { id: 1, status: 'pending', created_at: '2026-12-18T00:00:00Z', updated_at: '2026-12-18T00:00:00Z' } })
    submitCoachApplication.mockResolvedValue({})
    renderWithRouter(<CoachApplication user={USER} />)
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Who are you?'), 'Long time player')
    await user.type(screen.getByLabelText('Tournament finishes'), '1st Ohio Regional')
    await user.click(screen.getByRole('button', { name: 'Limited' }))
    await user.click(screen.getByRole('button', { name: /Live sessions/ }))
    await user.click(screen.getByRole('button', { name: 'Send application' }))
    expect(submitCoachApplication).toHaveBeenCalledWith(expect.objectContaining({
      display_name: 'Bea', about: 'Long time player', finishes: '1st Ohio Regional',
      formats: ['Limited'], delivery: ['live'],
    }))
    expect(await screen.findByText('Application sent')).toBeInTheDocument()
  })

  it('shows the note on a turned-down application and lets them apply again', async () => {
    getMyCoachApplication.mockResolvedValue({ ...META, application: {
      id: 2, status: 'rejected', admin_note: 'Come back after another event',
      created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-01T00:00:00Z',
      display_name: 'Bea', formats: ['Constructed'], delivery: ['written'], about: 'Me',
    } })
    renderWithRouter(<CoachApplication user={USER} />)
    expect(await screen.findByText(/Come back after another event/)).toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole('button', { name: 'Apply again' }))
    expect(screen.getByLabelText('Who are you?')).toHaveValue('Me')
  })
})
