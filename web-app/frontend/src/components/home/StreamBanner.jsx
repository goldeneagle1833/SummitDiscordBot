import { useEffect, useState } from 'react'
import { getAvatarImageFiles } from '@/api/cards'
import { getAvatarImagePath } from '@/utils/avatarBadges'
import { sizedImage } from '@/utils/sizedImage'
import { FEATURED_STREAM, countdownParts, streamDateText, streamPhase } from '@/utils/featuredStream'

const LOGO = '/static/images/summit-logo-hero.png'

function useNow(active) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!active) return
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [active])
  return now
}

function Tile({ value, label }) {
  return (
    <div className="flex flex-col items-center justify-center w-11 sm:w-14 h-11 sm:h-14 rounded-md bg-black/60 border border-secondary/50">
      <span className="text-lg sm:text-2xl font-bold leading-none text-secondary tabular-nums">
        {String(value).padStart(2, '0')}
      </span>
      <span className="text-[9px] sm:text-[10px] uppercase tracking-wider text-text-muted mt-0.5">{label}</span>
    </div>
  )
}

// Each art box is 56% of the banner; the visible half of the banner is 50%,
// so its middle sits at 25 / 56 of the left box (mirrored on the right).
const LEFT_CENTER = 25 / 56

function Art({ src, focus = { x: 0.5, y: 0.3 }, center, className, clip, testId }) {
  return (
    <div className={`absolute inset-y-0 w-[56%] overflow-hidden ${className}`} style={{ clipPath: clip }}>
      {src && (
        <img
          src={src}
          alt=""
          data-testid={testId}
          className="absolute max-w-none w-[max(115%,380px)] h-auto top-[30%] sm:top-[36%]"
          style={{
            left: `${center * 100}%`,
            transform: `translate(-${focus.x * 100}%, -${focus.y * 100}%)`,
          }}
        />
      )}
    </div>
  )
}

function Player({ player, side }) {
  const right = side === 'right'
  return (
    <div className={`absolute bottom-3 sm:bottom-5 ${right ? 'right-3 sm:right-6 text-right' : 'left-3 sm:left-6'} max-w-[38%] sm:max-w-[30%]`}>
      <div className="text-lg sm:text-3xl font-display font-bold text-white leading-tight [text-shadow:0_2px_8px_rgba(0,0,0,0.9)]">
        {player.name}
      </div>
      <div className="text-xs sm:text-sm font-semibold text-secondary [text-shadow:0_1px_4px_rgba(0,0,0,0.9)]">{player.avatar}</div>
      {player.blurb && (
        <p className="hidden md:block text-xs leading-snug text-white/80 mt-1 [text-shadow:0_1px_4px_rgba(0,0,0,0.9)]">
          {player.blurb}
        </p>
      )}
    </div>
  )
}

/**
 * Banner at the top of the home page promoting a live stream: the two
 * players' Avatar art split down the middle, a countdown and a YouTube link.
 * Hides itself once the stream's live window has passed.
 */
