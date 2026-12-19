import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { sound } from './sound'

export function SoundControls() {
  const prefs = useSyncExternalStore(
    (listener) => sound.subscribe(listener),
    () => sound.prefs,
  )
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const close = (e: PointerEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('pointerdown', close)
    return () => document.removeEventListener('pointerdown', close)
  }, [open])

  return (
    <div className="sound" ref={ref}>
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
        {prefs.muted ? 'Sound off' : 'Sound'}
      </button>
      {open && (
        <div className="sound-panel" role="group" aria-label="Sound settings">
          <label className="toggle">
            <input type="checkbox" checked={!prefs.muted} onChange={(e) => sound.setPrefs({ muted: !e.target.checked })} />
            Sound on
          </label>
          <label className="toggle">
            <input type="checkbox" checked={prefs.ambience} onChange={(e) => sound.setPrefs({ ambience: e.target.checked })} />
            Winter wind
          </label>
          <label className="volume">
            Volume
            <input
              type="range"
              min={0}
              max={1}
              step={0.05}
              value={prefs.volume}
              onChange={(e) => sound.setPrefs({ volume: Number(e.target.value) })}
            />
          </label>
          <button type="button" onClick={sound.test} disabled={prefs.muted || prefs.volume === 0}>
            Play test sound
          </button>
          {sound.status === 'suspended' && (
            <p className="hint">The browser is holding audio back. Click the test sound to allow it.</p>
          )}
        </div>
      )}
    </div>
  )
}
