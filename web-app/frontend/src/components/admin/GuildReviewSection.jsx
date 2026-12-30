import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { getGuildReviewQueue, reviewGuildMedia } from '@/api/guilds'
import Spinner from '@/components/ui/Spinner'

// Mod Tools > Guilds: approve or reject guild emblems, banners and videos
// before anyone else sees them; list of every guild for take-downs.
const KIND = { emblem: 'Emblem', banner: 'Banner', video: 'Video' }

function when(s) {
  if (!s) return ''
  return new Date(s.replace(' ', 'T') + 'Z').toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
}

export default function GuildReviewSection() {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const load = useCallback(() => {
    getGuildReviewQueue().then(setData).catch((e) => setError(e.message))
  }, [])
  useEffect(() => { load() }, [load])

  if (error) return <p className="text-sm text-red-400">{error}</p>
  if (!data) return <Spinner className="py-10" />

  return (
    <div className="space-y-6">
      <section className="space-y-3">
        <div>
          <h2 className="font-display text-xl text-secondary">Waiting for review ({data.pending.length})</h2>
          <p className="text-xs text-text-muted">Nobody but the group's leader and officers can see these until you approve them. Reject anything with nudity, gore, hate or that breaks the server rules.</p>
        </div>
        {data.pending.length === 0 ? (
          <p className="text-sm text-text-muted bg-bg-surface border border-dashed border-border rounded-lg p-6 text-center">Nothing to review.</p>
        ) : (
          <ul className="grid gap-3 sm:grid-cols-2">
            {data.pending.map((item) => <ReviewCard key={item.id} item={item} onDone={load} />)}
          </ul>
        )}
      </section>

      {data.recent.length > 0 && (
        <section className="space-y-2">
          <h2 className="font-display text-lg text-secondary">Recently reviewed</h2>
          <ul className="bg-bg-surface border border-border rounded-lg divide-y divide-border text-sm">
            {data.recent.map((r) => (
              <li key={r.id} className="px-3 py-2 flex flex-wrap gap-x-3 gap-y-0.5">
                <span className={r.status === 'approved' ? 'text-accent-green' : 'text-red-300'}>{r.status === 'approved' ? 'Approved' : r.status === 'removed' ? 'Taken down' : 'Rejected'}</span>
                <span>{KIND[r.kind]} for <Link to={`/groups/${r.guild_id}`} className="text-secondary hover:underline">{r.guild_name}</Link></span>
                <span className="text-text-muted">by {r.reviewed_by_name} · {when(r.reviewed_at)}</span>
                {r.reason && <span className="text-text-muted w-full text-xs">Reason: {r.reason}</span>}
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="space-y-2">
        <h2 className="font-display text-lg text-secondary">All groups ({data.guilds.length})</h2>
        <p className="text-xs text-text-muted">Open a group and use Manage to take down a picture or video, or disband it (members get your reason).</p>
        <ul className="bg-bg-surface border border-border rounded-lg divide-y divide-border text-sm">
          {data.guilds.map((g) => (
            <li key={g.id} className="px-3 py-2 flex items-center gap-3">
              <span className="font-mono text-xs text-text-muted w-12">[{g.tag}]</span>
              <Link to={`/groups/${g.id}?tab=manage`} className="flex-1 hover:text-secondary">{g.name}</Link>
              <span className="text-xs text-text-muted">{g.member_count} members</span>
            </li>
          ))}
        </ul>
      </section>
    </div>
  )
}

function ReviewCard({ item, onDone }) {
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const act = (action) => {
    setBusy(true)
    setError(null)
    reviewGuildMedia(item.id, action, reason).then(onDone).catch((e) => { setError(e.message); setBusy(false) })
  }
  return (
    <li className="bg-bg-surface border border-border rounded-lg overflow-hidden flex flex-col">
      <div className="bg-black/40 flex items-center justify-center">
        {item.kind === 'video' ? (
          <div className="aspect-video w-full">
            <iframe src={`https://www.youtube-nocookie.com/embed/${item.video_id}`} title="Video to review" className="w-full h-full" allowFullScreen />
          </div>
        ) : (
          <img src={item.preview} alt={`${KIND[item.kind]} to review`} className={item.kind === 'banner' ? 'w-full aspect-[3/1] object-cover' : 'h-40 w-40 object-cover my-3 rounded'} />
        )}
      </div>
      <div className="p-3 space-y-2 flex-1 flex flex-col">
        <p className="text-sm">
          <span className="font-semibold">{KIND[item.kind]}</span> for{' '}
          <Link to={`/groups/${item.guild_id}`} className="text-secondary hover:underline">{item.guild_name}</Link>{' '}
          <span className="text-text-muted">[{item.guild_tag}]</span>
        </p>
        <p className="text-xs text-text-muted">Sent by {item.submitted_by_name} · {when(item.submitted_at)}</p>
        {item.kind === 'video' && (
          <a href={`https://youtu.be/${item.video_id}`} target="_blank" rel="noreferrer" className="text-xs text-secondary hover:underline">Open on YouTube</a>
        )}
        <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} placeholder="Reason (sent to them if you reject)"
          className="w-full bg-bg-elevated border border-border rounded px-2.5 py-1.5 text-sm mt-auto" />
        <div className="flex gap-2">
          <button type="button" disabled={busy} onClick={() => act('approve')} className="flex-1 px-3 py-1.5 rounded-soft text-sm font-medium bg-accent-green text-white hover:opacity-90 disabled:opacity-40">Approve</button>
          <button type="button" disabled={busy} onClick={() => act('reject')} className="flex-1 px-3 py-1.5 rounded-soft text-sm font-medium bg-accent-red text-white hover:opacity-90 disabled:opacity-40">Reject</button>
        </div>
        {error && <p className="text-xs text-red-400">{error}</p>}
      </div>
    </li>
  )
}
