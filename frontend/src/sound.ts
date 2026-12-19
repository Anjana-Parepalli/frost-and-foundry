// Synthesized sound effects and winter wind (Web Audio API, no audio files).
// The audio context is created only after the first user interaction, as
// browsers require; until then every call is a no-op.

import type { WeatherName } from './types'

export type Cue =
  | 'move'
  | 'capture'
  | 'build'
  | 'order'
  | 'steam'
  | 'research'
  | 'check'
  | 'coal'
  | 'victory'
  | 'defeat'
  | 'draw'
  | 'frozen'

export interface SoundPrefs {
  muted: boolean
  volume: number // 0..1
  ambience: boolean
}

const KEY = 'frost-foundry-sound'
const WIND: Record<WeatherName, { gain: number; freq: number; depth: number }> = {
  clear: { gain: 0.008, freq: 320, depth: 80 },
  snowfall: { gain: 0.05, freq: 480, depth: 180 },
  blizzard: { gain: 0.12, freq: 820, depth: 420 },
}

function loadPrefs(): SoundPrefs {
  // Reduced-motion users get the wind off by default; effects stay on.
  const quiet = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
  const fallback: SoundPrefs = { muted: false, volume: 0.6, ambience: !quiet }
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) ?? 'null')
    return saved ? { ...fallback, ...saved } : fallback
  } catch {
    return fallback
  }
}

class SoundEngine {
  prefs: SoundPrefs = loadPrefs()
  private ctx: AudioContext | null = null
  private master!: GainNode
  private fx!: GainNode
  private wind!: GainNode
  private windFilter!: BiquadFilterNode
  private windLfo!: GainNode
  private noise!: AudioBuffer
  private weather: WeatherName = 'clear'
  private listeners = new Set<() => void>()

  /** Call from a user gesture; creates or resumes the audio context. */
  unlock = () => {
    if (this.ctx) {
      if (this.ctx.state === 'suspended') void this.ctx.resume()
      return
    }
    const ctx = new AudioContext()
    this.ctx = ctx
    this.master = ctx.createGain()
    // A fast compressor acts as a limiter, so effects can be loud on small
    // speakers without clipping when several overlap.
    const limiter = ctx.createDynamicsCompressor()
    limiter.threshold.value = -10
    limiter.knee.value = 6
    limiter.ratio.value = 12
    limiter.attack.value = 0.002
    limiter.release.value = 0.15
    this.master.connect(limiter).connect(ctx.destination)
    this.fx = ctx.createGain()
    this.fx.gain.value = 2.4
    this.fx.connect(this.master)

    const length = ctx.sampleRate * 2
    this.noise = ctx.createBuffer(1, length, ctx.sampleRate)
    const data = this.noise.getChannelData(0)
    for (let i = 0; i < length; i++) data[i] = Math.random() * 2 - 1

    // Wind: looped noise through a slowly wandering band-pass filter.
    const source = ctx.createBufferSource()
    source.buffer = this.noise
    source.loop = true
    this.windFilter = ctx.createBiquadFilter()
    this.windFilter.type = 'bandpass'
    this.windFilter.Q.value = 0.8
    const lfo = ctx.createOscillator()
    lfo.frequency.value = 0.13
    this.windLfo = ctx.createGain()
    lfo.connect(this.windLfo).connect(this.windFilter.frequency)
    this.wind = ctx.createGain()
    this.wind.gain.value = 0
    source.connect(this.windFilter).connect(this.wind).connect(this.master)
    source.start()
    lfo.start()
    this.apply(0.01)
  }

  /** 'off' before the first interaction, otherwise the audio context's state. */
  get status(): AudioContextState | 'off' {
    return this.ctx?.state ?? 'off'
  }

  /** Unlock (if needed) and play a short sample, from a click. */
  test = () => {
    this.unlock()
    void this.ctx?.resume().then(() => this.listeners.forEach((l) => l()))
    this.play('move')
    this.play('check', 0.35)
  }

  subscribe(listener: () => void) {
    this.listeners.add(listener)
    return () => void this.listeners.delete(listener)
  }

  setPrefs(change: Partial<SoundPrefs>) {
    this.prefs = { ...this.prefs, ...change }
    localStorage.setItem(KEY, JSON.stringify(this.prefs))
    this.apply(0.15)
    this.listeners.forEach((l) => l())
  }

  setWeather(weather: WeatherName) {
    this.weather = weather
    this.apply(3)
  }

  private apply(seconds: number) {
    const ctx = this.ctx
    if (!ctx) return
    const t = ctx.currentTime
    const level = this.prefs.muted ? 0 : this.prefs.volume
    this.master.gain.setTargetAtTime(level, t, seconds / 3)
    const w = WIND[this.weather]
    this.wind.gain.setTargetAtTime(this.prefs.ambience ? w.gain : 0, t, seconds / 3)
    this.windFilter.frequency.setTargetAtTime(w.freq, t, seconds / 3)
    this.windLfo.gain.setTargetAtTime(w.depth, t, seconds / 3)
  }

