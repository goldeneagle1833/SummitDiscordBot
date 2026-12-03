import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import usePageTitle from '@/hooks/usePageTitle'
import Spinner from '@/components/ui/Spinner'
import {
  adminListFeatures, createFeature, deleteFeature, setUpdateHidden, updateFeature,
} from '@/api/siteFeatures'
import { featureDate, updateTime } from '@/pages/NewFeatures'

const TITLE_MAX = 80
const BODY_MAX = 280
const EMPTY = { title: '', body: '', link: '' }

const inputClass = 'w-full bg-bg-base border border-border rounded-soft px-3 py-2 text-sm text-text-primary focus:outline-none focus:border-secondary'

// What the bar under the menu will look like
function BarPreview({ title, body, link }) {
  return (
    <div className="bg-secondary/10 border border-secondary/30 rounded-soft px-3 py-2.5 flex items-start gap-3 text-sm">
      <span className="shrink-0 mt-0.5 text-[10px] font-bold uppercase tracking-wider px-1.5 py-0.5 rounded bg-secondary text-bg-base">
        New feature
      </span>
      <span className="flex-1 min-w-0">
        <span className="font-semibold text-text-primary">{title || 'Your title'}</span>
        {body && <span className="text-text-muted"> · {body}</span>}
        {link && <span className="ml-2 text-secondary font-semibold whitespace-nowrap">Try it →</span>}
      </span>
      <span className="text-text-muted text-lg leading-none px-1">&times;</span>
    </div>
  )
}

function FeatureForm({ initial = EMPTY, submitLabel, onSubmit, onCancel }) {
  const [form, setForm] = useState({ ...EMPTY, ...initial, link: initial.link || '' })
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }))

  const submit = async (e) => {
    e.preventDefault()
    setSaving(true)
    setError('')
    try {
      await onSubmit({ title: form.title, body: form.body, link: form.link })
      if (!initial.id) setForm(EMPTY)
    } catch (err) {
      setError(err.message || 'Could not save')
    } finally {
      setSaving(false)
    }
  }

  return (
    <form onSubmit={submit} className="space-y-3">
      <label className="block">
        <span className="flex justify-between text-xs font-semibold text-text-muted mb-1">
          <span>Title</span><span>{form.title.length}/{TITLE_MAX}</span>
        </span>
        <input className={inputClass} value={form.title} maxLength={TITLE_MAX} onChange={set('title')}
          placeholder="Share buttons on Deck Rec" required />
      </label>
      <label className="block">
        <span className="flex justify-between text-xs font-semibold text-text-muted mb-1">
          <span>Short description (optional)</span><span>{form.body.length}/{BODY_MAX}</span>
        </span>
        <textarea className={`${inputClass} min-h-[70px]`} value={form.body} maxLength={BODY_MAX} onChange={set('body')}
          placeholder="Every deck page now has a Share button that copies a link with a preview." />
      </label>
      <label className="block">
        <span className="block text-xs font-semibold text-text-muted mb-1">Link (optional)</span>
        <input className={inputClass} value={form.link} onChange={set('link')}
          placeholder="/deck-rec or https://..." />
      </label>
      <div>
        <span className="block text-xs font-semibold text-text-muted mb-1">Preview</span>
        <BarPreview {...form} />
      </div>
      {error && <p className="text-sm text-red-400">{error}</p>}
      <div className="flex gap-2">
        <button type="submit" disabled={saving || !form.title.trim()}
          className="bg-brand-blue text-white hover:bg-brand-blue-light px-4 py-1.5 rounded-soft text-sm font-semibold disabled:opacity-50">
          {saving ? 'Saving…' : submitLabel}
        </button>
        {onCancel && (
          <button type="button" onClick={onCancel} className="px-4 py-1.5 rounded-soft text-sm text-text-muted hover:text-text border border-border">
            Cancel
          </button>
        )}
      </div>
    </form>
  )
}

function FeatureRow({ feature, onChanged, onDeleted }) {
  const [editing, setEditing] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [busy, setBusy] = useState(false)

  const toggleHidden = async () => {
    setBusy(true)
    try {
      const data = await updateFeature(feature.id, { hidden: !feature.hidden })
      onChanged(data.feature)
    } finally {
      setBusy(false)
    }
  }
  const remove = async () => {
    setBusy(true)
    try {
      await deleteFeature(feature.id)
      onDeleted(feature.id)
    } finally {
      setBusy(false)
    }
  }

  if (editing) {
    return (
      <li className="bg-bg-surface border border-secondary/40 rounded-soft p-4">
        <FeatureForm
          initial={feature}
          submitLabel="Save"
          onCancel={() => setEditing(false)}
          onSubmit={async (body) => {
            const data = await updateFeature(feature.id, body)
            onChanged(data.feature)
            setEditing(false)
          }}
        />
      </li>
    )
  }

  const btn = 'text-xs px-2.5 py-1 rounded border border-border hover:border-secondary/60 disabled:opacity-50'
  return (
    <li className={`bg-bg-surface border border-border rounded-soft p-4 ${feature.hidden ? 'opacity-60' : ''}`}>
      <div className="flex items-baseline justify-between gap-3">
        <span className="font-semibold text-text-primary">
          {feature.title}
          {feature.hidden && <span className="ml-2 text-[10px] font-bold uppercase px-1.5 py-0.5 rounded bg-bg-raised text-text-muted">Hidden</span>}
        </span>
        <span className="text-xs text-text-muted whitespace-nowrap">{featureDate(feature.created_at)}</span>
      </div>
      {feature.body && <p className="text-sm text-text-muted mt-1">{feature.body}</p>}
      {feature.link && <p className="text-xs text-secondary mt-1 break-all">{feature.link}</p>}
      <div className="flex flex-wrap gap-2 mt-3">
        <button type="button" className={btn} onClick={() => setEditing(true)} disabled={busy}>Edit</button>
        <button type="button" className={btn} onClick={toggleHidden} disabled={busy}>
          {feature.hidden ? 'Show' : 'Hide'}
        </button>
        {confirmDelete ? (
          <>
            <button type="button" className={`${btn} border-red-500/60 text-red-400`} onClick={remove} disabled={busy}>Yes, delete</button>
            <button type="button" className={btn} onClick={() => setConfirmDelete(false)} disabled={busy}>Keep</button>
          </>
        ) : (
          <button type="button" className={btn} onClick={() => setConfirmDelete(true)} disabled={busy}>Delete</button>
        )}
      </div>
    </li>
  )
}

