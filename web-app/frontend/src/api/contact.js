import { post } from './client'

// Contact us form: saved with the feedback items (type "contact"), never
// sent to the auto PR run. Staff get a Discord DM with the email.
export const sendContactMessage = ({ email, title, description, website }) =>
  post('/api/feedback/feedback', { type: 'contact', email, title, description, website })
