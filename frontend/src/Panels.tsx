import { useState } from 'react'
import { GLYPH } from './Board'
import type {
  Colour,
  GameAction,
  ManufactureAction,
  MoveAction,
  NewGameOptions,
  PieceKind,
  Resource,
  Snapshot,
  WeatherName,
} from './types'

const RESOURCES: Resource[] = ['gold', 'iron', 'coal']
const WEATHER_LABEL: Record<WeatherName, string> = { clear: 'Clear', snowfall: 'Snowfall', blizzard: 'Blizzard' }
const cap = (s: string) => s[0].toUpperCase() + s.slice(1)

export function WeatherBand({ s }: { s: Snapshot }) {
  const c = s.config
  return (
    <section className={`weather-band weather-${s.weather}`} aria-label="Weather">
      <div className="weather-now">
        <span className="weather-name">{WEATHER_LABEL[s.weather]}</span>
        <ul className="weather-effects">
          <li>
            Rooks, bishops and queens reach <b>{s.max_slide_range}</b> {s.max_slide_range === 1 ? 'square' : 'squares'}
          </li>
          <li>
            King heating <b>{c.king_upkeep[s.weather]}</b> coal
          </li>
          <li>
            Production <b>{c.factory_upkeep[s.weather]}</b> coal per factory turn
          </li>
        </ul>
      </div>
      <div className="forecast">
        <span className="forecast-label">
          Forecast for round {s.completed_rounds + 2}
          {s.forecast_after_this_turn ? ', drawn after this move' : ', drawn after Black moves'}
        </span>
        <div className="forecast-bar">
          {s.forecast.map((f) => (
            <span
              key={f.weather}
              className={`forecast-seg weather-${f.weather}`}
              style={{ flexGrow: f.probability }}
              title={`${WEATHER_LABEL[f.weather]}: ${Math.round(f.probability * 100)}%`}
            >
              {WEATHER_LABEL[f.weather]} {Math.round(f.probability * 100)}%
            </span>
          ))}
        </div>
      </div>
    </section>
  )
}

