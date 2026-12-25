import { describe, it, expect, vi } from 'vitest'
import { screen, fireEvent } from '@testing-library/react'
import { renderWithRouter } from '@/test/test-utils'
import PlayerHeader from '../PlayerHeader'
import { PaperFinishChip } from '../PaperFinishes'

describe('player header chips', () => {
  it('links a rating chip to that Avatar\'s standings', () => {
    renderWithRouter(
      <PlayerHeader data={{ name: 'Alice' }} playerId="1" eventFilter="current" pastEvents={[]} onEventChange={() => {}}
        avatarEntries={[{ avatar: 'Druid', event_elo: 1848, rank: 9 }]} />,
    )
    expect(screen.getByRole('link', { name: /Druid.*1848/ })).toHaveAttribute('href', '/avatars/top-players?avatar=Druid&event=current')
  })

  it('opens the Postseason tab from a badge that has no event page', () => {
    const onClick = vi.fn()
    renderWithRouter(<PaperFinishChip finish={{ manual: true, label: 'Winner', event: 'Local', title: 'Winner' }} onClick={onClick} />)
    fireEvent.click(screen.getByRole('button', { name: /Winner/ }))
    expect(onClick).toHaveBeenCalled()
  })
})
