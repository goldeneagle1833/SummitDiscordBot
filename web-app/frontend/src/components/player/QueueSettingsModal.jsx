import { useState, useEffect } from 'react'
import { getQueueSettings, setQueueSettings, getSkillWaitEstimate } from '@/api/players'

const DEFAULT_LIMITS = { min_start: 50, max_start: 400, largest_max: 800, step: 10, default_start: 120, default_max: 400 }
const QUEUE_CHOICES = [
  { value: 'ranked', label: 'Ranked' },
  { value: 'unranked', label: 'Unranked' },
  { value: 'testing', label: 'Casual' },
]

/** "instant", "40 s", "2 min 10 s" */
export function formatWait(seconds) {
  if (seconds == null) return null
  if (seconds < 5) return 'instant'
  if (seconds < 60) return `${Math.round(seconds)} s`
  const m = Math.floor(seconds / 60)
  const s = Math.round(seconds - m * 60)
  return s ? `${m} min ${s} s` : `${m} min`
}

/** Seconds of waiting before the range reaches its max (10 more every 10 seconds). */
export function secondsToMax(start, max) {
  return Math.max(0, Math.ceil((max - start) / 10) * 10)
}

const QUEUE_LABELS = { ranked: 'Ranked', unranked: 'Unranked', testing: 'Casual' }

