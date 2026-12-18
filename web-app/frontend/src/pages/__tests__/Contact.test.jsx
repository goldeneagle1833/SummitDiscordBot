import { describe, it, expect } from 'vitest'
import { screen, renderWithRouter } from '@/test/test-utils'
import Contact, { DISCORD_INVITE } from '../Contact'

describe('Contact', () => {
  it('links to Discord, feedback and orders', () => {
    renderWithRouter(<Contact />)
    expect(screen.getByRole('heading', { name: 'Contact us' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Join our Discord/ })).toHaveAttribute('href', DISCORD_INVITE)
    expect(screen.getByRole('link', { name: 'Send feedback' })).toHaveAttribute('href', '/feedback')
    expect(screen.getByRole('link', { name: 'See your orders' })).toHaveAttribute('href', '/store/orders')
  })
})
