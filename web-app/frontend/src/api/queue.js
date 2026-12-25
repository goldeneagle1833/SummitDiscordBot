import { get, post, del } from './client'

// The logged-in player's queues ({ membership, queues: [{ type, label, joined, waiting_count, voice_choices, ... }], result })
export const getQueueStatus = () => get('/api/queue/status')

// Join one queue with a Deck Rec deck; returns the same shape as getQueueStatus
export const joinQueue = ({ deckId, queueType, voice, voiceFlexible, durationMinutes }) =>
  post('/api/queue/join', {
    deck_id: deckId,
    queue_type: queueType,
    voice,
    voice_flexible: Boolean(voiceFlexible),
    duration_minutes: durationMinutes,
  })

// Leave every queue (like Leave in Discord); returns the same shape as getQueueStatus
export const leaveQueues = () => del('/api/queue')
