import { describe, it, expect, vi, beforeEach } from 'vitest'
import userEvent from '@testing-library/user-event'
import { screen, renderWithRouter } from '@/test/test-utils'

vi.mock('@/api/coaching', async () => {
  const actual = await vi.importActual('@/api/coaching')
  return { ...actual, adminGetCoachApplications: vi.fn(), adminReviewCoachApplication: vi.fn() }
})
vi.mock('@/api/paperFinishes', () => ({ getPlayerPaperEvents: vi.fn().mockResolvedValue({ events: [] }) }))

import { adminGetCoachApplications } from '@/api/coaching'
import CoachApplicationsAdmin, { applicationForUser } from '../CoachApplicationsAdmin'

const base = { formats: ['Constructed'], delivery: ['written'], username: 'u', created_at: '2026-12-20T00:00:00Z' }
const DATA = {
  applications: [
    { ...base, id: 2, user_id: '20', display_name: 'Ann', status: 'approved', about: 'Ann answer',
      reviewed_at: '2026-12-21T00:00:00Z', reviewed_by_name: 'Bruce' },
    { ...base, id: 1, user_id: '10', display_name: 'Bo', status: 'rejected', about: 'Bo answer' },
  ],
  pending: 0,
  questions: [{ key: 'about', label: 'Who are you?' }],
  default_coach_percent: 65,
}

describe('CoachApplicationsAdmin', () => {
  beforeEach(() => vi.clearAllMocks())

  it('opens on Approved when nothing is waiting, so approved applications stay findable', async () => {
    adminGetCoachApplications.mockResolvedValue(DATA)
    renderWithRouter(<CoachApplicationsAdmin />)
    expect(await screen.findByRole('button', { name: 'Approved (1)' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText('Ann')).toBeInTheDocument()
    expect(screen.queryByText('Bo')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Show answers' }))
    expect(screen.getByText('Ann answer')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'All (2)' }))
    expect(screen.getByText('Bo')).toBeInTheDocument()
  })

  it('opens on Waiting when someone is waiting', async () => {
    adminGetCoachApplications.mockResolvedValue({
      ...DATA, pending: 1,
      applications: [{ ...base, id: 3, user_id: '30', display_name: 'Cy', status: 'pending' }, ...DATA.applications],
    })
    renderWithRouter(<CoachApplicationsAdmin />)
    expect(await screen.findByRole('button', { name: 'Waiting (1)' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText('Cy')).toBeInTheDocument()
    expect(screen.queryByText('Ann')).not.toBeInTheDocument()
  })

  it('finds a coach\'s approved application over newer ones', () => {
    const apps = [
      { id: 9, user_id: '20', status: 'withdrawn' },
      { id: 2, user_id: '20', status: 'approved' },
    ]
    expect(applicationForUser(apps, 20).id).toBe(2)
    expect(applicationForUser(apps, '99')).toBeNull()
  })
})
