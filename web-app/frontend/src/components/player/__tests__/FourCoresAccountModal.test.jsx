import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'

vi.mock('@/api/fourCores', () => ({
  getFourCoresAccount: vi.fn(),
  unlinkFourCores: vi.fn(),
  fourCoresLinkHref: (p) => `/auth/fourcores/start?next=${encodeURIComponent(p)}`,
}))

import { getFourCoresAccount } from '@/api/fourCores'
import FourCoresAccountModal from '../FourCoresAccountModal'

describe('FourCoresAccountModal', () => {
  beforeEach(() => vi.clearAllMocks())

  it('offers Link Four Cores that comes back to the profile', async () => {
    getFourCoresAccount.mockResolvedValue({ enabled: true, linked: false })
    render(<FourCoresAccountModal returnPath="/player/123" onClose={() => {}} />)
    const link = await screen.findByText('Link Four Cores')
    expect(link.closest('a').getAttribute('href')).toBe('/auth/fourcores/start?next=%2Fplayer%2F123')
  })

  it('shows the linked username with Unlink, and the result of the trip back', async () => {
    getFourCoresAccount.mockResolvedValue({ enabled: true, linked: true, username: 'michael' })
    render(<FourCoresAccountModal returnPath="/player/123" result="linked" onClose={() => {}} />)
    await waitFor(() => expect(screen.getByText('michael')).toBeTruthy())
    expect(screen.getByText('Unlink')).toBeTruthy()
    expect(screen.getByText(/Four Cores is linked/)).toBeTruthy()
  })
})
