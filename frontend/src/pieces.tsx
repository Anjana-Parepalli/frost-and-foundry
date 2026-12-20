import type { Colour, PieceKind } from './types'

// Riveted, cast-iron chess pieces drawn on a 100 x 100 grid. Silhouettes stay
// conventional (crenellated rook, mitred bishop, horse-head knight, crowned
// queen, cross-topped king); the industrial character comes from plinths,
// collars, seams and rivets. Colours come from CSS custom properties so each
// army keeps its contrast under every weather tint.

const PLINTH = 'M22 92H78V85L74 80H26L22 85Z'

const SHAPES: Record<PieceKind, { body: string[]; lines?: string; rivets: [number, number, number?][] }> = {
  pawn: {
    body: ['M36 80L41 57H59L64 80Z', 'M34 57V50H66V57Z', 'M50 49A13 13 0 1 0 50 23A13 13 0 1 0 50 49Z'],
    lines: 'M38 36H62',
    rivets: [[31, 86], [50, 86], [69, 86], [50, 36, 2.6]],
  },
  rook: {
    body: ['M33 80L36 44H64L67 80Z', 'M29 44V18H38V27H45V18H55V27H62V18H71V44Z'],
    lines: 'M35 56H65M34.5 68H65.5',
    rivets: [[31, 86], [50, 86], [69, 86], [41, 62], [50, 62], [59, 62], [50, 35, 2.4]],
  },
  knight: {
    body: [
      'M30 80L36 62L29 56L21 54L17 46L27 30L39 20L44 9L50 17L58 17L66 27L70 41V80Z',
    ],
    lines: 'M60 22L54 30M66 32L59 38M69 45L62 49M70 57L63 60M29 56L41 44',
    rivets: [[31, 86], [50, 86], [69, 86], [37, 31, 3.2], [22, 47, 1.6], [45, 45, 2.4]],
  },
  bishop: {
    body: ['M39 80L44 52H56L61 80Z', 'M36 52V45H64V52Z', 'M50 11C60 19 66 30 62 45H38C34 30 40 19 50 11Z', 'M50 13A4.5 4.5 0 1 0 50 4A4.5 4.5 0 1 0 50 13Z'],
    lines: 'M56 23L46 36',
    rivets: [[31, 86], [50, 86], [69, 86], [41, 48.5], [50, 48.5], [59, 48.5]],
  },
  queen: {
    body: ['M37 80L43 51H57L63 80Z', 'M33 51V45H67V51Z', 'M31 45L22 20L32 31L36 13L43 29L50 9L57 29L64 13L68 31L78 20L69 45Z'],
    lines: 'M40 66H60',
    rivets: [[31, 86], [50, 86], [69, 86], [22, 20, 3.4], [36, 13, 3.4], [50, 9, 3.4], [64, 13, 3.4], [78, 20, 3.4], [50, 37, 3.6]],
  },
  king: {
    body: ['M37 80L42 49H58L63 80Z', 'M33 49V43H67V49Z', 'M33 43C33 25 67 25 67 43Z', 'M46 3H54V11H62V19H54V30H46V19H38V11H46Z'],
    lines: 'M40 64H60',
    rivets: [[31, 86], [50, 86], [69, 86], [40, 37], [50, 33.5], [60, 37]],
  },
}

export function PieceIcon({ kind, owner, className = '' }: { kind: PieceKind; owner: Colour; className?: string }) {
  const shape = SHAPES[kind]
  return (
    <svg className={`piece piece-${owner} ${className}`} viewBox="0 0 100 100" aria-hidden focusable="false">
      <path className="pc-body" d={PLINTH} />
      {shape.body.map((d) => (
        <path key={d} className="pc-body" d={d} />
      ))}
      {shape.lines && <path className="pc-line" d={shape.lines} />}
      {shape.rivets.map(([cx, cy, r]) => (
        <circle key={`${cx},${cy}`} className="pc-rivet" cx={cx} cy={cy} r={r ?? 1.9} />
      ))}
    </svg>
  )
}
