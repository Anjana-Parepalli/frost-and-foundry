import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, ApiError, forgetInvite, inviteLink, newSeatKey, PENDING_JOIN_KEY, refOf, type InvitePreview, type PendingJoin } from './api'
import { Board, type Marks, type Puff } from './Board'
import {
  ActionPanel,
  BoreasReadout,
  History,
  Ledger,
  MapGrid,
  NewGameForm,
  OnlinePanel,
  QuickStart,
  ResultBanner,
  Rules,
  SpectatorControls,
  WeatherBand,
  type Mode,
  type WeatherChange,
} from './Panels'
import type { Difficulty, MapPreset, GameAction, ManufactureAction, MoveAction, NewGameOptions, Position, Snapshot, WeatherName } from './types'
import { WeatherLayer } from './Weather'
import { actingColour, coalOutlook, other, plyCues } from './derive'
import { sound } from './sound'
import { Lab } from './Lab'
import { SoundControls } from './SoundControls'

const STORAGE_KEY = 'frost-foundry-game'
const FLIP_KEY = 'frost-foundry-flip'
const GUIDE_KEY = 'frost-foundry-guide-dismissed'
// Shown until /api/presets answers; the server's definitions replace it.
const FALLBACK_DIFFICULTIES: Difficulty[] = [
  { id: 'recruit', name: 'Recruit', time_budget_s: 0.5, description: '' },
  { id: 'commander', name: 'Commander', time_budget_s: 1, description: '' },
  { id: 'general', name: 'General', time_budget_s: 2, description: '' },
  { id: 'marshal', name: 'Marshal', time_budget_s: 3, description: '' },
]
const DEFAULT_OPTIONS: NewGameOptions = { mode: 'versus', human: 'white', ai: 'commander', black_ai: 'commander', seed: null }

const BUSY_MESSAGE = 'The server is busy with other games. Boreas will try again.'
// Engine requests refused because capacity is full are retried this many times in a row, then left to the player.
const MAX_BUSY_RETRIES = 12

/** Busy engines (503) and spectator pacing (429) are retried after the server's Retry-After. */
function retryable(error: unknown): error is ApiError {
  return error instanceof ApiError && (error.code === 'busy' || error.code === 'paced')
}

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === 'stale') return 'The game moved on since this screen was drawn. It has been refreshed; try again.'
    if (error.code === 'busy') return BUSY_MESSAGE
    if (error.code === 'paced') return 'Spectated games advance at most once every few seconds.'
    if (error.code === 'rate_limited') return 'Too many new games from this connection. Please try again later.'
    if (error.code === 'not_your_turn') return "It is your opponent's turn. Their move will appear here."
    if (error.code === 'not_joined') return 'Your opponent has not joined yet. Send them the invitation link.'
    if (error.code === 'invite_used') return 'Someone has already joined that game, so this link no longer works.'
    if (error.code === 'invite_expired') return 'That invitation has expired. Ask your friend for a new one.'
    if (error.code === 'invite_invalid') return 'That invitation link is not valid. Check that it was copied in full.'
    if (error.code === 'game_over') return 'That game has already ended.'
    if (error.code === 'unauthorized' || error.code === 'unavailable')
      return 'That game cannot be reopened in this browser. Start a new game.'
    return error.message
  }
  return 'Cannot reach the game server. Check that the API is running, then try again.'
}

