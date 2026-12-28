import { describe, it, expect, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import SectionPills from '../SectionPills'

function Page() {
  const [more, setMore] = useState(false)
  return (
    <div>
      <SectionPills label="Deck sections" />
      <div data-pill="Stats">stats</div>
      <h4 data-pill="Minions">Minions</h4>
      <h4 data-pill="Minions">duplicate label is skipped</h4>
      <h4 data-pill="Atlas" id="custom-atlas">Atlas</h4>
      {more && <section data-pill="More decks">more</section>}
      <button type="button" onClick={() => setMore(true)}>load more</button>
    </div>
  )
}

describe('SectionPills', () => {
  it('makes one pill per marked section, in page order', async () => {
    render(<Page />)
    const nav = await screen.findByRole('navigation', { name: 'Deck sections' })
    expect([...nav.querySelectorAll('button')].map((b) => b.textContent)).toEqual(['Stats', 'Minions', 'Atlas'])
    expect(document.getElementById('section-stats')).not.toBeNull()
    expect(document.getElementById('custom-atlas')).not.toBeNull()
  })

  it('picks up sections that appear later', async () => {
    render(<Page />)
    await userEvent.click(screen.getByRole('button', { name: 'load more' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'More decks' })).toBeInTheDocument())
  })

  it('scrolls to the section that was tapped', async () => {
    window.scrollTo = vi.fn()
    render(<Page />)
    await userEvent.click(await screen.findByRole('button', { name: 'Atlas' }))
    await waitFor(() => expect(window.scrollTo).toHaveBeenCalled())
    expect(screen.getByRole('button', { name: 'Atlas' })).toHaveAttribute('aria-current', 'true')
  })
})
