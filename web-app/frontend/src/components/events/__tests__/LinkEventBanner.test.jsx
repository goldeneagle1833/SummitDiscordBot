import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

vi.mock('@/api/paperFinishes', () => ({ getEventLinkStatus: vi.fn() }))

import { getEventLinkStatus } from '@/api/paperFinishes'
import LinkEventBanner from '../LinkEventBanner'

const show = () => render(<MemoryRouter><LinkEventBanner folder="LinCon 2026" /></MemoryRouter>)

describe('LinkEventBanner', () => {
  beforeEach(() => {
    window.localStorage.clear()
  })

  it('offers to link the event, through the profile modal', async () => {
    getEventLinkStatus.mockResolvedValue({ available: true, logged_in: true, names: [], you: null })
    show()
    const link = await screen.findByRole('link', { name: 'Link this event' })
    expect(link.getAttribute('href')).toBe('/me/link-sorcery?event=LinCon%202026')
  })

  it('asks a logged-out visitor to log in, and can be hidden', async () => {
    getEventLinkStatus.mockResolvedValue({ available: true, logged_in: false, names: [], you: null })
    show()
    expect(await screen.findByRole('link', { name: 'Log in to link' })).toBeTruthy()
    fireEvent.click(screen.getByLabelText('Hide this prompt'))
    expect(screen.queryByText('Played in this event?')).toBeNull()
  })

  it('says so when the player is already in the event', async () => {
    getEventLinkStatus.mockResolvedValue({
      available: true, logged_in: true, names: [],
      you: { place: 3, label: null, players: 30, wins: 4, losses: 1, draws: 0 },
    })
    show()
    expect(await screen.findByText(/#3 of 30, 4-1/)).toBeTruthy()
  })

  it('shows nothing for an event without player names', async () => {
    getEventLinkStatus.mockResolvedValue({ available: false, names: [], you: null })
    const { container } = show()
    await Promise.resolve()
    expect(container.textContent).toBe('')
  })
})
