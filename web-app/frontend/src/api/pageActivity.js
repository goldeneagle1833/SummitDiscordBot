import { get } from './client'

// Admin > Page Activity: time on page, exits, next pages, clicks
export const getPageActivity = (days = 7, device = '') =>
  get(`/api/admin/page-activity?days=${days}${device ? `&device=${device}` : ''}`)

export const getPageActivityDetail = (page, days = 7, device = '') =>
  get(`/api/admin/page-activity/page?page=${encodeURIComponent(page)}&days=${days}${device ? `&device=${device}` : ''}`)
