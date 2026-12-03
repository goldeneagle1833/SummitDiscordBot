import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import ViewCount from '../ViewCount'

describe('ViewCount', () => {
  it('shows nothing until the count loads', () => {
    expect(render(<ViewCount count={null} />).container.textContent).toBe('')
  })
  it('reads "1 view" and "1,234 views"', () => {
    expect(render(<ViewCount count={1} />).container.textContent).toContain('1 view')
    expect(render(<ViewCount count={1234} />).container.textContent).toContain('1,234 views')
  })
})