export default function App() {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null)
  const [pending, setPending] = useState(false)
  const [aiThinking, setAiThinking] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [mode, setMode] = useState<Mode>('move')
  const [selected, setSelected] = useState<string | null>(null)
  const [promotion, setPromotion] = useState<MoveAction[] | null>(null)
  const [showInfluence, setShowInfluence] = useState(false)
  // Reviewing earlier moves: the ply on show (null means the live game) and the replayed positions.
  // Both are tagged with their game, so a different game shows live without any reset.
  const [reviewAt, setReviewAt] = useState<{ game: string; ply: number } | null>(null)
  const [replayed, setReplayed] = useState<{ game: string; list: Position[] }>({ game: '', list: [] })
  // An invitation opened in this browser: read from the URL fragment (then removed from the
  // address bar) or from an earlier attempt whose answer never arrived.
  const [joining, setJoining] = useState<PendingJoin | null>(() => {
    const m = /^#join=([0-9a-f]{8,64})\.([A-Za-z0-9_-]{32,128})$/.exec(location.hash)
    if (m) {
      history.replaceState(null, '', location.pathname + location.search)
      const pending = { id: m[1], invite: m[2], seatKey: newSeatKey() }
      localStorage.setItem(PENDING_JOIN_KEY, JSON.stringify(pending))
      return pending
    }
    try {
      return JSON.parse(localStorage.getItem(PENDING_JOIN_KEY) ?? 'null') as PendingJoin | null
    } catch {
      return null
    }
  })
  // An invitation pasted into a tab that already shows the game changes only the fragment,
  // which does not reload the page: reload so the invitation is read as above.
  useEffect(() => {
    const onHash = () => {
      if (location.hash.startsWith('#join=')) location.reload()
    }
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])
  const [dialog, setDialog] = useState<'rules' | 'new' | 'join' | null>(() =>
    joining ? 'join' : localStorage.getItem(STORAGE_KEY) ? null : 'new',
  )
  const [view, setView] = useState<'game' | 'lab'>('game')
  const [options, setOptions] = useState<NewGameOptions>(DEFAULT_OPTIONS)
  const [difficulties, setDifficulties] = useState<Difficulty[]>(FALLBACK_DIFFICULTIES)
  // The server's minimum pause between spectated moves, in seconds (0 locally).
  const [spectatorPause, setSpectatorPause] = useState(0)
  const [seedsAllowed, setSeedsAllowed] = useState(true)
  const [onlineAvailable, setOnlineAvailable] = useState(false)
  const [maps, setMaps] = useState<MapPreset[]>([])
  // What an opened invitation leads to (map and seat), fetched before accepting it.
  const [invitePreview, setInvitePreview] = useState<InvitePreview | null>(null)
  // Online: the latest poll's view of the opponent (idle seconds, whether the game can be claimed).
  const [presence, setPresence] = useState<{ game: string; idle: number; claimable: boolean } | null>(null)
  useEffect(() => {
    // Keep the built-in list if the server is unreachable.
    api.presets().then((p) => {
      setDifficulties(p.difficulties)
      setSpectatorPause(p.spectatorPauseS)
      setSeedsAllowed(p.seedsAllowed)
      setOnlineAvailable(p.online)
      setMaps(p.maps)
    }, () => {})
  }, [])
  const aiRequested = useRef<string | null>(null)
  const [puffs, setPuffs] = useState<Puff[]>([])
  const [weatherChange, setWeatherChange] = useState<WeatherChange | null>(null)
  const previous = useRef<Snapshot | null>(null)
  // The game on screen. Responses for any other game (say, an engine move that
  // finishes after the player started a new game) are ignored.
  const activeId = useRef<string | null>(null)
  // Spectator playback: automatic engine actions run only while playing, or once per step.
  const [playing, setPlaying] = useState(false)
  const [step, setStep] = useState(false)
  const [delay, setDelay] = useState(900)
  // When the next engine request may be sent after a busy or paced refusal, and how many refusals in a row.
  const [retryAt, setRetryAt] = useState(0)
  const busyRetries = useRef(0)
  const [fullscreen, setFullscreen] = useState(false)
  // Turned relative to the default orientation (your own side at the bottom).
  const [turned, setTurned] = useState(() => localStorage.getItem(FLIP_KEY) === '1')
  const [guide, setGuide] = useState(() => localStorage.getItem(GUIDE_KEY) !== '1')

  const flipBoard = () => {
    localStorage.setItem(FLIP_KEY, turned ? '0' : '1')
    setTurned(!turned)
  }
  const closeGuide = () => {
    localStorage.setItem(GUIDE_KEY, '1')
    setGuide(false)
  }

  // Audio may only start after a user gesture.
  useEffect(() => {
    window.addEventListener('pointerdown', sound.unlock)
    window.addEventListener('keydown', sound.unlock)
    return () => {
      window.removeEventListener('pointerdown', sound.unlock)
      window.removeEventListener('keydown', sound.unlock)
    }
  }, [])

  useEffect(() => sound.setWeather(snapshot?.weather ?? 'clear'), [snapshot?.weather])

  useEffect(() => {
    const onChange = () => setFullscreen(!!document.fullscreenElement)
    document.addEventListener('fullscreenchange', onChange)
    return () => document.removeEventListener('fullscreenchange', onChange)
  }, [])

  const toggleFullscreen = () => {
    if (document.fullscreenElement) void document.exitFullscreen()
    else void document.documentElement.requestFullscreen().catch(() => setError('The browser refused full screen.'))
  }

  // Every snapshot passes through here. Plies that are new relative to the
  // previous snapshot of the same game trigger the one-off effects (factory
  // smoke, weather announcement); a reload or a new game starts with none.
  const receive = useCallback((s: Snapshot) => {
    if (s.id !== activeId.current) return
    const prev = previous.current
    // Polling and actions can answer out of order: never step back to an older revision.
    if (prev && prev.id === s.id && s.revision < prev.revision) return
    previous.current = s
    setSnapshot(s)
    if (!prev || prev.id !== s.id) {
      setPuffs([])
      setWeatherChange(null)
      return
    }
    const seen = prev.history.length ? prev.history[prev.history.length - 1].ply : 0
    const fresh = s.history.filter((h) => h.ply > seen)
    const built: Puff[] = fresh.flatMap((h) => (h.action.type === 'build' ? [{ square: h.action.square, key: `${s.id}:${h.ply}` }] : []))
    if (built.length) {
      setPuffs((p) => [...p, ...built])
      window.setTimeout(() => setPuffs((p) => p.filter((x) => !built.some((b) => b.key === x.key))), 2400)
    }
    // Sounds follow confirmed plies only, so refreshes and reloads stay silent.
    plyCues(fresh).forEach((cues, i) => cues.forEach((cue, j) => sound.play(cue, i * 0.45 + j * 0.25)))
    if (s.mode !== 'spectate') {
      const me = actingColour(s)
      if (coalOutlook(s, me).unpaid && !coalOutlook(prev, me).unpaid) sound.play('coal', 0.6)
    }
    if (s.result && !prev.result) {
      const { winner, reason } = s.result
      if (reason === 'king_frozen') sound.play('frozen', 0.3)
      const lost = (s.mode === 'versus' || s.mode === 'online') && winner !== null && winner !== s.human
      sound.play(winner === null ? 'draw' : lost ? 'defeat' : 'victory', reason === 'king_frozen' ? 1.4 : 0.5)
    }
    const turned = fresh.flatMap((h) => h.events).filter((e) => e.type === 'weather' && e.from !== e.to).at(-1)
    if (turned?.from && turned.to) {
      const key = Date.now()
      setWeatherChange({ from: turned.from as WeatherName, to: turned.to as WeatherName, key })
      window.setTimeout(() => setWeatherChange((c) => (c && c.key === key ? null : c)), 9000)
    }
  }, [])

  const clearSelection = () => {
    setSelected(null)
    setPromotion(null)
  }

  const load = useCallback(
    async (s: Snapshot) => {
      activeId.current = s.id
      previous.current = null
      receive(s)
      localStorage.setItem(STORAGE_KEY, refOf(s))
    },
    [receive],
  )

  // Restore the last game after a reload, if the server still has it.
  useEffect(() => {
    const id = localStorage.getItem(STORAGE_KEY)
    if (!id) return
    api
      .get(id)
      .then(load)
      .catch((e) => {
        // Earlier releases kept games in server memory without session keys; those cannot be resumed.
        localStorage.removeItem(STORAGE_KEY)
        if (e instanceof ApiError && e.status !== 0) setError('Your previous game could not be reopened. Start a new game.')
        setDialog((d) => (d === 'join' ? d : 'new'))
      })
  }, [load])

  const startGame = async (o: NewGameOptions) => {
    setOptions(o)
    setDialog(null)
    setPlaying(false)
    setStep(false)
    setPending(true)
    setError(null)
    clearSelection()
    setMode('move')
    try {
      await load(await api.create(o))
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setPending(false)
    }
  }

  const refresh = useCallback(
    async (id: string) => {
      try {
        receive(await api.get(id))
      } catch {
        /* keep the error already shown */
      }
    },
    [receive],
  )

  const submit = async (action: GameAction) => {
    if (!snapshot || pending) return
    setPending(true)
    setError(null)
    try {
      receive(await api.act(refOf(snapshot), snapshot.revision, action))
      clearSelection()
    } catch (e) {
      setError(errorMessage(e))
      await refresh(refOf(snapshot))
    } finally {
      setPending(false)
    }
  }

  // Engine turns: immediately against a human; when spectating, only while
  // playing (after the chosen pause) or once per step. A request is sent at most
  // once per revision and the next waits for its answer, so searches never overlap.
  useEffect(() => {
    if (!snapshot || snapshot.awaiting !== 'ai') return
    const spectating = snapshot.mode === 'spectate'
    if (spectating && !playing && !step) return
    const key = `${snapshot.id}:${snapshot.revision}`
    if (aiRequested.current === key) return
    let sent = false
    const timer = window.setTimeout(
      () => {
        sent = true
        aiRequested.current = key
        setStep(false)
        setAiThinking(true)
        api
          .aiMove(snapshot.id, snapshot.revision, spectating)
          .then((s) => {
            busyRetries.current = 0
            setError((m) => (m === BUSY_MESSAGE ? null : m))
            receive(s)
          })
          .catch(async (e) => {
            if (snapshot.id !== activeId.current) return
            // Full engines or spectator pacing: wait as the server asks, a bounded number of times.
            if (retryable(e) && (e.code === 'paced' || busyRetries.current < MAX_BUSY_RETRIES)) {
              if (e.code === 'busy') busyRetries.current += 1
              aiRequested.current = null
              setRetryAt(Date.now() + (e.retryAfter ?? 2) * 1000)
              if (e.code === 'busy') setError(BUSY_MESSAGE)
            } else {
              busyRetries.current = 0
              setPlaying(false)
              setError(retryable(e) ? 'The engines are still busy. Use Step or Play to try again.' : errorMessage(e))
            }
            await refresh(refOf(snapshot))
          })
          .finally(() => setAiThinking(false))
      },
      Math.max(spectating && !step ? Math.max(delay, spectatorPause * 1000) : 0, retryAt - Date.now()),
    )
    return () => {
      if (!sent) window.clearTimeout(timer)
    }
  }, [snapshot, receive, refresh, playing, step, delay, spectatorPause, retryAt])

  // Claim the open seat of an online game. The proposed key was stored before sending, so a
  // lost answer can be retried; the server accepts a repeat only with that same key.
  const acceptInvite = async () => {
    if (!joining) return
    setPending(true)
    setError(null)
    try {
      const s = await api.join(joining)
      localStorage.removeItem(PENDING_JOIN_KEY)
      setJoining(null)
      setDialog(null)
      clearSelection()
      setMode('move')
      await load(s)
    } catch (e) {
      if (e instanceof ApiError && e.status !== 0 && !['busy', 'rate_limited'].includes(e.code)) {
        localStorage.removeItem(PENDING_JOIN_KEY)  // final answer: this link will not work
        setJoining(null)
        setDialog(snapshot ? null : 'new')
      }
      setError(errorMessage(e))
    } finally {
      setPending(false)
    }
  }
  useEffect(() => {
    if (!joining) return
    let stale = false
    api
      .previewInvite(joining)
      .then((p) => !stale && setInvitePreview(p))
      .catch(() => !stale && setInvitePreview(null))
    return () => {
      stale = true
    }
  }, [joining])

  const declineInvite = () => {
    localStorage.removeItem(PENDING_JOIN_KEY)
    setJoining(null)
    setDialog(snapshot ? null : 'new')
  }

  // Online games: poll a small status route and fetch the full snapshot only when something
  // changed. Every 2.5 s while waiting for the opponent, every 10 s on our own turn (to notice a
  // resignation), every 20 s in a hidden tab, immediately when the tab becomes visible again.
  // One request at a time, with backoff after failures; stops when the game ends.
  useEffect(() => {
    if (!snapshot?.online || snapshot.result) return
    const ref = refOf(snapshot)
    const seen = { revision: snapshot.revision, joined: snapshot.online.joined }
    if (seen.joined) forgetInvite(snapshot.id)
    const mine = snapshot.awaiting === 'human'
    let cancelled = false
    let failures = 0
    let timer = 0
    const interval = () => (document.hidden ? 20000 : mine && seen.joined ? 10000 : 2500)
    const schedule = (ms: number) => {
      window.clearTimeout(timer)
      timer = window.setTimeout(tick, ms + Math.random() * 400)
    }
    const tick = async () => {
      try {
        const st = await api.status(ref)
        if (cancelled) return
        failures = 0
        if (st.opponent_idle !== undefined)
          setPresence({ game: ref, idle: st.opponent_idle, claimable: st.claimable ?? false })
        if (st.revision !== seen.revision || st.joined !== seen.joined || st.over) {
          receive(await api.get(ref))  // the next snapshot restarts this effect
          return
        }
      } catch (e) {
        if (cancelled) return
        if (e instanceof ApiError && (e.code === 'unauthorized' || e.code === 'unavailable' || e.code === 'not_found')) {
          setError(errorMessage(e))
          return
        }
        failures = Math.min(failures + 1, 4)
      }
      if (!cancelled) schedule(Math.min(interval() * 2 ** failures, 30000))
    }
    const onVisible = () => {
      if (!document.hidden) schedule(0)
    }
    schedule(interval())
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [snapshot, receive])

  const claimWin = async () => {
    if (!snapshot || snapshot.result) return
    if (!window.confirm('Claim the win? Your opponent has been away too long; the game ends now.')) return
    setPending(true)
    try {
      receive(await api.claim(refOf(snapshot), snapshot.revision))
    } catch (e) {
      setError(errorMessage(e))
      await refresh(refOf(snapshot))
    } finally {
      setPending(false)
    }
  }

  const resign = async () => {
    if (!snapshot || snapshot.result) return
    const question = snapshot.mode === 'local' ? `Resign for ${snapshot.active}?` : 'Resign this game?'
    if (!window.confirm(question)) return
    setPending(true)
    try {
      receive(await api.resign(refOf(snapshot), snapshot.revision))
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setPending(false)
    }
  }

  const plies = snapshot?.history.length ?? 0
  const review = snapshot && reviewAt?.game === snapshot.id ? reviewAt.ply : null
  const positions = useMemo(
    () => (snapshot && replayed.game === snapshot.id ? replayed.list : []),
    [snapshot, replayed],
  )
  const setReview = useCallback(
    (ply: number | null) => setReviewAt(ply === null || !snapshot ? null : { game: snapshot.id, ply }),
    [snapshot],
  )
  const stepReview = useCallback(
    async (delta: number) => {
      if (!snapshot || plies === 0) return
      const from = review ?? plies
      const to = Math.max(0, Math.min(plies, from + delta))
      if (to === plies) return setReview(null)
      let list = positions
      if (list.length !== plies + 1) {
        try {
          list = await api.positions(refOf(snapshot))
        } catch (e) {
          return setError(e instanceof Error ? e.message : String(e))
        }
        setReplayed({ game: snapshot.id, list })
      }
      setReview(Math.min(to, list.length - 1))
    },
    [snapshot, plies, review, positions, setReview],
  )
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (dialog || view !== 'game' || e.altKey || e.ctrlKey || e.metaKey) return
      if (e.target instanceof Element && e.target.closest('input, select, textarea, [contenteditable="true"]')) return
      if (e.key === 'ArrowLeft') stepReview(-1)
      else if (e.key === 'ArrowRight') stepReview(1)
      else if (e.key === 'Escape' && review !== null) setReview(null)
      else return
      e.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [stepReview, dialog, view, review, setReview])
  const shown = review === null ? null : positions[review]
  // The board as it was at the reviewed ply: only what the board draws is replaced.
  const boardSnapshot: Snapshot | null =
    snapshot && shown
      ? {
          ...snapshot,
          pieces: shown.pieces,
          factories: shown.factories,
          weather: shown.weather,
          players: {
            white: { ...snapshot.players.white, in_check: false, exposure: { ...snapshot.players.white.exposure, name: shown.exposure.white } },
            black: { ...snapshot.players.black, in_check: false, exposure: { ...snapshot.players.black.exposure, name: shown.exposure.black } },
          },
        }
      : snapshot

  const yourTurn = !!snapshot && snapshot.awaiting === 'human' && !pending && !aiThinking && review === null
  // The colour at the bottom of the board: your side against an AI, otherwise White; Flip board turns it.
  const bottom = snapshot ? (turned ? other(snapshot.human) : snapshot.human) : 'white'
  const lastMoveAction = snapshot?.history.findLast((h) => h.action.type === 'move')?.action
  const lastMove = lastMoveAction?.type === 'move' ? { from: lastMoveAction.from, to: lastMoveAction.to } : null

  const marks: Marks = useMemo(() => {
    const targets = new Map<string, 'move' | 'capture' | 'site' | 'deploy' | 'factory' | 'nofuel'>()
    const costs = new Map<string, number>()
    if (!snapshot || !yourTurn) return { selected, targets }
    const legal = snapshot.legal_actions
    const occupied = new Set(snapshot.pieces.map((p) => p.square))
    if (mode === 'move' && selected) {
      for (const a of snapshot.unaffordable_moves)
        if (a.from === selected) {
          targets.set(a.to, 'nofuel')
          costs.set(a.to, a.coal ?? 0)
        }
      for (const a of legal)
        if (a.type === 'move' && a.from === selected) {
          targets.set(a.to, occupied.has(a.to) ? 'capture' : 'move')
          costs.set(a.to, a.coal ?? 0)
        }
    }
    if (mode === 'build') {
      if (selected) {
        for (const a of legal) if (a.type === 'build' && a.square === selected) targets.set(a.deploy, 'deploy')
      } else {
        for (const a of legal) if (a.type === 'build') targets.set(a.square, 'site')
      }
    }
    if (mode === 'manufacture') {
      for (const f of snapshot.factories) if (f.owner === actingColour(snapshot)) targets.set(f.square, 'factory')
    }
    const factory = snapshot.factories.find((f) => f.square === selected)
    const anyCost = selected ? costs.values().next().value : undefined
    const fuel =
      mode === 'move' && selected && anyCost !== undefined
        ? { square: selected, cost: anyCost, short: ![...targets.values()].some((t) => t !== 'nofuel') }
        : null
    return { selected, targets, costs, fuel, deployPreview: mode === 'manufacture' && factory ? factory.deploy : null }
  }, [snapshot, mode, selected, yourTurn])

  const onSquare = (square: string) => {
    if (!snapshot || !yourTurn) return
    const legal = snapshot.legal_actions
    if (mode === 'move') {
      setPromotion(null)
      if (selected) {
        const moves = legal.filter((a): a is MoveAction => a.type === 'move' && a.from === selected && a.to === square)
        if (moves.length === 1) return void submit(moves[0])
        if (moves.length > 1) return setPromotion(moves)
        // A destination the piece lacks coal for: keep the selection and its explanation.
        if (snapshot.unaffordable_moves.some((a) => a.from === selected && a.to === square)) return
      }
      const own = snapshot.pieces.find((p) => p.square === square && p.owner === actingColour(snapshot))
      // A piece that only lacks coal can still be selected, to show where fuel would take it.
      const movable =
        legal.some((a) => a.type === 'move' && a.from === square) || snapshot.unaffordable_moves.some((a) => a.from === square)
      setSelected(own && movable ? (selected === square ? null : square) : null)
    } else if (mode === 'build') {
      if (selected) {
        const build = legal.find((a) => a.type === 'build' && a.square === selected && a.deploy === square)
        if (build) return void submit(build)
      }
      setSelected(legal.some((a) => a.type === 'build' && a.square === square) && selected !== square ? square : null)
    } else if (mode === 'manufacture') {
      const mine = snapshot.factories.some((f) => f.square === square && f.owner === actingColour(snapshot))
      setSelected(mine ? square : null)
    }
  }

  const changeMode = (m: Mode) => {
    setMode(m)
    clearSelection()
  }

  return (
    <div className="app">
      <WeatherLayer weather={snapshot?.weather ?? 'clear'} />
      <header className="topbar">
        <h1>
          Frost <span className="amp">&amp;</span> Foundry
        </h1>
        {snapshot && (
          <p className="round">
            Round {snapshot.completed_rounds + 1} of {snapshot.config.round_limit}
          </p>
        )}
        <nav>
          <div className="views" role="group" aria-label="View">
            <button type="button" aria-pressed={view === 'game'} onClick={() => setView('game')}>
              Game
            </button>
            <button
              type="button"
              aria-pressed={view === 'lab'}
              onClick={() => {
                setView('lab')
                setDialog(null)
                setPlaying(false)
              }}
            >
              Engine lab
            </button>
          </div>
          {view === 'game' && (
            <label className="toggle">
              <input type="checkbox" checked={showInfluence} onChange={(e) => setShowInfluence(e.target.checked)} />
              Show influence
            </label>
          )}
          <SoundControls />
          {view === 'game' && (
            <>
              <button type="button" onClick={flipBoard} aria-pressed={turned} title="Turn the board around">
                Flip board
              </button>
              <button type="button" onClick={() => setGuide(!guide)} aria-pressed={guide}>
                Guide
              </button>
            </>
          )}
          {document.fullscreenEnabled && (
            <button type="button" onClick={toggleFullscreen} aria-pressed={fullscreen}>
              {fullscreen ? 'Exit full screen' : 'Full screen'}
            </button>
          )}
          <button type="button" onClick={() => setDialog('rules')}>
            Rules
          </button>
          <button
            type="button"
            onClick={resign}
            disabled={!snapshot || !!snapshot.result || pending || snapshot.mode === 'spectate'}
          >
            Resign
          </button>
          <button
            type="button"
            className="primary"
            onClick={() => {
              setView('game')
              setDialog('new')
            }}
          >
            New game
          </button>
        </nav>
      </header>

      {error && (
        <div className="error" role="alert">
          {error}
          <button type="button" onClick={() => setError(null)} aria-label="Dismiss">
            Dismiss
          </button>
        </div>
      )}

      {view === 'lab' ? (
        <Lab />
      ) : snapshot ? (
        <main className="layout">
          <aside className="ledgers">
            <Ledger s={snapshot} colour={other(bottom)} />
            <Ledger s={snapshot} colour={bottom} />
            <p className="legend">
              <span className="deposit deposit-gold">Au</span> gold
              <span className="deposit deposit-iron">Fe</span> iron
              <span className="deposit deposit-coal">C</span> coal deposit. Furnace marks are factories; lit ones are
              producing.
            </p>
          </aside>
          <section className="centre">
            <WeatherBand s={snapshot} change={weatherChange} />
            <ResultBanner s={snapshot} onNewGame={() => setDialog('new')} />
            {shown ? (
              <div className="review-bar" role="status">
                <button type="button" onClick={() => stepReview(-1)} disabled={review === 0} aria-label="Previous move">
                  ◀
                </button>
                <span>
                  {shown.ply === 0 ? 'Starting position' : `Reviewing ply ${shown.ply} of ${plies}: ${shown.notation ?? ''}`}
                </span>
                <button type="button" onClick={() => stepReview(1)} aria-label="Next move">
                  ▶
                </button>
                <button type="button" onClick={() => setReview(null)}>
                  Back to game
                </button>
              </div>
            ) : (
              plies > 0 && <p className="review-tip">Press ← and → to review earlier moves.</p>
            )}
            {snapshot.map && snapshot.map.id !== 'foundry' && (
              <p className="map-caption">
                Map: {snapshot.map.name}
                {snapshot.map.id === 'custom' && !snapshot.map.symmetric ? ' (not symmetric)' : ''}
              </p>
            )}
            <div className={`board-stage ${shown ? 'reviewing' : ''}`}>
              <Board
                snapshot={boardSnapshot!}
                marks={marks}
                showInfluence={showInfluence}
                onSquare={onSquare}
                disabled={!yourTurn}
                puffs={puffs}
                flipped={bottom === 'black'}
                lastMove={shown ? shown.last_move : lastMove}
              />
            </div>
          </section>
          <aside className="side">
            {guide && <QuickStart onClose={closeGuide} />}
            {snapshot.mode === 'spectate' ? (
              <SpectatorControls
                s={snapshot}
                playing={playing}
                onPlay={setPlaying}
                onStep={() => setStep(true)}
                delay={delay}
                onDelay={setDelay}
                thinking={aiThinking}
                minPause={spectatorPause}
              />
            ) : (
            <>
            {snapshot.online && (
              <OnlinePanel
                s={snapshot}
                link={inviteLink(snapshot.id)}
                presence={presence?.game === refOf(snapshot) ? presence : null}
                onClaim={claimWin}
              />
            )}
            <ActionPanel
              s={snapshot}
              mode={mode}
              setMode={changeMode}
              selected={selected}
              promotion={promotion}
              onPromote={submit}
              onManufacture={(a: ManufactureAction) => submit(a)}
              onResearch={(a) => submit(a)}
              onSelectFactory={(sq) => setSelected(sq)}
              pending={pending}
              aiThinking={aiThinking}
            />
            </>
            )}
            <BoreasReadout s={snapshot} />
            <History s={snapshot} />
          </aside>
        </main>
      ) : (
        <main className="empty">
          {pending ? (
            <p>Starting a game…</p>
          ) : (
            <p>
              Start a game: against Boreas, against a friend, or watch two engines.{' '}
              <button type="button" className="primary" onClick={() => setDialog('new')}>
                New game
              </button>
            </p>
          )}
        </main>
      )}

      {dialog && (
        <div className="overlay" role="dialog" aria-modal="true" onClick={() => snapshot && setDialog(null)}>
          <div className="dialog" onClick={(e) => e.stopPropagation()}>
            {dialog === 'join' && joining ? (
              <>
                <h2>Join an online game</h2>
                <p>
                  A friend has invited you to a game of Frost &amp; Foundry. You take the seat they left open, and
                  the game is saved in this browser so you can come back after a refresh.
                </p>
                {invitePreview && (
                  <div className="invite-preview">
                    <p>
                      You would play <strong>{invitePreview.your_seat === 'white' ? 'White' : 'Black'}</strong> on{' '}
                      <strong>{invitePreview.map.name}</strong>
                      {invitePreview.map.symmetric ? '' : ' (not symmetric)'}.
                      {invitePreview.joined && ' Someone has already joined this game.'}
                      {invitePreview.expired && ' This invitation has expired.'}
                    </p>
                    <MapGrid deposits={invitePreview.map.deposits} />
                  </div>
                )}
                {snapshot && !snapshot.result && snapshot.history.length > 0 && (
                  <p className="warning">Your game in progress will be set aside. It stays saved in this browser.</p>
                )}
                <div className="form-actions">
                  <button type="button" className="primary" disabled={pending} onClick={acceptInvite}>
                    {pending ? 'Joining…' : 'Join the game'}
                  </button>
                  <button type="button" onClick={declineInvite} disabled={pending}>
                    Not now
                  </button>
                </div>
              </>
            ) : dialog === 'rules' ? (
              <>
                <Rules s={snapshot} />
                <button type="button" className="primary" onClick={() => setDialog(null)}>
                  Close
                </button>
              </>
            ) : (
              <>
                <h2>New game</h2>
                <NewGameForm
                  initial={options}
                  difficulties={difficulties}
                  onStart={startGame}
                  onCancel={snapshot ? () => setDialog(null) : undefined}
                  seedsAllowed={seedsAllowed}
                  onlineAvailable={onlineAvailable}
                  maps={maps}
                  abandoning={
                    snapshot && !snapshot.result && snapshot.history.length > 0 ? snapshot.completed_rounds + 1 : undefined
                  }
                />
                {!snapshot && (
                  <p className="hint">
                    Curious how the engine was measured first?{' '}
                    <button
                      type="button"
                      className="link"
                      onClick={() => {
                        setDialog(null)
                        setView('lab')
                      }}
                    >
                      Open the engine lab
                    </button>
                  </p>
                )}
              </>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
