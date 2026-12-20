import { useEffect, useRef, useState } from 'react'
import { api, refOf } from './api'
import { PieceIcon } from './pieces'
import { Tip } from './Tip'
import { actingColour, coalOutlook, engineName, other, seatName } from './derive'
import type { Colour, DepositSpec, Difficulty, MapPreset, TechSpec, Factory, GameAction, GameMode, HistoryEntry, ManufactureAction, MoveAction, NewGameOptions, PieceKind, PlayerInfo, ResearchAction, Resource, Resources, Snapshot, WeatherName } from './types'

const RESOURCES: Resource[] = ['gold', 'iron', 'coal']
const WEATHER_LABEL: Record<WeatherName, string> = { clear: 'Clear', snowfall: 'Snowfall', blizzard: 'Blizzard' }
const cap = (s: string) => s[0].toUpperCase() + s.slice(1)

export type WeatherChange = { from: WeatherName; to: WeatherName; key: number }

const SEVERITY: Record<WeatherName, number> = { clear: 0, snowfall: 1, blizzard: 2 }

function changeTitle(from: WeatherName, to: WeatherName): string {
  if (to === 'blizzard') return 'A blizzard sets in'
  if (to === 'snowfall') return from === 'clear' ? 'Snow begins to fall' : 'The blizzard eases to snowfall'
  return 'The snow stops: clear skies'
}

