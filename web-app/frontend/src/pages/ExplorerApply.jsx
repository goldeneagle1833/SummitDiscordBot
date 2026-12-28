import { useState, useEffect } from 'react'
import { ES_PATHS } from '@/utils/explorerSite'
import { Link, useSearchParams } from 'react-router-dom'
import usePageTitle from '@/hooks/usePageTitle'
import { useAuth } from '@/context/AuthContext'
import {
  submitApplication,
  getMyApplication,
  updateMyApplication,
  setMyEventLink,
  getApplicationsOpen,
} from '@/api/explorerApplications'
import EventLinkForm from '@/components/explorer/EventLinkForm'
import NavigatorFee from '@/components/explorer/NavigatorFee'

const NAVIGATOR_INFO_URL = 'https://jamesboo.com/explorer-series-2027-application'

const EXPLORER_DISCORD_INVITE = 'https://discord.gg/GrxsArdzr'

const ATTENDANCE_OPTIONS = [
  'Fewer than 8',
  '8-16',
  '17-24',
  '25-32',
  '33-48',
  'More than 48',
]

// The API only ever shows an applicant a published decision; anything the
// Council hasn't published yet comes back as "pending".
const STATUS_LABELS = {
  pending: 'Under review',
  approved: 'Approved',
  rejected: 'Not accepted',
}

const SORCERY_STORES_URL = 'https://sorcerytcg.com/stores'
// Kept in step with SORCERY_STORE_URL_RE on the server.
const STORE_URL_RE = /^https?:\/\/(play\.)?sorcerytcg\.com\/stores\/[A-Za-z0-9_-]+/i
// Stored in lgs_url when the store has no sorcerytcg.com page.
const NOT_LISTED = 'not registered'

// The control is nested inside the <label> so it is implicitly associated with
// it — no id plumbing, and screen readers announce the label correctly.
function Field({ label, hint, children, required }) {
  return (
    <label className="block space-y-1">
      <span className="block text-sm text-text-primary">
        {label} {required && <span className="text-accent-red">*</span>}
      </span>
      {hint && <span className="block text-xs text-text-muted">{hint}</span>}
      {children}
    </label>
  )
}

const inputClass =
  'w-full bg-bg-surface border border-border rounded px-3 py-2 text-sm text-text-primary' +
  ' focus:outline-none focus:border-primary/60 placeholder:text-text-muted'

const EMPTY_FORM = {
    first_name: '',
    last_name: '',
    email: '',
    discord_handle: '',
    city: '',
    state: '',
    country: 'USA',
    lgs_name: '',
    store_address: '',
    lgs_url: '',
    lgs_confirmed: 'No',
    expected_attendance: ATTENDANCE_OPTIONS[3],
    proposed_dates: '',
    // Three date pickers. The server turns these into proposed_dates text too.
    proposed_date_list: ['', '', ''],
    proposed_dates_notes: '',
    events_run_count: '',
    events_run: '',
    avg_headcount: '',
    motivation: '',
    read_navigator_role: false,
    reference_contact: '',
    anything_else: '',
    referral: '',
}

// Carried from their latest application into a new one so they don't retype them.
const CONTACT_FIELDS = ['first_name', 'last_name', 'email', 'discord_handle']

// Copy an application's saved answers over a form, skipping blanks.
function fillForm(base, application, keys = Object.keys(base)) {
  const filled = { ...base }
  keys.forEach((key) => {
    const value = application?.[key]
    if (value === null || value === undefined) return
    if (key === 'proposed_date_list') {
      filled[key] = padDates(value)
      return
    }
    filled[key] = key === 'read_navigator_role' ? Boolean(value) : value
  })
  return filled
}

const DATE_CHOICES = ['First choice', 'Second choice', 'Third choice']

// Always three picker slots, blanks for any not chosen.
const padDates = (list) =>
  DATE_CHOICES.map((_, i) => (Array.isArray(list) && list[i]) || '')

// An admin-added row the applicant hasn't filled in themselves yet.
const isUnfinishedCandidate = (application) =>
  application.source === 'admin_added' &&
  application.editable !== false &&
  !application.read_navigator_role

