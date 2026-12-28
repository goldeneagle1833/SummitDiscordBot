import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, renderWithRouter, userEvent } from '@/test/test-utils'

vi.mock('@/api/store', async () => {
  const actual = await vi.importActual('@/api/store')
  return { ...actual, adminGetOrderMessages: vi.fn(), adminMessageBuyer: vi.fn() }
})

import { adminGetOrderMessages, adminMessageBuyer } from '@/api/store'
import MessageBuyer from '../MessageBuyer'

const ORDER = {
  id: 5, order_number: 'SUM-20261218-ABC123', ship_name: 'test buyer', username: 'tester',
  ship_line1: '1 Main St', ship_city: 'Columbus', ship_state: 'OH', ship_postal: '43201',
  tracking_number: '9400111', tracking_carrier: 'USPS',
}

describe('MessageBuyer', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    adminGetOrderMessages.mockResolvedValue({
      email: 'buyer@example.com', email_configured: true, discord_buyer: true,
      messages: [{ id: 1, channel: 'email', subject: 'Receipt for order', body: 'Thanks', status: 'sent', created_at: '2026-12-18T12:00:00Z' }],
    })
    adminMessageBuyer.mockResolvedValue({ success: true, result: { email: 'sent', site: 'sent', discord: 'queued' }, messages: [] })
  })

  it('fills a template and sends by email and site', async () => {
    renderWithRouter(<MessageBuyer order={ORDER} onClose={() => {}} />)
    expect(await screen.findByText('To buyer@example.com')).toBeInTheDocument()
    expect(screen.getByText('Receipt for order')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Shipped' }))
    expect(screen.getByDisplayValue('Order SUM-20261218-ABC123 is on the way')).toBeInTheDocument()
    expect(screen.getByLabelText('Message').value).toContain('USPS: 9400111')
    expect(screen.getByLabelText('Message').value).toContain('Hi Test,')
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))
    expect(adminMessageBuyer).toHaveBeenCalledWith(5, expect.objectContaining({ email: true, in_app: true }))
    expect(await screen.findByText(/Email sent/)).toBeInTheDocument()
  })

  it('turns email off when the order has no email', async () => {
    adminGetOrderMessages.mockResolvedValue({ email: null, email_configured: true, discord_buyer: false, messages: [] })
    renderWithRouter(<MessageBuyer order={ORDER} onClose={() => {}} />)
    expect(await screen.findByText('No email on this order')).toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: /Email from the store/ })).toBeDisabled()
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))
    expect(adminMessageBuyer).toHaveBeenCalledWith(5, expect.objectContaining({ email: false, in_app: true }))
  })
})