export function WeatherBand({ s, change }: { s: Snapshot; change: WeatherChange | null }) {
  const c = s.config
  const was = (now: number, before: number) =>
    change && now !== before ? <span className="was"> (was {before})</span> : null
  const from = change?.from ?? s.weather
  const me = s.players[actingColour(s)]
  // Your own value when a technology changes it.
  const yours = (mine: number, base: number) =>
    mine !== base ? <span className="yours"> (yours {mine})</span> : null
  const tone = change ? (SEVERITY[change.to] > SEVERITY[change.from] ? 'freeze' : 'thaw') : ''
  return (
    <section className={`weather-band weather-${s.weather} ${change ? `changed ${tone}` : ''}`} aria-label="Weather">
      <p className="visually-hidden" aria-live="polite">
        {change ? `${changeTitle(change.from, change.to)}.` : ''}
      </p>
      <div className="weather-now">
        <Tip text="Weather is drawn once per round, after Black moves, from the forecast odds. It is the same for both sides and changes how far long-range pieces move and how much coal everything burns.">
          <span className="weather-name">{WEATHER_LABEL[s.weather]}</span>
        </Tip>
        <ul className="weather-effects">
          <li>
            Rooks, bishops and queens reach <b>{s.max_slide_range}</b> {s.max_slide_range === 1 ? 'square' : 'squares'}
            {was(s.max_slide_range, c.max_slide_range[from])}
            {yours(me.slide_range, s.max_slide_range)}
          </li>
          <li>
            King heating <b>{c.king_upkeep[s.weather]}</b> coal{was(c.king_upkeep[s.weather], c.king_upkeep[from])}
            {yours(me.heating[s.weather], c.king_upkeep[s.weather])}
          </li>
          <li>
            Production <b>{c.factory_upkeep[s.weather]}</b> coal per factory turn
            {was(c.factory_upkeep[s.weather], c.factory_upkeep[from])}
            {yours(me.production_upkeep[s.weather], c.factory_upkeep[s.weather])}
          </li>
          <li className="weather-moves">
            <Tip text="Coal for one move by each piece in this weather, whatever the distance. Kings move free.">Moves</Tip>
            {(['queen', 'rook', 'bishop', 'knight', 'pawn'] as PieceKind[]).map((k) => (
              <span key={k} className="move-cost">
                <PieceIcon kind={k} owner={actingColour(s)} className="mini-piece" />
                <b>{s.movement_cost[k]}</b>
                {was(s.movement_cost[k], c.movement_cost[k][from])}
              </span>
            ))}
            <span className="unit">coal</span>
          </li>
        </ul>
      </div>
      <div className="forecast">
        {change && (
          <strong key={change.key} className="weather-headline">
            {changeTitle(change.from, change.to)}
          </strong>
        )}
        <span className="forecast-label">
          <Tip text="The chance of each weather next round. Only these odds are known; the actual draw happens at the round boundary.">
            Forecast
          </Tip>{' '}
          for round {s.completed_rounds + 2}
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

const RESOURCE_TIP: Record<Resource, string> = {
  gold: 'Gold pays for factories and research. It comes in every turn, from gold deposits you control and from captures.',
  iron: 'Iron pays for manufacturing new pieces. It comes in every turn and from iron deposits you control.',
  coal: 'Coal moves your pieces, heats your king at each of your turn starts and runs production. Each unpaid heating makes the king one step colder, each paid one warms it a step; at the last step it freezes and loses.',
}

function Delta({ delta }: { delta: Resources }) {
  const changed = RESOURCES.filter((r) => delta[r] !== 0)
  if (!changed.length) return <span className="delta-none">no change</span>
  return (
    <>
      {changed.map((r) => (
        <span key={r} className={delta[r] > 0 ? 'gain' : 'spend'}>
          {delta[r] > 0 ? '+' : '−'}
          {Math.abs(delta[r])} {r}
        </span>
      ))}
    </>
  )
}

/** The side's latest action and the turn-start phase before it, from recorded plies. */
function lastChanges(s: Snapshot, colour: Colour): { action?: HistoryEntry; start?: Resources } {
  const action = s.history.findLast((h) => h.player === colour)
  const opponentPly = s.history.findLast((h) => h.player !== colour)
  if (!opponentPly) return { action }
  const event = opponentPly.events.find((e) => e.type === 'resources' && e.player === colour)
  return { action, start: event?.delta ?? { gold: 0, iron: 0, coal: 0 } }
}

function factoryStatus(f: Factory): string {
  if (!f.order) return 'idle'
  if (f.order.remaining === 0) return `${f.order.piece} ready, waiting for ${f.deploy} to clear`
  return `${f.order.piece}, ${f.order.total - f.order.remaining} of ${f.order.total} turns done`
}

export function Ledger({ s, colour }: { s: Snapshot; colour: Colour }) {
  const p = s.players[colour]
  const other: Colour = colour === 'white' ? 'black' : 'white'
  const c = s.config
  const factories = s.factories.filter((f) => f.owner === colour)
  const outlook = coalOutlook(s, colour)
  const live = !s.result // no forecasts once the game is over
  const { worstHeating, pUnpaid } = outlook
  const [unpaid, freezeRisk, pauseRisk, low] = [outlook.unpaid, outlook.freeze, outlook.pause, outlook.low].map((x) => live && x)
  const cold = p.exposure
  const chance = `${Math.round(pUnpaid * 100)}%`
  const advantage = p.material - s.players[other].material
  const { action, start } = lastChanges(s, colour)
  return (
    <section className={`ledger ledger-${colour} ${s.active === colour && !s.result ? 'ledger-active' : ''}`}>
      <header>
        <span className={`swatch swatch-${colour}`} aria-hidden />
        <h2>{seatName(s, colour)}</h2>
        <span className="ledger-colour">{cap(colour)}</span>
        {p.in_check && <span className="badge badge-danger">In check</span>}
      </header>
      <table>
        <tbody>
          {RESOURCES.map((r) => (
            <tr key={r} className={`res-${r}`}>
              <th scope="row">
                <Tip text={RESOURCE_TIP[r]}>
                  <span className={`res-dot res-dot-${r}`} aria-hidden />
                  {cap(r)}
                </Tip>
              </th>
              <td className="num">{p.inventory[r]}</td>
              <td className="num income">+{p.income_per_turn[r]}/turn</td>
            </tr>
          ))}
        </tbody>
      </table>
      {(action || start) && (
        <div className="changes">
          {start && (
            <p>
              <Tip text="Collected and paid automatically at this side's last turn start: income, then king heating, then production.">
                Turn start
              </Tip>{' '}
              <Delta delta={start} />
            </p>
          )}
          {action && (
            <p>
              <span className="changes-what">{action.description}</span> <Delta delta={action.action_delta} />
            </p>
          )}
        </div>
      )}
      <div className="spoils">
        <Tip text="Enemy pieces this side has captured. Each capture paid gold.">Captured</Tip>
        <span className="captured">
          {p.captured.length === 0
            ? 'none'
            : p.captured.map((k, i) => <PieceIcon key={i} kind={k} owner={other} className="mini-piece" />)}
        </span>
      </div>
      <p className="material">
        <Tip text="Value of this side's pieces now on the board: pawn 1, knight and bishop 3, rook 5, queen 9. Manufacturing adds material, so this can differ from what was captured.">
          Material on board
        </Tip>{' '}
        <b>{p.material}</b>
        {advantage !== 0 && <span className={advantage > 0 ? 'ahead' : 'behind'}>{advantage > 0 ? `+${advantage}` : `−${-advantage}`}</span>}
      </p>
      <div className="factory-list">
        <Tip text="Factories turn iron into new pieces over several turns. Each producing factory burns coal every turn; finished pieces appear on its deployment square.">
          Factories {p.factories}
          {c.max_factories_per_player !== null && ` of ${c.max_factories_per_player}`}
        </Tip>
        {factories.length > 0 && (
          <ul>
            {factories.map((f) => (
              <li key={f.square}>
                <b>{f.square}</b> to {f.deploy}: {factoryStatus(f)}
              </li>
            ))}
          </ul>
        )}
      </div>
      {p.technologies.length > 0 && (
        <div className="tech-chips">
          {s.config.research
            .filter((t) => p.technologies.includes(t.id))
            .map((t) => (
              <Tip key={t.id} text={t.effect} className="tech-chip">
                {t.name}
              </Tip>
            ))}
        </div>
      )}
      <ExposureMeter exposure={cold} />
      <p className="ledger-meta">
        <Tip text="Coal burned at this side's turn start to keep the king warm. Worse weather costs more. If it cannot be paid in full, nothing is paid and the king gets colder.">
          Heating {p.heating_now} coal now, up to {worstHeating} next round
        </Tip>
      </p>
      {freezeRisk && (
        <p className="warning warning-danger" role="alert">
          {cold.level > 0 ? 'Critical: ' : ''}if the next heating goes unpaid ({chance} chance at the current coal), this
          king freezes and {seatName(s, colour) === 'You' ? 'you lose' : `${seatName(s, colour)} loses`}. Keep{' '}
          {worstHeating} coal for the next turn start.
        </p>
      )}
      {unpaid && !freezeRisk && (
        <p className="warning warning-cold" role="status">
          Next heating may go unpaid ({chance} chance at the current coal): the king would turn{' '}
          {cold.level + 1 === cold.threshold - 1 ? 'critical' : 'cold'}. {cold.threshold - cold.level} unheated turns in a
          row would freeze it.
        </p>
      )}
      {live && !unpaid && cold.level > 0 && (
        <p className="warning warning-recover" role="status">
          Recovering: each fully paid heating warms the king one step.
        </p>
      )}
      {pauseRisk && <p className="warning">Coal may not cover production next turn: factories would pause.</p>}
      {low && <p className="warning">Coal reserves are low for a long winter.</p>}
    </section>
  )
}

const COLD_LABEL = ['Warm', 'Cold', 'Critical']

/** Warm, Cold, Critical: one segment per level below the freezing threshold. */
function ExposureMeter({ exposure }: { exposure: PlayerInfo['exposure'] }) {
  const levels = Array.from({ length: exposure.threshold }, (_, i) => i)
  const label = exposure.name === 'frozen' ? 'Frozen' : exposure.name[0].toUpperCase() + exposure.name.slice(1)
  return (
    <div className={`exposure exposure-${exposure.name}`}>
      <Tip text="Cold exposure. Each turn start whose heating cannot be paid in full makes the king one step colder; each fully paid heating warms it one step. At the last step it freezes and its side loses.">
        King
      </Tip>
      <span className="exposure-steps" role="meter" aria-valuemin={0} aria-valuemax={exposure.threshold}
        aria-valuenow={exposure.level} aria-label={`Cold exposure ${exposure.level} of ${exposure.threshold}: ${label}`}>
        {levels.map((i) => (
          <i key={i} className={i <= exposure.level ? 'on' : ''} title={i < COLD_LABEL.length ? COLD_LABEL[i] : `Level ${i}`} />
        ))}
      </span>
      <b>{label}</b>
      {exposure.level > 0 && exposure.name !== 'frozen' && (
        <span className="exposure-left">
          {exposure.threshold - exposure.level} unheated {exposure.threshold - exposure.level === 1 ? 'turn' : 'turns'} from
          freezing
        </span>
      )}
    </div>
  )
}

const GUIDE_STEPS = [
  ['One action per turn', 'Move a piece, build a factory or order a piece at one of your factories. Each uses your whole turn.'],
  ['Captures and territory pay', 'Captures pay gold. Each deposit pays its resource every turn to the side with more pieces bearing on it.'],
  ['Factories make pieces', 'A factory turns iron into a new piece over a few turns, burning coal as it works. The piece appears on its deployment square.'],
  ['Not quite chess', 'There is no castling and no en passant. Everything else moves as in chess, until the weather shortens the long-range pieces.'],
  ['Moves burn coal', 'Moving a piece costs coal by piece and weather, whatever the distance: queens cost most, kings move free, and pawns are free only in clear weather. A piece without coal to move still attacks, defends and gives check.'],
  ['Weather bites', 'Snowfall and blizzards shorten rook, bishop and queen moves and raise coal costs. The forecast shows the odds for the next round.'],
  ['Keep the king warm', 'Each of your turn starts burns coal to heat your king. If you cannot pay in full, it gets one step colder: Cold, then Critical, then frozen, and you lose. Each fully paid heating warms it one step.'],
  ['Two ways to lose', 'Checkmate, or a frozen king.'],
]

export function QuickStart({ onClose }: { onClose: () => void }) {
  return (
    <section className="quick-start" aria-label="Quick start">
      <header>
        <h2>Quick start</h2>
        <button type="button" onClick={onClose}>
          Got it
        </button>
      </header>
      <ol>
        {GUIDE_STEPS.map(([title, text]) => (
          <li key={title}>
            <b>{title}.</b> {text}
          </li>
        ))}
      </ol>
    </section>
  )
}

/** Coal costs for moves, from the server's figures for the current weather. */
function MoveHint({ s, selected }: { s: Snapshot; selected: string | null }) {
  const acting = actingColour(s)
  const coal = s.players[acting].inventory.coal
  const weather = WEATHER_LABEL[s.weather].toLowerCase()
  const piece = selected ? s.pieces.find((p) => p.square === selected) : undefined
  const legalFrom = s.legal_actions.filter((a): a is MoveAction => a.type === 'move' && a.from === selected)
  const lackingFrom = s.unaffordable_moves.filter((a) => a.from === selected)
  const unfuelled = new Set(s.unaffordable_moves.map((a) => a.from))
  return (
    <>
      {piece ? (
        legalFrom.length === 0 && lackingFrom.length > 0 ? (
          <p className="hint hint-danger">
            This {piece.kind} needs {s.movement_cost[piece.kind]} coal to move in {weather}; you have {coal}. Dashed
            squares show where it could go with fuel. It still attacks, defends and holds deposits.
          </p>
        ) : (
          <p>
            {s.movement_cost[piece.kind] === 0
              ? `This ${piece.kind} moves free in ${weather}.`
              : `Moving this ${piece.kind} costs ${s.movement_cost[piece.kind]} coal in ${weather}, whatever the distance.`}{' '}
            Pick a highlighted square; red rings are captures.
            {piece.kind === 'king' && ' Kings cannot castle in this game.'}
            {piece.kind === 'pawn' && ' There is no en passant capture.'}
          </p>
        )
      ) : (
        <p>Select one of your pieces, then a highlighted square. Red rings are captures.</p>
      )}
      {unfuelled.size > 0 && !piece && (
        <p className="hint">
          {unfuelled.size} of your pieces cannot afford to move. Unfuelled pieces still attack: they give check, defend
          and count for deposit control.
        </p>
      )}
    </>
  )
}

export type Mode = 'move' | 'build' | 'manufacture' | 'research'

const MODE_LABEL: Record<Mode, string> = { move: 'Move', build: 'Build factory', manufacture: 'Manufacture', research: 'Research' }

export function ActionPanel({
  s,
  mode,
  setMode,
  selected,
  promotion,
  onPromote,
  onManufacture,
  onResearch,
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
  onResearch: (a: ResearchAction) => void
  onSelectFactory: (square: string) => void
  pending: boolean
  aiThinking: boolean
}) {
  const c = s.config
  const legal = s.legal_actions
  const builds = legal.filter((a) => a.type === 'build')
  const orders = legal.filter((a): a is ManufactureAction => a.type === 'manufacture')
  const acting = actingColour(s)
  const me = s.players[acting]
  const myFactories = s.factories.filter((f) => f.owner === acting)
  const yourTurn = s.awaiting === 'human'
  const who = s.mode === 'local' ? `${cap(acting)} to move` : 'Your turn'

  let status: string
  if (s.result) status = 'Game over. Start a new game to play again.'
  else if (aiThinking) status = `${seatName(s, s.active)} is thinking…`
  else if (pending) status = 'Sending the action…'
  else if (yourTurn)
    status = me.in_check ? `${who}. In check: only moves that end the check are allowed.` : `${who}: take one action.`
  else if (s.online && !s.online.joined) status = 'Waiting for your opponent to join. Send them the invitation link.'
  else if (s.online) status = `Your opponent (${cap(s.active)}) is to move. Their move appears here automatically.`
  else status = `${seatName(s, s.active)}'s turn.`

  return (
    <section className="actions" aria-label="Your action">
      <p className={`turn-status ${aiThinking ? 'thinking' : ''}`} aria-live="polite">
        {status}
      </p>
      {!s.result && (
      <>
      <div className="mode-tabs" role="tablist">
        {(['move', 'build', 'manufacture', 'research'] as Mode[]).map((m) => (
          <button
            key={m}
            role="tab"
            aria-selected={mode === m}
            className={mode === m ? 'tab active' : 'tab'}
            onClick={() => setMode(m)}
            type="button"
          >
            {MODE_LABEL[m]}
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
                    <PieceIcon kind={a.promotion as PieceKind} owner={acting} />
                    {cap(a.promotion as string)}
                  </button>
                ))}
              </div>
            </>
          ) : (
            <MoveHint s={s} selected={selected} />
          )}
        </div>
      )}

      {mode === 'build' && (
        <div className="mode-body">
          <p>
            A factory costs {c.factory_cost.gold} gold. Build on an empty square where you have more influence than
            your opponent, then choose the adjacent square where its pieces will appear.
          </p>
          {yourTurn && builds.length === 0 && <p className="hint">{buildBlocker(s)}</p>}
          {yourTurn && builds.length > 0 && (
            <p className="hint">{selected ? `Site ${selected}: now pick a deployment square.` : 'Pick a highlighted site.'}</p>
          )}
        </div>
      )}

      {mode === 'manufacture' && (
        <div className="mode-body">
          {myFactories.length === 0 && (
            <>
              <p>
                You have no factories yet. Build one first (
                {RESOURCES.filter((r) => c.factory_cost[r] > 0)
                  .map((r) => `${c.factory_cost[r]} ${r}`)
                  .join(', ')}
                ). Price list for reference:
              </p>
              <table className="orders price-list" aria-label="Manufacturing costs">
                <tbody>
                  {(Object.entries(c.production) as [PieceKind, { cost: Record<Resource, number>; ticks: number }][]).map(
                    ([piece, spec]) => (
                      <tr key={piece}>
                        <td>
                          <PieceIcon kind={piece} owner={acting} /> {cap(piece)}
                        </td>
                        <td className="num">
                          {RESOURCES.filter((r) => spec.cost[r] > 0)
                            .map((r) => `${spec.cost[r]} ${r}`)
                            .join(', ')}
                        </td>
                        <td className="num">
                          {spec.ticks} turn{spec.ticks > 1 ? 's' : ''}
                        </td>
                      </tr>
                    ),
                  )}
                </tbody>
              </table>
            </>
          )}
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
                        const short = RESOURCES.filter((r) => spec.cost[r] > me.inventory[r])
                        const reason = action
                          ? null
                          : me.in_check
                            ? 'Not while in check'
                            : short.length
                              ? `Needs ${short.map((r) => `${spec.cost[r]} ${r}`).join(', ')}`
                              : 'Not from this factory'
                        return (
                          <tr key={piece}>
                            <td>
                              <PieceIcon kind={piece} owner={acting} /> {cap(piece)}
                            </td>
                            <td className="num">
                              {RESOURCES.filter((r) => spec.cost[r] > 0)
                                .map((r) => `${spec.cost[r]} ${r}`)
                                .join(', ')}
                            </td>
                            <td className="num">{spec.ticks} turn{spec.ticks > 1 ? 's' : ''}</td>
                            <td>
                              {reason ? (
                                <span className="unavailable">{reason}</span>
                              ) : (
                                <button type="button" disabled={pending} onClick={() => action && onManufacture(action)}>
                                  Order
                                </button>
                              )}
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
            Each production turn costs {me.production_upkeep[s.weather]} coal in {WEATHER_LABEL[s.weather].toLowerCase()}; without
            coal, production pauses. Pawns cannot be ordered at factories that deploy onto a back rank.
          </p>
        </div>
      )}

      {mode === 'research' && <ResearchPanel s={s} yourTurn={yourTurn} pending={pending} onResearch={onResearch} />}
      </>
      )}
    </section>
  )
}