export default function ExplorerApply() {
  usePageTitle('Explorer Series Navigators')
  // Back from paying the event fee on Stripe: ?fee=<application>&session_id=
  const [searchParams] = useSearchParams()
  const feeReturn = { id: searchParams.get('fee'), session: searchParams.get('session_id') }

  const { user, loading } = useAuth()
  // All of the user's applications, newest first. One person may apply more
  // than once, e.g. to host at several stores.
  const [applications, setApplications] = useState([])
  // null = writing a new application; otherwise the id being edited.
  const [editingId, setEditingId] = useState(null)
  // 'form' shows the form; 'list' shows their applications.
  const [view, setView] = useState('form')
  const [checking, setChecking] = useState(true)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState(null)
  const [submitted, setSubmitted] = useState(false)
  const [saved, setSaved] = useState(false)
  const [form, setForm] = useState(EMPTY_FORM)
  // Explorer admins can stop new applications; editing existing ones still works.
  const [acceptingNew, setAcceptingNew] = useState(true)

  useEffect(() => {
    getApplicationsOpen().then((d) => setAcceptingNew(d.open !== false)).catch(() => {})
  }, [])

  const loadApplications = () =>
    getMyApplication().then((data) => {
      const list = data.applications || (data.application ? [data.application] : [])
      setApplications(list)
      return list
    })

  useEffect(() => {
    if (!user) {
      setChecking(false)
      return
    }
    loadApplications()
      .then((list) => {
        if (list.length === 0) return
        // An admin started one for them: take them straight to finishing it.
        const candidate = list.length === 1 && isUnfinishedCandidate(list[0]) ? list[0] : null
        if (candidate) {
          setEditingId(candidate.id)
          setForm((f) => fillForm(f, candidate))
        } else {
          setView('list')
        }
      })
      .catch(() => setApplications([]))
      .finally(() => setChecking(false))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user])

  useEffect(() => {
    // Only a Discord login tells us their real handle; Google users type it.
    if (user?.username && user?.auth_provider === 'discord') {
      setForm((f) => (f.discord_handle ? f : { ...f, discord_handle: user.username }))
    }
  }, [user])

  const sessionHandle = () =>
    user?.username && user?.auth_provider === 'discord' ? user.username : ''

  // Load an application's answers in so they can correct them.
  const startEditing = (application) => {
    setEditingId(application.id)
    setForm(fillForm({ ...EMPTY_FORM, discord_handle: sessionHandle() }, application))
    setSubmitted(false)
    setSaved(false)
    setError(null)
    setView('form')
    window.scrollTo({ top: 0 })
  }

  // A fresh application, with their contact details carried over.
  const startNew = () => {
    setEditingId(null)
    setForm(
      fillForm({ ...EMPTY_FORM, discord_handle: sessionHandle() }, applications[0], CONTACT_FIELDS)
    )
    setSubmitted(false)
    setSaved(false)
    setError(null)
    setView('form')
    window.scrollTo({ top: 0 })
  }

  const showList = () => {
    setSubmitted(false)
    setSaved(false)
    setError(null)
    setView('list')
  }

  const update = (name) => (e) => {
    const value = e.target.type === 'checkbox' ? e.target.checked : e.target.value
    setForm((f) => ({ ...f, [name]: value }))
  }

  const updateDate = (index) => (e) => {
    const value = e.target.value
    setForm((f) => {
      const list = padDates(f.proposed_date_list)
      list[index] = value
      return { ...f, proposed_date_list: list }
    })
  }

  // Answers stay editable until the Council publishes a decision.
  const storeNotListed = form.lgs_url.trim().toLowerCase() === NOT_LISTED
  const storeUrlError =
    !storeNotListed && form.lgs_url.trim() && !STORE_URL_RE.test(form.lgs_url.trim())
      ? 'That doesn’t look like a sorcerytcg.com store page. It should start with https://sorcerytcg.com/stores/'
      : null

  const existing = applications.find((a) => a.id === editingId) || null
  const editing = Boolean(existing) && existing.editable !== false

  const handleSubmit = async (e) => {
    e.preventDefault()
    if (storeUrlError) {
      setError(storeUrlError)
      return
    }
    setSubmitting(true)
    setError(null)
    setSaved(false)
    try {
      if (editing) {
        const data = await updateMyApplication(existing.id, form)
        setApplications((list) =>
          list.map((a) => (a.id === existing.id ? { ...a, ...data.application } : a))
        )
        setSaved(true)
        window.scrollTo({ top: 0, behavior: 'smooth' })
      } else {
        const data = await submitApplication(form)
        const newId = data?.application_id ?? null
        setEditingId(newId)
        setSubmitted(true)
        loadApplications().catch(() => {})
      }
    } catch (err) {
      setError(err.message || 'Something went wrong submitting your application.')
    }
    setSubmitting(false)
  }

  if (loading || checking) {
    return (
      <div className="max-w-content mx-auto px-4 py-8">
        <p className="text-sm text-text-muted">Loading…</p>
      </div>
    )
  }

  const closedNotice = (
    <div className="bg-bg-surface border border-border rounded-lg p-6 space-y-2">
      <p className="text-text-primary font-medium">We&apos;re not taking new applications right now.</p>
      <p className="text-sm text-text-muted">
        Keep an eye on the{' '}
        <a href={EXPLORER_DISCORD_INVITE} target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">
          Explorer Series Discord server
        </a>{' '}
        for news about the next round.
      </p>
    </div>
  )

  if (!user) {
    return (
      <div className="max-w-content mx-auto px-4 py-8 space-y-4">
        <h1 className="text-2xl font-display text-text-primary">
          Navigator Login
        </h1>
        <p className="text-sm text-text-muted">
          Navigators run Explorer Series events at their stores. Log in with Discord to manage
          your event{acceptingNew ? ', or to apply to host one' : ''}.
        </p>
        {!acceptingNew && closedNotice}
        <a
          href={`/auth/discord?next=${encodeURIComponent(window.location.origin + ES_PATHS.navigators)}`}
          className="inline-block px-5 py-2.5 text-sm bg-[#5865F2] text-white font-medium rounded hover:bg-[#4752C4] transition-colors"
        >
          Log in with Discord
        </a>
      </div>
    )
  }

  if (submitted) {
    const justSubmitted = applications.find((a) => a.id === editingId)
    return (
      <div className="max-w-content mx-auto px-4 py-8 space-y-4">
        <h1 className="text-2xl font-display text-text-primary">
          Apply to Host an Explorer Event
        </h1>
        <div className="bg-bg-surface border border-border rounded-lg p-6 space-y-2">
          <p className="text-text-primary font-medium">Thanks — your application is in.</p>
          <p className="text-sm text-text-muted">
            Status: <span className="text-text-primary">{STATUS_LABELS.pending}</span>
          </p>
          <p className="text-sm text-text-muted">
            The Explorer Series Council reviews applications in batches. If you have questions
            or need to change anything, join the{' '}
            <a
              href={EXPLORER_DISCORD_INVITE}
              target="_blank"
              rel="noopener noreferrer"
              className="text-primary hover:underline"
            >
              Explorer Series Discord server
            </a>{' '}
            and ask for help in our #questions channel.
          </p>
          <div className="flex flex-wrap items-center gap-4 pt-1">
            {justSubmitted && (
              <button
                onClick={() => startEditing(justSubmitted)}
                className="text-sm text-primary hover:underline"
              >
                Edit your application
              </button>
            )}
            <button onClick={startNew} className="text-sm text-primary hover:underline">
              Submit another application
            </button>
            {applications.length > 1 && (
              <button onClick={showList} className="text-sm text-primary hover:underline">
                View all your applications
              </button>
            )}
            <Link to={ES_PATHS.home} className="text-sm text-primary hover:underline">
              Back to the Explorer Series
            </Link>
          </div>
        </div>
      </div>
    )
  }

  if (view === 'list') {
    return (
      <div className="max-w-content mx-auto px-4 py-8 space-y-4">
        <h1 className="text-2xl font-display text-text-primary">
          Navigator page
        </h1>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-text-primary font-medium">
            {applications.length === 1 ? 'Your application' : 'Your applications'}
          </p>
          {acceptingNew && (
            <button
              onClick={startNew}
              className="px-4 py-2 text-sm bg-secondary text-black font-medium rounded hover:bg-secondary/80 transition-colors"
            >
              Submit another application
            </button>
          )}
        </div>
        <ul className="space-y-3">
          {applications.map((app) => {
            const status = app.status || 'pending'
            const canEdit = app.editable !== false
            return (
              <li
                key={app.id}
                className="bg-bg-surface border border-border rounded-lg p-4 space-y-1"
              >
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <p className="text-text-primary font-medium">
                    {app.lgs_name || 'Application'}
                    {(app.city || app.state) && (
                      <span className="text-sm text-text-muted font-normal">
                        {' '}· {[app.city, app.state].filter(Boolean).join(', ')}
                      </span>
                    )}
                  </p>
                  {canEdit && (
                    <button
                      onClick={() => startEditing(app)}
                      className="text-sm text-primary hover:underline"
                    >
                      {isUnfinishedCandidate(app) ? 'Finish this application' : 'Edit'}
                    </button>
                  )}
                </div>
                <p className="text-sm text-text-muted">
                  Status: <span className="text-text-primary">{STATUS_LABELS[status] || status}</span>
                </p>
                {status === 'approved' && (
                  <>
                    <p className="text-sm text-text-muted">
                      The Council has made its decision. Congratulations! We&apos;ll be in touch
                      with next steps.
                    </p>
                    <div className="mt-3 pt-3 border-t border-border space-y-2">
                      <p className="text-sm text-text-primary font-medium">Your Explorer Series Event</p>
                      <p className="text-sm text-text-muted">
                        Confirmed date:{' '}
                        <span className="text-text-primary font-medium">
                          {app.confirmed_date
                            ? new Date(`${app.confirmed_date}T12:00:00`).toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' })
                            : 'Not confirmed yet'}
                        </span>
                      </p>
                      <p className="text-xs text-text-muted">
                        The Explorer Series admins set the confirmed date. Message them if it needs to change.
                      </p>
                      <p className="text-xs text-text-muted">
                        Once you&apos;ve made your event on sorcerytcg.com, paste its link here. It goes on
                        the Explorer Series map and calendar so players can find it.
                      </p>
                      <EventLinkForm
                        application={app}
                        save={(url, date) => setMyEventLink(app.id, url, date)}
                        onSaved={(event) => setApplications((list) =>
                          list.map((a) => (a.id === app.id ? { ...a, ...event } : a)))}
                        inputClass={inputClass}
                        buttonClass="px-4 py-2 text-sm bg-secondary text-black font-medium rounded hover:bg-secondary/80 disabled:opacity-40"
                      />
                    </div>
                    <NavigatorFee
                      applicationId={app.id}
                      returnSessionId={feeReturn.id === String(app.id) ? feeReturn.session : null}
                    />
                  </>
                )}
                {status === 'rejected' && (
                  <p className="text-sm text-text-muted">
                    The Council has made its decision. Thank you for applying. We weren&apos;t
                    able to accept your application this time.
                  </p>
                )}
                {isUnfinishedCandidate(app) && (
                  <p className="text-xs text-text-muted">
                    An Explorer admin has already started this application for you.
                  </p>
                )}
              </li>
            )
          })}
        </ul>
        <p className="text-sm text-text-muted">
          The Explorer Series Council reviews applications in batches. You can change an application until the Council publishes its decision. If you have
          questions, join the{' '}
          <a
            href={EXPLORER_DISCORD_INVITE}
            target="_blank"
            rel="noopener noreferrer"
            className="text-primary hover:underline"
          >
            Explorer Series Discord server
          </a>{' '}
          and ask for help in our #questions channel.
        </p>
        <Link to={ES_PATHS.home} className="inline-block text-sm text-primary hover:underline">
          Back to the Explorer Series
        </Link>
      </div>
    )
  }

  if (!acceptingNew && !editing) {
    return (
      <div className="max-w-content mx-auto px-4 py-8 space-y-4">
        <h1 className="text-2xl font-display text-text-primary">
          Apply to Host an Explorer Event
        </h1>
        {closedNotice}
        {applications.length > 0 && (
          <button onClick={showList} className="text-sm text-primary hover:underline">
            See your application{applications.length === 1 ? '' : 's'}
          </button>
        )}
      </div>
    )
  }

  return (
    <div className="max-w-content mx-auto px-4 py-8">
      <div className="mb-6">
        <h1 className="text-2xl font-display text-text-primary">
          Apply to Host an Explorer Event
        </h1>
        <p className="text-sm text-text-muted mt-1 max-w-3xl">
          The Sorcery Explorer Series is a player-run annual circuit. Hosts (&ldquo;Navigators&rdquo;)
          run an event at their local game store. {editing ? 'For reference, see' : 'Before applying, please read'} the{' '}
          <a
            href={NAVIGATOR_INFO_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="text-primary hover:underline"
          >
            Navigator role summary and FAQs
          </a>
          .
        </p>
      </div>

      {editing && existing.source === 'admin_added' && (
        <div className="mb-6 bg-bg-surface border border-border rounded-lg p-4 space-y-1">
          <p className="text-sm text-text-primary font-medium">
            An Explorer admin has already started an application for you.
          </p>
          <p className="text-xs text-text-muted">
            Fill in the rest below and save. Your answers go onto that same application,
            so the Council won&apos;t see two of you.
          </p>
        </div>
      )}

      {editing && existing.source !== 'admin_added' && (
        <div className="mb-6 bg-bg-surface border border-border rounded-lg p-4 space-y-1">
          <p className="text-sm text-text-primary font-medium">
            You have already applied — status:{' '}
            {STATUS_LABELS[existing.status] || existing.status}
          </p>
          <p className="text-xs text-text-muted">
            You can change your answers below until the Council publishes its decision.
          </p>
        </div>
      )}

      {applications.length > 0 && (
        <div className="mb-6 flex flex-wrap items-center gap-4">
          <button onClick={showList} className="text-sm text-primary hover:underline">
            ← Back to your applications
          </button>
          {editing && (
            <button onClick={startNew} className="text-sm text-primary hover:underline">
              Submit another application
            </button>
          )}
        </div>
      )}

      {saved && (
        <div
          role="status"
          className="mb-6 text-sm rounded p-3 border bg-accent-green/10 border-accent-green/30 text-accent-green"
        >
          Your application has been updated.
        </div>
      )}

      <form onSubmit={handleSubmit} className="space-y-6">
        <section className="bg-bg-surface border border-border rounded-lg p-4 space-y-4">
          <h2 className="text-base font-semibold text-text-primary">About you</h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field label="First name" required>
              <input required value={form.first_name} onChange={update('first_name')} className={inputClass} />
            </Field>
            <Field label="Last name" required>
              <input required value={form.last_name} onChange={update('last_name')} className={inputClass} />
            </Field>
            <Field label="Email address" required>
              <input required type="email" value={form.email} onChange={update('email')} className={inputClass} />
            </Field>
            <Field label="Discord handle">
              <input value={form.discord_handle} onChange={update('discord_handle')} className={inputClass} />
            </Field>
          </div>
        </section>

        <section className="bg-bg-surface border border-border rounded-lg p-4 space-y-4">
          <h2 className="text-base font-semibold text-text-primary">Where you play</h2>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <Field label="City or town" hint="Just one, where you play Sorcery locally" required>
              <input required value={form.city} onChange={update('city')} className={inputClass} />
            </Field>
            <Field label="State or province" required>
              <input required value={form.state} onChange={update('state')} className={inputClass} />
            </Field>
            <Field label="Country">
              <input value={form.country} onChange={update('country')} className={inputClass} />
            </Field>
          </div>
        </section>

        <section className="bg-bg-surface border border-border rounded-lg p-4 space-y-4">
          <h2 className="text-base font-semibold text-text-primary">Your local game store</h2>
          <Field label="Name of the LGS where you wish to host" hint="Just one, please" required>
            <input required value={form.lgs_name} onChange={update('lgs_name')} className={inputClass} />
          </Field>
          <Field
            label="Store's street address"
            hint="Puts your store on its own spot on the map. Leave it blank and we use its sorcerytcg.com page, or your town."
          >
            <input
              value={form.store_address}
              onChange={update('store_address')}
              placeholder="For example, 1516 NE 37th Ave"
              autoComplete="street-address"
              className={inputClass}
            />
          </Field>
          <Field
            label="Link to the store's page on sorcerytcg.com"
            required={!storeNotListed}
            hint={
              <>
                Find the store in the{' '}
                <a
                  href={SORCERY_STORES_URL}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-primary hover:underline"
                >
                  sorcerytcg.com store directory
                </a>{' '}
                and paste the link to its page. We use it to look up the store&apos;s recent
                event attendance.
              </>
            }
          >
            <input
              type="url"
              required={!storeNotListed}
              disabled={storeNotListed}
              value={storeNotListed ? '' : form.lgs_url}
              onChange={update('lgs_url')}
              placeholder="For example, https://sorcerytcg.com/stores/..."
              aria-invalid={Boolean(storeUrlError)}
              className={`${inputClass} disabled:opacity-50`}
            />
          </Field>
          {storeUrlError && <p className="text-xs text-accent-red -mt-2">{storeUrlError}</p>}
          <label className="flex items-center gap-2 text-sm text-text-muted">
            <input
              type="checkbox"
              checked={storeNotListed}
              onChange={(e) => setForm((f) => ({ ...f, lgs_url: e.target.checked ? NOT_LISTED : '' }))}
            />
            The store isn&apos;t listed on sorcerytcg.com
          </label>
          <Field label="Has the LGS owner already confirmed they'd like to host this with you?">
            <select value={form.lgs_confirmed} onChange={update('lgs_confirmed')} className={inputClass}>
              <option value="Yes">Yes</option>
              <option value="No">No</option>
              <option value="In discussion">In discussion</option>
            </select>
          </Field>
        </section>

        <section className="bg-bg-surface border border-border rounded-lg p-4 space-y-4">
          <h2 className="text-base font-semibold text-text-primary">The event</h2>
          <Field
            label="Roughly how many players would you expect to attend?"
            hint="Based on prior attendance"
          >
            <select value={form.expected_attendance} onChange={update('expected_attendance')} className={inputClass}>
              {ATTENDANCE_OPTIONS.map((option) => (
                <option key={option} value={option}>{option}</option>
              ))}
            </select>
          </Field>
          <fieldset className="space-y-2">
            <legend className="block text-sm text-text-primary">
              Three potential dates from March through October when you'd like to host?
            </legend>
            <span className="block text-xs text-text-muted">
              Rough ideas are fine for now. Pick up to three dates.
            </span>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              {DATE_CHOICES.map((choice, i) => (
                <label key={choice} className="block space-y-1">
                  <span className="block text-xs text-text-muted">{choice}</span>
                  <input
                    type="date"
                    value={form.proposed_date_list[i]}
                    onChange={updateDate(i)}
                    className={inputClass}
                  />
                </label>
              ))}
            </div>
          </fieldset>
          <Field
            label="Anything else about timing?"
            hint="Optional, for example “any weekend in June also works”"
          >
            <input
              value={form.proposed_dates_notes}
              onChange={update('proposed_dates_notes')}
              className={inputClass}
            />
          </Field>
        </section>

        <section className="bg-bg-surface border border-border rounded-lg p-4 space-y-4">
          <h2 className="text-base font-semibold text-text-primary">Your experience</h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field label="How many local events have you run?">
              <input
                type="number"
                min="0"
                value={form.events_run_count}
                onChange={update('events_run_count')}
                className={inputClass}
              />
            </Field>
            <Field label="Rough average headcount at those events">
              <input value={form.avg_headcount} onChange={update('avg_headcount')} className={inputClass} />
            </Field>
          </div>
          <Field label="Describe the events you've managed">
            <textarea
              rows={4}
              value={form.events_run}
              onChange={update('events_run')}
              className={inputClass}
            />
          </Field>
          <Field
            label="Why do you want to host this event?"
            hint="If you'd rather answer on video or a voice memo, paste a direct link here (under 3 minutes)."
          >
            <textarea
              rows={4}
              value={form.motivation}
              onChange={update('motivation')}
              className={inputClass}
            />
          </Field>
        </section>

        <section className="bg-bg-surface border border-border rounded-lg p-4 space-y-4">
          <h2 className="text-base font-semibold text-text-primary">Anything else</h2>
          <Field
            label="Reference from the Explorer Series"
            hint="A Navigator, Council Member or avid player — name and email, so we can speak with them."
          >
            <input value={form.reference_contact} onChange={update('reference_contact')} className={inputClass} />
          </Field>
          <Field label="Is there anything else you'd like us to know?">
            <textarea rows={3} value={form.anything_else} onChange={update('anything_else')} className={inputClass} />
          </Field>
          <Field
            label="Another TO you think we should contact?"
            hint="Who they are, where they're located, and how to reach them."
          >
            <textarea rows={2} value={form.referral} onChange={update('referral')} className={inputClass} />
          </Field>
        </section>

        <label className="flex items-start gap-2 text-sm text-text-primary">
          <input
            type="checkbox"
            required
            checked={form.read_navigator_role}
            onChange={update('read_navigator_role')}
            className="mt-1"
          />
          <span>
            I have read the summary of the Navigator role and responsibilities, and the FAQs.{' '}
            <a
              href={NAVIGATOR_INFO_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="text-primary hover:underline"
            >
              Read it here
            </a>
            .
          </span>
        </label>

        {error && (
          <div className="text-sm rounded p-3 border bg-accent-red/10 border-accent-red/30 text-accent-red">
            {error}
          </div>
        )}

        <button
          type="submit"
          disabled={submitting}
          className="px-5 py-2 text-sm bg-secondary text-black font-medium rounded hover:bg-secondary/80 disabled:opacity-40 transition-colors"
        >
          {submitting
            ? (editing ? 'Saving…' : 'Submitting…')
            : (editing ? 'Update Application' : 'Submit Application')}
        </button>
      </form>
    </div>
  )
}
