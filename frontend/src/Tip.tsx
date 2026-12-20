import { useId, useState, type ReactNode } from 'react'

/**
 * Hover or focus to show a short explanation. The bubble is fixed-positioned so
 * scrolling side panels never clip it.
 */
export function Tip({ text, children, className }: { text: string; children: ReactNode; className?: string }) {
  const id = useId()
  const [at, setAt] = useState<{ x: number; y: number } | null>(null)
  const show = (el: HTMLElement) => {
    const r = el.getBoundingClientRect()
    const x = Math.min(Math.max(r.left + r.width / 2, 150), window.innerWidth - 150)
    setAt({ x, y: r.bottom + 6 })
  }
  return (
    <span
      className={`tip ${className ?? ''}`}
      tabIndex={0}
      aria-describedby={at ? id : undefined}
      onMouseEnter={(e) => show(e.currentTarget)}
      onFocus={(e) => show(e.currentTarget)}
      onMouseLeave={() => setAt(null)}
      onBlur={() => setAt(null)}
    >
      {children}
      {at && (
        <span role="tooltip" id={id} className="tip-bubble" style={{ left: at.x, top: at.y }}>
          {text}
        </span>
      )}
    </span>
  )
}