function ResearchPanel({
  s,
  yourTurn,
  pending,
  onResearch,
}: {
  s: Snapshot
  yourTurn: boolean
  pending: boolean
  onResearch: (a: ResearchAction) => void
}) {
  const me = s.players[actingColour(s)]
  const rival = other(actingColour(s))
  const techs = s.config.research
  const byId = new Map(techs.map((t) => [t.id, t]))
  const next = new Map(techs.filter((t) => t.requires).map((t) => [t.requires!, t]))
  // Each upgrade line: a root technology and the technologies that build on it.
  const lines = techs
    .filter((t) => !t.requires || !byId.has(t.requires))
    .map((root) => {
      const chain = [root]
      for (let t = next.get(root.id); t; t = next.get(t.id)) chain.push(t)
      return chain
    })
  const tiered = lines.some((l) => l.length > 1)
  const categories = [...new Set(lines.map((l) => l[0].category))]
  const [chosen, setChosen] = useState<string | null>(null)
  const selected = chosen ? byId.get(chosen) : undefined

  const stateOf = (t: TechSpec) => {
    if (me.technologies.includes(t.id)) return 'owned'
    if (t.requires && !me.technologies.includes(t.requires)) return 'locked'
    if (RESOURCES.some((r) => t.cost[r] > me.inventory[r])) return 'unaffordable'
    return 'available'
  }
  const label = (t: TechSpec, i: number) => (tiered && i === 0 && !t.name.endsWith(' I') ? `${t.name} I` : t.name)
  const costText = (t: TechSpec) =>
    RESOURCES.filter((r) => t.cost[r] > 0)
      .map((r) => `${t.cost[r]} ${r}`)
      .join(', ')
  const STATUS: Record<string, string> = {
    owned: 'Unlocked',
    available: 'Available',
    locked: 'Locked',
    unaffordable: 'Too expensive',
  }

  let detail = null
  if (selected) {
    const st = stateOf(selected)
    const action = s.legal_actions.find((a): a is ResearchAction => a.type === 'research' && a.tech === selected.id)
    const short = RESOURCES.filter((r) => selected.cost[r] > me.inventory[r])
    const reason =
      st === 'owned'
        ? 'You already have this technology.'
        : st === 'locked'
          ? `Research ${byId.get(selected.requires!)?.name ?? 'its prerequisite'} first.`
          : st === 'unaffordable'
            ? `Needs ${short.map((r) => `${selected.cost[r]} ${r}`).join(', ')} (you have ${short.map((r) => `${me.inventory[r]} ${r}`).join(', ')}).`
            : !yourTurn
              ? 'Wait for your turn.'
              : me.in_check
                ? 'Not while in check: deal with the check first.'
                : !action
                  ? 'Not available right now.'
                  : null
    detail = (
      <div className="tech-detail" aria-live="polite">
        <div className="tech-head">
          <b>{selected.name}</b>
          <span className="tech-cost">{costText(selected)}</span>
        </div>
        <p>{selected.effect}</p>
        {selected.requires && <p className="hint">Requires {byId.get(selected.requires)?.name}.</p>}
        {reason ? (
          <p className="unavailable">{reason}</p>
        ) : (
          <button type="button" className="primary" disabled={pending} onClick={() => action && onResearch(action)}>
            Research {selected.name} (uses your turn)
          </button>
        )}
      </div>
    )
  }

  return (
    <div className="mode-body research">
      {tiered && (
        <div className="tech-columns" aria-hidden="true">
          <span>Tier I</span>
          <span>Tier II</span>
        </div>
      )}
      {categories.map((category) => (
        <section key={category} className="tech-category">
          <h3>{category}</h3>
          <ul className="tech-tree">
            {lines
              .filter((l) => l[0].category === category)
              .map((line) => (
                <li key={line[0].id} className="tech-line">
                  {line.map((t, i) => {
                    const st = stateOf(t)
                    return (
                      <span key={t.id} className="tech-step">
                        {i > 0 && <span className={`tech-link ${stateOf(line[i - 1]) === 'owned' ? 'tech-link-open' : ''}`} aria-hidden="true" />}
                        <button
                          type="button"
                          className={`tech-node tech-${st} ${chosen === t.id ? 'tech-chosen' : ''}`}
                          aria-pressed={chosen === t.id}
                          aria-label={`${t.name}, ${costText(t)}, ${STATUS[st]}${t.requires ? `, requires ${byId.get(t.requires)?.name}` : ''}`}
                          title={t.effect}
                          onClick={() => setChosen(chosen === t.id ? null : t.id)}
                        >
                          <span className="tech-node-name">{label(t, i)}</span>
                          <span className="tech-node-meta">
                            {st === 'owned' ? 'Unlocked' : costText(t)}
                            {s.players[rival].technologies.includes(t.id) && (
                              <span className="tech-rival" title={`${seatName(s, rival)} has it`}> · rival has it</span>
                            )}
                          </span>
                        </button>
                      </span>
                    )
                  })}
                </li>
              ))}
          </ul>
        </section>
      ))}
      {detail ?? <p className="hint">Select a technology to see what it does and research it.</p>}
      <p className="hint">
        Research uses your whole turn and lasts for the rest of the game, for every piece and factory you have now or get
        later. {tiered ? 'A tier II technology needs its tier I first and replaces its effect with a stronger one.' : ''}
      </p>
    </div>
  )
}