function everyoneLabel(queues) {
  const names = queues.map((q) => QUEUE_LABELS[q] || q)
  if (names.length <= 1) return names.join('')
  return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`
}

export default function QueueSettingsModal({ playerId, onClose }) {
  const [voiceOnly, setVoiceOnly] = useState(false)
  // On unless the player turned it off
  const [tagMe, setTagMe] = useState(true)
  // Opt-in test: off unless the player turned it on
  const [skillMatch, setSkillMatch] = useState(false)
  // Queues where an admin turned Skill matching on for everyone
  const [everyone, setEveryone] = useState([])
  // Only send Skill matching when the player changed it, so saving another
  // setting never counts as turning it off
  const [skillTouched, setSkillTouched] = useState(false)
  const [startGap, setStartGap] = useState(DEFAULT_LIMITS.default_start)
  const [maxGap, setMaxGap] = useState(DEFAULT_LIMITS.default_max)
  const [limits, setLimits] = useState(DEFAULT_LIMITS)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState(null)

  useEffect(() => {
    getQueueSettings(playerId)
      .then((data) => {
        setVoiceOnly(Boolean(data.voice_only))
        setTagMe(data.tag_me !== false)
        const everyoneQueues = Array.isArray(data.skill_match_everyone) ? data.skill_match_everyone : []
        setEveryone(everyoneQueues)
        // With the admin "on for everyone" switch, it's on unless the player turned it off
        setSkillMatch(Boolean(data.skill_match) || (everyoneQueues.length > 0 && !data.skill_match_opted_out))
        if (data.skill_range_limits) setLimits({ ...DEFAULT_LIMITS, ...data.skill_range_limits })
        if (data.skill_start_gap) setStartGap(data.skill_start_gap)
        if (data.skill_max_gap) setMaxGap(data.skill_max_gap)
      })
      .catch((err) => setError(err.message || 'Failed to load settings'))
      .finally(() => setLoading(false))
  }, [playerId])

  useEffect(() => {
    const handler = (e) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', handler)
    return () => document.removeEventListener('keydown', handler)
  }, [onClose])

  const handleSave = async () => {
    setSaving(true)
    setError(null)
    try {
      await setQueueSettings(playerId, {
        voice_only: voiceOnly,
        tag_me: tagMe,
        ...(skillTouched ? { skill_match: skillMatch } : {}),
        skill_start_gap: startGap,
        skill_max_gap: Math.max(startGap, maxGap),
      })
      onClose()
    } catch (err) {
      setError(err.message || 'Failed to save settings')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60" onClick={onClose}>
      <div className="bg-bg-surface border border-border rounded-lg p-6 w-full max-w-md mx-4 max-h-[90vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
        <h3 className="text-lg font-semibold text-text-primary mb-1">Queue Settings</h3>
        <p className="text-xs text-text-muted mb-4">
          How the Summit bot treats you in the Discord queues.
        </p>

        {loading && <p className="text-sm text-text-muted py-4 text-center">Loading...</p>}

        {error && <p className="text-xs text-accent-red mb-3">{error}</p>}

        {!loading && (
          <div className="space-y-2">
            <SettingRow
              checked={voiceOnly}
              onToggle={() => setVoiceOnly((v) => !v)}
              title="🔊 Voice-only player"
              detail="Don't DM me when someone joins looking for a no-voice game while I'm queued for voice."
            />
            <SettingRow
              checked={tagMe}
              onToggle={() => setTagMe((v) => !v)}
              title="🔔 Tag me"
              detail="Ping me in the LFG channel when I'm matched with someone. When off, the match post still shows my name but doesn't notify me."
            />
            <SettingRow
              checked={skillMatch}
              onToggle={() => { setSkillMatch((v) => !v); setSkillTouched(true) }}
              title="🎯 Skill matching (test)"
              detail={`In Ranked, Unranked and Casual, only pair me with players near my lifetime rating (how good I am overall, whichever Avatar I queue with): within ${startGap} points at first, widening by 10 every 10 seconds I wait (60 a minute), up to ${Math.max(startGap, maxGap)}. Waits may be a little longer, mostly near the top or bottom of the ladder.`}
            />
            {everyone.length > 0 && (
              <p className="text-xs text-secondary px-1">
                Skill matching is on for everyone in {everyoneLabel(everyone)} right now.{' '}
                {skillMatch ? 'Turn it off here if you would rather not use it.' : "You've turned it off, so it doesn't apply to you."}
              </p>
            )}
            {skillMatch && (
              <SkillRangePanel
                playerId={playerId}
                startGap={startGap}
                maxGap={maxGap}
                limits={limits}
                onStart={(v) => { setStartGap(v); if (maxGap < v) setMaxGap(v) }}
                onMax={(v) => setMaxGap(Math.max(v, startGap))}
              />
            )}
          </div>
        )}

        <p className="text-xs text-text-muted mt-3">
          You can also use <code>/voice-only</code> or <code>!voice_only on</code> / <code>off</code>, and{' '}
          <code>/tag-me</code> or <code>!tag_me on</code> / <code>off</code>, and{' '}
          <code>/skill-match</code> or <code>!skill_match on</code> / <code>off</code> /{' '}
          <code>range 100 300</code> in Discord.
        </p>

        <div className="flex justify-end gap-2 mt-4">
          <button
            onClick={onClose}
            className="px-4 py-2 text-sm rounded border border-border text-text-muted hover:text-text-primary"
          >
            Cancel
          </button>
          <button
            onClick={handleSave}
            disabled={saving || loading}
            className="px-4 py-2 text-sm rounded bg-secondary text-black hover:opacity-90 disabled:opacity-50"
          >
            {saving ? 'Saving...' : 'Save'}
          </button>
        </div>
      </div>
    </div>
  )
}

function SettingRow({ checked, onToggle, title, detail }) {
  return (
    <label className="flex items-start gap-3 px-3 py-3 rounded bg-bg-raised border border-border cursor-pointer hover:border-secondary/50 transition-colors">
      <input
        type="checkbox"
        checked={checked}
        onChange={onToggle}
        className="w-4 h-4 mt-0.5 accent-secondary"
      />
      <span>
        <span className="block text-sm text-text-primary">{title}</span>
        <span className="block text-xs text-text-muted mt-0.5">{detail}</span>
      </span>
      <span className={`ml-auto text-xs whitespace-nowrap ${checked ? 'text-green-400' : 'text-text-muted'}`}>
        {checked ? 'On' : 'Off'}
      </span>
    </label>
  )
}

function RangeSlider({ label, value, min, max, step, onChange, hint }) {
  return (
    <label className="block">
      <span className="flex items-baseline justify-between text-xs text-text-muted">
        <span>{label}</span>
        <span className="text-sm text-text-primary font-semibold tabular-nums">±{value}</span>
      </span>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        className="w-full accent-secondary"
        aria-label={label}
      />
      {hint && <span className="block text-[11px] text-text-muted">{hint}</span>}
    </label>
  )
}

function SkillRangePanel({ playerId, startGap, maxGap, limits, onStart, onMax }) {
  const [queue, setQueue] = useState('ranked')
  const [estimate, setEstimate] = useState(null)
  const [estimating, setEstimating] = useState(false)
  const [estimateError, setEstimateError] = useState(null)
  const top = Math.max(startGap, maxGap)

  // Look up the saved estimate a moment after the sliders stop moving
  useEffect(() => {
    let cancelled = false
    setEstimating(true)
    const timer = setTimeout(() => {
      getSkillWaitEstimate(playerId, { start: startGap, max: top, queue })
        .then((data) => { if (!cancelled) { setEstimate(data); setEstimateError(null) } })
        .catch((err) => { if (!cancelled) setEstimateError(err.message || 'Could not estimate the wait') })
        .finally(() => { if (!cancelled) setEstimating(false) })
    }, 150)
    return () => { cancelled = true; clearTimeout(timer) }
  }, [playerId, startGap, top, queue])

  const est = estimate?.estimate
  const off = estimate?.without_skill_matching
  const noGameShare = est?.found_share != null ? 1 - est.found_share : null

  return (
    <div className="px-3 py-3 rounded bg-bg-raised border border-secondary/40 space-y-3">
      <RangeSlider
        label="Starting range"
        value={startGap}
        min={limits.min_start}
        max={limits.max_start}
        step={limits.step}
        onChange={onStart}
        hint="Rating points apart you'll accept as soon as you join."
      />
      <RangeSlider
        label="Max range"
        value={top}
        min={limits.min_start}
        max={limits.largest_max}
        step={limits.step}
        onChange={onMax}
        hint={top > startGap
          ? `Widens to this after ${formatWait(secondsToMax(startGap, top))} in queue. You're never paired further apart.`
          : 'Same as your starting range: the range never widens.'}
      />
      {(startGap !== limits.default_start || top !== limits.default_max) && (
        <button
          type="button"
          onClick={() => { onStart(limits.default_start); onMax(limits.default_max) }}
          className="text-[11px] text-secondary hover:underline"
        >
          Reset to {limits.default_start} / {limits.default_max}
        </button>
      )}

      <div className="border-t border-border pt-3" data-testid="wait-estimate">
        <div className="flex items-center justify-between gap-2 mb-1">
          <span className="text-xs font-semibold text-text-primary">⏱️ Estimated wait</span>
          <div className="flex gap-1">
            {QUEUE_CHOICES.map((q) => (
              <button
                key={q.value}
                type="button"
                onClick={() => setQueue(q.value)}
                className={`px-2 py-0.5 rounded text-[11px] border ${queue === q.value ? 'border-secondary text-secondary' : 'border-border text-text-muted hover:text-text-primary'}`}
              >
                {q.label}
              </button>
            ))}
          </div>
        </div>
        {estimateError && <p className="text-xs text-accent-red">{estimateError}</p>}
        {!estimateError && !estimate && <p className="text-xs text-text-muted">Loading...</p>}
        {!estimateError && estimate && !estimate.ready && (
          <p className="text-xs text-text-muted">Estimates are being worked out. Check back in a few minutes.</p>
        )}
        {!estimateError && estimate?.ready && !est && (
          <p className="text-xs text-text-muted">Not enough recent games in this queue to estimate yet.</p>
        )}
        {!estimateError && est && (
          <div className={estimating ? 'opacity-60 transition-opacity' : 'transition-opacity'}>
            {est.median_seconds != null ? (
              <p className="text-sm text-text-primary">
                Usually <strong>{formatWait(est.median_seconds)}</strong>
                {est.p90_seconds != null && est.p90_seconds > est.median_seconds && (
                  <span className="text-text-muted text-xs"> · 9 in 10 games within {formatWait(est.p90_seconds)}</span>
                )}
              </p>
            ) : (
              <p className="text-sm text-text-primary">No fair opponent found in 30 minutes at most times.</p>
            )}
            {noGameShare != null && noGameShare >= 0.05 && (
              <p className="text-xs text-amber-400 mt-0.5">
                {Math.round(noGameShare * 100)}% of the time nobody in range showed up within 30 minutes. Try a wider max range.
              </p>
            )}
            {off?.median_seconds != null && (
              <p className="text-xs text-text-muted mt-0.5">
                With Skill matching off: usually {formatWait(off.median_seconds)}
                {off.p90_seconds != null && off.p90_seconds > off.median_seconds && <>, 9 in 10 within {formatWait(off.p90_seconds)}</>}.
              </p>
            )}
            <p className="text-[11px] text-text-muted mt-1">
              Rough guide from {estimate.days} days of real {QUEUE_CHOICES.find((q) => q.value === estimate.queue)?.label || ''} queue
              joins at your lifetime rating {estimate.rating}
              {estimate.built_at ? `, updated ${new Date(estimate.built_at).toLocaleDateString()}` : ''}. Waits are longer late at night.
            </p>
          </div>
        )}
      </div>
    </div>
  )
}
