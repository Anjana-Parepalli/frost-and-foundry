import { PieceIcon } from './pieces'
import type { Colour, Factory, Resource, Snapshot } from './types'

const FILES = 'abcdefgh'
const RESOURCE_MARK: Record<Resource, string> = { gold: 'Au', iron: 'Fe', coal: 'C' }

function squareIndex(name: string): number {
  return (Number(name[1]) - 1) * 8 + FILES.indexOf(name[0])
}

export type Marks = {
  selected?: string | null
  /** ``nofuel``: the selected piece could go there but lacks coal; never a playable target. */
  targets?: Map<string, 'move' | 'capture' | 'site' | 'deploy' | 'factory' | 'nofuel'>
  /** Coal cost of moving the selected piece to each target square (server figures), for labels. */
  costs?: Map<string, number>
  /** The selected piece's move cost, badged on its square; ``short`` when it cannot be paid. */
  fuel?: { square: string; cost: number; short: boolean } | null
  deployPreview?: string | null
}

/** A construction that just succeeded: its square and a key unique to that build. */
export type Puff = { square: string; key: string }

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)

export function Board({
  snapshot,
  marks,
  showInfluence,
  onSquare,
  disabled,
  puffs,
  flipped,
  lastMove,
}: {
  snapshot: Snapshot
  marks: Marks
  showInfluence: boolean
  onSquare: (square: string) => void
  disabled: boolean
  puffs: Puff[]
  /** Black at the bottom. */
  flipped: boolean
  /** The most recent move by either side. */
  lastMove: { from: string; to: string } | null
}) {
  const pieces = new Map(snapshot.pieces.map((p) => [p.square, p]))
  const factories = new Map<string, Factory>(snapshot.factories.map((f) => [f.square, f]))
  // Several factories may share a deployment square; the list keeps the server's order
  // (by factory square), which is also the order in which they deploy.
  const deploys = new Map<string, Factory[]>()
  for (const f of snapshot.factories) deploys.set(f.deploy, [...(deploys.get(f.deploy) ?? []), f])
  const deposits = new Map(snapshot.deposits.map((d) => [d.square, d]))
  const smoke = new Map(puffs.map((p) => [p.square, p.key]))
  const checkedKing = (['white', 'black'] as Colour[]).filter((c) => snapshot.players[c].in_check)
  const ranks = flipped ? [1, 2, 3, 4, 5, 6, 7, 8] : [8, 7, 6, 5, 4, 3, 2, 1]
  const files = flipped ? [...FILES].reverse() : [...FILES]

  return (
    <div className="board-frame">
      <div className={`board weather-${snapshot.weather}`} role="grid" aria-label="Game board">
        {ranks.map((rank) => (
          <div className="board-row" role="row" key={rank}>
            {files.map((file) => {
              const name = `${file}${rank}`
              const index = squareIndex(name)
              const light = (FILES.indexOf(file) + rank) % 2 === 1
              const piece = pieces.get(name)
              const factory = factories.get(name)
              const feeding = deploys.get(name) ?? []
              // One marker per side feeding this square, and per side the next piece to appear
              // (its first factory with an order, in deployment order).
              const feeders = (['white', 'black'] as Colour[]).filter((c) => feeding.some((f) => f.owner === c))
              const queued = feeding.filter((f) => f.order)
              const shadows = feeders
                .map((c) => queued.find((f) => f.owner === c))
                .filter((f): f is Factory => f !== undefined)
              const deposit = deposits.get(name)
              const target = marks.targets?.get(name)
              const cost = marks.costs?.get(name)
              const white = snapshot.influence.white[index]
              const black = snapshot.influence.black[index]
              const control = white > black ? 'white' : black > white ? 'black' : null
              const inCheck = piece?.kind === 'king' && checkedKing.includes(piece.owner)
              // Cold exposure from the server: warm, cold, critical or frozen.
              const chill = piece?.kind === 'king' ? snapshot.players[piece.owner].exposure.name : 'warm'
              const classes = [
                'square',
                light ? 'light' : 'dark',
                marks.selected === name && 'selected',
                target && `target-${target}`,
                marks.deployPreview === name && 'deploy-preview',
                lastMove?.from === name && 'last-from',
                lastMove?.to === name && 'last-to',
                inCheck && 'in-check',
                chill !== 'warm' && `king-${chill}`,
                showInfluence && control && `control-${control}`,
              ]
                .filter(Boolean)
                .join(' ')
              const label = [
                name,
                piece && `${piece.owner} ${piece.kind}`,
                inCheck && 'in check',
                chill !== 'warm' && `king ${chill === 'frozen' ? 'frozen solid' : chill}`,
                lastMove?.to === name && 'moved last',
                factory && `${factory.owner} factory`,
                ...feeding.map((f) => `deployment square of the ${f.owner} factory on ${f.square}`),
                ...queued.map((f) =>
                  f.order!.remaining > 0
                    ? `${f.owner} ${f.order!.piece} arrives in ${f.order!.remaining} production turn${f.order!.remaining === 1 ? '' : 's'}`
                    : `${f.owner} ${f.order!.piece} ready, waiting for a free square`,
                ),
                deposit && `${deposit.resource} deposit`,
                target === 'nofuel' && `needs ${cost} coal to move here`,
                target && target !== 'nofuel' && cost ? `move costs ${cost} coal` : null,
              ]
                .filter(Boolean)
                .join(', ')
              return (
                <button
                  key={name}
                  type="button"
                  role="gridcell"
                  className={classes}
                  aria-label={label}
                  disabled={disabled}
                  onClick={() => onSquare(name)}
                >
                  {deposit && (
                    <span className={`deposit deposit-${deposit.resource}`} title={`${deposit.resource} deposit`}>
                      {RESOURCE_MARK[deposit.resource]}
                    </span>
                  )}
                  {feeders.map((c) => (
                    <span
                      key={c}
                      className={`deploy-mark deploy-mark-${c} ${feeders.length > 1 ? `deploy-mark-pair-${c}` : ''}`}
                      title={`${cap(c)} pieces from the factory on ${feeding
                        .filter((f) => f.owner === c)
                        .map((f) => f.square)
                        .join(' and ')} appear here`}
                    />
                  ))}
                  {factory && <FactoryMark factory={factory} smokeKey={smoke.get(name)} />}
                  {shadows.map((shadow) => {
                      const more = queued.filter((f) => f.owner === shadow.owner).length - 1
                      return (
                        <span
                          key={shadow.owner}
                          className={`deploy-shadow deploy-shadow-${shadow.owner} ${shadows.length > 1 ? 'deploy-shadow-pair' : ''} ${
                            piece ? 'deploy-shadow-under' : ''
                          }`}
                          title={`${cap(shadow.owner)} ${shadow.order!.piece} from the factory on ${shadow.square}${
                            shadow.order!.remaining > 0
                              ? `: ${shadow.order!.remaining} production turn${shadow.order!.remaining === 1 ? '' : 's'} left`
                              : ': ready'
                          }${more > 0 ? `; ${more} more ${shadow.owner} order${more > 1 ? 's' : ''} queued for this square` : ''}`}
                        >
                          <PieceIcon kind={shadow.order!.piece} owner={shadow.owner} className="piece-shadow" />
                          <span className="shadow-turns" aria-hidden>
                            {shadow.order!.remaining > 0 ? shadow.order!.remaining : '✓'}
                          </span>
                        </span>
                      )
                    })}
                  {piece && <PieceIcon kind={piece.kind} owner={piece.owner} />}
                  {chill !== 'warm' && <IceOverlay level={chill} />}
                  {marks.fuel?.square === name && marks.fuel.cost > 0 && (
                    <span className={`fuel-badge ${marks.fuel.short ? 'fuel-short' : ''}`} aria-hidden
                      title={`Moving this piece costs ${marks.fuel.cost} coal`}>
                      {marks.fuel.cost}
                    </span>
                  )}
                  {showInfluence && (white > 0 || black > 0) && (
                    <span className="influence" aria-hidden>
                      <span className="inf-white">{white}</span>
                      <span className="inf-black">{black}</span>
                    </span>
                  )}
                  {file === files[0] && <span className="coord coord-rank">{rank}</span>}
                  {rank === ranks[7] && <span className="coord coord-file">{file}</span>}
                </button>
              )
            })}
          </div>
        ))}
      </div>
    </div>
  )
}

