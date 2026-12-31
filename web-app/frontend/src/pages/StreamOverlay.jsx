import { useSearchParams } from 'react-router-dom'
import OverlayCardPanel from '@/components/streamOverlay/OverlayCardPanel'
import OverlayPlayersBar from '@/components/streamOverlay/OverlayPlayersBar'
import OverlayScene from '@/components/streamOverlay/OverlayScene'
import { useOverlayState, useCardVisible, useTransparentPage } from '@/components/streamOverlay/useOverlay'

/**
 * OBS Browser Source pages (no site menu, see-through background):
 *   /stream-overlay/card?key=...     the card pop-up
 *   /stream-overlay/players?key=...  the two-player match bar
 *   /stream-overlay/scene?key=...    the whole 1920x1080 frame (card slot,
 *                                    webcam hole, match box) over the PSO capture
 * Optional ?size=<px> scales the text (default 16). Set them up from
 * /stream-overlay/control.
 */
export default function StreamOverlay({ mode = 'card' }) {
  const [params] = useSearchParams()
  const key = params.get('key') || ''
  const size = Math.min(48, Math.max(8, Number(params.get('size')) || 16))
  useTransparentPage()
  const { state, clockOffset, error } = useOverlayState(key)
  const visible = useCardVisible(state, clockOffset)

  if (mode === 'scene') {
    return (
      <div className="font-sans text-text-primary">
        {(!key || error === 'bad-key') && (
          <div className="absolute z-10 m-2 rounded bg-accent-red/90 px-3 py-2 text-sm text-white">
            Overlay key missing or out of date. Copy the link again from the Stream Overlay control page.
          </div>
        )}
        <OverlayScene state={state} cardVisible={visible} />
      </div>
    )
  }

  return (
    <div className="p-2 font-sans text-text-primary" style={{ fontSize: `${size}px` }}>
      {(!key || error === 'bad-key') && (
        <div className="rounded bg-accent-red/90 px-3 py-2 text-sm text-white">
          Overlay key missing or out of date. Copy the link again from the Stream Overlay control page.
        </div>
      )}
      {mode === 'players'
        ? <OverlayPlayersBar state={state} />
        : <OverlayCardPanel name={state?.card?.name} visible={visible} settings={state?.settings} />}
    </div>
  )
}
