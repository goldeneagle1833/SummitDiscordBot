import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'

vi.mock('@/api/fourCores', () => ({
  dismissFourCoresPrompt: vi.fn(() => Promise.resolve({ success: true })),
  fourCoresLinkHref: (p) => `/auth/fourcores/start?next=${encodeURIComponent(p)}`,
}))

import { dismissFourCoresPrompt } from '@/api/fourCores'
import FourCoresLinkBanner from '../FourCoresLinkBanner'

describe('FourCoresLinkBanner', () => {
  it('shows while not linked, links back to the Decks tab, and closes for good', () => {
    render(<FourCoresLinkBanner playerId="123" account={{ enabled: true, linked: false, prompt_dismissed: false }} />)
    expect(screen.getByText('Link Four Cores').getAttribute('href')).toContain('tab%3Ddecks')
    fireEvent.click(screen.getByLabelText('Dismiss'))
    expect(dismissFourCoresPrompt).toHaveBeenCalled()
    expect(screen.queryByText('Link Four Cores')).toBeNull()
  })

  it('hidden when linked, dismissed before, or linking is off', () => {
    for (const account of [
      { enabled: true, linked: true },
      { enabled: true, linked: false, prompt_dismissed: true },
      { enabled: false, linked: false },
      null,
    ]) {
      const { container, unmount } = render(<FourCoresLinkBanner playerId="123" account={account} />)
      expect(container.textContent).toBe('')
      unmount()
    }
  })
})
