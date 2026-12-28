import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, renderWithRouter, userEvent, waitFor } from '@/test/test-utils'

vi.mock('@/api/explorerApplications', () => ({
  getBroadcastGroups: vi.fn(),
  sendBroadcast: vi.fn(),
}))

import { getBroadcastGroups, sendBroadcast } from '@/api/explorerApplications'
import MessageApplicantsModal from '../MessageApplicantsModal'

const GROUPS = [
  { value: 'all', label: 'Everyone who applied', people: 40, dms: 38, emails: 40, site: 40 },
  { value: 'approved', label: 'Approved Navigators', people: 12, dms: 12, emails: 11, site: 12 },
]

describe('MessageApplicantsModal', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    getBroadcastGroups.mockResolvedValue({ groups: GROUPS, sent: [] })
    sendBroadcast.mockResolvedValue({ sent: { people: 12, dms: 12, emails: 11, site: 12 } })
  })

  it('needs a subject, message and typed confirmation before sending', async () => {
    renderWithRouter(<MessageApplicantsModal onClose={() => {}} />)
    const sendButton = await screen.findByRole('button', { name: 'Send to 12 people' })
    expect(sendButton).toBeDisabled()

    await userEvent.type(screen.getByLabelText('Subject'), 'Timeline')
    await userEvent.type(screen.getByLabelText('Message'), 'Hi {{first_name}')
    expect(sendButton).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Type send to confirm'), 'send')
    expect(sendButton).toBeEnabled()
    await userEvent.click(sendButton)

    await waitFor(() => expect(sendBroadcast).toHaveBeenCalledWith({
      audience: 'approved', subject: 'Timeline', body: 'Hi {first_name}', confirm: 'send',
    }))
    expect(await screen.findByRole('status')).toHaveTextContent('Sent to 12 people')
  })
})
