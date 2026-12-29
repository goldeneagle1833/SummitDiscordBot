import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import WhereNext from '../WhereNext'

const show = (props) => render(
  <MemoryRouter><WhereNext imageFiles={[]} {...props} /></MemoryRouter>,
)
const hrefs = () => screen.getAllByRole('link').map((a) => a.getAttribute('href'))

describe('WhereNext', () => {
  it('offers the Avatar, its decks, the player and the event for an event deck', () => {
    show({ avatarName: 'Avatar of Air', playerName: 'Sky', eventName: 'Milano 2026' })
    expect(hrefs()).toEqual([
      '/avatar/Avatar%20of%20Air',
      '/top-8?avatar=Avatar%20of%20Air',
      '/top-8?q=Sky',
      '/top-8/Milano%202026',
    ])
  })

  it('points a deck with no event at the Meta Report and skips the player', () => {
    show({ avatarName: 'Sorcerer', playerName: 'Staff' })
    expect(hrefs()).toEqual(['/avatar/Sorcerer', '/top-8?avatar=Sorcerer', '/meta-report'])
  })

  it('still offers the Meta Report with no Avatar', () => {
    show({})
    expect(hrefs()).toEqual(['/meta-report'])
  })
})
