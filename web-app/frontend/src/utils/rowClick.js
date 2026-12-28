const INTERACTIVE = 'a,button,input,select,textarea,label,summary,[role="button"]'

/**
 * Click handler for a whole table row or card. Links and buttons inside the
 * row keep doing their own thing, and selecting text never triggers it.
 */
export function rowClick(action) {
  return (e) => {
    if (e.defaultPrevented || e.target.closest?.(INTERACTIVE)) return
    if (window.getSelection?.()?.toString()) return
    action(e)
  }
}

/** A row that opens a page, from its top (Ctrl/Cmd+click: in a new tab, like a link). */
export function rowLink(navigate, to) {
  return rowClick((e) => {
    if (e.ctrlKey || e.metaKey) {
      window.open(to, '_blank', 'noopener')
      return
    }
    navigate(to)
    window.scrollTo(0, 0)
  })
}
