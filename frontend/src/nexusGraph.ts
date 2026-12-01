import type { VaultIndex } from './FilingsCoverage'
import { matchesMemberName, type MemberProfile } from './memberDirectory'

type FilingRecord = VaultIndex['records'][number]
type Transaction = FilingRecord['transactions'][number]
export type TradeKind = 'member' | 'filing' | 'asset'
export type NodeKind = TradeKind | 'group' | 'official'

export type GraphNode = {
  id: string
  kind: NodeKind
  label: string
  detail: string
}

export const nodeKinds: Record<NodeKind, string> = {
  member: 'House member', filing: 'House filing', asset: 'Reported asset',
  group: 'Organization, group or role', official: 'Public official',
}

type EvidenceRow = Record<TradeKind, GraphNode> & { record: FilingRecord; transaction: Transaction }

export type ConnectionSource = {
  type: 'House role' | 'Caucus or House role' | 'Documented official link' | 'FEC payment' | 'LD-203 report'
  detail: string
  url: string
}

export type GraphEdge = { id: string; from: GraphNode; to: GraphNode; rows: EvidenceRow[]; sources: ConnectionSource[] }
export type SharedAsset = { asset: GraphNode; memberCount: number }

const normalize = (value: string) => value.trim().replace(/\s+/g, ' ').toLowerCase()
const isTradeKind = (kind: NodeKind): kind is TradeKind => kind === 'member' || kind === 'filing' || kind === 'asset'
const pairs = (row: EvidenceRow) => [[row.member, row.filing], [row.filing, row.asset]] as const
const edgeId = (from: GraphNode, to: GraphNode) => JSON.stringify([from.id, to.id])

export function buildNexus(index: VaultIndex, directory: Record<string, MemberProfile> = {}) {
  const nodes = new Map<string, GraphNode>()
  const rows: EvidenceRow[] = []
  const edges = new Map<string, GraphEdge>()
  const assetReporters = new Map<GraphNode, Set<GraphNode>>()

  function node(kind: NodeKind, key: string, label: string, detail = '') {
    const id = kind + ':' + key
    const existing = nodes.get(id)
    if (existing) return existing
    const entry = { id, kind, label, detail }
    nodes.set(id, entry)
    return entry
  }

  function connect(from: GraphNode, to: GraphNode) {
    const id = edgeId(from, to)
    const edge = edges.get(id) ?? { id, from, to, rows: [], sources: [] }
    edges.set(id, edge)
    return edge
  }

  for (const record of index.records) {
    if (record.status !== 'Imported' || record.transactions.length === 0) continue
    const profile = directory[record.district]
    const person = profile && matchesMemberName(record.name, profile.name) ? profile : undefined
    const member = node('member', person?.bioguide ?? record.district + ':' + normalize(record.name), person?.name ?? record.name, record.district)
    const filing = node('filing', record.filing_id, '#' + record.filing_id, record.filed)
    for (const transaction of record.transactions) {
      const nameKey = normalize(transaction.asset_name)
      // Untickered labels can describe different instruments in separate reports.
      const assetKey = transaction.ticker
        ? transaction.ticker.toUpperCase() + ':' + nameKey
        : record.filing_id + ':' + nameKey
      const asset = node('asset', assetKey, transaction.asset_name, transaction.ticker ?? '')
      const row = { member, filing, asset, record, transaction }
      rows.push(row)
      for (const [from, to] of pairs(row)) connect(from, to).rows.push(row)
      if (asset.detail) {
        const reporters = assetReporters.get(asset) ?? new Set<GraphNode>()
        reporters.add(member)
        assetReporters.set(asset, reporters)
      }
    }
  }

  const labelOrder = (a: GraphNode, b: GraphNode) => a.label.localeCompare(b.label)
  const members = [...nodes.values()].filter(n => n.kind === 'member').sort(labelOrder)
  const sharedAssets: SharedAsset[] = [...assetReporters]
    .filter(([, reporters]) => reporters.size > 1)
    .map(([asset, reporters]) => ({ asset, memberCount: reporters.size }))
    .sort((a, b) => b.memberCount - a.memberCount || a.asset.detail.localeCompare(b.asset.detail) || labelOrder(a.asset, b.asset))
  const usd = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2 })

  for (const member of members) {
    const person = directory[member.detail]
    if (!person || member.id !== `member:${person.bioguide}`) continue

    function add(kind: 'group' | 'official', label: string, source: ConnectionSource) {
      const key = normalize(label)
      const matches = kind === 'official' ? members.filter(candidate => normalize(candidate.label) === key) : []
      const entity = matches.length === 1 ? matches[0] : node(kind, key, label)
      if (entity.id === member.id) return
      const reverse = edges.get(edgeId(entity, member))
      const link = reverse?.sources.length ? reverse : connect(member, entity)
      if (!link.sources.some(item => item.type === source.type && item.url === source.url && item.detail === source.detail)) {
        link.sources.push(source)
      }
    }

    for (const ref of person.committees) {
      add('group', ref.label, { type: 'House role', detail: `${person.name} · ${ref.detail}`, url: ref.source })
    }
    for (const ref of person.groups) {
      add('group', ref.label, { type: 'Caucus or House role', detail: `${person.name} · ${ref.detail}`, url: ref.source })
    }
    for (const ref of person.officials) {
      add('official', ref.label, { type: 'Documented official link', detail: `${person.name} · ${ref.detail}`, url: ref.source })
    }
    for (const ref of person.campaign_groups) {
      add('group', ref.label, { type: 'FEC payment', detail: `${ref.detail} reported ${usd.format(ref.amount)} to ${person.name}’s campaign committee · ${ref.date}`, url: ref.source })
    }
    for (const ref of person.lobby_reports) {
      add('group', ref.label, { type: 'LD-203 report', detail: `${ref.contributor} reported ${usd.format(ref.amount)} to ${ref.detail} · Named honoree: ${person.name} · ${ref.date}`, url: ref.source })
    }
  }
  const connected = new Map<string, GraphEdge[]>()
  for (const edge of edges.values()) {
    for (const endpoint of [edge.from, edge.to]) {
      const list = connected.get(endpoint.id) ?? []
      list.push(edge)
      connected.set(endpoint.id, list)
    }
  }
  return { nodes, rows, members, sharedAssets, edges, connected }
}

