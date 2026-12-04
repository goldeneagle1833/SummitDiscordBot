import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { DecayTag } from '../DecayTag'

describe('DecayTag', () => {
  it('shows points lost to inactivity', () => {
    render(<DecayTag decay={30} />)
    expect(screen.getByTestId('decay-tag')).toHaveTextContent('-30 idle')
  })

  it('warns a day or two before decay starts', () => {
    render(<DecayTag decay={0} inDays={2} />)
    expect(screen.getByTestId('decay-soon-tag')).toHaveTextContent('decays in 2d')
  })

  it('shows a paused tag when an admin paused decay', () => {
    render(<DecayTag decay={0} inDays={1} paused />)
    expect(screen.getByTestId('decay-paused-tag')).toHaveTextContent('decay paused')
  })

  it('keeps points already lost on a paused tag', () => {
    render(<DecayTag decay={20} paused />)
    expect(screen.getByTestId('decay-paused-tag')).toHaveTextContent('-20 idle · paused')
  })

  it('renders nothing for an active entry', () => {
    const { container } = render(<DecayTag decay={0} inDays={null} />)
    expect(container).toBeEmptyDOMElement()
  })
})