export function Ledger({ s, colour }: { s: Snapshot; colour: Colour }) {
  const p = s.players[colour]
  const c = s.config
  const isHuman = colour === s.human
  const coal = p.inventory.coal
  const nextWeathers = new Set<WeatherName>([s.weather, ...s.forecast.map((f) => f.weather)])
  const worstHeating = Math.max(...[...nextWeathers].map((w) => c.king_upkeep[w]))
  const shortfall = coal + p.income_per_turn.coal < worstHeating
  const low = !shortfall && coal < 3 * Math.max(...Object.values(c.king_upkeep))
  return (
    <section className={`ledger ledger-${colour} ${s.active === colour && !s.result ? 'ledger-active' : ''}`}>
      <header>
        <span className={`swatch swatch-${colour}`} aria-hidden />
        <h2>{isHuman ? 'You' : 'Boreas'}</h2>
        <span className="ledger-colour">{cap(colour)}</span>
        {p.in_check && <span className="badge badge-danger">In check</span>}
      </header>
      <table>
        <tbody>
          {RESOURCES.map((r) => (
            <tr key={r} className={`res-${r}`}>
              <th scope="row">
                <span className={`res-dot res-dot-${r}`} aria-hidden />
                {cap(r)}
              </th>
              <td className="num">{p.inventory[r]}</td>
              <td className="num income">+{p.income_per_turn[r]}/turn</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="ledger-meta">
        <span>
          Factories {p.factories}
          {c.max_factories_per_player !== null && ` of ${c.max_factories_per_player}`}
        </span>
        <span>
          Heating {c.king_upkeep[s.weather]} coal now, up to {worstHeating} next round
        </span>
      </p>
      {shortfall && (
        <p className="warning warning-danger">
          Coal is short: if the weather worsens, this king cannot be heated next turn and freezes.
        </p>
      )}
      {low && <p className="warning">Coal reserves are low for a long winter.</p>}
    </section>
  )
}

export type Mode = 'move' | 'build' | 'manufacture'

export function ActionPanel({
  s,
  mode,
  setMode,
  selected,
  promotion,
  onPromote,
  onManufacture,
  onSelectFactory,
  pending,
  aiThinking,
}: {
  s: Snapshot
  mode: Mode
  setMode: (m: Mode) => void
  selected: string | null
  promotion: MoveAction[] | null
  onPromote: (a: MoveAction) => void
  onManufacture: (a: ManufactureAction) => void
  onSelectFactory: (square: string) => void
  pending: boolean
  aiThinking: boolean
}) {
  const c = s.config
  const legal = s.legal_actions
  const builds = legal.filter((a) => a.type === 'build')
  const orders = legal.filter((a): a is ManufactureAction => a.type === 'manufacture')
  const me = s.players[s.human]
  const myFactories = s.factories.filter((f) => f.owner === s.human)
  const yourTurn = s.awaiting === 'human'

  let status: string
  if (s.result) status = 'Game over. Start a new game to play again.'
  else if (aiThinking) status = 'Boreas is thinking…'
  else if (pending) status = 'Sending your action…'
  else if (yourTurn) status = me.in_check ? 'Your turn. You are in check: only moves that end the check are allowed.' : 'Your turn: take one action.'
  else status = "Boreas's turn."

  return (
    <section className="actions" aria-label="Your action">
      <p className={`turn-status ${aiThinking ? 'thinking' : ''}`} aria-live="polite">
        {status}
      </p>
      {!s.result && (
      <>
      <div className="mode-tabs" role="tablist">
        {(['move', 'build', 'manufacture'] as Mode[]).map((m) => (
          <button
            key={m}
            role="tab"
            aria-selected={mode === m}
            className={mode === m ? 'tab active' : 'tab'}
            onClick={() => setMode(m)}
            type="button"
          >
            {m === 'move' ? 'Move' : m === 'build' ? 'Build factory' : 'Manufacture'}
          </button>
        ))}
      </div>

      {mode === 'move' && (
        <div className="mode-body">
          {promotion ? (
            <>
              <p>Promote the pawn to:</p>
              <div className="promotion">
                {promotion.map((a) => (
                  <button key={a.promotion} type="button" onClick={() => onPromote(a)} disabled={pending}>
                    <span className={`piece piece-${s.human}`}>{GLYPH[a.promotion as PieceKind]}</span>
                    {cap(a.promotion as string)}
                  </button>
                ))}
              </div>
            </>
          ) : (
            <p>Select one of your pieces, then a highlighted square. Red rings are captures.</p>
          )}
        </div>
      )}

      {mode === 'build' && (
        <div className="mode-body">
          <p>
            A factory costs {c.factory_cost.gold} gold. Build on an empty square where you have more influence than
            Boreas, then choose the adjacent square where its pieces will appear.
          </p>
          {yourTurn && builds.length === 0 && <p className="hint">{buildBlocker(s)}</p>}
          {yourTurn && builds.length > 0 && (
            <p className="hint">{selected ? `Site ${selected}: now pick a deployment square.` : 'Pick a highlighted site.'}</p>
          )}
        </div>
      )}

      {mode === 'manufacture' && (
        <div className="mode-body">
          {myFactories.length === 0 && <p>You have no factories yet. Build one first.</p>}
          {myFactories.map((f) => (
            <div key={f.square} className={`factory-row ${selected === f.square ? 'chosen' : ''}`}>
              <button type="button" className="factory-pick" onClick={() => onSelectFactory(f.square)}>
                Factory {f.square}, deploys to {f.deploy}
              </button>
              <span className="factory-status">
                {!f.order
                  ? 'Idle'
                  : f.order.remaining === 0
                    ? `${cap(f.order.piece)} ready, waiting for ${f.deploy} to clear`
                    : `${cap(f.order.piece)}: ${f.order.remaining} of ${f.order.total} production turns left`}
              </span>
              {selected === f.square && !f.order && (
                <table className="orders">
                  <tbody>
                    {(Object.entries(c.production) as [PieceKind, { cost: Record<Resource, number>; ticks: number }][]).map(
                      ([piece, spec]) => {
                        const action = orders.find((o) => o.factory === f.square && o.piece === piece)
                        return (
                          <tr key={piece}>
                            <td>
                              <span className={`piece piece-${s.human}`}>{GLYPH[piece]}</span> {cap(piece)}
                            </td>
                            <td className="num">{spec.cost.iron} iron</td>
                            <td className="num">{spec.ticks} turn{spec.ticks > 1 ? 's' : ''}</td>
                            <td>
                              <button type="button" disabled={!action || pending} onClick={() => action && onManufacture(action)}>
                                Order
                              </button>
                            </td>
                          </tr>
                        )
                      },
                    )}
                  </tbody>
                </table>
              )}
            </div>
          ))}
          <p className="hint">
            Each production turn costs {c.factory_upkeep[s.weather]} coal in {WEATHER_LABEL[s.weather].toLowerCase()}; without
            coal, production pauses. Pawns cannot be ordered at factories that deploy onto a back rank.
          </p>
        </div>
      )}
      </>
      )}
    </section>
  )
}

function buildBlocker(s: Snapshot): string {
  const c = s.config
  const me = s.players[s.human]
  if (me.in_check) return 'You cannot build while in check.'
  if (c.max_factories_per_player !== null && me.factories >= c.max_factories_per_player)
    return `You already have ${me.factories} factories, the most allowed.`
  if (me.inventory.gold < c.factory_cost.gold) return `You need ${c.factory_cost.gold} gold.`
  return 'No empty square where you have more influence than Boreas.'
}

export function BoreasReadout({ s }: { s: Snapshot }) {
  const ai = s.last_ai
  if (!ai) return <section className="readout"><h2>Boreas</h2><p>{s.ai.label}. No move yet.</p></section>
  const value = ai.value
  return (
    <section className="readout" aria-label="Boreas's last decision">
      <h2>Boreas</h2>
      <p className="readout-move">{ai.description}</p>
      <dl>
        {ai.completed_depth !== undefined && (
          <>
            <dt>Search depth</dt>
            <dd>{ai.completed_depth} {ai.completed_depth === 1 ? 'action' : 'actions'} ahead</dd>
            <dt>Positions</dt>
            <dd>{ai.nodes?.toLocaleString()} searched, {ai.chance_outcomes?.toLocaleString()} weather branches</dd>
            <dt>Time</dt>
            <dd>{ai.elapsed_s?.toFixed(2)} s</dd>
          </>
        )}
        {value !== undefined && value !== null && (
          <>
            <dt>Estimate</dt>
            <dd>
              {Math.abs(value) >= 50000
                ? value > 0
                  ? 'Boreas sees a winning line (selective search, not a proof)'
                  : 'Boreas sees a losing line (selective search, not a proof)'
                : `${value > 0 ? '+' : ''}${value.toFixed(2)} from Boreas's side (heuristic, about pawn units)`}
            </dd>
          </>
        )}
        {ai.fallback && (
          <>
            <dt>Note</dt>
            <dd>Search ran out of time; a quick legal move was played.</dd>
          </>
        )}
      </dl>
      <p className="readout-foot">{s.ai.label}</p>
    </section>
  )
}

export function History({ s }: { s: Snapshot }) {
  const entries = [...s.history].reverse()
  return (
    <section className="history" aria-label="History">
      <h2>History</h2>
      <ol reversed>
        {entries.map((e) => (
          <li key={e.ply} className={e.actor ? `by-${e.actor}` : ''}>
            <span className="history-action">
              {e.player ? `${e.actor === 'human' ? 'You' : 'Boreas'}: ` : ''}
              {e.action}
            </span>
            {e.events.map((ev, i) => (
              <span key={i} className="history-event">
                {ev}
              </span>
            ))}
          </li>
        ))}
      </ol>
    </section>
  )
}

const REASON: Record<string, string> = {
  checkmate: 'by checkmate',
  stalemate: 'Stalemate: no legal action remains',
  round_limit: 'Draw: the round limit was reached',
  king_frozen: 'the king froze for lack of coal',
  resignation: 'by resignation',
}

export function ResultBanner({ s, onNewGame }: { s: Snapshot; onNewGame: () => void }) {
  if (!s.result) return null
  const { winner, reason } = s.result
  const headline = winner === null ? 'Draw' : winner === s.human ? 'You win' : 'Boreas wins'
  const detail =
    winner === null
      ? REASON[reason]
      : reason === 'king_frozen'
        ? `${winner === s.human ? "Boreas's" : 'Your'} ${REASON[reason].replace('the ', '')}`
        : REASON[reason] ?? reason
  return (
    <div className={`result result-${winner === s.human ? 'win' : winner === null ? 'draw' : 'loss'}`} role="status">
      <strong>{headline}</strong>
      <span>{detail}</span>
      <button type="button" onClick={onNewGame}>
        New game
      </button>
    </div>
  )
}

export function NewGameForm({
  initial,
  onStart,
  onCancel,
}: {
  initial: NewGameOptions
  onStart: (o: NewGameOptions) => void
  onCancel?: () => void
}) {
  const [human, setHuman] = useState<Colour>(initial.human)
  const [ai, setAi] = useState(initial.ai)
  const [seed, setSeed] = useState('')
  return (
    <form
      className="new-game"
      onSubmit={(e) => {
        e.preventDefault()
        const n = seed.trim() === '' ? null : Number(seed)
        onStart({ human, ai, seed: n !== null && Number.isInteger(n) && n >= 0 ? n : null })
      }}
    >
      <fieldset>
        <legend>Play as</legend>
        {(['white', 'black'] as Colour[]).map((c) => (
          <label key={c}>
            <input type="radio" name="colour" checked={human === c} onChange={() => setHuman(c)} /> {cap(c)}
            {c === 'white' ? ' (moves first)' : ''}
          </label>
        ))}
      </fieldset>
      <label>
        Opponent
        <select value={ai} onChange={(e) => setAi(e.target.value)}>
          <option value="boreas-1s">Boreas, 1 second per move</option>
          <option value="boreas-0.5s">Boreas, half a second per move</option>
          <option value="boreas-2s">Boreas, 2 seconds per move</option>
          <option value="greedy">Greedy baseline (looks one action ahead)</option>
        </select>
      </label>
      <label>
        Weather seed (optional)
        <input inputMode="numeric" pattern="[0-9]*" value={seed} onChange={(e) => setSeed(e.target.value)} placeholder="Random" />
      </label>
      <div className="form-actions">
        <button type="submit" className="primary">
          Start game
        </button>
        {onCancel && (
          <button type="button" onClick={onCancel}>
            Cancel
          </button>
        )}
      </div>
    </form>
  )
}

export function Rules({ s }: { s: Snapshot | null }) {
  const c = s?.config
  return (
    <div className="rules">
      <h2>How to play</h2>
      <p>
        Chess on a frozen industrial map. Each turn you take exactly one action: move a piece, build a factory, or
        start manufacturing a piece. Income, heating, production and deployment happen automatically at the start
        of your turn.
      </p>
      <h3>Resources</h3>
      <p>
        Gold pays for factories, iron for manufacturing, and coal heats your king and runs production. Every turn you
        receive fixed income plus the yield of each deposit you control: a deposit is yours while more of your pieces
        attack its square than Boreas's. Ties give nothing. Captures pay gold.
      </p>
      <h3>Factories</h3>
      <p>
        Build on an empty square where your influence is greater, choosing an adjacent deployment square.
        {c?.max_factories_per_player != null && ` You may own at most ${c.max_factories_per_player} at a time.`} An
        enemy piece landing on a factory destroys it with its order. Pieces can stand on factories.
      </p>
      <h3>Manufacturing</h3>
      <p>
        Ordering a piece pays iron now. It advances one production turn at each of your turn starts, costing coal, and
        appears on the deployment square when finished. If that square is occupied, it waits. Manufactured pawns
        never get the two-square first move.
      </p>
      <h3>Winter</h3>
      <p>
        Weather changes after every full round, with the published probabilities. Snow and blizzards shorten how far
        rooks, bishops and queens reach and raise heating and production costs. Weather can create or lift a check.
      </p>
      <h3>Winning</h3>
      <p>
        Checkmate wins. A king that cannot be heated at the start of its turn freezes and loses. No legal action is a
        stalemate draw, and the game is drawn after {c?.round_limit ?? 100} rounds. Kings are never captured.
      </p>
      <p className="hint">
        Castling and en passant are not part of this game, and the fifty-move and repetition rules do not apply.
      </p>
    </div>
  )
}

export type { GameAction }
