import { useState, useEffect, useCallback, useMemo } from 'react'
import { ES_PATHS } from '@/utils/explorerSite'
import { Link } from 'react-router-dom'
import usePageTitle from '@/hooks/usePageTitle'
import { useAuth } from '@/context/AuthContext'
import {
  getApplications,
  getApplication,
  voteOnApplication,
  setApplicationStatus,
  addApplicationComment,
  getPublishPreview,
  publishDecisions,
  addCandidate,
  deleteApplication,
  regeocodeApplication,
  refreshLgsAttendance,
  confirmApplicationDates,
  setApplicationDates,
  setEventLink,
  getApplicationsOpen,
  setApplicationsOpen,
  EXPORT_CSV_URL,
} from '@/api/explorerApplications'

import { STATUS_COLORS } from '@/components/explorer/statusColors'
import LgsAttendance from '@/components/explorer/LgsAttendance'
import ApplicationDates from '@/components/explorer/ApplicationDates'
import ApplicantLocations from '@/components/explorer/ApplicantLocations'
import StateMultiSelect from '@/components/explorer/StateMultiSelect'
import { regionIdsOf, regionLabel, regionOptions } from '@/components/explorer/regions'
import RequestedDatesCalendar from '@/components/explorer/RequestedDatesCalendar'
import DecisionMessagesModal from '@/components/explorer/DecisionMessagesModal'
import MessageApplicantsModal from '@/components/explorer/MessageApplicantsModal'
import EventLinkForm from '@/components/explorer/EventLinkForm'
import ConfirmedDateForm from '@/components/explorer/ConfirmedDateForm'

const STATUS_OPTIONS = [
  { value: 'pending', label: 'Pending' },
  { value: 'pre_approved', label: 'Pre-approved' },
  { value: 'flagged', label: 'Flagged' },
  { value: 'approved', label: 'Approved' },
  { value: 'rejected', label: 'Rejected' },
]

const STATUS_STYLES = {
  pending: 'bg-amber-400/15 text-amber-300 border-amber-400/30',
  pre_approved: 'bg-blue-400/15 text-blue-300 border-blue-400/30',
  flagged: 'bg-orange-400/15 text-orange-300 border-orange-400/30',
  approved: 'bg-emerald-400/15 text-emerald-300 border-emerald-400/30',
  rejected: 'bg-red-400/15 text-red-300 border-red-400/30',
}

const CRITERIA = [
  { key: 'enthusiasm', label: 'Enthusiasm' },
  { key: 'track_record', label: 'Track record' },
  { key: 'local_activity', label: 'Local activity' },
]

const inputClass =
  'w-full bg-bg-surface border border-border rounded px-3 py-2 text-sm text-text-primary' +
  ' focus:outline-none focus:border-primary/60 placeholder:text-text-muted'

function statusLabel(status) {
  return STATUS_OPTIONS.find((o) => o.value === status)?.label || status
}

const DECIDED = ['approved', 'rejected']

// Applications with fewer votes than this still need Council attention.
const VOTE_TARGET = 3

function percent(count, total) {
  return total ? Math.round((count / total) * 100) : 0
}

/**
 * At-a-glance review progress, counted across every application whatever
 * the filters show. The tiles double as quick filters.
 */