type NexusGraph = ReturnType<typeof buildNexus>

export function overviewNexus(graph: NexusGraph, sharedLimit: number) {
  const assets = graph.sharedAssets.slice(0, sharedLimit).map(item => item.asset)
  const visible = new Set(assets)
  const rows = graph.rows.filter(row => visible.has(row.asset))
  const members = rows.length ? [...new Set(rows.map(row => row.member))] : graph.members
  const edges = new Map<string, GraphEdge>()
  for (const row of rows) {
    const id = edgeId(row.member, row.asset)
    const edge = edges.get(id) ?? { id, from: row.member, to: row.asset, rows: [], sources: [] }
    edge.rows.push(row)
    edges.set(id, edge)
  }
  return { rows, nodes: [...members, ...assets], edges }
}

export function focusNexus(graph: NexusGraph, focus: GraphNode, includeRelated = false) {
  const kind = focus.kind
  const rows = isTradeKind(kind) ? graph.rows.filter(row => row[kind].id === focus.id) : []
  const edges = new Map<string, GraphEdge>()
  const nodes = new Map([[focus.id, focus]])

  function include(edge: GraphEdge) {
    edges.set(edge.id, edge)
    nodes.set(edge.from.id, edge.from)
    nodes.set(edge.to.id, edge.to)
  }

  for (const edge of graph.connected.get(focus.id) ?? []) {
    if (edge.sources.length) include(edge)
  }
  const tradeEdges = new Map<string, GraphEdge>()
  for (const row of rows) {
    for (const [from, to] of pairs(row)) {
      if (!includeRelated && focus !== from && focus !== to) continue
      const id = edgeId(from, to)
      const edge = tradeEdges.get(id) ?? { id, from, to, rows: [], sources: [] }
      edge.rows.push(row)
      tradeEdges.set(id, edge)
    }
  }
  for (const edge of tradeEdges.values()) include(edge)
  return { rows, nodes: [...nodes.values()], edges }
}

export function summarizeNexusNode(node: GraphNode, graph: ReturnType<typeof buildNexus>) {
  const kind = node.kind
  const contextEdges = (graph.connected.get(node.id) ?? []).filter(edge => edge.sources.length)
  if (!isTradeKind(kind)) {
    const members = new Set(contextEdges.map(edge => edge.from.id === node.id ? edge.to.id : edge.from.id))
    return {
      kind: nodeKinds[kind],
      summary: 'Connections from sourced member profiles.',
      stats: [
        { label: 'Members', value: members.size },
        { label: 'Sources', value: new Set(contextEdges.flatMap(edge => edge.sources.map(source => source.url))).size },
      ],
    }
  }
  const related = graph.rows.filter(row => row[kind].id === node.id)
  const count = (type: TradeKind) => new Set(related.map(row => row[type].id)).size
  const filings = { label: 'Filings', value: count('filing') }
  const transactions = { label: 'Rows', value: related.length }
  const assets = { label: 'Assets', value: count('asset') }
  const members = { label: 'Members', value: count('member') }
  const reporters = [...new Set(related.map(row => row.member.label))]
  const tickers = [...new Set(related.map(row => row.transaction.ticker).filter(Boolean))]
  const shortList = (items: (string | null)[]) => items.slice(0, 2).join(', ') + (items.length > 2 ? ' and others' : '')

  switch (kind) {
    case 'member':
      return {
        kind: nodeKinds[kind],
        summary: tickers.length
          ? `${node.detail} · Disclosures include ${shortList(tickers)}.`
          : `${node.detail} · Disclosures include assets without ticker symbols.`,
        stats: [filings, transactions, assets],
      }
    case 'filing':
      return {
        kind: nodeKinds[kind],
        summary: `${related[0]?.member.label ?? 'House report'} · Filed ${node.detail}`,
        stats: [transactions, assets],
      }
    case 'asset':
      return {
        kind: nodeKinds[kind],
        summary: `Reported by ${shortList(reporters)}.`,
        stats: [members, filings, transactions],
      }
  }
}

export type NexusProfile = ReturnType<typeof summarizeNexusNode>
