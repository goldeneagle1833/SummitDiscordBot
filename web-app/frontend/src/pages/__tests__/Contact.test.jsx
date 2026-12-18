import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, renderWithRouter, userEvent } from '@/test/test-utils'

vi.mock('@/api/contact', () => ({ sendContactMessage: vi.fn() }))

import { sendContactMessage } from '@/api/contact'
import Contact, { DISCORD_INVITE } from '../Contact'

describe('Contact', () => {
  beforeEach(() => { vi.clearAllMocks(); sendContactMessage.mockResolvedValue({ success: true }) })

  it('links to Discord, feedback and orders', () => {
    renderWithRouter(<Contact />)
    expect(screen.getByRole('heading', { name: 'Contact us' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Join our Discord/ })).toHaveAttribute('href', DISCORD_INVITE)
    expect(screen.getByRole('link', { name: 'Send feedback' })).toHaveAttribute('href', '/feedback')
    expect(screen.getByRole('link', { name: 'See your orders' })).toHaveAttribute('href', '/store/orders')
  })

  it('sends a message with the email, topic and order number', async () => {
    renderWithRouter(<Contact />)
    await userEvent.type(screen.getByLabelText(/Your email/), 'me@example.com')
    await userEvent.type(screen.getByLabelText(/Order number/), 'SUM-1')
    await userEvent.type(screen.getByLabelText(/Subject/), 'Late package')
    await userEvent.type(screen.getByLabelText(/Message/), 'Where is it?')
    await userEvent.click(screen.getByRole('button', { name: 'Send message' }))
    expect(sendContactMessage).toHaveBeenCalledWith({
      email: 'me@example.com', title: 'Store order: Late package',
      description: 'Order: SUM-1\n\nWhere is it?', website: '',
    })
    expect(await screen.findByText(/write back to me@example.com/)).toBeInTheDocument()
  })
})