function ApplicationMetrics({
  applications, statusFilter, onStatusFilter, fewVotes, onFewVotes, needsMyVote, onNeedsMyVote,
  datesCheck, onDatesCheck,
}) {
  const total = applications.length
  const candidates = applications.filter((a) => a.source === 'admin_added').length
  const needVotes = applications.filter((a) => (a.vote_count || 0) < VOTE_TARGET).length
  const needMine = applications.filter((a) => !a.my_vote).length
  const needDates = applications.filter((a) => a.dates_need_check).length
  const tile = 'bg-bg-raised border rounded-lg p-4 text-left transition-colors'

  return (
    <section aria-label="Application metrics" className="space-y-3">
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        <button
          onClick={() => { onStatusFilter(''); onFewVotes(false); onNeedsMyVote(false); onDatesCheck(false) }}
          className={`${tile} ${!statusFilter && !fewVotes && !needsMyVote && !datesCheck ? 'border-secondary/60' : 'border-border hover:border-secondary'}`}
        >
          <div className="text-xs text-text-muted">Applications received</div>
          <div className="text-3xl font-display text-secondary">{total}</div>
          {candidates > 0 && (
            <div className="text-xs text-text-muted">
              includes {candidates} admin-added candidate{candidates === 1 ? '' : 's'}
            </div>
          )}
        </button>
        <button
          onClick={() => onFewVotes(!fewVotes)}
          aria-pressed={fewVotes}
          className={`${tile} ${fewVotes ? 'border-amber-400/60 bg-amber-400/5' : 'border-border hover:border-secondary'}`}
        >
          <div className="text-xs text-text-muted">Fewer than {VOTE_TARGET} votes</div>
          <div className="text-3xl font-display text-amber-300">{needVotes}</div>
          <div className="text-xs text-text-muted">
            {fewVotes ? 'Showing only these. Click to show all.' : 'Click to show only these'}
          </div>
        </button>
        <button
          onClick={() => onNeedsMyVote(!needsMyVote)}
          aria-pressed={needsMyVote}
          className={`${tile} ${needsMyVote ? 'border-sky-400/60 bg-sky-400/5' : 'border-border hover:border-secondary'}`}
        >
          <div className="text-xs text-text-muted">Need my vote</div>
          <div className="text-3xl font-display text-sky-300">{needMine}</div>
          <div className="text-xs text-text-muted">
            {needsMyVote ? 'Showing only these. Click to show all.' : "Click to show ones you haven't voted on"}
          </div>
        </button>
        <button
          onClick={() => onDatesCheck(!datesCheck)}
          aria-pressed={datesCheck}
          className={`${tile} ${datesCheck ? 'border-violet-400/60 bg-violet-400/5' : 'border-border hover:border-secondary'}`}
        >
          <div className="text-xs text-text-muted">Dates need a check</div>
          <div className="text-3xl font-display text-violet-300">{needDates}</div>
          <div className="text-xs text-text-muted">
            {datesCheck ? 'Showing only these. Click to show all.' : 'Vague or unreadable dates nobody has checked'}
          </div>
        </button>
      </div>

      <div className="bg-bg-raised border border-border rounded-lg p-4 space-y-3">
        <div className="text-xs text-text-muted">Status</div>
        <div className="flex h-2.5 rounded-full overflow-hidden bg-bg-surface" aria-hidden="true">
          {STATUS_OPTIONS.map((o) => {
            const count = applications.filter((a) => a.status === o.value).length
            return count ? (
              <div
                key={o.value}
                style={{ width: `${(count / total) * 100}%`, backgroundColor: STATUS_COLORS[o.value] }}
              />
            ) : null
          })}
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
          {STATUS_OPTIONS.map((o) => {
            const count = applications.filter((a) => a.status === o.value).length
            const active = statusFilter === o.value
            return (
              <button
                key={o.value}
                onClick={() => onStatusFilter(active ? '' : o.value)}
                aria-pressed={active}
                aria-label={`${o.label}: ${percent(count, total)}%, ${count} application${count === 1 ? '' : 's'}`}
                className={`rounded border px-3 py-2 text-left transition-colors ${
                  active ? STATUS_STYLES[o.value] : 'border-border hover:border-secondary'
                }`}
              >
                <div className="flex items-center gap-1.5 text-xs text-text-muted">
                  <span className="w-2 h-2 rounded-full" style={{ backgroundColor: STATUS_COLORS[o.value] }} />
                  {o.label}
                </div>
                <div className="text-lg text-text-primary font-medium">
                  {percent(count, total)}%{' '}
                  <span className="text-xs text-text-muted font-normal">({count})</span>
                </div>
                <div className="mt-1.5 h-1.5 rounded-full bg-bg-surface overflow-hidden" aria-hidden="true">
                  <div
                    className="h-full rounded-full"
                    style={{ width: `${percent(count, total)}%`, backgroundColor: STATUS_COLORS[o.value] }}
                  />
                </div>
              </button>
            )
          })}
        </div>
      </div>
    </section>
  )
}

// Status changes stay with the Council until someone publishes them.
function isUnpublished(application) {
  const published = application.published_status || null
  return DECIDED.includes(application.status)
    ? published !== application.status
    : published !== null
}

const CONFIRM_WORD = 'publish'

function PublishModal({ preview, onClose, onPublished, onEditMessages }) {
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  const confirmed = typed.trim().toLowerCase() === CONFIRM_WORD

  const submit = async (e) => {
    e.preventDefault()
    if (!confirmed) return
    setBusy(true)
    setError(null)
    try {
      const data = await publishDecisions(typed.trim())
      onPublished(data.published)
    } catch (err) {
      setError(err.message || 'Publishing failed')
      setBusy(false)
    }
  }

  const messaged = preview.approved + preview.rejected - preview.no_account

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
      <form
        role="dialog"
        aria-label="Publish decisions"
        onSubmit={submit}
        className="bg-bg-base border border-border rounded-lg w-full max-w-md p-5 space-y-4"
      >
        <h2 className="text-lg font-display text-secondary">Publish decisions</h2>
        <div className="text-sm text-text-muted space-y-2">
          <p>
            Each applicant will see their decision on their application page and get a
            Discord DM, an email and a site notification.{' '}
            <button type="button" onClick={onEditMessages} className="text-secondary underline">
              Check the messages
            </button>
          </p>
          <ul className="list-disc pl-5 text-text-primary">
            <li>{preview.approved} approved</li>
            <li>{preview.rejected} rejected</li>
            {preview.withdrawn > 0 && (
              <li>
                {preview.withdrawn} earlier decision{preview.withdrawn === 1 ? '' : 's'} moved
                back to review (hidden again, no message sent)
              </li>
            )}
          </ul>
          {preview.no_account > 0 && (
            <p>
              {preview.no_account} of these {preview.no_account === 1 ? 'is a candidate' : 'are candidates'}{' '}
              added by an admin, with no account to message.
            </p>
          )}
          <p>
            {messaged} applicant{messaged === 1 ? '' : 's'} will be messaged
            {preview.with_email != null && <> ({preview.with_email} also by email)</>}. This can&apos;t be undone.
          </p>
        </div>
        <label className="block space-y-1">
          <span className="block text-sm text-text-primary">
            Type <span className="font-mono text-secondary">{CONFIRM_WORD}</span> to confirm
          </span>
          <input
            autoFocus
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
            aria-label="Type publish to confirm"
            className={inputClass}
          />
        </label>
        {error && <p className="text-xs text-accent-red">{error}</p>}
        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            className="px-4 py-2 text-sm bg-bg-elevated border border-border rounded hover:border-secondary disabled:opacity-40"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={!confirmed || busy}
            className="px-4 py-2 text-sm bg-secondary text-black font-medium rounded hover:opacity-90 disabled:opacity-40"
          >
            {busy ? 'Publishing…' : 'Publish'}
          </button>
        </div>
      </form>
    </div>
  )
}