  play(cue: Cue, delay = 0) {
    const ctx = this.ctx
    if (!ctx || this.prefs.muted || this.prefs.volume === 0) return
    const t = ctx.currentTime + 0.01 + delay
    switch (cue) {
      case 'move':
        this.thunk(t, 150, 90, 0.18)
        this.burst(t, 0.04, 'bandpass', 2600, 2600, 0.22, 3)
        break
      case 'capture':
        this.thunk(t, 120, 55, 0.35)
        this.burst(t, 0.03, 'highpass', 3000, 3000, 0.3, 1)
        ;[430, 1030, 1720, 2640].forEach((f, i) => this.tone(t, f, 0.7 - i * 0.12, 'sine', 0.09 - i * 0.015))
        break
      case 'build':
        for (let i = 0; i < 3; i++) {
          const s = t + i * 0.17
          this.thunk(s, 190, 70, 0.3)
          this.burst(s, 0.05, 'bandpass', 1300, 1300, 0.28, 2)
          this.tone(s, 2150, 0.18, 'sine', 0.04)
        }
        break
      case 'order':
        for (let i = 0; i < 4; i++) this.burst(t + i * 0.055, 0.025, 'bandpass', 3200, 3200, 0.2, 4)
        this.thunk(t + 0.24, 160, 100, 0.15)
        break
      case 'steam':
        this.burst(t, 1.0, 'bandpass', 3400, 900, 0.16, 0.9, 0.06)
        break
      case 'research':
        this.burst(t, 0.03, 'bandpass', 2800, 2800, 0.2, 3)
        this.tone(t + 0.03, 660, 0.14, 'triangle', 0.12)
        this.tone(t + 0.16, 990, 0.26, 'triangle', 0.12)
        break
      case 'check':
        this.tone(t, 880, 0.15, 'triangle', 0.14)
        this.tone(t + 0.18, 660, 0.24, 'triangle', 0.14)
        break
      case 'coal':
        this.tone(t, 110, 0.35, 'triangle', 0.2)
        this.tone(t + 0.45, 104, 0.45, 'triangle', 0.2)
        break
      case 'victory':
        ;[523, 659, 784, 1047].forEach((f, i) => this.tone(t + i * 0.13, f, 0.7, 'triangle', 0.12))
        break
      case 'defeat':
        ;[392, 311, 262].forEach((f, i) => this.tone(t + i * 0.22, f, 0.8, 'triangle', 0.12))
        break
      case 'draw':
        this.tone(t, 440, 0.5, 'triangle', 0.1)
        this.tone(t + 0.25, 440, 0.6, 'triangle', 0.1)
        break
      case 'frozen':
        ;[2093, 2637, 3136, 2349].forEach((f, i) => this.tone(t + i * 0.14, f, 1.1, 'sine', 0.035))
        this.tone(t, 440, 1.4, 'triangle', 0.1, 196)
        this.burst(t, 1.4, 'highpass', 6000, 4000, 0.05, 0.7, 0.3)
        break
    }
  }

  private tone(t: number, freq: number, dur: number, type: OscillatorType, gain: number, freqEnd?: number) {
    const ctx = this.ctx!
    const osc = ctx.createOscillator()
    const env = ctx.createGain()
    osc.type = type
    osc.frequency.setValueAtTime(freq, t)
    if (freqEnd) osc.frequency.exponentialRampToValueAtTime(freqEnd, t + dur)
    env.gain.setValueAtTime(0.0001, t)
    env.gain.exponentialRampToValueAtTime(gain, t + 0.006)
    env.gain.exponentialRampToValueAtTime(0.0001, t + dur)
    osc.connect(env).connect(this.fx)
    osc.start(t)
    osc.stop(t + dur + 0.05)
  }

  // A wooden or iron knock. Laptop and phone speakers barely reproduce
  // frequencies below about 200 Hz, so the body sits above that, with a harmonic.
  private thunk(t: number, from: number, to: number, gain: number) {
    const lift = Math.max(1, 260 / to)
    this.tone(t, from * lift, 0.12, 'triangle', gain, to * lift)
    this.tone(t, from * lift * 2.4, 0.06, 'sine', gain * 0.5, to * lift * 2.4)
  }

  private burst(
    t: number,
    dur: number,
    filter: BiquadFilterType,
    freq: number,
    freqEnd: number,
    gain: number,
    q: number,
    attack = 0.003,
  ) {
    const ctx = this.ctx!
    const source = ctx.createBufferSource()
    source.buffer = this.noise
    const shape = ctx.createBiquadFilter()
    shape.type = filter
    shape.Q.value = q
    shape.frequency.setValueAtTime(freq, t)
    if (freqEnd !== freq) shape.frequency.exponentialRampToValueAtTime(freqEnd, t + dur)
    const env = ctx.createGain()
    env.gain.setValueAtTime(0.0001, t)
    env.gain.exponentialRampToValueAtTime(gain, t + attack)
    env.gain.exponentialRampToValueAtTime(0.0001, t + dur)
    source.connect(shape).connect(env).connect(this.fx)
    source.start(t, Math.random())
    source.stop(t + dur + 0.05)
  }
}

export const sound = new SoundEngine()
