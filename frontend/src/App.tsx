import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, ApiError } from './api'
import { Board, type Marks, type Puff } from './Board'
import {
  ActionPanel,
  BoreasReadout,
  History,
  Ledger,
  NewGameForm,
  ResultBanner,
  Rules,
  WeatherBand,
  type Mode,
  type WeatherChange,
} from './Panels'
import type { GameAction, ManufactureAction, MoveAction, NewGameOptions, Snapshot } from './types'
import { WeatherLayer } from './Weather'

const STORAGE_KEY = 'frost-foundry-game'
const DEFAULT_OPTIONS: NewGameOptions = { human: 'white', ai: 'boreas-1s', seed: null }

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === 'stale') return 'The game moved on since this screen was drawn. It has been refreshed; try again.'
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
  const [options, setOptions] = useState<NewGameOptions>(DEFAULT_OPTIONS)
  const aiRequested = useRef<string | null>(null)
  const [puffs, setPuffs] = useState<Puff[]>([])
  const [weatherChange, setWeatherChange] = useState<WeatherChange | null>(null)
  const previous = useRef<Snapshot | null>(null)

  // Every snapshot passes through here. Plies that are new relative to the
  // previous snapshot of the same game trigger the one-off effects (factory
  // smoke, weather announcement); a reload or a new game starts with none.
  const receive = useCallback((s: Snapshot) => {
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
    const turned = fresh.flatMap((h) => h.events).filter((e) => e.type === 'weather' && e.from !== e.to).at(-1)
    if (turned?.from && turned.to) {
      const key = Date.now()
      setWeatherChange({ from: turned.from, to: turned.to, key })
      window.setTimeout(() => setWeatherChange((c) => (c && c.key === key ? null : c)), 9000)
    }
  }, [])

  const clearSelection = () => {
    setSelected(null)
    setPromotion(null)
  }

  const load = useCallback(
    async (s: Snapshot) => {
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

  // Let Boreas move whenever the server is waiting for it.
  useEffect(() => {
    if (!snapshot || snapshot.awaiting !== 'ai') return
    const key = `${snapshot.id}:${snapshot.revision}`
    if (aiRequested.current === key) return
    aiRequested.current = key
    setAiThinking(true)
    api
      .aiMove(snapshot.id, snapshot.revision)
      .then(receive)
      .catch(async (e) => {
        setError(errorMessage(e))
        await refresh(snapshot.id)
      })
      .finally(() => setAiThinking(false))
  }, [snapshot, receive, refresh])

  const resign = async () => {
    if (!snapshot || snapshot.result || !window.confirm('Resign this game?')) return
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

  const marks: Marks = useMemo(() => {
    const targets = new Map<string, 'move' | 'capture' | 'site' | 'deploy' | 'factory'>()
    if (!snapshot || !yourTurn) return { selected, targets }
    const legal = snapshot.legal_actions
    const occupied = new Set(snapshot.pieces.map((p) => p.square))
    if (mode === 'move' && selected) {
      for (const a of legal) if (a.type === 'move' && a.from === selected) targets.set(a.to, occupied.has(a.to) ? 'capture' : 'move')
    }
    if (mode === 'build') {
      if (selected) {
        for (const a of legal) if (a.type === 'build' && a.square === selected) targets.set(a.deploy, 'deploy')
      } else {
        for (const a of legal) if (a.type === 'build') targets.set(a.square, 'site')
      }
    }
    if (mode === 'manufacture') {
      for (const f of snapshot.factories) if (f.owner === snapshot.human) targets.set(f.square, 'factory')
    }
    const factory = snapshot.factories.find((f) => f.square === selected)
    return { selected, targets, deployPreview: mode === 'manufacture' && factory ? factory.deploy : null }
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
      }
      const own = snapshot.pieces.find((p) => p.square === square && p.owner === snapshot.human)
      setSelected(own && legal.some((a) => a.type === 'move' && a.from === square) ? (selected === square ? null : square) : null)
    } else if (mode === 'build') {
      if (selected) {
        const build = legal.find((a) => a.type === 'build' && a.square === selected && a.deploy === square)
        if (build) return void submit(build)
      }
      setSelected(legal.some((a) => a.type === 'build' && a.square === square) && selected !== square ? square : null)
    } else {
      const mine = snapshot.factories.some((f) => f.square === square && f.owner === snapshot.human)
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
          <label className="toggle">
            <input type="checkbox" checked={showInfluence} onChange={(e) => setShowInfluence(e.target.checked)} />
            Show influence
          </label>
          <button type="button" onClick={() => setDialog('rules')}>
            Rules
          </button>
          <button type="button" onClick={resign} disabled={!snapshot || !!snapshot.result || pending}>
            Resign
          </button>
          <button type="button" className="primary" onClick={() => setDialog('new')}>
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

      {snapshot ? (
        <main className="layout">
          <aside className="ledgers">
            <Ledger s={snapshot} colour={snapshot.human === 'white' ? 'black' : 'white'} />
            <Ledger s={snapshot} colour={snapshot.human} />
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
            <Board
              snapshot={snapshot}
              marks={marks}
              showInfluence={showInfluence}
              onSquare={onSquare}
              disabled={!yourTurn}
              puffs={puffs}
            />
          </section>
          <aside className="side">
            <ActionPanel
              s={snapshot}
              mode={mode}
              setMode={changeMode}
              selected={selected}
              promotion={promotion}
              onPromote={submit}
              onManufacture={(a: ManufactureAction) => submit(a)}
              onSelectFactory={(sq) => setSelected(sq)}
              pending={pending}
              aiThinking={aiThinking}
            />
            <BoreasReadout s={snapshot} />
            <History s={snapshot} />
          </aside>
        </main>
      ) : (
        <main className="empty">{pending ? <p>Starting a game…</p> : <p>Start a game to play against Boreas.</p>}</main>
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
                <NewGameForm initial={options} onStart={startGame} onCancel={snapshot ? () => setDialog(null) : undefined} />
              </>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
