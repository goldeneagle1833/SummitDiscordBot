import { Fragment, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import usePageTitle from '@/hooks/usePageTitle'
import Spinner from '@/components/ui/Spinner'
import { forceDeploy, getDeploys } from '@/api/admin'

const fmt = (n) => (n ?? 0).toLocaleString('en-US')
const when = (epoch) =>
  new Date(epoch * 1000).toLocaleString('en-US', {
    month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: 'America/New_York',
  })
const rate = (s) => (s?.requests ? `${((s.errors / s.requests) * 100).toFixed(1)}%` : '–')
const secs = (p) => (p == null ? '–' : `${Number(p).toFixed(2)} s`)
const duration = (a, b) => {
  const m = Math.max(0, Math.round((b - a) / 60))
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`
}

const KIND = { canary: 'Canary', web: 'All at once', rollback: 'Rollback' }

function StateBadge({ state }) {
  const style = {
    running: 'bg-secondary/20 text-secondary',
    done: 'bg-accent-green/20 text-accent-green',
    failed: 'bg-accent-red/20 text-accent-red',
  }[state] || 'bg-bg-elevated text-text-muted'
  const label = { running: 'Rolling out', done: 'Live', failed: 'Stopped' }[state] || state
  return <span className={`text-xs font-semibold px-2 py-0.5 rounded-full ${style}`}>{label}</span>
}

/** New vs live for one step: requests, error rate and slowest-5% time. */
function Compare({ step }) {
  const rows = [
    { key: 'new', label: 'New release', s: step.new },
    { key: 'live', label: 'Live release', s: step.live },
  ]
  return (
    <table className="w-full text-sm tabular-nums">
      <thead>
        <tr className="text-text-muted text-xs">
          <th className="text-left font-normal py-1"></th>
          <th className="text-right font-normal">Requests</th>
          <th className="text-right font-normal">Errors</th>
          <th className="text-right font-normal">Slowest 5%</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.key} className="border-t border-border">
            <td className="py-1.5 text-text-primary">{r.label}</td>
            <td className="text-right">{fmt(r.s?.requests)}</td>
            <td className={`text-right ${r.s?.errors ? 'text-accent-red' : ''}`}>{fmt(r.s?.errors)} ({rate(r.s)})</td>
            <td className="text-right">{secs(r.s?.p95)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

/** 5% → 20% → 50% → everyone, with done / current / failed marks. */
function Steps({ rollout }) {
  const plan = (rollout.plan || '').split(/\s+/).filter(Boolean).map(Number)
  const done = Object.fromEntries((rollout.steps || []).map((s) => [s.percent, s.verdict]))
  const all = [...plan, 100]
  return (
    <ol className="flex flex-wrap items-center gap-1.5 text-sm" aria-label="Rollout steps">
      {all.map((p, i) => {
        let cls = 'border-border text-text-muted'
        if (done[p] === 'passed' || (p === 100 && rollout.state === 'done')) cls = 'border-accent-green text-accent-green'
        else if (done[p] === 'failed') cls = 'border-accent-red text-accent-red'
        else if (rollout.state === 'running' && rollout.percent === p) cls = 'border-secondary text-secondary font-semibold'
        return (
          <li key={p} className="flex items-center gap-1.5">
            {i > 0 && <span className="text-text-muted">→</span>}
            <span className={`border rounded-full px-2.5 py-0.5 ${cls}`}>{p === 100 ? 'Everyone' : `${p}%`}</span>
          </li>
        )
      })}
    </ol>
  )
}

/**
 * What changed in a release: one bullet per merged PR (linked to GitHub) with
 * links to the site pages it changed, plus
 * a link to the full GitHub compare. The list is open on the rollout card and
 * folded on earlier deploys.
 */
export function Changes({ deploy, repoUrl, open = false }) {
  const items = deploy.changes
  const link = deploy.compare_url
  if (!link && !items?.length) return null
  if (!items?.length) {
    return (
      <p className="text-xs mt-1">
        <a href={link} target="_blank" rel="noopener noreferrer" className="text-secondary hover:underline">
          See what changed on GitHub
        </a>
      </p>
    )
  }
  return (
    <details className="text-sm mt-1" open={open} data-testid="changes">
      <summary className="cursor-pointer text-text-muted">
        What changed ({items.length} {items.length === 1 ? 'change' : 'changes'})
      </summary>
      <ul className="list-disc pl-5 mt-1 space-y-0.5 text-text-primary">
        {items.map((c, i) => (
          <li key={c.number ?? `c${i}`}>
            {c.title}
            {(c.links || []).map((href) => (
              <Fragment key={href}>
                {' '}
                <Link to={href} className="text-xs text-secondary hover:underline whitespace-nowrap">
                  {href === '/' ? 'Home page' : href} ↗
                </Link>
              </Fragment>
            ))}
            {c.number != null && repoUrl && (
              <>
                {' '}
                <a href={`${repoUrl}/pull/${c.number}`} target="_blank" rel="noopener noreferrer"
                  className="text-xs text-text-muted hover:text-secondary hover:underline">#{c.number}</a>
              </>
            )}
          </li>
        ))}
      </ul>
      {link && (
        <p className="text-xs mt-1">
          <a href={link} target="_blank" rel="noopener noreferrer" className="text-secondary hover:underline">
            Full compare on GitHub
          </a>
        </p>
      )}
    </details>
  )
}

/**
 * Force deploy: while a canary rolls out, put it live for everyone now;
 * otherwise deploy all at once without a merge (picks up .env changes).
 * Two taps (button, then "Yes") so it can't go off by accident.
 */
export function ForceDeploy({ force, onDone }) {
  const [confirm, setConfirm] = useState(false)
  const [bot, setBot] = useState(true)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState(null)
  if (!force) return null
  const skip = force.mode === 'skip_canary'
  const pending = force.pending
  const disabled = !force.ready || force.mode === 'wait' || !!pending || busy

  const go = () => {
    setBusy(true)
    setMsg(null)
    forceDeploy({ bot: skip ? false : bot })
      .then(() => { setConfirm(false); setMsg({ ok: true, text: 'Sent. The server starts it within a few seconds.' }); onDone?.() })
      .catch((e) => setMsg({ ok: false, text: e.message || 'Could not force the deploy' }))
      .finally(() => setBusy(false))
  }

  let note
  if (pending) note = `${pending.by || 'An admin'} forced a deploy at ${when(pending.at)}. Starting…`
  else if (!force.ready) note = 'This button starts working after the next deploy finishes (the server needs this update first).'
  else if (force.mode === 'wait') note = 'A deploy is running right now. Wait for it to finish, then try again.'
  else if (skip) note = 'Skips the rest of the canary checks and puts the new release live for everyone now.'
  else note = `Deploys ${force.tag || 'the live release'} all at once, right now, without a merge. Use it after changing the server's .env, or to push through a release whose canary was stopped.`

  return (
    <section className="bg-bg-surface border border-border rounded-soft p-3 sm:p-4 space-y-2" data-testid="force-deploy">
      <h2 className="font-semibold text-text-primary">{skip ? 'Skip the canary' : 'Force deploy'}</h2>
      <p className="text-sm text-text-muted">{note}</p>
      {!skip && !disabled && (
        <label className="flex items-center gap-2 text-sm text-text-primary">
          <input type="checkbox" checked={bot} onChange={(e) => setBot(e.target.checked)} />
          Restart the bot too (needed for bot settings in .env, takes the bot offline for about 30 s)
        </label>
      )}
      {!confirm ? (
        <button type="button" disabled={disabled} onClick={() => setConfirm(true)}
          className="px-3 py-1.5 rounded-soft text-sm font-semibold bg-accent-red text-white hover:opacity-90 disabled:opacity-40 disabled:cursor-not-allowed">
          {skip ? 'Put it live for everyone now' : 'Force deploy now'}
        </button>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm text-text-primary">
            {skip ? 'Put it live for everyone?' : `Deploy ${force.tag || 'now'}${bot ? ' and restart the bot' : ''}?`}
          </span>
          <button type="button" onClick={go} disabled={busy}
            className="px-3 py-1.5 rounded-soft text-sm font-semibold bg-accent-red text-white disabled:opacity-40">
            {busy ? 'Sending…' : 'Yes, do it'}
          </button>
          <button type="button" onClick={() => setConfirm(false)} disabled={busy}
            className="px-3 py-1.5 rounded-soft text-sm border border-border text-text-primary">
            Cancel
          </button>
        </div>
      )}
      {msg && <p className={`text-sm ${msg.ok ? 'text-accent-green' : 'text-accent-red'}`}>{msg.text}</p>}
    </section>
  )
}

function Rollout({ rollout, now, repoUrl }) {
  const cur = rollout.current
  const left = cur && rollout.minutes ? cur.since + rollout.minutes * 60 - now : null
  return (
    <section className="bg-bg-surface border border-border rounded-soft p-3 sm:p-4 space-y-3" data-testid="rollout">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="font-semibold text-text-primary">{rollout.tag}</h2>
        <StateBadge state={rollout.state} />
        <span className="text-xs text-text-muted">
          {KIND[rollout.kind] || rollout.kind} · from {rollout.from || '–'} · started {when(rollout.started)}
          {rollout.forced_by ? ` · forced by ${rollout.forced_by}` : ''}
        </span>
      </div>
      <Changes deploy={rollout} repoUrl={repoUrl} open />
      {rollout.kind === 'canary' && <Steps rollout={rollout} />}
      {rollout.state === 'running' && cur && (
        <div>
          <p className="text-sm text-text-primary mb-1">
            {cur.percent}% of visitors (and all admins) are on the new release
            {left != null && (left > 0 ? `, next check in about ${Math.ceil(left / 60)} min` : ', checking now')}.
          </p>
          <Compare step={cur} />
        </div>
      )}
      {rollout.reason && <p className="text-sm text-accent-red">{rollout.reason}</p>}
      {(rollout.steps || []).length > 0 && (
        <details className="text-sm" open={rollout.state !== 'running'}>
          <summary className="cursor-pointer text-text-muted">Finished steps</summary>
          <div className="mt-2 space-y-3">
            {rollout.steps.map((s) => (
              <div key={s.percent}>
                <p className="text-xs text-text-muted">
                  {s.percent}% · {{ passed: 'passed', skipped: 'skipped (forced live)' }[s.verdict] || 'failed'} · {duration(s.since, s.ended)}
                </p>
                <Compare step={s} />
              </div>
            ))}
          </div>
        </details>
      )}
    </section>
  )
}

export default function Deploys() {
  usePageTitle('Deploys')
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)

  const [reload, setReload] = useState(0)

  useEffect(() => {
    let stop = false
    let timer
    const load = () =>
      getDeploys()
        .then((d) => {
          if (stop) return
          setData(d)
          setError(null)
          // Refresh every 15 s while a deploy runs or a forced one is waiting, else every minute
          timer = setTimeout(load, d.rollout?.state === 'running' || d.force?.pending ? 15000 : 60000)
        })
        .catch((e) => {
          if (stop) return
          setError(e.message || 'Could not load deploys')
          timer = setTimeout(load, 60000)
        })
    load()
    return () => { stop = true; clearTimeout(timer) }
  }, [reload])

  const running = data?.rollout?.state === 'running'
  const past = (data?.history || []).filter((h) => !(running && h.started === data.rollout.started))

  return (
    <div className="max-w-3xl mx-auto px-3 sm:px-4 py-6 space-y-4">
      <div>
        <Link to="/admin" className="text-sm text-text-muted hover:text-secondary">&larr; Admin</Link>
        <h1 className="text-2xl font-display text-secondary mt-1">Deploys</h1>
        <p className="text-sm text-text-muted mt-1">
          Site releases and canary rollouts. A canary gives the new release to a growing share of visitors and
          compares its errors and speed with the live release after each step. Admins get it from the first step.
        </p>
      </div>

      {error && <p className="text-accent-red text-sm">{error}</p>}
      {!data && !error && <Spinner className="py-12" />}

      {data && (
        <>
          <p className="text-sm text-text-primary">
            This page is served by <span className="font-semibold">{data.release || 'an unknown release'}</span>.
          </p>
          {!data.available && (
            <p className="text-sm text-text-muted">
              Deploys show here once the site runs on release images (after the one-time cutover).
            </p>
          )}
          {data.available && !data.rollout && past.length === 0 && (
            <p className="text-sm text-text-muted">
              No deploys yet. The next canary, all-at-once release or rollback will show here.
            </p>
          )}
          {data.available && <ForceDeploy force={data.force} onDone={() => setTimeout(() => setReload((n) => n + 1), 3000)} />}
          {data.rollout && <Rollout rollout={data.rollout} now={data.now} repoUrl={data.repo_url} />}
          {past.length > 0 && (
            <section className="bg-bg-surface border border-border rounded-soft p-3 sm:p-4">
              <h2 className="font-semibold text-text-primary">Earlier deploys</h2>
              <ul className="divide-y divide-border mt-2">
                {past.map((h) => (
                  <li key={`${h.started}-${h.tag}`} className="py-2 text-sm">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium text-text-primary">{h.tag}</span>
                      <StateBadge state={h.state} />
                      <span className="text-xs text-text-muted">
                        {KIND[h.kind] || h.kind} · {when(h.started)} · {duration(h.started, h.updated)}
                        {h.from ? ` · was ${h.from}` : ''}
                        {h.forced_by ? ` · forced by ${h.forced_by}` : ''}
                      </span>
                    </div>
                    {h.reason && <p className="text-xs text-accent-red mt-0.5">{h.reason}</p>}
                    <Changes deploy={h} repoUrl={data.repo_url} />
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
    </div>
  )
}
