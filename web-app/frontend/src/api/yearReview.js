import { get } from './client'

// The logged-in player's own Year in Review: { years: [2026, ...], review }
export const getMyYearReview = (year) =>
  get(`/api/me/year-review${year ? `?year=${encodeURIComponent(year)}` : ''}`)