function buildBlocker(s: Snapshot): string {
  const c = s.config
  const me = s.players[actingColour(s)]
  if (me.in_check) return 'You cannot build while in check.'
  if (c.max_factories_per_player !== null && me.factories >= c.max_factories_per_player)
    return `You already have ${me.factories} factories, the most allowed.`
  if (me.inventory.gold < c.factory_cost.gold) return `You need ${c.factory_cost.gold} gold.`
  return 'No empty square where you have more influence than your opponent.'
}

export function BoreasReadout({ s }: { s: Snapshot }) {
  const ai = s.last_ai
  if (!s.ai) return null
  if (!ai) return <section className="readout"><h2>{engineName(s.ai.preset)}</h2><p>{s.ai.label}. No move yet.</p></section>
  const value = ai.value
  const name = engineName(ai.agent)
  const seat = s.seats[ai.player]
  const aiSide = s.players[ai.player]
  // Coal the engine's last move burned, from the recorded ply (the server's accounting).
  const lastPly = s.history.findLast((h) => h.actor === 'ai' && h.player === ai.player)
  const fuel = lastPly?.events.find((e) => e.type === 'fuel')?.coal ?? 0
  return (
    <section className="readout" aria-label="The engine's last decision">
      <h2>
        {name}
        {s.mode === 'spectate' && <span className="ledger-colour"> {cap(ai.player)}</span>}
      </h2>
      <p className="readout-move">{ai.description}</p>
      <dl>
        {ai.completed_depth !== undefined && (
          <>
            <dt>Search depth</dt>
            <dd>{ai.completed_depth} {ai.completed_depth === 1 ? 'action' : 'actions'} ahead</dd>
            <dt>Positions</dt>
            <dd>
              {ai.nodes?.toLocaleString()} searched
              {ai.chance_outcomes ? `, ${ai.chance_outcomes.toLocaleString()} weather branches` : ', assuming the weather holds'}
            </dd>
            <dt>Time</dt>
            <dd>{ai.elapsed_s?.toFixed(2)} s</dd>
            <dt>Coal</dt>
            <dd>
              {fuel ? `${fuel} burned by this move` : 'none burned by this action'}; {aiSide.inventory.coal} left, king{' '}
              {aiSide.exposure.name}
            </dd>
          </>
        )}
        {value !== undefined && value !== null && (
          <>
            <dt>Estimate</dt>
            <dd>
              {Math.abs(value) >= 50000
                ? value > 0
                  ? `${name} sees a winning line (selective search, not a proof)`
                  : `${name} sees a losing line (selective search, not a proof)`
                : `${value > 0 ? '+' : ''}${value.toFixed(2)} from ${name}'s side (heuristic, about pawn units)`}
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
      <p className="readout-foot">{seat.type === 'ai' ? seat.label : ''}</p>
    </section>
  )
}

async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    // Clipboard API needs a secure context; fall back to a hidden selection.
    const area = document.createElement('textarea')
    area.value = text
    area.setAttribute('readonly', '')
    area.style.position = 'fixed'
    area.style.opacity = '0'
    document.body.appendChild(area)
    area.select()
    const ok = document.execCommand('copy')
    area.remove()
    return ok
  }
}