function ScoreSelect({ value, onChange, label, hint }) {
  return (
    <label className="flex items-center justify-between gap-3 text-sm">
      <span className="text-text-muted">
        {label}
        {hint && <span className="block text-xs text-secondary/80">{hint}</span>}
      </span>
      <select
        value={value ?? ''}
        onChange={(e) => onChange(e.target.value === '' ? null : Number(e.target.value))}
        aria-label={label}
        className="bg-bg-surface border border-border rounded px-2 py-1 text-sm"
      >
        <option value="">—</option>
        {[1, 2, 3, 4, 5].map((n) => (
          <option key={n} value={n}>{n}</option>
        ))}
      </select>
    </label>
  )
}

// Approved and told, but no sorcerytcg.com event page on the map yet.
const needsLink = (a) => a.status === 'approved' && a.published_status === 'approved' && !a.event_url

function ApplicationsOpenToggle() {
  const [open, setOpen] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  useEffect(() => {
    getApplicationsOpen().then((d) => setOpen(d.open)).catch(() => setOpen(null))
  }, [])

  const flip = async () => {
    setBusy(true)
    setError(null)
    try {
      const d = await setApplicationsOpen(!open)
      setOpen(d.open)
    } catch (err) {
      setError(err.message || 'Could not change it')
    }
    setBusy(false)
  }

  if (open === null) return null
  return (
    <div
      className={`flex flex-wrap items-center justify-between gap-3 rounded-lg border p-3 ${
        open ? 'border-accent-green/40 bg-accent-green/5' : 'border-amber-400/50 bg-amber-400/5'
      }`}
    >
      <div>
        <p className="text-sm font-medium text-text-primary">
          Accepting new applications: {open ? 'On' : 'Off'}
        </p>
        <p className="text-xs text-text-muted">
          {open
            ? 'Anyone can apply on the Host an event page.'
            : 'The Host an event page says applications are closed. People who already applied can still see and edit theirs.'}
        </p>
        {error && <p className="text-xs text-accent-red">{error}</p>}
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={open}
        aria-label="Accepting new applications"
        disabled={busy}
        onClick={flip}
        className={`relative inline-flex h-7 w-12 shrink-0 items-center rounded-full transition-colors disabled:opacity-50 ${
          open ? 'bg-accent-green' : 'bg-bg-elevated border border-border'
        }`}
      >
        <span
          className={`inline-block h-5 w-5 rounded-full bg-white shadow transition-transform ${open ? 'translate-x-6' : 'translate-x-1'}`}
        />
      </button>
    </div>
  )
}

function ApplicationCard({ application, onOpen }) {
  const name = [application.first_name, application.last_name].filter(Boolean).join(' ')
  const place = [application.city, application.state].filter(Boolean).join(', ')

  return (
    <button
      onClick={() => onOpen(application)}
      className="text-left bg-bg-raised border border-border rounded-lg p-4 hover:border-secondary transition-colors space-y-2"
    >
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="text-text-primary font-medium">{name || application.discord_handle || 'Unnamed'}</div>
          {application.discord_handle && (
            <div className="text-xs text-text-muted">{application.discord_handle}</div>
          )}
        </div>
        <div className="flex flex-col items-end gap-1">
          <span className={`text-xs px-2 py-0.5 rounded border ${STATUS_STYLES[application.status] || ''}`}>
            {statusLabel(application.status)}
          </span>
          {isUnpublished(application) && (
            <span className="text-[11px] text-amber-400">Not published</span>
          )}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-1.5 text-sm text-text-muted">
        <span>{place || 'Location unknown'}</span>
        {regionIdsOf(application).map((id) => (
          <span key={id} className="text-[11px] px-1.5 py-0.5 rounded border border-border bg-bg-surface text-text-muted">
            {regionLabel(id)}
          </span>
        ))}
      </div>
      {application.lgs_name && (
        <div className="text-xs text-text-muted truncate">{application.lgs_name}</div>
      )}
      {application.status === 'approved' && (
        <div className="text-[11px] flex flex-wrap gap-1">
          {application.confirmed_date ? (
            <span className="px-1.5 py-0.5 rounded border border-accent-green/40 text-accent-green">Confirmed {application.confirmed_date}</span>
          ) : (
            <span className="px-1.5 py-0.5 rounded border border-amber-400/40 text-amber-300">Date not confirmed</span>
          )}
          {application.event_url ? (
            <span className="px-1.5 py-0.5 rounded border border-accent-green/40 text-accent-green">
              Event linked{application.event_date ? ` · ${application.event_date}` : ''}
            </span>
          ) : (
            <span className="px-1.5 py-0.5 rounded border border-amber-400/40 text-amber-300">No event link yet</span>
          )}
        </div>
      )}

      <div className="flex items-center justify-between text-xs pt-1">
        <span className="text-text-muted">
          {application.vote_count || 0} vote{application.vote_count === 1 ? '' : 's'}
          {application.comment_count ? ` · ${application.comment_count} note${application.comment_count === 1 ? '' : 's'}` : ''}
        </span>
        <span className="text-secondary font-medium">
          {application.average_score != null ? `${application.average_score} / 5` : 'Unscored'}
        </span>
      </div>

      {application.source === 'admin_added' && (
        <div className="text-xs text-text-muted italic">Added by {application.created_by || 'an admin'}</div>
      )}
    </button>
  )
}