export default function StreamBanner({ stream = FEATURED_STREAM }) {
  const [art, setArt] = useState({})
  const initialPhase = streamPhase(stream)
  const now = useNow(initialPhase !== 'over')
  const phase = streamPhase(stream, now)

  useEffect(() => {
    if (!stream || initialPhase === 'over') return
    let alive = true
    getAvatarImageFiles()
      .then((files) => {
        if (!alive || !Array.isArray(files)) return
        const src = (name) => {
          const f = getAvatarImagePath(name, files)
          return f ? sizedImage(`/avatar-images/${f}`, 800) : null
        }
        setArt({ left: src(stream.left.avatar), right: src(stream.right.avatar) })
      })
      .catch(() => {})
    return () => { alive = false }
  }, [stream, initialPhase])

  if (!stream || phase === 'over') return null

  const live = phase === 'live'
  const { days, hours, mins, secs } = countdownParts(stream.start, now)

  return (
    <section
      aria-label={`${stream.title} live stream`}
      data-testid="stream-banner"
      className="relative overflow-hidden rounded-[10px] border border-secondary/40 bg-bg-dark h-[300px] sm:h-[280px] shadow-[0_0_40px_rgba(54,83,160,0.35)]"
    >
      {/* Avatar art, split on a diagonal. Each half is its own box so the
          character can be centered in the part of it that shows. */}
      <Art
        src={art.left}
        focus={stream.left.focus}
        center={LEFT_CENTER}
        className="left-0 bg-brand-panel"
        clip="polygon(0 0, 100% 0, 78.57% 100%, 0 100%)"
        testId="stream-art-left"
      />
      <Art
        src={art.right}
        focus={stream.right.focus}
        center={1 - LEFT_CENTER}
        className="right-0 bg-[#1b2a1d]"
        clip="polygon(21.43% 0, 100% 0, 100% 100%, 0 100%)"
        testId="stream-art-right"
      />
      <svg className="absolute inset-0 w-full h-full pointer-events-none" preserveAspectRatio="none" viewBox="0 0 100 100" aria-hidden="true">
        <line x1="56" y1="0" x2="44" y2="100" stroke="white" strokeWidth="3" vectorEffect="non-scaling-stroke" />
      </svg>
      {/* Darken the middle and bottom so the text reads on any art */}
      <div className="absolute inset-0 bg-[radial-gradient(ellipse_at_center,rgba(13,17,23,0.82)_0%,rgba(13,17,23,0.5)_35%,rgba(13,17,23,0.05)_70%)]" />
      <div className="absolute inset-x-0 bottom-0 h-2/5 bg-gradient-to-t from-black/85 to-transparent" />

      {/* Centre */}
      <div className="relative h-full flex flex-col items-center justify-start sm:justify-center pt-4 sm:pt-0 px-4 text-center">
        <div className="flex items-center gap-2 text-white/90 text-xs sm:text-sm font-display">
          <img src={LOGO} alt="" className="h-5 sm:h-6 w-auto" />
          {stream.kicker}
        </div>
        <h2 className="text-2xl sm:text-4xl lg:text-5xl font-display font-bold text-secondary leading-tight [text-shadow:0_3px_12px_rgba(0,0,0,0.9)]">
          {stream.title}
        </h2>
        <div className="text-3xl sm:text-5xl font-black italic text-red-500 leading-none my-1 [text-shadow:0_3px_10px_rgba(0,0,0,0.9)]">
          VS
        </div>
        {live ? (
          <div className="flex items-center gap-2 mt-1">
            <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-red-600 text-white text-xs font-bold uppercase tracking-wider">
              <span className="w-2 h-2 rounded-full bg-white animate-pulse" /> Live now
            </span>
          </div>
        ) : (
          <div className="flex gap-1.5 sm:gap-2 mt-1" aria-label={`${days} days ${hours} hours ${mins} minutes until the stream`}>
            <Tile value={days} label="days" />
            <Tile value={hours} label="hours" />
            <Tile value={mins} label="mins" />
            <Tile value={secs} label="sec" />
          </div>
        )}
        <p className="text-[11px] sm:text-xs text-white/85 mt-2 [text-shadow:0_1px_4px_rgba(0,0,0,0.9)]">
          {streamDateText(stream.start)}{stream.format ? ` · ${stream.format}` : ''}
        </p>
        <a
          href={stream.url}
          target="_blank"
          rel="noopener noreferrer"
          className="mt-2 inline-flex items-center gap-1.5 h-9 px-4 rounded-soft bg-secondary hover:bg-secondary-light text-bg-dark text-sm font-bold transition-colors"
        >
          {live ? 'Watch live on YouTube' : 'Get a reminder on YouTube'}
          <span aria-hidden="true">↗</span>
        </a>
      </div>

      <Player player={stream.left} side="left" />
      <Player player={stream.right} side="right" />
    </section>
  )
}
