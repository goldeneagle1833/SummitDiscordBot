import { describe, expect, it } from 'vitest'
import { activityBadge, activityKind } from '../GuildDetail'

describe('guild activity feed', () => {
  it('sorts items into the filter tabs', () => {
    expect(activityKind({ kind: 'game' })).toBe('games')
    expect(activityKind({ kind: 'milestone', action: 'streak' })).toBe('wins')
    expect(activityKind({ kind: 'event', action: 'achievement' })).toBe('wins')
    expect(activityKind({ kind: 'event', action: 'join' })).toBe('people')
  })

  it('tags rival games, streaks and new members', () => {
    expect(activityBadge({ kind: 'game', rival: true, won: true })).toBe('Rival win')
    expect(activityBadge({ kind: 'game', rival: true, won: false })).toBe('Rival loss')
    expect(activityBadge({ kind: 'game', internal: true })).toBe('Group practice')
    expect(activityBadge({ kind: 'game', won: true })).toBeNull()
    expect(activityBadge({ kind: 'milestone', action: 'streak' })).toBe('Hot streak')
    expect(activityBadge({ kind: 'milestone', action: 'wins' })).toBe('Milestone')
    expect(activityBadge({ kind: 'event', action: 'join' })).toBe('New member')
  })
})
