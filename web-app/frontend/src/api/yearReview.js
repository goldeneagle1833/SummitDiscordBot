import { get, post } from './client'

// The logged-in player's own Year in Review: { years: [2026, ...], review }
export const getMyYearReview = (year) =>
  get(`/api/me/year-review${year ? `?year=${encodeURIComponent(year)}` : ''}`)

// { live, year, dismissed } for the profile notice
export const getYearReviewStatus = () => get('/api/me/year-review/status')
export const dismissYearReviewNotice = () => post('/api/me/year-review/dismiss')

// Count a share image or notice tap for Admin > Year in Review Stats (counts only)
export const trackYearReview = (kind, year) =>
  post('/api/me/year-review/track', { kind, year }).catch(() => {})