function saveFile(text: string, name: string, type: string) {
  const url = URL.createObjectURL(new Blob([text], { type }))
  const link = document.createElement('a')
  link.href = url
  link.download = name
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

const SHOWN = new Set(['capture', 'factory_destroyed', 'deployed', 'production_paused', 'deployment_blocked', 'king_frozen', 'fuel', 'exposure'])

export function History({ s }: { s: Snapshot }) {
  const listRef = useRef<HTMLOListElement>(null)
  const [status, setStatus] = useState<string | null>(null)
  const count = s.history.length
  useEffect(() => {
    const list = listRef.current
    if (list) list.scrollTop = list.scrollHeight
  }, [count, s.result])

  const run = async (label: string, job: () => Promise<void>) => {
    try {
      await job()
      setStatus(label)
    } catch {
      setStatus('The record could not be loaded. Try again.')
    }
    setTimeout(() => setStatus(null), 2500)
  }
  const base = `frost-and-foundry-${s.id.slice(0, 8)}`
  const copy = () =>
    run('Record copied', async () => {
      if (!(await copyText(await api.record(refOf(s), 'txt')))) throw new Error('copy failed')
    })
  const download = (format: 'txt' | 'json') =>
    run(format === 'txt' ? 'Text record downloaded' : 'JSON record downloaded', async () =>
      saveFile(await api.record(refOf(s), format), `${base}.${format}`, format === 'txt' ? 'text/plain' : 'application/json'),
    )
  const score = !s.result ? null : s.result.winner === null ? '½–½' : s.result.winner === 'white' ? '1–0' : '0–1'

  return (
    <section className="history" aria-label="Game record">
      <h2>Game record</h2>
      <ol ref={listRef} className="plies">
        {count === 0 && <li className="ply-empty">No actions yet. White moves first.</li>}
        {s.history.map((h) => (
          <li key={h.ply} className={`ply by-${h.actor}`}>
            <span className="ply-num">
              {h.round}
              {h.player === 'white' ? '.' : '…'}
            </span>
            <span className="ply-body">
              <span className="ply-notation" title={h.description}>
                {h.notation}
              </span>
              <span className="ply-desc">
                {seatName(s, h.player)}: {h.description}
              </span>
              {h.events
                .filter((e) => SHOWN.has(e.type) || (e.type === 'weather' && e.token))
                .map((e, i) => (
                  <span key={i} className={`ply-event ev-${e.type}`}>
                    {e.token && <span className="token">[{e.token}]</span>} {e.text}
                  </span>
                ))}
            </span>
          </li>
        ))}
        {s.result && (
          <li className="ply-result">
            <span className="ply-num">{score}</span>
            <span className="ply-body">{resultText(s)}</span>
          </li>
        )}
      </ol>
      <div className="export">
        <button type="button" onClick={copy} disabled={count === 0}>
          Copy record
        </button>
        <button type="button" onClick={() => download('txt')} disabled={count === 0}>
          Download text
        </button>
        <button type="button" onClick={() => download('json')} disabled={count === 0}>
          Download JSON
        </button>
      </div>
      <p className="export-status" role="status" aria-live="polite">
        {status}
      </p>
    </section>
  )
}

const REASON: Record<string, string> = {
  checkmate: 'by checkmate',
  stalemate: 'Stalemate: no legal action remains',
  round_limit: 'Draw: the round limit was reached',
  king_frozen: 'the king froze for lack of coal',
  resignation: 'by resignation',
  abandonment: 'the opponent left the game',
}

function resultText(s: Snapshot): string {
  if (!s.result) return ''
  const { winner, reason } = s.result
  if (winner === null) return REASON[reason] ?? reason
  const loser = winner === 'white' ? 'Black' : 'White'
  if (reason === 'resignation') return `${loser} resigned`
  if (reason === 'abandonment') return `${loser} left the game`
  if (reason === 'king_frozen') return `${loser}'s king froze`
  return `${cap(winner)} wins ${REASON[reason] ?? reason}`
}

export function ResultBanner({ s, onNewGame }: { s: Snapshot; onNewGame: () => void }) {
  if (!s.result) return null
  const { winner, reason } = s.result
  const versus = s.mode === 'versus' || s.mode === 'online'
  const named = (c: Colour) => (s.mode === 'spectate' ? `${cap(c)} (${seatName(s, c)})` : seatName(s, c))
  const headline = winner === null ? 'Draw' : versus && winner === s.human ? 'You win' : `${named(winner)} wins`
  let detail = REASON[reason] ?? reason
  if (winner !== null && reason === 'king_frozen') {
    const loser = other(winner)
    const turns = s.config.exposure_threshold
    detail = `${versus && loser === s.human ? 'Your' : `${named(loser)}'s`} king froze: ${
      turns > 1 ? `cold exposure reached ${turns}` : 'no coal for heating'}`
  }
  const tone = winner === null ? 'draw' : versus ? (winner === s.human ? 'win' : 'loss') : 'win'
  return (
    <div className={`result result-${tone}`} role="status">
      <strong>{headline}</strong>
      <span>{detail}</span>
      <button type="button" onClick={onNewGame}>
        New game
      </button>
    </div>
  )
}

const MODE_OPTIONS: [GameMode, string][] = [
  ['versus', 'Play against Boreas'],
  ['local', 'Two players on this device'],
  ['spectate', 'Watch two engines play'],
  ['online', 'Play a friend online (separate devices)'],
]

function thinkingTime(seconds: number): string {
  return seconds < 1 ? 'about half a second' : `about ${seconds} ${seconds === 1 ? 'second' : 'seconds'}`
}

function PresetSelect({
  label,
  value,
  onChange,
  difficulties,
}: {
  label: string
  value: string
  onChange: (v: string) => void
  difficulties: Difficulty[]
}) {
  const chosen = difficulties.find((d) => d.id === value)
  return (
    <div className="difficulty">
      <label>
        {label}
        <select value={value} onChange={(e) => onChange(e.target.value)}>
          {difficulties.map((d) => (
            <option key={d.id} value={d.id}>
              {d.name}, {thinkingTime(d.time_budget_s)} per move
            </option>
          ))}
        </select>
      </label>
      {chosen && <p className="hint">{chosen.description}</p>}
    </div>
  )
}

export function NewGameForm({
  initial,
  difficulties,
  onStart,
  onCancel,
  abandoning,
  seedsAllowed = true,
  onlineAvailable = false,
  maps = [],
}: {
  initial: NewGameOptions
  /** Server-defined difficulties, weakest first. */
  difficulties: Difficulty[]
  onStart: (o: NewGameOptions) => void
  onCancel?: () => void
  /** Round of a game in progress that starting a new one would abandon. */
  abandoning?: number
  /** False when the server always draws the weather seed itself (the cloud service). */
  seedsAllowed?: boolean
  /** True when the server offers online games between two devices (the cloud service). */
  onlineAvailable?: boolean
  /** Premade maps offered by the server (default first); empty when the server offers none. */
  maps?: MapPreset[]
}) {
  const [mode, setMode] = useState<GameMode>(initial.mode)
  const [mapId, setMapId] = useState(initial.map ?? maps[0]?.id ?? 'foundry')
  const [deposits, setDeposits] = useState<DepositSpec[]>(initial.deposits ?? maps[0]?.deposits ?? [])
  const [human, setHuman] = useState<Colour>(initial.human)
  const [ai, setAi] = useState(initial.ai)
  const [blackAi, setBlackAi] = useState(initial.black_ai)
  const [seed, setSeed] = useState('')
  return (
    <form
      className="new-game"
      onSubmit={(e) => {
        e.preventDefault()
        const n = seed.trim() === '' ? null : Number(seed)
        onStart({
          mode, human, ai, black_ai: blackAi, seed: n !== null && Number.isInteger(n) && n >= 0 ? n : null,
          map: maps.length ? mapId : undefined,
          deposits: mapId === 'custom' ? deposits : undefined,
        })
      }}
    >
      <fieldset>
        <legend>Game</legend>
        {MODE_OPTIONS.filter(([m]) => m !== 'online' || onlineAvailable).map(([m, text]) => (
          <label key={m}>
            <input type="radio" name="mode" checked={mode === m} onChange={() => setMode(m)} /> {text}
          </label>
        ))}
      </fieldset>
      {(mode === 'versus' || mode === 'online') && (
        <>
          <fieldset>
            <legend>Play as</legend>
            {(['white', 'black'] as Colour[]).map((c) => (
              <label key={c}>
                <input type="radio" name="colour" checked={human === c} onChange={() => setHuman(c)} /> {cap(c)}
                {c === 'white' ? ' (moves first)' : ''}
              </label>
            ))}
          </fieldset>
          {mode === 'versus' ? (
            <PresetSelect label="Opponent" value={ai} onChange={setAi} difficulties={difficulties} />
          ) : (
            <p className="hint">
              You get a private link to send to a friend. They open it on their own device to take the other
              seat; moves appear on both screens. No account is needed.
            </p>
          )}
        </>
      )}
      {mode === 'local' && (
        <p className="hint">Two players take turns at this screen, White first. The board can be flipped at any time.</p>
      )}
      {mode === 'spectate' && (
        <>
          <PresetSelect label="White engine" value={ai} onChange={setAi} difficulties={difficulties} />
          <PresetSelect label="Black engine" value={blackAi} onChange={setBlackAi} difficulties={difficulties} />
          <p className="hint">You control the pace: play, pause, or step one action at a time.</p>
        </>
      )}
      {maps.length > 0 && (
        <MapPicker maps={maps} mapId={mapId} onMap={setMapId} deposits={deposits} onDeposits={setDeposits} />
      )}
      {seedsAllowed ? (
        <label>
          Weather seed (optional)
          <input inputMode="numeric" pattern="[0-9]*" value={seed} onChange={(e) => setSeed(e.target.value)} placeholder="Random" />
        </label>
      ) : (
        <p className="hint">The server draws the weather seed and reveals it in the record when the game ends.</p>
      )}
      {abandoning !== undefined && (
        <p className="warning">Your game in progress (round {abandoning}) will be abandoned and cannot be resumed.</p>
      )}
      <div className="form-actions">
        <button type="submit" className="primary">
          {abandoning !== undefined ? 'Abandon it and start' : 'Start game'}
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

export function SpectatorControls({
  s,
  playing,
  onPlay,
  onStep,
  delay,
  onDelay,
  thinking,
  minPause,
}: {
  s: Snapshot
  playing: boolean
  onPlay: (play: boolean) => void
  onStep: () => void
  delay: number
  onDelay: (ms: number) => void
  thinking: boolean
  /** Server-enforced minimum pause between spectated engine moves, in seconds. */
  minPause?: number
}) {
  const over = !!s.result
  const floor = Math.round((minPause ?? 0) * 1000)
  const shown = Math.max(delay, floor)
  const status = over
    ? 'Game over.'
    : thinking
      ? `${cap(s.active)} (${seatName(s, s.active)}) is thinking…`
      : `${cap(s.active)} (${seatName(s, s.active)}) to move${playing ? '' : ' (paused)'}.`
  return (
    <section className="actions spectator" aria-label="Playback">
      <p className={`turn-status ${thinking ? 'thinking' : ''}`} aria-live="polite">
        {status}
      </p>
      <div className="form-actions">
        <button type="button" className="primary" disabled={over} onClick={() => onPlay(!playing)}>
          {playing ? 'Pause' : 'Play'}
        </button>
        <button type="button" disabled={over || playing || thinking} onClick={onStep}>
          Step one action
        </button>
      </div>
      <label className="volume">
        Pause between actions: {(shown / 1000).toFixed(1)} s
        <input type="range" min={floor} max={floor + 3000} step={100} value={shown} onChange={(e) => onDelay(Number(e.target.value))} />
      </label>
      <p className="hint">
        Each action waits for the previous search to finish, so engine searches never overlap.
        {floor > 0 && ` To share engine time fairly, the server allows one spectated move every ${(floor / 1000).toFixed(0)} s at most.`}
      </p>
    </section>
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
      <div className="rules-notice" role="note">
        <b>Differences from chess</b>
        <ul>
          <li>No castling.</li>
          <li>No en passant.</li>
          <li>No fifty-move or repetition draws; the game is drawn after {c?.round_limit ?? 100} rounds instead.</li>
          <li>Kings are never captured, and a king can also lose by freezing.</li>
        </ul>
      </div>
      <h3>Resources</h3>
      <p>
        Gold pays for factories and research, iron for manufacturing, and coal moves your pieces, heats your king and
        runs production. Every turn you receive fixed income plus the yield of each deposit you control: a deposit is
        yours while more of your pieces attack its square than your opponent's. Ties give nothing. Captures pay gold.
        Where the deposits are depends on the map chosen when the game was created; it never changes during play.
      </p>
      <h3>Moving burns coal</h3>
      <p>
        Each move costs coal by piece and weather, whatever the distance
        {c && (
          <>
            {' '}(clear / snowfall / blizzard):{' '}
            {(['pawn', 'knight', 'bishop', 'rook', 'queen'] as PieceKind[])
              .map((k) => `${k} ${c.movement_cost[k].clear}/${c.movement_cost[k].snowfall}/${c.movement_cost[k].blizzard}`)
              .join(', ')}
            ; kings move free
          </>
        )}
        . Captures cost the same as any move by that piece, and a promotion pays the pawn's cost. Deployment is not a
        move. A move you cannot pay for is not allowed, even to escape check. Fuel only limits movement: a piece
        without coal still attacks, defends, gives check and counts for deposit control.
      </p>
      <h3>Keeping the king warm</h3>
      <p>
        At each of your turn starts, after income, your king burns coal: {c ? `${c.king_upkeep.clear}, ${c.king_upkeep.snowfall} or ${c.king_upkeep.blizzard}` : 'more'}{' '}
        in clear, snowfall or blizzard. If you cannot pay in full you pay nothing, your king turns Cold, and coal for
        unfinished factory orders is kept for the king that turn. Each unheated turn makes the king one step colder and
        each fully paid heating warms it one step: Cold, then Critical, and at exposure {c?.exposure_threshold ?? 3}{' '}
        it freezes.
      </p>
      <h3>Factories</h3>
      <p>
        Build on an empty square where your influence is greater, choosing an adjacent deployment square.
        {c?.max_factories_per_player != null && ` You may own at most ${c.max_factories_per_player} at a time.`} An
        enemy piece landing on a factory destroys it with its order. Pieces can stand on factories.
      </p>
      <h3>Research</h3>
      <p>
        Researching a technology uses your turn and costs gold. It lasts all game and applies to pieces and factories you
        get later too. Some technologies have a tier II that needs tier I first and replaces its effect with a stronger
        one: rooks and knights reach two squares (a piece on the first square blocks the second), winter range improves
        by two, and heating, production or move costs drop by two, never below one coal. Fuel Efficiency only discounts
        moves that normally cost 2 or more coal.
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
        Checkmate wins. A frozen king loses, and freezing is decided before checkmate. No legal action, including moves
        you cannot pay for, is a stalemate draw, and the game is drawn after {c?.round_limit ?? 100} rounds. Kings are never captured.
      </p>
    </div>
  )
}

export type { GameAction }

/** Online games: this browser's seat and, until the guest joins, the invitation to send. */
export function OnlinePanel({
  s,
  link,
  presence,
  onClaim,
}: {
  s: Snapshot
  link: string | null
  /** The latest poll's view of the opponent (fresher than the snapshot). */
  presence: { idle: number; claimable: boolean } | null
  onClaim: () => void
}) {
  const [copied, setCopied] = useState(false)
  const online = s.online!
  const idle = presence?.idle ?? online.opponent_idle
  const claimable = presence?.claimable ?? online.claimable
  const waiting = online.joined && !s.result && s.awaiting === 'opponent'
  const minutes = Math.round(online.abandon_after / 60)
  const expires = online.invite_expires ? new Date(online.invite_expires * 1000) : null
  return (
    <section className="online-panel" aria-label="Online game">
      <p>
        <strong>Online game.</strong> You play <strong>{cap(online.seat)}</strong>
        {online.joined ? '; your opponent has joined.' : '.'}
      </p>
      {waiting && idle >= 30 && !claimable && (
        <p className="hint">
          No contact from your opponent for {idle < 90 ? `${idle} seconds` : `${Math.floor(idle / 60)} minutes`}. If they
          stay away for {minutes} minutes on their turn, you can claim the win.
        </p>
      )}
      {waiting && claimable && (
        <div className="claim">
          <p>Your opponent seems to have left: no contact for {Math.floor(idle / 60)} minutes on their turn.</p>
          <button type="button" className="primary" onClick={onClaim}>
            Claim the win
          </button>
        </div>
      )}
      {!online.joined && !s.result && (
        link ? (
          <>
            <p className="hint">
              Send this private link to your opponent. It works once{expires ? `, until ${expires.toLocaleString()}` : ''}.
              Anyone with the link can take the other seat.
            </p>
            <div className="invite-row">
              <input readOnly value={link} aria-label="Invitation link" onFocus={(e) => e.currentTarget.select()} />
              <button
                type="button"
                onClick={async () => setCopied(await copyText(link))}
              >
                {copied ? 'Copied' : 'Copy link'}
              </button>
            </div>
          </>
        ) : (
          <p className="hint">The invitation link was created in another browser; it is not stored here.</p>
        )
      )}
    </section>
  )
}

const FILES = 'abcdefgh'
const PAINT: (Resource | 'erase')[] = ['gold', 'iron', 'coal', 'erase']
const mirrorOf = (sq: string) => `${FILES[7 - FILES.indexOf(sq[0])]}${9 - Number(sq[1])}`
const editable = (sq: string) => Number(sq[1]) >= 3 && Number(sq[1]) <= 6

/** A small read-only or editable 8x8 view of deposit placements (White at the bottom). */
export function MapGrid({ deposits, onSquare }: { deposits: DepositSpec[]; onSquare?: (sq: string) => void }) {
  const at = new Map(deposits.map((d) => [d.square, d.resource]))
  const rows = [8, 7, 6, 5, 4, 3, 2, 1]
  return (
    <div className={`map-grid ${onSquare ? 'map-grid-edit' : ''}`} role={onSquare ? 'grid' : 'img'}
      aria-label={onSquare ? 'Map editor' : `Map with ${deposits.length} deposits`}>
      {rows.map((r) =>
        [...FILES].map((f) => {
          const sq = `${f}${r}`
          const res = at.get(sq)
          const open = editable(sq)
          const cls = `map-cell ${(FILES.indexOf(f) + r) % 2 ? 'map-light' : 'map-dark'} ${open ? '' : 'map-home'} ${res ? `map-${res}` : ''}`
          return onSquare && open ? (
            <button key={sq} type="button" className={cls} onClick={() => onSquare(sq)}
              aria-label={`${sq}${res ? `, ${res}` : ', empty'}`} />
          ) : (
            <span key={sq} className={cls} title={res ? `${sq}: ${res}` : undefined} />
          )
        }),
      )}
    </div>
  )
}

function MapPicker({
  maps,
  mapId,
  onMap,
  deposits,
  onDeposits,
}: {
  maps: MapPreset[]
  mapId: string
  onMap: (id: string) => void
  deposits: DepositSpec[]
  onDeposits: (d: DepositSpec[]) => void
}) {
  const [brush, setBrush] = useState<Resource | 'erase'>('coal')
  const [mirror, setMirror] = useState(true)
  const preset = maps.find((m) => m.id === mapId)
  const shown = mapId === 'custom' ? deposits : preset?.deposits ?? []
  const counts = Object.fromEntries(RESOURCES.map((r) => [r, shown.filter((d) => d.resource === r).length])) as Record<Resource, number>
  const at = new Map(deposits.map((d) => [d.square, d.resource]))
  const symmetric = deposits.every((d) => at.get(mirrorOf(d.square)) === d.resource)
  const paint = (sq: string) => {
    const next = new Map(at)
    for (const target of mirror ? [sq, mirrorOf(sq)] : [sq]) {
      if (brush === 'erase') next.delete(target)
      else next.set(target, brush)
    }
    onDeposits([...next].map(([square, resource]) => ({ square, resource })))
  }
  const warnings: string[] = []
  if (mapId === 'custom') {
    if (deposits.length === 0) warnings.push('No deposits: income comes only from passive income and captures.')
    if (counts.coal === 0) warnings.push('No coal deposits: kings are likely to freeze once the starting coal runs out.')
    if (!symmetric) warnings.push('Not symmetric: one side starts closer to more resources.')
  }
  return (
    <fieldset className="map-picker">
      <legend>Map</legend>
      <select value={mapId} aria-label="Map" onChange={(e) => {
        const id = e.target.value
        if (id === 'custom' && mapId !== 'custom') onDeposits(preset?.deposits ?? [])
        onMap(id)
      }}>
        {maps.map((m) => (
          <option key={m.id} value={m.id}>
            {m.name}
          </option>
        ))}
        <option value="custom">Custom map…</option>
      </select>
      <p className="hint">{mapId === 'custom' ? 'Click squares on ranks 3 to 6 to place or erase deposits.' : preset?.summary}</p>
      <MapGrid deposits={shown} onSquare={mapId === 'custom' ? paint : undefined} />
      <p className="map-counts">
        {RESOURCES.map((r) => (
          <span key={r} className={`map-count map-count-${r}`}>
            {counts[r]} {r}
          </span>
        ))}
      </p>
      {mapId === 'custom' && (
        <>
          <div className="map-tools" role="group" aria-label="Brush">
            {PAINT.map((p) => (
              <button key={p} type="button" className={`map-brush map-brush-${p}`} aria-pressed={brush === p}
                onClick={() => setBrush(p)}>
                {p === 'erase' ? 'Erase' : cap(p)}
              </button>
            ))}
          </div>
          <label>
            <input type="checkbox" checked={mirror} onChange={(e) => setMirror(e.target.checked)} /> Mirror for the other side
            (rotational symmetry)
          </label>
          <div className="map-tools">
            <button type="button" onClick={() => onDeposits(maps[0]?.deposits ?? [])}>
              Reset to {maps[0]?.name ?? 'default'}
            </button>
            <button type="button" onClick={() => onDeposits([])}>
              Clear
            </button>
          </div>
          {warnings.map((w) => (
            <p key={w} className="warning">
              {w}
            </p>
          ))}
        </>
      )}
      <p className="hint">Symmetric maps mirror each side's access; they do not guarantee a fair game.</p>
    </fieldset>
  )
}