// Merged PRs listed on /new-features automatically; hide any that shouldn't show
function RecentUpdates({ updates, hours, onToggle }) {
  return (
    <section>
      <h2 className="text-xs font-bold text-text-muted uppercase tracking-wider mb-1">Recent updates (automatic)</h2>
      <p className="text-sm text-text-muted mb-2">
        Every pull request merged in the last {hours} hours is listed on the New Features page by itself. These never
        show in the bar. Hide any you don't want players to see.
      </p>
      {updates.length === 0 ? (
        <p className="text-sm text-text-muted">Nothing merged in the last {hours} hours.</p>
      ) : (
        <ul className="bg-bg-surface border border-border rounded-soft divide-y divide-border">
          {updates.map((u) => (
            <li key={u.number} className={`px-4 py-2.5 flex items-center gap-3 text-sm ${u.hidden ? 'opacity-60' : ''}`}>
              <span className="flex-1 min-w-0">
                <span className="text-text-primary">{u.title}</span>
                {u.hidden && <span className="ml-2 text-[10px] font-bold uppercase px-1.5 py-0.5 rounded bg-bg-raised text-text-muted">Hidden</span>}
                <span className="block text-xs text-text-muted">PR #{u.number} · {updateTime(u.merged_at)}</span>
              </span>
              <button type="button" onClick={() => onToggle(u)}
                className="text-xs px-2.5 py-1 rounded border border-border hover:border-secondary/60 shrink-0">
                {u.hidden ? 'Show' : 'Hide'}
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

// Post the "New feature" bar that shows under the menu for everyone
export default function NewFeaturesAdmin() {
  usePageTitle('New Features')
  const [features, setFeatures] = useState(null)
  const [updates, setUpdates] = useState([])
  const [updateHours, setUpdateHours] = useState(96)
  const [error, setError] = useState('')

  useEffect(() => {
    adminListFeatures()
      .then((data) => {
        setFeatures(data.features || [])
        setUpdates(data.updates || [])
        if (data.update_hours) setUpdateHours(data.update_hours)
      })
      .catch((err) => setError(err.message || 'Could not load'))
  }, [])

  const toggleUpdate = async (u) => {
    const data = await setUpdateHidden(u.number, !u.hidden)
    setUpdates((all) => all.map((x) => (x.number === u.number ? { ...x, hidden: data.hidden } : x)))
  }

  const replace = (f) => setFeatures((all) => all.map((x) => (x.id === f.id ? f : x)))

  return (
    <div className="max-w-3xl mx-auto space-y-6">
      <div>
        <Link to="/admin" className="text-xs text-text-muted hover:text-text">← Admin</Link>
        <h1 className="text-2xl font-display text-secondary mt-1">New Features</h1>
        <p className="text-sm text-text-muted mt-1">
          Post a new feature and it shows in a bar under the menu on every page, for everyone, until they close it.
          Only the newest one shows; the rest are on the <Link to="/new-features" className="text-secondary hover:underline">New Features</Link> page.
          The bar stops showing after 30 days. Use it for big features only; merged updates are listed on that page
          automatically and never pop up in the bar.
        </p>
      </div>

      <section className="bg-bg-surface border border-border rounded-soft p-4">
        <h2 className="font-semibold mb-3">Post a new feature</h2>
        <FeatureForm
          submitLabel="Post"
          onSubmit={async (body) => {
            const data = await createFeature(body)
            setFeatures((all) => [data.feature, ...(all || [])])
          }}
        />
      </section>

      <RecentUpdates updates={updates} hours={updateHours} onToggle={toggleUpdate} />

      <section>
        <h2 className="text-xs font-bold text-text-muted uppercase tracking-wider mb-2">Posted</h2>
        {error && <p className="text-sm text-red-400">{error}</p>}
        {!error && features === null && <Spinner />}
        {features && features.length === 0 && <p className="text-sm text-text-muted">Nothing posted yet.</p>}
        {features && features.length > 0 && (
          <ul className="space-y-3">
            {features.map((f) => (
              <FeatureRow
                key={f.id}
                feature={f}
                onChanged={replace}
                onDeleted={(id) => setFeatures((all) => all.filter((x) => x.id !== id))}
              />
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}
