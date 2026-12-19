import type { Colour, Factory, PieceKind, Resource, Snapshot } from './types'

const FILES = 'abcdefgh'
const GLYPH: Record<PieceKind, string> = {
  king: '\u265A\uFE0E',
  queen: '\u265B\uFE0E',
  rook: '\u265C\uFE0E',
  bishop: '\u265D\uFE0E',
  knight: '\u265E\uFE0E',
  pawn: '\u265F\uFE0E',
}
const RESOURCE_MARK: Record<Resource, string> = { gold: 'Au', iron: 'Fe', coal: 'C' }

export function squareIndex(name: string): number {
  return (Number(name[1]) - 1) * 8 + FILES.indexOf(name[0])
}

export type Marks = {
  selected?: string | null
  targets?: Map<string, 'move' | 'capture' | 'site' | 'deploy' | 'factory'>
  deployPreview?: string | null
}

export function Board({
  snapshot,
  marks,
  showInfluence,
  onSquare,
  disabled,
}: {
  snapshot: Snapshot
  marks: Marks
  showInfluence: boolean
  onSquare: (square: string) => void
  disabled: boolean
}) {
  const pieces = new Map(snapshot.pieces.map((p) => [p.square, p]))
  const factories = new Map<string, Factory>(snapshot.factories.map((f) => [f.square, f]))
  const deposits = new Map(snapshot.deposits.map((d) => [d.square, d]))
  const checkedKing = (['white', 'black'] as Colour[]).filter((c) => snapshot.players[c].in_check)
  const flipped = snapshot.human === 'black'
  const ranks = flipped ? [1, 2, 3, 4, 5, 6, 7, 8] : [8, 7, 6, 5, 4, 3, 2, 1]
  const files = flipped ? [...FILES].reverse() : [...FILES]

  return (
    <div className={`board weather-${snapshot.weather}`} role="grid" aria-label="Game board">
      {ranks.map((rank) => (
        <div className="board-row" role="row" key={rank}>
          {files.map((file) => {
            const name = `${file}${rank}`
            const index = squareIndex(name)
            const light = (FILES.indexOf(file) + rank) % 2 === 1
            const piece = pieces.get(name)
            const factory = factories.get(name)
            const deposit = deposits.get(name)
            const target = marks.targets?.get(name)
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
              inCheck && 'in-check',
              showInfluence && control && `control-${control}`,
            ]
              .filter(Boolean)
              .join(' ')
            const label = [
              name,
              piece && `${piece.owner} ${piece.kind}`,
              factory && `${factory.owner} factory`,
              deposit && `${deposit.resource} deposit`,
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
                {factory && <FactoryMark factory={factory} />}
                {piece && <span className={`piece piece-${piece.owner}`}>{GLYPH[piece.kind]}</span>}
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
  )
}

function FactoryMark({ factory }: { factory: Factory }) {
  const order = factory.order
  const state = !order ? 'idle' : order.remaining === 0 ? 'waiting' : 'producing'
  return (
    <span className={`factory factory-${factory.owner} factory-${state}`} title={`${factory.owner} factory`}>
      <svg viewBox="0 0 24 14" aria-hidden>
        <path d="M1 13V6l6 3V6l6 3V2h4v11z" />
      </svg>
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

export { GLYPH }
