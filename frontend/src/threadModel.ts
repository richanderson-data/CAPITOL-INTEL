import type { VaultIndex } from './FilingsCoverage'

export const PIN_WIDTH = 194
export const WALL_WIDTH = 900
export const WALL_HEIGHT = 580
export const pinKinds = { hypothesis: 'Hypothesis', note: 'Research note', filing: 'House filing', article: 'Article / document', photo: 'Photo' } as const
export const relationships = { relates: 'Relates to', supports: 'Supports', challenges: 'Challenges' } as const
export const confidences = { unrated: 'Unrated', tentative: 'Tentative', moderate: 'Moderate', strong: 'Strong' } as const
export type Pin = {
  id: string; kind: keyof typeof pinKinds; title: string; body: string; source: string; date: string | null
  url: string | null; image: string | null; filing: { filing_id: string; row: number; sha256: string | null } | null
  argus_note: string | null; x: number; y: number
}
export type Connection = {
  id: string; source: string; target: string
  relationship: keyof typeof relationships; confidence: keyof typeof confidences; note: string; type?: string; sources?: number[]
}
const connectionKinds: Record<string, string> = {
  'reported-trade': 'Reported trade', 'reported-transaction': 'Reported transaction',
  'reported-issuer': 'Reported issuer', trade: 'Reported trade', contribution: 'Campaign contribution',
  'connected-organization': 'Connected organization', 'named-honoree': 'Named honoree',
  'committee-role': 'Committee role', contract: 'Contract', legislation: 'Legislation',
  chronological: 'Chronological sequence', chronology: 'Chronological sequence',
  'name-match': 'Shared name', 'shared-name': 'Shared name', evidence: 'Evidence',
  'source-support': 'Supporting source', 'source-challenge': 'Challenging source', 'case-check': 'Evidence check',
  citation: 'Citation', finding: 'Finding', context: 'Context', lead: 'Unverified lead', entity: 'Named entity',
  disagreement: 'Conflicting records', correction: 'Correction', 'committee-record': 'Committee record',
  'company-filing': 'Company filing', 'company-announcement': 'Company announcement',
  'source-context': 'Source context', interpretation: 'Interpretation', alternative: 'Alternative explanation',
}
export function connectionKindKey(type: string | undefined) {
  return type?.toLowerCase().replace(/_/g, '-') || ''
}
export function connectionKindLabel(type: string | undefined) {
  const key = connectionKindKey(type)
  if (!key) return null
  return connectionKinds[key] ?? key.replace(/^./, char => char.toUpperCase()).replace(/-/g, ' ')
}
type ComparedGroup = { label: string; rate: number | null; matches: number; checks: number }
export type BriefComparison = {
  headline: string; interpretation: string; measure: string; selected: ComparedGroup; reference: ComparedGroup
}
export type NarrativeClaim = {
  text: string; sources: number[]; date: string | null; kind?: string
  evidence?: { source_id: number; quote: string }[]
  pin_id?: string
}
export type ExecutiveBrief = {
  narrative?: {
    title: string; why: string; gap: string; claims: NarrativeClaim[]
    alternatives?: { question: string; test: string; sources?: number[] }[]
  }
  kind: 'backtest' | 'research'; takeaway: string; source_count: number; readable_count: number
  evidence_ids: number[]; evidence_preview: { title: string; publisher: string; snippet: string } | null
  next_check: { question: string; test: string } | null
  lead: { label: string; observation: string; prior_year: number; test_year: number } | null
  window: [number, number] | null
  comparison: BriefComparison | null
}
export type BoardInfo = {
  id: string; title: string; updated_at: string; brief?: ExecutiveBrief
  entities?: string[]; period?: [number, number] | null; score?: number; reason?: string
  organizations?: string[]; score_parts?: { label: string; points: number; maximum: number; detail: string }[]
}
export type Board = BoardInfo & { pins: Pin[]; connections: Connection[] }
export type CaseVersion = {
  id: string; topic: string; status: 'queued' | 'running' | 'completed' | 'failed'; created_at: string
  board_id: string | null; stage?: string; error?: string | null
}

export function boardPeriod(board: BoardInfo): [number, number] | null {
  const claimYears = board.brief?.narrative?.claims.flatMap(claim => claim.date ? [Number(claim.date.slice(0, 4))] : [])
    .filter(year => year >= 1900 && year <= 2100)
  const period = board.brief?.window ?? board.period ?? (claimYears?.length ? [Math.min(...claimYears), Math.max(...claimYears)] : null)
  return period && Number.isInteger(period[0]) && Number.isInteger(period[1]) &&
    period[0] >= 1900 && period[0] <= period[1] && period[1] <= 2100 ? [period[0], period[1]] : null
}

export function organizationKey(name: string) {
  return name.toLowerCase().replace(/[.,]/g, '').replace(/\s+/g, ' ').trim()
}

export function matchesBoard(board: BoardInfo, query: string, year: string, organization = '') {
  const period = year ? boardPeriod(board) : null
  if (year && (!period || +year < period[0] || +year > period[1])) return false
  if (organization && !board.organizations?.some(name => organizationKey(name) === organizationKey(organization))) return false
  if (!query.trim()) return true
  const normalize = (value: string) => value.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase()
    .match(/[\p{L}\p{N}]+/gu) ?? []
  const words = normalize(query)
  const haystack = normalize([board.title, board.brief?.takeaway, board.brief?.lead?.label,
    board.brief?.comparison?.headline, board.brief?.narrative?.title, board.brief?.narrative?.why,
    board.brief?.evidence_preview?.title, board.reason, ...(board.entities ?? []), ...(board.organizations ?? [])].filter(Boolean).join(' '))
  return words.length > 0 && words.every(word => haystack.some(term => term.startsWith(word)))
}

export type EvidenceStep = { from: string; to: string; connection: Connection }

export function traceEvidence(board: Board, pinId: string, through?: string): EvidenceStep[] {
  const root = board.pins[0]?.id
  if (!root || !pinId || root === pinId) return []
  if (through && through !== pinId) {
    const connection = board.connections.find(item => (item.source === through && item.target === pinId) ||
      (item.target === through && item.source === pinId))
    if (connection) {
      const prior = traceEvidence(board, through)
      if (through === root || (prior.length && !prior.some(step => step.to === pinId))) {
        return [...prior, { from: through, to: pinId, connection }]
      }
    }
  }
  const visited = new Set([root])
  const pending: { pin: string; path: EvidenceStep[] }[] = [{ pin: root, path: [] }]
  for (const { pin, path } of pending) {
    for (const connection of board.connections) {
      const next = connection.source === pin ? connection.target : connection.target === pin ? connection.source : ''
      if (!next || visited.has(next)) continue
      const branch = [...path, { from: pin, to: next, connection }]
      if (next === pinId) return branch
      visited.add(next)
      pending.push({ pin: next, path: branch })
    }
  }
  return []
}

const dateFormat = new Intl.DateTimeFormat('en-US', { dateStyle: 'medium', timeZone: 'UTC' })
export function pinDate(value: string) {
  return dateFormat.format(new Date(value + 'T00:00:00Z'))
}
export function canOpenTrade(pin: Pin, index: VaultIndex | null) {
  const reference = pin.filing
  const record = index?.records.find(item => item.filing_id === reference?.filing_id)
  return Boolean(reference?.sha256 && record?.sha256 === reference.sha256 && record.transactions.some(tx => tx.row_number === reference.row))
}
