import { useEffect, useMemo, useRef, useState } from 'react'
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
      <FrostBorder />
    </div>
  )
}

// Deterministic frost along all four screen edges: sprigs grow inward from the
// border, longer towards the corners, with loose six-armed crystals among them.
// Snowfall shows the first frost; a blizzard grows it fully.

function seeded(seed: number) {
  let s = seed
  return () => {
    s = (s * 16807) % 2147483647
    return s / 2147483647
  }
}

const f = (n: number) => n.toFixed(1)

/** A branch from (x, y) along `angle`, with paired side twigs, as path data (main, twigs). */
function sprig(x: number, y: number, angle: number, length: number, rand: () => number): [string, string] {
  const ex = x + Math.cos(angle) * length
  const ey = y + Math.sin(angle) * length
  let twigs = ''
  for (let t = 0.18; t < 0.92; t += 0.14 + rand() * 0.1) {
    const px = x + Math.cos(angle) * length * t
    const py = y + Math.sin(angle) * length * t
    const twig = (1 - t) * length * (0.28 + rand() * 0.16)
    for (const side of [-1, 1]) {
      const a = angle + side * (Math.PI / 3)
      twigs += `M${f(px)} ${f(py)}l${f(Math.cos(a) * twig)} ${f(Math.sin(a) * twig)}`
    }
  }
  return [`M${f(x)} ${f(y)}L${f(ex)} ${f(ey)}`, twigs]
}

/** A small six-armed dendrite centred on (x, y). */
function crystal(x: number, y: number, r: number, rand: () => number): [string, string] {
  let main = ''
  let twigs = ''
  const turn = rand() * Math.PI
  for (let k = 0; k < 6; k++) {
    const [m, t] = sprig(x, y, turn + (k * Math.PI) / 3, r, rand)
    main += m
    twigs += t
  }
  return [main, twigs]
}

function frostBorder(width: number, height: number): [string, string] {
  const rand = seeded(7)
  const scale = Math.min(1.15, Math.max(0.55, Math.min(width, height) / 850))
  const reach = Math.min(width, height) * 0.3 // distance over which corner frost fades out
  let main = ''
  let twigs = ''
  const add = ([m, t]: [string, string]) => {
    main += m
    twigs += t
  }
  // Each edge: start point, direction along it, and inward normal.
  const edges: [number, number, number, number, number, number][] = [
    [0, 0, 1, 0, 0, 1], // top
    [width, height, -1, 0, 0, -1], // bottom
    [0, height, 0, -1, 1, 0], // left
    [width, 0, 0, 1, -1, 0], // right
  ]
  for (const [sx, sy, dx, dy, nx, ny] of edges) {
    const length = Math.abs(dx) * width + Math.abs(dy) * height
    const inward = Math.atan2(ny, nx)
    for (let d = rand() * 30; d < length; d += (34 + rand() * 46) * scale) {
      const corner = Math.max(0, 1 - Math.min(d, length - d) / reach)
      const x = sx + dx * d - nx * 3
      const y = sy + dy * d - ny * 3
      const size = (16 + rand() * 26) * scale * (1 + 1.6 * corner * corner)
      const branches = 2 + Math.floor(rand() * 3)
      for (let b = 0; b < branches; b++) {
        const angle = inward + (rand() - 0.5) * (Math.PI * 0.85)
        add(sprig(x, y, angle, size * (0.6 + rand() * 0.6), rand))
      }
      if (rand() < 0.28) {
        const depth = size * (1.1 + rand() * 0.9)
        add(crystal(x + nx * depth + dx * (rand() - 0.5) * 20, y + ny * depth + dy * (rand() - 0.5) * 20, (5 + rand() * 6) * scale, rand))
      }
    }
  }
  return [main, twigs]
}

function FrostBorder() {
  const [size, setSize] = useState(() => [window.innerWidth, window.innerHeight])
  useEffect(() => {
    let timer = 0
    const onResize = () => {
      window.clearTimeout(timer)
      timer = window.setTimeout(() => setSize([window.innerWidth, window.innerHeight]), 150)
    }
    window.addEventListener('resize', onResize)
    return () => {
      window.clearTimeout(timer)
      window.removeEventListener('resize', onResize)
    }
  }, [])
  const [width, height] = size
  const [main, twigs] = useMemo(() => frostBorder(width, height), [width, height])
  return (
    <svg className="frost-border" viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none">
      <path className="frost-main" d={main} />
      <path className="frost-twigs" d={twigs} />
    </svg>
  )
}
