import { post } from './client'

// Counts one visit to a page (once per visitor per day, on the server) and
// returns { views } with the page's all-time count.
// kind: top8_event | card | avatar | meta_report | year_review | store | coaching
export const recordView = (kind, id) => post(`/api/views/${kind}`, { id })
