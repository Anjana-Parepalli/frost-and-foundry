import { useEffect, useRef } from 'react'
import type { WeatherName } from './types'

// Cosmetic weather: snow on a canvas behind the board, frost creeping in from the
// screen edges, and a colder tint. Density changes gradually, so a freeze fills
// the sky from the top and a thaw lets the remaining flakes fall away. Nothing
// here covers the board or changes what the player can do.

type Flake = { x: number; y: number; r: number; vy: number; drift: number; phase: number; alpha: number }

const DENSITY: Record<WeatherName, number> = { clear: 14, snowfall: 110, blizzard: 190 } // per 1440 x 900
const WIND: Record<WeatherName, number> = { clear: 0.15, snowfall: 0.35, blizzard: 2.6 }
const FALL: Record<WeatherName, number> = { clear: 0.18, snowfall: 0.9, blizzard: 2.2 }

function reducedMotion(): boolean {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

function spawn(width: number, height: number, weather: WeatherName, anywhere: boolean): Flake {
  const clear = weather === 'clear'
  return {
    x: Math.random() * (width + 200) - 100,
    y: anywhere ? Math.random() * height : -10 - Math.random() * 40,
    r: clear ? 0.6 + Math.random() * 0.9 : 0.8 + Math.random() * (weather === 'blizzard' ? 2.2 : 1.9),
    vy: (0.6 + Math.random() * 0.8) * FALL[weather],
    drift: Math.random() * 0.6 + 0.2,
    phase: Math.random() * Math.PI * 2,
    alpha: clear ? 0.12 + Math.random() * 0.18 : weather === 'blizzard' ? 0.22 + Math.random() * 0.38 : 0.35 + Math.random() * 0.45,
  }
}

export function WeatherLayer({ weather }: { weather: WeatherName }) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const weatherRef = useRef(weather)
  useEffect(() => {
    weatherRef.current = weather
  }, [weather])

  useEffect(() => {
    const canvas = canvasRef.current
    const ctx = canvas?.getContext('2d')
    if (!canvas || !ctx) return
    let flakes: Flake[] = []
    let frame = 0
    let last = performance.now()
    let width = 0
    let height = 0

    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2)
      width = window.innerWidth
      height = window.innerHeight
      canvas.width = Math.round(width * dpr)
      canvas.height = Math.round(height * dpr)
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    }
    resize()
    window.addEventListener('resize', resize)

    const tick = (now: number) => {
      const dt = Math.min((now - last) / 16.67, 3)
      last = now
      const w = weatherRef.current
      const target = Math.round((DENSITY[w] * width * height) / (1440 * 900))
      // Freeze: a few new flakes per frame from the top. First frame: fill the sky.
      if (flakes.length === 0 && target > 0 && frame === 1) {
        flakes = Array.from({ length: target }, () => spawn(width, height, w, true))
      }
      for (let i = 0; i < 4 && flakes.length < target; i++) flakes.push(spawn(width, height, w, false))
      const gust = WIND[w] * (1 + 0.35 * Math.sin(now / 1700))
      ctx.clearRect(0, 0, width, height)
      ctx.fillStyle = '#e8f1f7'
      ctx.strokeStyle = '#e8f1f7'
      const streak = w === 'blizzard'
      const keep: Flake[] = []
      let alive = flakes.length
      for (const f of flakes) {
        f.phase += 0.02 * dt
        f.x += (gust * f.drift + Math.sin(f.phase) * 0.3) * dt
        f.y += f.vy * dt
        if (f.y > height + 10 || f.x > width + 120) {
          // Thaw: a flake leaving the screen is dropped while there are too many.
          if (alive > target) {
            alive--
            continue
          }
          Object.assign(f, spawn(width, height, w, false))
        }
        keep.push(f)
        ctx.globalAlpha = f.alpha
        if (streak) {
          ctx.lineWidth = f.r
          ctx.beginPath()
          ctx.moveTo(f.x, f.y)
          ctx.lineTo(f.x - gust * f.drift * 3, f.y - f.vy * 3)
          ctx.stroke()
        } else {
          ctx.beginPath()
          ctx.arc(f.x, f.y, f.r, 0, Math.PI * 2)
          ctx.fill()
        }
      }
      flakes = keep
      ctx.globalAlpha = 1
      frame++
      if (!reducedMotion()) raf = requestAnimationFrame(tick)
      else ctx.clearRect(0, 0, width, height)
    }

    let raf = 0
    const start = () => {
      cancelAnimationFrame(raf)
      if (reducedMotion()) {
        ctx.clearRect(0, 0, width, height)
        return
      }
      frame = 1
      last = performance.now()
      raf = requestAnimationFrame(tick)
    }
    start()
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)')
    motion.addEventListener('change', start)
    return () => {
      cancelAnimationFrame(raf)
      window.removeEventListener('resize', resize)
      motion.removeEventListener('change', start)
    }
  }, [])

  return (
    <div className={`atmosphere atmosphere-${weather}`} aria-hidden>
      <div className="chill" />
      <canvas ref={canvasRef} className="snow" />
      <div className="frost-edge" />
      <FrostCorners />
    </div>
  )
}

// Deterministic frost ferns growing from the four screen corners (shown in blizzards).
function fern(seed: number): string {
  let s = seed
  const rand = () => {
    s = (s * 16807) % 2147483647
    return s / 2147483647
  }
  const parts: string[] = []
  for (let b = 0; b < 7; b++) {
    const angle = (b / 6) * (Math.PI / 2) + (rand() - 0.5) * 0.2
    const length = 55 + rand() * 45
    const ex = Math.cos(angle) * length
    const ey = Math.sin(angle) * length
    parts.push(`M0 0L${ex.toFixed(1)} ${ey.toFixed(1)}`)
    for (let t = 0.2; t < 0.95; t += 0.13 + rand() * 0.08) {
      const px = Math.cos(angle) * length * t
      const py = Math.sin(angle) * length * t
      const twig = (1 - t) * (14 + rand() * 10)
      for (const side of [-1, 1]) {
        const a = angle + side * (Math.PI / 3)
        parts.push(`M${px.toFixed(1)} ${py.toFixed(1)}l${(Math.cos(a) * twig).toFixed(1)} ${(Math.sin(a) * twig).toFixed(1)}`)
      }
    }
  }
  return parts.join('')
}

const FERNS = [fern(11), fern(29), fern(47), fern(83)]

function FrostCorners() {
  return (
    <div className="frost-corners">
      {['tl', 'tr', 'bl', 'br'].map((corner, i) => (
        <svg key={corner} className={`frost-fern fern-${corner}`} viewBox="0 0 110 110">
          <path d={FERNS[i]} />
        </svg>
      ))}
    </div>
  )
}
