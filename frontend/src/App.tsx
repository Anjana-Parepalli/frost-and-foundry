import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, ApiError } from './api'
import { Board, type Marks, type Puff } from './Board'
import {
  ActionPanel,
  BoreasReadout,
  History,
  Ledger,
  NewGameForm,
  QuickStart,
  ResultBanner,
  Rules,
  SpectatorControls,
  WeatherBand,
  type Mode,
  type WeatherChange,
} from './Panels'
import type { Difficulty, GameAction, ManufactureAction, MoveAction, NewGameOptions, Snapshot, WeatherName } from './types'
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

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === 'stale') return 'The game moved on since this screen was drawn. It has been refreshed; try again.'
    if (error.code === 'busy' && error.message.startsWith('the server')) return BUSY_MESSAGE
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
  const [dialog, setDialog] = useState<'rules' | 'new' | null>(() => (localStorage.getItem(STORAGE_KEY) ? null : 'new'))
  const [view, setView] = useState<'game' | 'lab'>('game')
  const [options, setOptions] = useState<NewGameOptions>(DEFAULT_OPTIONS)
  const [difficulties, setDifficulties] = useState<Difficulty[]>(FALLBACK_DIFFICULTIES)
  useEffect(() => {
    api.difficulties().then(setDifficulties, () => {}) // keep the built-in list if the server is unreachable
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
      const lost = s.mode === 'versus' && winner !== null && winner !== s.human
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
      localStorage.setItem(STORAGE_KEY, s.id)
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
      .catch(() => setDialog('new'))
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
      receive(await api.act(snapshot.id, snapshot.revision, action))
      clearSelection()
    } catch (e) {
      setError(errorMessage(e))
      await refresh(snapshot.id)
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
          .aiMove(snapshot.id, snapshot.revision)
          .then((s) => {
            setError((m) => (m === BUSY_MESSAGE ? null : m))
            receive(s)
          })
          .catch(async (e) => {
            if (snapshot.id !== activeId.current) return
            // Server busy: ask again (the server itself waits before refusing). Spectating keeps playing.
            const retry = e instanceof ApiError && e.code === 'busy' && e.message.startsWith('the server')
            if (retry) aiRequested.current = null
            else setPlaying(false)
            setError(errorMessage(e))
            await refresh(snapshot.id)
          })
          .finally(() => setAiThinking(false))
      },
      spectating && !step ? delay : 0,
    )
    return () => {
      if (!sent) window.clearTimeout(timer)
    }
  }, [snapshot, receive, refresh, playing, step, delay])

  const resign = async () => {
    if (!snapshot || snapshot.result) return
    const question = snapshot.mode === 'local' ? `Resign for ${snapshot.active}?` : 'Resign this game?'
    if (!window.confirm(question)) return
    setPending(true)
    try {
      receive(await api.resign(snapshot.id, snapshot.revision))
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setPending(false)
    }
  }

  const yourTurn = !!snapshot && snapshot.awaiting === 'human' && !pending && !aiThinking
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
            <div className="board-stage">
              <Board
                snapshot={snapshot}
                marks={marks}
                showInfluence={showInfluence}
                onSquare={onSquare}
                disabled={!yourTurn}
                puffs={puffs}
                flipped={bottom === 'black'}
                lastMove={lastMove}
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
              />
            ) : (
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
            {dialog === 'rules' ? (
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
