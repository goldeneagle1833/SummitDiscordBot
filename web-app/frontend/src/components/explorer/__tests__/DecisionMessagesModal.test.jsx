import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, renderWithRouter, userEvent, waitFor } from '@/test/test-utils'

vi.mock('@/api/explorerApplications', () => ({
  getDecisionMessages: vi.fn(),
  saveDecisionMessages: vi.fn(),
}))

import { getDecisionMessages, saveDecisionMessages } from '@/api/explorerApplications'
import DecisionMessagesModal, { fillPlaceholders } from '../DecisionMessagesModal'

const MESSAGES = {
  approved: { subject: 'Approved!', body: 'Great news {first_name}! Join https://discord.gg/x' },
  rejected: { subject: 'Sorry', body: 'Not this time.' },
}

describe('DecisionMessagesModal', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    getDecisionMessages.mockResolvedValue({
      messages: MESSAGES, defaults: MESSAGES, placeholders: ['first_name', 'store', 'link'],
    })
    saveDecisionMessages.mockImplementation(async (m) => ({ messages: m }))
  })

  it('fills placeholders for the preview and leaves unknown ones', () => {
    expect(fillPlaceholders('Hi {first_name} at {store} {other}')).toBe('Hi Ruben at Waterloo Games {other}')
  })

  it('edits and saves the approved message', async () => {
    renderWithRouter(<DecisionMessagesModal onClose={() => {}} />)
    const body = await screen.findByLabelText('Message')
    expect(screen.getByText('Great news Ruben! Join https://discord.gg/x')).toBeInTheDocument()
    await userEvent.clear(body)
    await userEvent.type(body, 'Welcome!')
    await userEvent.click(screen.getByRole('button', { name: 'Save messages' }))
    await waitFor(() => expect(saveDecisionMessages).toHaveBeenCalledWith({
      ...MESSAGES, approved: { subject: 'Approved!', body: 'Welcome!' },
    }))
    expect(await screen.findByText('Saved.')).toBeInTheDocument()
  })

  it('switches to the rejected message', async () => {
    renderWithRouter(<DecisionMessagesModal onClose={() => {}} />)
    await screen.findByLabelText('Message')
    await userEvent.click(screen.getByRole('tab', { name: 'Rejected' }))
    expect(screen.getByLabelText('Message')).toHaveValue('Not this time.')
  })
})
