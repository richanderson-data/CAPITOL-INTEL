import type { GraphNode, NodeKind, focusNexus } from './nexusGraph'

export type Point3 = { x: number; y: number; z: number }
export type Camera = { yaw: number; pitch: number; zoom: number }
export const DEFAULT_CAMERA: Camera = { yaw: -.18, pitch: .19, zoom: 1 }

const TAU = Math.PI * 2
const origin = { x: 0, y: 0, z: 0 }
const add = (a: Point3, b: Point3): Point3 => ({ x: a.x + b.x, y: a.y + b.y, z: a.z + b.z })
const scale = (p: Point3, n: number): Point3 => ({ x: p.x * n, y: p.y * n, z: p.z * n })

function spherePoint(index: number, count: number, radius: number): Point3 {
  const vertical = 1 - 2 * (index + .5) / count
  const angle = index * Math.PI * (3 - Math.sqrt(5))
  const equator = Math.sqrt(1 - vertical ** 2)
  return { x: Math.cos(angle) * equator * radius, y: vertical * radius, z: Math.sin(angle) * equator * radius }
}

function orbitPoint(index: number, count: number, radius: number, phase: number): Point3 {
  const angle = index / count * TAU + phase
  return { x: Math.cos(angle) * radius * 1.31, y: Math.sin(angle) * radius * .8, z: Math.sin(angle * 2 + .7) * radius * .32 }
}

export function layoutScene({ nodes, edges }: ReturnType<typeof focusNexus>, focus?: GraphNode) {
  const points = new Map<string, Point3>()
  if (focus) {
    points.set(focus.id, origin)
    const neighbors = new Set<string>()
    for (const { from, to } of edges.values()) {
      if (from.id === focus.id) neighbors.add(to.id)
      if (to.id === focus.id) neighbors.add(from.id)
    }
    const kinds: NodeKind[] = ['member', 'filing', 'asset', 'group', 'official']
    const sorted = [...nodes].sort((a, b) => kinds.indexOf(a.kind) - kinds.indexOf(b.kind) || a.label.localeCompare(b.label))
    const direct = sorted.filter(node => neighbors.has(node.id))
    const related = sorted.filter(node => node.id !== focus.id && !neighbors.has(node.id))
    direct.forEach((node, i) => {
      const radius = related.length ? 162 : direct.length > 7 ? 254 : 203
      points.set(node.id, orbitPoint(i, direct.length, radius - (direct.length > 25 && i % 2 ? 45 : 0), .42))
    })
    related.forEach((node, i) => {
      const point = spherePoint(i, related.length, 275)
      points.set(node.id, { x: point.x * 1.22, y: point.y * .86, z: point.z * .74 })
    })
    return points
  }

  const assets = nodes.filter(node => node.kind === 'asset')
  const columns = Math.min(assets.length, 6)
  assets.forEach((node, i) => {
    const x = columns === 1 ? 0 : ((i % columns) / (columns - 1) - .5) * 516
    const row = Math.floor(i / columns)
    const y = (assets.length > columns ? (row * 2 - 1) * 64 : 0) + (i % 2 === 0 ? -22 : 12)
    points.set(node.id, { x, y, z: 55 + Math.cos(i * 1.8) * 27 })
  })
  const members = nodes.filter(node => node.kind === 'member')
  const firstAsset = new Map<string, GraphNode>()
  for (const edge of edges.values()) {
    if (!firstAsset.has(edge.from.id)) firstAsset.set(edge.from.id, edge.to)
  }
  const assetX = (member: GraphNode) => points.get(firstAsset.get(member.id)?.id ?? '')?.x ?? 0
  members.sort((a, b) => assetX(a) - assetX(b) || a.label.localeCompare(b.label))
  members.forEach((member, i) => {
    const x = members.length > 1 ? (i / (members.length - 1) - .5) * 624 : 0
    const side = i % 2 === 0 ? -1 : 1
    const y = side * (112 + Math.cos(x / 225) * 44 + (i % 5) * 10)
    points.set(member.id, { x, y, z: Math.sin(i * 2.4) * 145 })
  })
  return points
}

function cross(a: Point3, b: Point3): Point3 {
  return { x: a.y * b.z - a.z * b.y, y: a.z * b.x - a.x * b.z, z: a.x * b.y - a.y * b.x }
}

function unit(point: Point3): Point3 {
  const length = Math.hypot(point.x, point.y, point.z)
  return length ? scale(point, 1 / length) : origin
}

function phaseFor(id: string) {
  let bits = 0
  for (const character of id) bits = (Math.imul(bits, 31) + character.charCodeAt(0)) >>> 0
  return (bits % 997) / 997 * TAU
}

export function connectionFilaments(from: Point3, to: Point3, id: string, strandCount = 6) {
  const delta = add(to, scale(from, -1))
  const normal = unit(cross(delta, Math.abs(delta.y) > Math.abs(delta.z) ? { x: 0, y: 0, z: 1 } : { x: 0, y: 1, z: 0 }))
  const binormal = unit(cross(delta, normal))
  const length = Math.hypot(delta.x, delta.y, delta.z)
  const phase = phaseFor(id)
  // Every strand shares the two evidence endpoints. The extra strands only describe the rendered edge.
  return Array.from({ length: strandCount }, (_, strand) => Array.from({ length: 23 }, (_, index) => {
    if (index === 0) return from
    if (index === 22) return to
    const t = index / 22
    const envelope = Math.sin(Math.PI * t)
    const curve = add(scale(normal, Math.sin(t * 3.5 + phase)), scale(binormal, .58 * Math.cos(t * 4 + phase)))
    const center = add(add(from, scale(delta, t)), scale(curve, Math.min(length * .23, 52) * envelope))
    if (strand === 0) return center
    const twist = t * (7 + strand * .68) + phase + strand * 1.31
    const sweep = add(scale(normal, Math.cos(twist)), scale(binormal, Math.sin(twist)))
    const taper = .55 + .35 * Math.cos(t * 10 + strand)
    // Narrow peaks fold the decorative strands into facets along the same connection.
    const peakAt = 5 + ((strand * 3 + Math.floor(phase)) % 13)
    const peak = Math.max(0, 1 - Math.abs(index - peakAt) / 2)
    const spread = taper * Math.min(length * .18, 24) + peak * Math.min(length * .28, 34)
    return add(center, scale(sweep, envelope * spread))
  }))
}

export function makeProjection(camera: Camera, width: number, height: number) {
  const cy = Math.cos(camera.yaw), sy = Math.sin(camera.yaw)
  const cp = Math.cos(camera.pitch), sp = Math.sin(camera.pitch)
  const baseScale = Math.min(width / 790, height / 535) * camera.zoom

  return (point: Point3) => {
    const x = point.x * cy - point.z * sy
    const rotatedZ = point.x * sy + point.z * cy
    const y = point.y * cp - rotatedZ * sp
    const depth = point.y * sp + rotatedZ * cp
    const perspective = 850 / (850 - depth)
    const size = baseScale * perspective
    return { x: width / 2 + x * size, y: height / 2 + y * size, depth, perspective }
  }
}