function DetailRow({ label, value }) {
  if (value === null || value === undefined || value === '') return null
  return (
    <div className="grid grid-cols-1 sm:grid-cols-3 gap-1 py-2 border-b border-border/50">
      <dt className="text-xs text-text-muted">{label}</dt>
      <dd className="sm:col-span-2 text-sm text-text-primary whitespace-pre-wrap break-words">
        {value}
      </dd>
    </div>
  )
}

function ApplicationDetail({ applicationId, currentUserId, onClose, onChanged }) {
  const [detail, setDetail] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [scores, setScores] = useState({ enthusiasm: null, track_record: null, local_activity: null })
  // Whether this reviewer has already saved a Local activity score of their own.
  const [savedLocalActivity, setSavedLocalActivity] = useState(false)
  const [comment, setComment] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const data = await getApplication(applicationId)
      setDetail(data)
      const mine = (data.votes || []).find((v) => String(v.voter_user_id) === String(currentUserId))
      // Local activity starts from the score suggested by the store's real
      // attendance; the reviewer can change it before saving.
      setScores({
        enthusiasm: mine?.enthusiasm ?? null,
        track_record: mine?.track_record ?? null,
        local_activity: mine?.local_activity ?? data.application?.lgs_activity_score ?? null,
      })
      setSavedLocalActivity(mine?.local_activity != null)
      setError(null)
    } catch (err) {
      setError(err.message || 'Failed to load application')
    }
    setLoading(false)
  }, [applicationId, currentUserId])

  useEffect(() => { load() }, [load])

  const run = async (action) => {
    setBusy(true)
    setError(null)
    try {
      await action()
      await load()
      onChanged?.()
    } catch (err) {
      setError(err.message || 'Request failed')
    }
    setBusy(false)
  }

  const application = detail?.application

  const autoLocalActivity = application?.lgs_activity_score ?? null
  const localActivityHint = (() => {
    if (autoLocalActivity == null) return null
    if (!savedLocalActivity && scores.local_activity === autoLocalActivity) {
      return `Auto-filled from store attendance (not saved yet)`
    }
    if (scores.local_activity === autoLocalActivity) return 'Matches store attendance'
    return `Store attendance suggests ${autoLocalActivity}`
  })()

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/60 p-4">
      <div
        role="dialog"
        aria-label="Application detail"
        className="bg-bg-base border border-border rounded-lg w-full max-w-3xl my-8"
      >
        <div className="flex items-center justify-between gap-3 p-4 border-b border-border">
          <h2 className="text-lg font-display text-secondary">
            {loading
              ? 'Loading…'
              : [application?.first_name, application?.last_name].filter(Boolean).join(' ')
                || application?.discord_handle
                || 'Application'}
          </h2>
          <button onClick={onClose} className="text-sm text-text-muted hover:text-text-primary">
            Close
          </button>
        </div>

        <div className="p-4 space-y-5">
          {error && (
            <div className="text-sm rounded p-3 border bg-accent-red/10 border-accent-red/30 text-accent-red">
              {error}
            </div>
          )}

          {application && (
            <>
              <div className="flex flex-wrap items-center gap-2">
                {STATUS_OPTIONS.map((option) => (
                  <button
                    key={option.value}
                    disabled={busy}
                    onClick={() => run(() => setApplicationStatus(application.id, option.value))}
                    title={option.value === 'flagged' ? 'Red flag to follow up on. Stays internal: Publish never sends it.' : undefined}
                    className={`text-xs px-3 py-1 rounded border transition-colors disabled:opacity-40 ${
                      application.status === option.value
                        ? STATUS_STYLES[option.value]
                        : 'border-border text-text-muted hover:border-secondary'
                    }`}
                  >
                    {option.label}
                  </button>
                ))}
                <button
                  disabled={busy}
                  onClick={() => run(() => regeocodeApplication(application.id))}
                  title="Puts the pin on the store's address when we have one, else the town"
                  className="text-xs px-3 py-1 rounded border border-border text-text-muted hover:border-secondary disabled:opacity-40"
                >
                  {application.latitude == null ? 'Find on map' : 'Re-place pin'}
                </button>
              </div>

              {application.status === 'approved' && (
                <ConfirmedDateForm
                  key={`${application.id}-${application.confirmed_date || ''}`}
                  application={application}
                  onSaved={() => { load(); onChanged?.() }}
                  inputClass={inputClass}
                />
              )}

              {application.status === 'approved' && (
                <section className="rounded border border-border p-3 space-y-2" aria-label="Event link section">
                  <h3 className="text-sm font-medium text-text-primary">Event link</h3>
                  <p className="text-xs text-text-muted">
                    {application.published_status === 'approved'
                      ? 'Shown on the public Explorer Series map and calendar. The Navigator can add this themselves on their application page.'
                      : 'Shows on the public map and calendar once this approval is published.'}
                  </p>
                  <EventLinkForm
                    key={`${application.id}-${application.event_url || ''}`}
                    application={{
                      ...application,
                      proposed_date_list: (detail.dates || []).map((d) => d.precision === 'day' ? d.start_date : null),
                    }}
                    save={(url, date) => setEventLink(application.id, url, date)}
                    onSaved={() => { load(); onChanged?.() }}
                    inputClass={inputClass}
                    buttonClass="px-3 py-1.5 text-sm bg-secondary text-black font-medium rounded hover:opacity-90 disabled:opacity-40"
                  />
                </section>
              )}

              <dl>
                <DetailRow label="Discord handle" value={application.discord_handle} />
                <DetailRow label="Email" value={application.email} />
                <DetailRow
                  label="Location"
                  value={[application.city, application.state, application.country]
                    .filter(Boolean).join(', ')}
                />
                <DetailRow label="Local game store" value={application.lgs_name} />
                <DetailRow
                  label="Store address"
                  value={
                    application.store_address
                    || (application.lgs_address ? `${application.lgs_address} (from sorcerytcg.com)` : '')
                  }
                />
                <DetailRow label="Store on sorcerytcg.com" value={application.lgs_url} />
                <DetailRow label="Owner confirmed?" value={application.lgs_confirmed} />
                <DetailRow label="Expected attendance" value={application.expected_attendance} />
                <DetailRow label="Proposed dates" value={application.proposed_dates} />
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-1 py-2 border-b border-border/50">
                  <dt className="text-xs text-text-muted">Dates for the calendar</dt>
                  <dd className="sm:col-span-2">
                    <ApplicationDates
                      key={(detail.dates || []).map((d) => `${d.id}${d.confirmed_at || ''}`).join()}
                      dates={detail.dates || []}
                      needsCheck={detail.dates_need_check}
                      busy={busy}
                      onConfirm={() => run(() => confirmApplicationDates(application.id))}
                      onSave={(dates) => run(() => setApplicationDates(application.id, dates))}
                    />
                  </dd>
                </div>
                <DetailRow label="Timing notes" value={application.proposed_dates_notes} />
                <DetailRow label="Events run" value={application.events_run_count} />
                <DetailRow label="Average headcount" value={application.avg_headcount} />
                <DetailRow label="Event experience" value={application.events_run} />
                <DetailRow label="Why they want to host" value={application.motivation} />
                <DetailRow label="Reference" value={application.reference_contact} />
                <DetailRow label="Anything else" value={application.anything_else} />
                <DetailRow label="Other TOs to contact" value={application.referral} />
                <DetailRow label="Submitted" value={application.submitted_at} />
              </dl>

              <LgsAttendance
                application={application}
                refreshing={busy}
                onRefresh={() => run(() => refreshLgsAttendance(application.id))}
              />

              <section className="space-y-3">
                <h3 className="text-sm font-semibold text-text-primary">Your scores</h3>
                <div className="bg-bg-raised border border-border rounded-lg p-4 space-y-2">
                  {CRITERIA.map(({ key, label }) => (
                    <ScoreSelect
                      key={key}
                      label={label}
                      hint={key === 'local_activity' ? localActivityHint : null}
                      value={scores[key]}
                      onChange={(value) => setScores((s) => ({ ...s, [key]: value }))}
                    />
                  ))}
                  <button
                    disabled={busy}
                    onClick={() => run(() => voteOnApplication(application.id, scores))}
                    className="mt-2 px-4 py-2 text-sm bg-secondary text-black rounded hover:opacity-90 disabled:opacity-40"
                  >
                    Save scores
                  </button>
                </div>
              </section>

              <section className="space-y-2">
                <h3 className="text-sm font-semibold text-text-primary">
                  All reviewers ({detail.votes.length})
                </h3>
                {detail.votes.length === 0 ? (
                  <p className="text-sm text-text-muted">No scores yet.</p>
                ) : (
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="text-left text-xs text-text-muted border-b border-border">
                        <th className="py-1 font-normal">Reviewer</th>
                        {CRITERIA.map((c) => (
                          <th key={c.key} className="py-1 font-normal">{c.label}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {detail.votes.map((vote) => (
                        <tr key={vote.id} className="border-b border-border/50">
                          <td className="py-1">{vote.voter_name || vote.voter_user_id}</td>
                          {CRITERIA.map((c) => (
                            <td key={c.key} className="py-1">{vote[c.key] ?? '—'}</td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </section>

              <section className="space-y-2">
                <h3 className="text-sm font-semibold text-text-primary">
                  Notes ({detail.comments.length})
                </h3>
                {detail.comments.map((c) => (
                  <div key={c.id} className="bg-bg-raised border border-border rounded p-3">
                    <div className="text-xs text-text-muted">
                      {c.author_name || c.author_user_id} · {c.created_at}
                    </div>
                    <p className="text-sm text-text-primary whitespace-pre-wrap">{c.body}</p>
                  </div>
                ))}
                <textarea
                  rows={3}
                  value={comment}
                  onChange={(e) => setComment(e.target.value)}
                  placeholder="Add a note for the other Explorer admins..."
                  aria-label="Add a note"
                  className={inputClass}
                />
                <button
                  disabled={busy || !comment.trim()}
                  onClick={() => run(async () => {
                    await addApplicationComment(application.id, comment.trim())
                    setComment('')
                  })}
                  className="px-4 py-2 text-sm bg-bg-elevated border border-border rounded hover:border-secondary disabled:opacity-40"
                >
                  Add note
                </button>
              </section>

              <div className="pt-2 border-t border-border">
                <button
                  disabled={busy}
                  onClick={() => {
                    if (!confirm('Delete this application permanently?')) return
                    run(async () => {
                      await deleteApplication(application.id)
                      onClose()
                    })
                  }}
                  className="text-xs text-accent-red hover:underline disabled:opacity-40"
                >
                  Delete application
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  )
}

function AddCandidateForm({ onAdded }) {
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState({
    discord_handle: '', first_name: '', last_name: '', city: '', state: '', country: '',
  })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  const update = (name) => (e) => setForm((f) => ({ ...f, [name]: e.target.value }))

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await addCandidate(form)
      setForm({ discord_handle: '', first_name: '', last_name: '', city: '', state: '', country: '' })
      setOpen(false)
      onAdded?.()
    } catch (err) {
      setError(err.message || 'Request failed')
    }
    setBusy(false)
  }

  if (!open) {
    return (
      <button
        onClick={() => setOpen(true)}
        className="px-3 py-1.5 text-sm bg-bg-elevated border border-border rounded hover:border-secondary text-text-primary transition-colors"
      >
        + Add Candidate
      </button>
    )
  }

  return (
    <form onSubmit={submit} className="w-full bg-bg-raised border border-border rounded-lg p-4 space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold text-text-primary">Add a candidate</h3>
        <button type="button" onClick={() => setOpen(false)} className="text-xs text-text-muted hover:text-text-primary">
          Cancel
        </button>
      </div>
      <p className="text-xs text-text-muted">
        For prospective Navigators who haven&apos;t applied yet. They can still submit a real
        application later.
      </p>
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <input value={form.discord_handle} onChange={update('discord_handle')} placeholder="Discord handle" aria-label="Discord handle" className={inputClass} />
        <input value={form.first_name} onChange={update('first_name')} placeholder="First name" aria-label="First name" className={inputClass} />
        <input value={form.last_name} onChange={update('last_name')} placeholder="Last name" aria-label="Last name" className={inputClass} />
        <input value={form.city} onChange={update('city')} placeholder="City" aria-label="City" className={inputClass} />
        <input value={form.state} onChange={update('state')} placeholder="State" aria-label="State" className={inputClass} />
        <input value={form.country} onChange={update('country')} placeholder="Country" aria-label="Country" className={inputClass} />
      </div>
      {error && <p className="text-xs text-accent-red">{error}</p>}
      <button
        type="submit"
        disabled={busy}
        className="px-4 py-2 text-sm bg-secondary text-black rounded hover:opacity-90 disabled:opacity-40"
      >
        {busy ? 'Adding…' : 'Add Candidate'}
      </button>
    </form>
  )
}

const VIEW_KEY = 'explorerApplications.view'

function readView() {
  try {
    return localStorage.getItem(VIEW_KEY) === 'calendar' ? 'calendar' : 'cards'
  } catch {
    return 'cards'
  }
}

/** Words an application can be found by in the search box. */
function searchText(a) {
  return [a.first_name, a.last_name, a.discord_handle, a.lgs_name, a.city, a.state, a.country]
    .filter(Boolean).join(' ').toLowerCase()
}

const MIN_SCORES = [
  { value: '', label: 'Any score' },
  { value: '3', label: '3+ score' },
  { value: '4', label: '4+ score' },
  { value: 'unscored', label: 'No score yet' },
]

function matchesScore(a, minScore) {
  if (!minScore) return true
  if (minScore === 'unscored') return a.average_score == null
  return a.average_score != null && a.average_score >= Number(minScore)
}

export default function ExplorerApplications() {
  usePageTitle('Review Explorer Series Applications')

  const { user } = useAuth()
  const [applications, setApplications] = useState([])
  const [statusFilter, setStatusFilter] = useState('')
  const [fewVotes, setFewVotes] = useState(false)
  const [needsMyVote, setNeedsMyVote] = useState(false)
  const [datesCheck, setDatesCheck] = useState(false)
  const [needsEventLink, setNeedsEventLink] = useState(false)
  const [search, setSearch] = useState('')
  const [stateFilter, setStateFilter] = useState([])
  const [regionFilter, setRegionFilter] = useState('')
  const [minScore, setMinScore] = useState('')
  const [view, setViewState] = useState(readView)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [selectedId, setSelectedId] = useState(null)
  const [preview, setPreview] = useState(null)
  const [publishOpen, setPublishOpen] = useState(false)
  const [publishResult, setPublishResult] = useState(null)
  const [messagesOpen, setMessagesOpen] = useState(false)
  const [broadcastOpen, setBroadcastOpen] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      // Fetch everything so the metrics count every application; the
      // filters apply on this page.
      const data = await getApplications()
      setApplications(data.applications || [])
      setError(null)
    } catch (err) {
      setError(err.message || 'Failed to load applications')
      setApplications([])
    }
    setLoading(false)
    // Counted across every status, whatever the filter shows.
    getPublishPreview()
      .then((data) => setPreview(data.pending))
      .catch(() => setPreview(null))
  }, [])

  useEffect(() => { load() }, [load])

  const setView = (value) => {
    setViewState(value)
    try { localStorage.setItem(VIEW_KEY, value) } catch { /* private mode */ }
  }

  const states = useMemo(
    () => [...new Set(applications.map((a) => a.state).filter(Boolean))].sort((a, b) => a.localeCompare(b)),
    [applications]
  )

  const stateCounts = useMemo(() => {
    const counts = {}
    for (const a of applications) if (a.state) counts[a.state] = (counts[a.state] || 0) + 1
    return counts
  }, [applications])

  const regions = useMemo(() => regionOptions(applications), [applications])

  const query = search.trim().toLowerCase()
  const shown = applications.filter((a) =>
    (!statusFilter || a.status === statusFilter)
    && (!fewVotes || (a.vote_count || 0) < VOTE_TARGET)
    && (!needsMyVote || !a.my_vote)
    && (!datesCheck || a.dates_need_check)
    && (!needsEventLink || needsLink(a))
    && (!stateFilter.length || stateFilter.includes(a.state))
    && (!regionFilter || regionIdsOf(a).includes(regionFilter))
    && matchesScore(a, minScore)
    && (!query || searchText(a).includes(query))
  )
  // Rejected events won't happen, so the calendar leaves them out unless
  // the status filter asks for them.
  const onCalendar = statusFilter ? shown : shown.filter((a) => a.status !== 'rejected')
  const hiddenRejected = shown.length - onCalendar.length
  const filtersOn = Boolean(query || stateFilter.length || regionFilter || minScore)
  const field = 'bg-bg-surface border border-border rounded px-3 py-1.5 text-sm'

  return (
    <div className="max-w-content mx-auto px-4 py-8 space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-display text-secondary">Review Explorer Series Applications</h1>
          <p className="text-sm text-text-muted">
            Review, score and approve applications to host Explorer Series events.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            aria-label="Filter by status"
            className="bg-bg-surface border border-border rounded px-3 py-1.5 text-sm"
          >
            <option value="">All statuses</option>
            {STATUS_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>{o.label}</option>
            ))}
          </select>
          <Link
            to={ES_PATHS.calendar}
            className="px-3 py-1.5 text-sm bg-bg-elevated border border-border rounded hover:border-secondary text-text-primary transition-colors"
          >
            Events calendar
          </Link>
          <a
            href={EXPORT_CSV_URL}
            className="px-3 py-1.5 text-sm bg-bg-elevated border border-border rounded hover:border-secondary text-text-primary transition-colors"
          >
            Export CSV
          </a>
          <AddCandidateForm onAdded={load} />
          <button
            type="button"
            onClick={() => setBroadcastOpen(true)}
            className="px-3 py-1.5 text-sm bg-bg-elevated border border-border rounded hover:border-secondary text-text-primary transition-colors"
          >
            Message applicants
          </button>
          <button
            type="button"
            onClick={() => setMessagesOpen(true)}
            className="px-3 py-1.5 text-sm bg-bg-elevated border border-border rounded hover:border-secondary text-text-primary transition-colors"
          >
            Decision messages
          </button>
          <button
            onClick={() => { setPublishResult(null); setPublishOpen(true) }}
            disabled={!preview || preview.total === 0}
            title={preview?.total === 0 ? 'No new decisions to publish' : undefined}
            className="px-3 py-1.5 text-sm bg-secondary text-black font-medium rounded hover:opacity-90 disabled:opacity-40 transition-opacity"
          >
            Publish{preview?.total ? ` (${preview.total})` : ''}
          </button>
        </div>
      </div>

      <ApplicationsOpenToggle />

      {publishResult && (
        <div
          role="status"
          className="text-sm rounded p-3 border bg-accent-green/10 border-accent-green/30 text-accent-green"
        >
          Published {publishResult.approved + publishResult.rejected} decision
          {publishResult.approved + publishResult.rejected === 1 ? '' : 's'}.{' '}
          {publishResult.dms_queued} Discord DM{publishResult.dms_queued === 1 ? '' : 's'} queued;
          the bot sends them within a minute.
          {publishResult.emails_queued != null && (
            <> {publishResult.emails_queued} email{publishResult.emails_queued === 1 ? '' : 's'} sent.</>
          )}
        </div>
      )}

      {error && (
        <div className="text-sm rounded p-3 border bg-accent-red/10 border-accent-red/30 text-accent-red">
          {error}
        </div>
      )}

      {!loading && applications.length > 0 && (
        <ApplicantLocations
          applications={applications}
          shown={shown}
          fitKey={`${regionFilter}|${stateFilter.join(',')}`}
          onSelect={(application) => setSelectedId(application.id)}
        />
      )}

      {!loading && applications.length > 0 && (
        <ApplicationMetrics
          applications={applications}
          statusFilter={statusFilter}
          onStatusFilter={setStatusFilter}
          fewVotes={fewVotes}
          onFewVotes={setFewVotes}
          needsMyVote={needsMyVote}
          onNeedsMyVote={setNeedsMyVote}
          datesCheck={datesCheck}
          onDatesCheck={setDatesCheck}
        />
      )}

      {!loading && applications.length > 0 && (
        <div className="flex flex-wrap items-center gap-2" aria-label="Board view and filters">
          <div className="inline-flex rounded border border-border overflow-hidden" role="group" aria-label="View">
            {[['cards', 'Cards'], ['calendar', 'Calendar']].map(([value, label]) => (
              <button
                key={value}
                type="button"
                aria-pressed={view === value}
                onClick={() => setView(value)}
                className={`px-3 py-1.5 text-sm ${view === value ? 'bg-secondary text-black font-medium' : 'text-text-muted hover:text-text-primary'}`}
              >
                {label}
              </button>
            ))}
          </div>
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search name, store, city"
            aria-label="Search applications"
            className={`${field} w-full sm:w-56`}
          />
          <select value={regionFilter} onChange={(e) => setRegionFilter(e.target.value)} aria-label="Filter by region" className={field}>
            <option value="">All regions</option>
            {regions.map((r) => (
              <option key={r.id} value={r.id}>
                {r.label} ({r.count})
              </option>
            ))}
          </select>
          <StateMultiSelect
            states={states}
            counts={stateCounts}
            value={stateFilter}
            onChange={setStateFilter}
            className={field}
          />
          <select value={minScore} onChange={(e) => setMinScore(e.target.value)} aria-label="Filter by score" className={field}>
            {MIN_SCORES.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
          <button
            type="button"
            onClick={() => setNeedsMyVote(!needsMyVote)}
            aria-pressed={needsMyVote}
            className={`px-3 py-1.5 text-sm rounded border transition-colors ${needsMyVote
              ? 'bg-sky-400/15 border-sky-400/60 text-sky-300 font-medium'
              : 'bg-bg-surface border-border text-text-primary hover:border-secondary'}`}
          >
            Needs my vote ({applications.filter((a) => !a.my_vote).length})
          </button>
          <button
            type="button"
            onClick={() => setNeedsEventLink(!needsEventLink)}
            aria-pressed={needsEventLink}
            title="Approved and published, but no sorcerytcg.com event link yet"
            className={`px-3 py-1.5 text-sm rounded border transition-colors ${needsEventLink
              ? 'bg-amber-400/15 border-amber-400/60 text-amber-300 font-medium'
              : 'bg-bg-surface border-border text-text-primary hover:border-secondary'}`}
          >
            Needs event link ({applications.filter(needsLink).length})
          </button>
          {filtersOn && (
            <button
              type="button"
              onClick={() => { setSearch(''); setStateFilter([]); setRegionFilter(''); setMinScore('') }}
              className="text-xs text-text-muted hover:text-secondary underline"
            >
              Clear
            </button>
          )}
          <span className="text-xs text-text-muted">
            Showing {view === 'calendar' ? onCalendar.length : shown.length} of {applications.length}
            {view === 'calendar' && hiddenRejected > 0 ? ` (${hiddenRejected} rejected hidden; pick Rejected in the status menu to see them)` : ''}
          </span>
        </div>
      )}

      {loading ? (
        <p className="text-sm text-text-muted">Loading applications…</p>
      ) : applications.length === 0 ? (
        <p className="text-sm text-text-muted">No applications yet.</p>
      ) : view === 'calendar' ? (
        <RequestedDatesCalendar
          applications={onCalendar}
          onSelect={(application) => setSelectedId(application.id)}
        />
      ) : shown.length === 0 ? (
        <p className="text-sm text-text-muted">No applications match these filters.</p>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {shown.map((application) => (
            <ApplicationCard
              key={application.id}
              application={application}
              onOpen={() => setSelectedId(application.id)}
            />
          ))}
        </div>
      )}

      {messagesOpen && <DecisionMessagesModal onClose={() => setMessagesOpen(false)} />}
      {broadcastOpen && <MessageApplicantsModal onClose={() => setBroadcastOpen(false)} />}

      {publishOpen && preview && (
        <PublishModal
          preview={preview}
          onClose={() => setPublishOpen(false)}
          onEditMessages={() => setMessagesOpen(true)}
          onPublished={(result) => {
            setPublishOpen(false)
            setPublishResult(result)
            load()
          }}
        />
      )}

      {selectedId && (
        <ApplicationDetail
          applicationId={selectedId}
          currentUserId={user?.id}
          onClose={() => setSelectedId(null)}
          onChanged={load}
        />
      )}
    </div>
  )
}
