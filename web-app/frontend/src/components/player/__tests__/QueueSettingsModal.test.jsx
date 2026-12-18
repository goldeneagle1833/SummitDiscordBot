import { describe, it, expect } from 'vitest'
import { formatWait, secondsToMax } from '../QueueSettingsModal'

describe('Skill matching range helpers', () => {
  it('formats waits', () => {
    expect(formatWait(null)).toBe(null)
    expect(formatWait(2)).toBe('instant')
    expect(formatWait(40)).toBe('40 s')
    expect(formatWait(120)).toBe('2 min')
    expect(formatWait(130)).toBe('2 min 10 s')
  })

  it('counts seconds to reach the max range (10 every 10 s)', () => {
    expect(secondsToMax(120, 400)).toBe(280)
    expect(secondsToMax(200, 200)).toBe(0)
  })
})