function FactoryMark({ factory, smokeKey }: { factory: Factory; smokeKey?: string }) {
  const order = factory.order
  const state = !order ? 'idle' : order.remaining === 0 ? 'waiting' : 'producing'
  return (
    <span className={`factory factory-${factory.owner} factory-${state}`} title={`${factory.owner} factory`}>
      <span className="factory-icon">
        <svg viewBox="0 0 32 24" aria-hidden focusable="false">
          <path className="fx-body" d="M1 23V12L8 7V12L15 7V12L22 7V12H24V2H29V23Z" />
          <path className="fx-window" d="M4 15H7V19H4ZM11 15H14V19H11ZM18 15H21V19H18Z" />
        </svg>
        {smokeKey && (
          <span className="smoke" key={smokeKey} aria-hidden>
            <i />
            <i />
          </span>
        )}
      </span>
      {order && (
        <span className="pips">
          {Array.from({ length: order.total }, (_, i) => (
            <i key={i} className={i < order.total - order.remaining ? 'done' : ''} />
          ))}
        </span>
      )}
    </span>
  )
}

/** Frost that creeps over a king as it gets colder; a frozen king is sealed in a block of ice. */
function IceOverlay({ level }: { level: string }) {
  const critical = level === 'critical' || level === 'frozen'
  return (
    <svg className={`ice ice-${level}`} viewBox="0 0 100 100" aria-hidden focusable="false">
      {/* Cold: rime along the base and a few crystal sprigs. */}
      <path className="ice-rime" d="M14 92 Q22 84 30 90 Q38 82 46 89 Q54 81 62 89 Q70 83 78 90 Q84 85 88 92 Z" />
      <g className="ice-sprig">
        <path d="M24 90 L18 74 M21 82 L15 79 M21 82 L25 76" />
        <path d="M76 90 L83 72 M80 81 L86 78 M80 81 L76 75" />
      </g>
      {critical && <path className="ice-crust" d="M8 96 L8 62 Q14 58 16 66 Q20 56 24 70 L28 96 Z M92 96 L92 60 Q86 56 84 64 Q80 54 76 68 L72 96 Z M30 96 Q40 80 50 88 Q60 78 70 96 Z" />}
      {critical && (
        <g className="ice-sprig ice-climb">
          <path d="M16 70 L10 50 M13 60 L7 57 M13 60 L18 53 M11 54 L15 46" />
          <path d="M84 68 L91 47 M88 58 L94 55 M88 58 L83 51 M90 51 L86 44" />
          <path d="M50 91 L50 78 M50 84 L45 80 M50 84 L55 80" />
          <path className="ice-icicle" d="M30 14 l3 9 l3 -9 Z M60 12 l2.5 11 l2.5 -11 Z M70 15 l2 7 l2 -7 Z" />
        </g>
      )}
      {level === 'frozen' && (
        <g className="ice-block">
          <path className="ice-face" d="M8 18 L20 6 L92 6 L92 88 L80 98 L8 98 Z" />
          <path className="ice-top" d="M8 18 L20 6 L92 6 L80 18 Z" />
          <path className="ice-side" d="M80 18 L92 6 L92 88 L80 98 Z" />
          <path className="ice-shine" d="M16 30 L30 22 M16 44 L42 28 M18 84 L26 78" />
          <path className="ice-crack" d="M56 18 L50 36 L58 46 L52 62 M50 36 L42 40" />
        </g>
      )}
    </svg>
  )
}
