import { describe, it, expect, beforeEach } from 'vitest'
import {
  FEATURES_SEEN_KEY, isSiteLink, loadLocalFeatureSeen, saveLocalFeatureSeen, unseenFeatures,
} from '../siteFeatures'

describe('siteFeatures', () => {
  beforeEach(() => localStorage.clear())

  it('keeps only features newer than the seen id', () => {
    const features = [{ id: 3 }, { id: 2 }, { id: 1 }]
    expect(unseenFeatures(features, 0).map((f) => f.id)).toEqual([3, 2, 1])
    expect(unseenFeatures(features, 2).map((f) => f.id)).toEqual([3])
    expect(unseenFeatures(features, 3)).toEqual([])
    expect(unseenFeatures(undefined, 0)).toEqual([])
  })

  it('remembers the seen id in this browser', () => {
    expect(loadLocalFeatureSeen()).toBe(0)
    saveLocalFeatureSeen(7)
    expect(localStorage.getItem(FEATURES_SEEN_KEY)).toBe('7')
    expect(loadLocalFeatureSeen()).toBe(7)
    localStorage.setItem(FEATURES_SEEN_KEY, 'junk')
    expect(loadLocalFeatureSeen()).toBe(0)
  })

  it('tells site links from outside links', () => {
    expect(isSiteLink('/deck-rec')).toBe(true)
    expect(isSiteLink('//evil.com')).toBe(false)
    expect(isSiteLink('https://x.com')).toBe(false)
    expect(isSiteLink(null)).toBe(false)
  })
})
