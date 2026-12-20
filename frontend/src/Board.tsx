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
  const deploys = new Map<string, Factory>(snapshot.factories.map((f) => [f.deploy, f]))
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
              const feeds = deploys.get(name)
              const deposit = deposits.get(name)
              const target = marks.targets?.get(name)
              const cost = marks.costs?.get(name)
              const white = snapshot.influence.white[index]
              const black = snapshot.influence.black[index]
              const control = white > black ? 'white' : black > white ? 'black' : null
              const inCheck = piece?.kind === 'king' && checkedKing.includes(piece.owner)
              const classes = [
                'square',
                light ? 'light' : 'dark',
                marks.selected === name && 'selected',
                target && `target-${target}`,
                marks.deployPreview === name && 'deploy-preview',
                lastMove?.from === name && 'last-from',
                lastMove?.to === name && 'last-to',
                inCheck && 'in-check',
                showInfluence && control && `control-${control}`,
              ]
                .filter(Boolean)
                .join(' ')
              const label = [
                name,
                piece && `${piece.owner} ${piece.kind}`,
                inCheck && 'in check',
                lastMove?.to === name && 'moved last',
                factory && `${factory.owner} factory`,
                feeds && `deployment square of the ${feeds.owner} factory on ${feeds.square}`,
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
                  {feeds && (
                    <span
                      className={`deploy-mark deploy-mark-${feeds.owner}`}
                      title={`Pieces from the factory on ${feeds.square} appear here`}
                    />
                  )}
                  {factory && <FactoryMark factory={factory} smokeKey={smoke.get(name)} />}
                  {piece && <PieceIcon kind={piece.kind} owner={piece.owner} />}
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
