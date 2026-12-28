import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, renderWithRouter, userEvent, waitFor } from '@/test/test-utils'

vi.mock('@/api/explorerApplications', () => ({
  getFees: vi.fn(),
  confirmFee: vi.fn(),
  undoConfirmFee: vi.fn(),
  setFeeCheckers: vi.fn(),
}))

import { getFees, confirmFee, setFeeCheckers } from '@/api/explorerApplications'
import ExplorerFees from '../ExplorerFees'

const fee = (over) => ({
  application_id: 1, store: 'Waterloo Games', navigator: 'Ruben Sanchez', discord_handle: 'rubonic',
  city: 'Waterloo', state: 'IA', event_date: '2099-04-10', player_count: 14, amount_cents: 14000,
  status: 'paid', reminders_sent: 0, ...over,
})

const data = {
  fees: [
    fee(),
    fee({ application_id: 2, store: 'Dragon Den', status: 'unpaid', amount_cents: 9000, player_count: 9, reminders_sent: 2, last_reminder_on: '2099-04-13' }),
    fee({ application_id: 3, store: 'Old Fort', status: 'confirmed', confirmed_by: 'Tim', amount_cents: 5000 }),
  ],
  admins: [{ discord_user_id: '111', display_name: 'Tim' }, { discord_user_id: '222', display_name: 'Kiel' }],
  checkers: ['111'],
  per_player_cents: 1000,
  stripe_ready: true,
}

describe('ExplorerFees admin page', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    getFees.mockResolvedValue(structuredClone(data))
  })

  it('shows totals and the fees that need action', async () => {
    renderWithRouter(<ExplorerFees />)
    expect(await screen.findByText('Waterloo Games')).toBeInTheDocument()
    expect(screen.getByText('Dragon Den')).toBeInTheDocument()
    expect(screen.queryByText('Old Fort')).not.toBeInTheDocument()
    expect(screen.getByText('Still owed').nextSibling).toHaveTextContent('$90')
    expect(screen.getByText(/2 reminders sent/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Confirmed' }))
    expect(screen.getByText('Old Fort')).toBeInTheDocument()
  })

  it('confirms a payment after asking', async () => {
    confirmFee.mockResolvedValue({ fee: fee({ status: 'confirmed', confirmed_by: 'Kiel' }) })
    renderWithRouter(<ExplorerFees />)
    const buttons = await screen.findAllByRole('button', { name: 'Confirm payment received' })
    await userEvent.click(buttons[0])
    expect(screen.getByText(/Did \$140 from Ruben Sanchez arrive/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Yes, confirm $140' }))
    expect(confirmFee).toHaveBeenCalledWith(1, '')
    await waitFor(() => expect(screen.queryByText('Waterloo Games')).not.toBeInTheDocument())
  })

  it('saves payment checkers', async () => {
    setFeeCheckers.mockResolvedValue({ checkers: ['111', '222'] })
    renderWithRouter(<ExplorerFees />)
    await userEvent.click(await screen.findByRole('checkbox', { name: 'Kiel' }))
    await userEvent.click(screen.getByRole('button', { name: 'Save checkers' }))
    expect(setFeeCheckers).toHaveBeenCalledWith(['111', '222'])
    expect(await screen.findByText('Saved')).toBeInTheDocument()
  })
})
