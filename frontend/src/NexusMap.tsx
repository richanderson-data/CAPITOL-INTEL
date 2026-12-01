import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import { nodeKinds, type GraphNode, type NexusProfile, type focusNexus } from './nexusGraph'
import type { MemberProfile } from './memberDirectory'
import { DEFAULT_CAMERA, connectionFilaments, layoutScene, makeProjection } from './nexusScene'

type View = ReturnType<typeof focusNexus>
type Props = {
  view: View
  focus?: GraphNode
  active: string
  evidence?: View['rows']
  profile?: NexusProfile
  member?: MemberProfile
  touring: boolean
  onSelect: (id: string) => void
  onInteract: () => void
  onTour: () => void
  onNextProfile: () => void
  wide: boolean
  onToggleWide: () => void
  canShowRelated: boolean
  showRelated: boolean
  onToggleRelated: () => void
}

const clamp = (n: number, min: number, max: number) => Math.max(min, Math.min(max, n))
const nodeName = (node: GraphNode) => node.kind === 'asset' && node.detail ? node.detail + ', ' + node.label : node.label

function activate(event: KeyboardEvent<SVGGElement>, callback: () => void) {
  if (event.key !== 'Enter' && event.key !== ' ') return
  event.preventDefault()
  callback()
}

export function NexusMap({ view, focus, active, evidence, profile, member, touring, onSelect, onInteract, onTour, onNextProfile,
  wide, onToggleWide, canShowRelated, showRelated, onToggleRelated }: Props) {
  const stage = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState({ width: 700, height: 500 })
  const [camera, setCamera] = useState(DEFAULT_CAMERA)
  const [hovered, setHovered] = useState('')
  const [dragging, setDragging] = useState(false)
  const [autoOrbit, setAutoOrbit] = useState(false)
  const pointer = useRef<{ id: number; x: number; y: number } | null>(null)
  const moved = useRef(false)

  useEffect(() => {
    const element = stage.current
    if (!element) return
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect
      if (width > 0 && height > 0) setSize({ width, height })
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    const drifting = touring && !window.matchMedia('(prefers-reduced-motion: reduce)').matches
    if (!autoOrbit && !drifting) return
    let previous = 0
    let frame = 0
    const turn = (time: number) => {
      if (!previous) previous = time
      if (time - previous >= 32) {
        const delta = Math.min(time - previous, 50)
        const rise = drifting ? .07 * (Math.sin(time / 1900) - Math.sin((time - delta) / 1900)) : 0
        setCamera(camera => ({
          ...camera,
          yaw: (camera.yaw + delta * (drifting ? .000075 : .00017)) % (2 * Math.PI),
          pitch: clamp(camera.pitch + rise, -1.53, 1.53),
        }))
        previous = time
      }
      frame = requestAnimationFrame(turn)
    }
    frame = requestAnimationFrame(turn)
    return () => cancelAnimationFrame(frame)
  }, [autoOrbit, touring])

  const { width, height } = size
  const dense = view.edges.size > 130
  const points = useMemo(() => layoutScene(view, focus), [view, focus])
  const filaments = useMemo(() => [...view.edges.values()].map(edge => ({
    edge,
    strands: dense ? [[points.get(edge.from.id)!, points.get(edge.to.id)!]]
      : connectionFilaments(points.get(edge.from.id)!, points.get(edge.to.id)!, edge.id, focus && view.edges.size <= 30 && edge.rows.length ? 6 : 1),
  })), [view, points, focus, dense])
  const { nodes, lines } = useMemo(() => {
    const project = makeProjection(camera, width, height)
    const toCoordinate = ({ x, y }: ReturnType<typeof project>) => `${x.toFixed(1)} ${y.toFixed(1)}`
    const pathFor = (strand: ReturnType<typeof project>[]) => 'M ' + strand.map(toCoordinate).join(' L ')
    const projected = new Map([...points].map(([id, point]) => [id, project(point)]))
    const nodes = view.nodes.map(node => ({ node, position: projected.get(node.id)! }))
      .sort((a, b) => a.position.depth - b.position.depth)
    const lines = filaments.map(({ edge, strands }) => {
      const a = projected.get(edge.from.id)!
      const b = projected.get(edge.to.id)!
      const projectedStrands = strands.map(strand => strand.map(project))
      const ribs = []
      const facets = []
      const marks = []
      for (let i = 3; strands.length > 1 && i < strands[0].length - 2; i += 2) {
        const strand = i % 4 === 1 ? 1 : 2
        ribs.push(pathFor([projectedStrands[strand][i], projectedStrands[0][i + 1], projectedStrands[strand + 2][i + 2]]))
        marks.push(`M ${toCoordinate(projectedStrands[strand + 1][i])} h .01`)
        if (i % 4 === 1) facets.push(pathFor([
          projectedStrands[0][i - 2], projectedStrands[strand][i], projectedStrands[0][i + 2],
        ]) + ' Z')
      }
      return {
        edge,
        path: pathFor(projectedStrands[0]),
        fibers: projectedStrands.slice(1).map(pathFor).join(' '),
        ribs: ribs.join(' '),
        facets: facets.join(' '),
        marks: marks.join(' '),
        opacity: clamp(.6 + (a.depth + b.depth) / 1400, .31, .95),
      }
    })
    return { nodes, lines }
  }, [camera, width, height, points, view, filaments])
  const selectedEdge = view.edges.get(active)
  const litNodes = useMemo(() => {
    const highlighted = new Set(evidence?.flatMap(row => [row.member.id, row.filing.id, row.asset.id]))
    if (selectedEdge) {
      highlighted.add(selectedEdge.from.id)
      highlighted.add(selectedEdge.to.id)
    }
    return highlighted
  }, [evidence, selectedEdge])
  const labelNode = nodes.find(({ node }) => node.id === hovered)
  const profileNode = !dragging && profile ? nodes.find(({ node }) => node.id === active) : undefined
  const profileWidth = Math.min(218, width * .47)
  const anchor = profileNode?.position
  const profileLeft = anchor ? clamp(anchor.x + (anchor.x < width / 2 ? 24 : -profileWidth - 24), 9, width - profileWidth - 9) : 0
  const profileTop = anchor ? clamp(anchor.y - 58, 10, height - 129) : 0
  const anchorVisible = anchor && anchor.x > 0 && anchor.x < width && anchor.y > 0 && anchor.y < height

  function orbit(deltaX: number, deltaY: number) {
    setCamera(previous => ({
      ...previous,
      yaw: (previous.yaw + deltaX) % (2 * Math.PI),
      pitch: clamp(previous.pitch + deltaY, -1.53, 1.53),
    }))
  }

  function startDrag(event: PointerEvent<SVGSVGElement>) {
    if (!event.isPrimary || event.button !== 0) return
    setAutoOrbit(false)
    onInteract()
    pointer.current = { id: event.pointerId, x: event.clientX, y: event.clientY }
    moved.current = false
  }

  function moveDrag(event: PointerEvent<SVGSVGElement>) {
    const start = pointer.current
    if (!start || start.id !== event.pointerId) return
    const dx = event.clientX - start.x
    const dy = event.clientY - start.y
    if (!moved.current && Math.hypot(dx, dy) < 5) return
    if (!moved.current) {
      event.currentTarget.setPointerCapture(event.pointerId)
      moved.current = true
      setDragging(true)
      setHovered('')
    }
    pointer.current = { id: start.id, x: event.clientX, y: event.clientY }
    orbit(dx * .009, dy * .009)
  }

  function endDrag(event: PointerEvent<SVGSVGElement>) {
    if (pointer.current?.id !== event.pointerId) return
    pointer.current = null
    setDragging(false)
  }

  function zoomBy(factor: number) {
    onInteract()
    setCamera(previous => ({ ...previous, zoom: clamp(previous.zoom * factor, .65, 1.85) }))
  }

  function handleKey(event: KeyboardEvent<SVGSVGElement>) {
    const direction = { ArrowLeft: [-.14, 0], ArrowRight: [.14, 0], ArrowUp: [0, -.14], ArrowDown: [0, .14] }[event.key]
    if (!direction) return
    event.preventDefault()
    setAutoOrbit(false)
    onInteract()
    orbit(direction[0], direction[1])
  }

  function selectWithPointer(id: string, clickCount: number) {
    if (clickCount === 0 || !moved.current) {
      setAutoOrbit(false)
      onSelect(id)
    }
  }

  return <div className="nexus-map" aria-label="3D disclosure map">
    <div className="nexus-map-bar">
      <div className="nexus-legend" aria-label="Map legend">
        <span data-kind="member">Members</span>
        {focus && <span data-kind="filing">House filings</span>}
        <span data-kind="asset">Assets</span>
        {focus && <><span data-kind="group">Groups and roles</span>
          <span data-kind="official">Officials</span></>}
      </div>
      <div className="nexus-camera">
        <button type="button" aria-label="Zoom out" disabled={camera.zoom <= .65} onClick={() => zoomBy(1 / 1.2)}>−</button>
        <button type="button" aria-label="Zoom in" disabled={camera.zoom >= 1.85} onClick={() => zoomBy(1.2)}>+</button>
        <button type="button" aria-label="Auto orbit" aria-pressed={autoOrbit} onClick={() => { onInteract(); setAutoOrbit(value => !value) }}>
          {autoOrbit ? 'Pause orbit' : 'Auto orbit'}
        </button>
        <button type="button" onClick={() => { onInteract(); setAutoOrbit(false); setCamera(DEFAULT_CAMERA) }}>Reset view</button>
        <button type="button" className="nexus-wide-toggle" aria-pressed={wide} onClick={onToggleWide}>
          {wide ? 'Show side panel' : 'Expand map'}
        </button>
      </div>
    </div>
    <div className="nexus-profile-controls" aria-label="Profile controls">
      {canShowRelated && <button className="nexus-expand-links" type="button" aria-pressed={showRelated}
        onClick={() => { setAutoOrbit(false); onInteract(); onToggleRelated() }}>
        {showRelated ? 'Hide related connections' : focus?.kind === 'member' ? 'Show assets on map' : 'Show reporting members on map'}
      </button>}
      <button type="button" disabled={!nodes.length} onClick={() => { setAutoOrbit(false); onNextProfile() }}>Random profile <span aria-hidden="true">↗</span></button>
      <button type="button" disabled={!nodes.length} aria-label="Profile tour" aria-pressed={touring} onClick={() => { setAutoOrbit(false); onTour() }}>
        {touring ? 'Pause profile tour' : 'Profile tour'}
      </button>
      {wide && selectedEdge && <a className="nexus-map-evidence-link" href="#nexus-evidence" onClick={event => {
        event.preventDefault()
        document.getElementById('nexus-evidence-title')?.focus()
      }}>View selected connection evidence ↓</a>}
    </div>
    <div className="nexus-stage" ref={stage}>
      {nodes.length === 0 && <p className="nexus-map-empty">No searchable filings to map for this index year.</p>}
      <svg id="nexus-graph" className={dragging ? 'nexus-scene dragging' : 'nexus-scene'} role="group"
        aria-label="3D relationship graph" aria-describedby="nexus-orbit-hint" tabIndex={0}
        viewBox={`0 0 ${width} ${height}`} onKeyDown={handleKey}
        onPointerDown={startDrag} onPointerMove={moveDrag} onPointerUp={endDrag}
        onPointerCancel={endDrag} onLostPointerCapture={endDrag}
        onPointerLeave={event => { if (!moved.current) endDrag(event) }}>
        {lines.map(({ edge, path, fibers, ribs, facets, marks, opacity }) => {
          return <g key={edge.id} className="nexus-edge" role="button" tabIndex={dense ? -1 : 0}
            data-route={edge.sources.length ? 'context' : focus ? edge.from.kind : 'reported'}
            aria-label={focus ? `Connection: ${nodeName(edge.from)} to ${nodeName(edge.to)}` : `${edge.from.label} reported ${nodeName(edge.to)}`} aria-pressed={active === edge.id}
            data-dimmed={Boolean(selectedEdge) && active !== edge.id}
            onClick={event => selectWithPointer(edge.id, event.detail)} onKeyDown={event => activate(event, () => selectWithPointer(edge.id, 0))}>
            {fibers && <>
              <path className="nexus-edge-facets" d={facets} aria-hidden="true" />
              <path className="nexus-edge-ribs" d={ribs} aria-hidden="true" />
              <path className="nexus-edge-marks" d={marks} aria-hidden="true" />
              <path className="nexus-edge-fibers" d={fibers} aria-hidden="true" style={{ opacity: opacity * .54 }} />
              <path className="nexus-edge-aura" d={path} aria-hidden="true" />
            </>}
            <path className="nexus-edge-line" d={path} style={{ opacity: active === edge.id ? 1 : opacity * (focus ? 1 : .72) }} />
            <path className="nexus-edge-hit" d={path} aria-hidden="true" />
            {active === edge.id && !dragging &&
              <path key={active} className="nexus-edge-trace" pathLength={1} d={path} aria-hidden="true" />}
          </g>
        })}
        {nodes.map(({ node, position }) => {
          const radius = (node.id === focus?.id ? 7.4 : !focus && node.kind === 'asset' ? 6 : 3.7) * position.perspective
          const shortLabel = node.kind === 'asset' ? node.detail || node.label : node.label
          const showLabel = !dragging && (
            (!focus && node.kind === 'asset') || (Boolean(focus) && view.nodes.length <= 12)
            || Boolean(selectedEdge && (selectedEdge.from === node || selectedEdge.to === node))
          )
          const down = position.y < 22
          return <g key={node.id} className="nexus-point" data-kind={node.kind} role="button" tabIndex={0}
            transform={`translate(${position.x} ${position.y})`}
            aria-label={`Explore ${nodeKinds[node.kind].toLowerCase()}: ${nodeName(node)}`} aria-pressed={active === node.id}
            data-dimmed={Boolean(selectedEdge) && !litNodes.has(node.id)}
            onClick={event => selectWithPointer(node.id, event.detail)} onKeyDown={event => activate(event, () => selectWithPointer(node.id, 0))}
            onPointerEnter={() => { if (!pointer.current) setHovered(node.id) }} onPointerLeave={() => setHovered('')}
            onFocus={() => setHovered(node.id)} onBlur={() => setHovered('')}>
            <circle className="nexus-point-hit" r={dense ? 9 : 13} />
            <circle className="nexus-point-bloom" r={radius + 7} />
            <circle className="nexus-point-halo" r={radius + 4} />
            {active === node.id && <path className="nexus-point-reticle" d="M-13 -7v-6h6m14 0h6v6m0 14v6h-6m-14 0h-6v-6" /> }
            {node.kind === 'member' && <circle className="nexus-point-shape" r={radius} />}
            {node.kind === 'filing' && <rect className="nexus-point-shape" x={-radius * .72} y={-radius * .72}
              width={radius * 1.44} height={radius * 1.44} />}
            {node.kind === 'group' && <rect className="nexus-point-shape" width={radius * 1.42}
              height={radius * 1.42} x={-radius * .71} y={-radius * .71} transform="rotate(45)" />}
            {node.kind === 'official' && <path className="nexus-point-shape"
              d={`M ${-radius} 0 H ${radius} M 0 ${-radius} V ${radius}`} />}
            {node.kind === 'asset' && <path className="nexus-point-shape"
              d={`M 0 ${-radius} L ${radius * .9} ${radius * .7} L ${-radius * .9} ${radius * .7} Z`} />}
            {showLabel && node.id !== profileNode?.node.id && node.id !== hovered && <text className="nexus-point-label" y={down ? radius + 14 : -radius - 8}>
              {shortLabel.length > 26 ? shortLabel.slice(0, 24) + '…' : shortLabel}
            </text>}
          </g>
        })}
        {anchorVisible && <path className="nexus-profile-leader" aria-hidden="true"
          d={`M ${anchor.x} ${anchor.y} L ${anchor.x < width / 2 ? profileLeft : profileLeft + profileWidth} ${profileTop + 39}`} />}
      </svg>
      {anchorVisible && profile && profileNode && <div className="nexus-floating-profile" key={profileNode.node.id}
        aria-hidden="true" style={{ left: profileLeft, top: profileTop, width: profileWidth }}>
        {member ? <div className="nexus-floating-identity">
          <img src={member.portrait} alt="" width="29" height="37" />
          <span><strong>{member.name}</strong><small>{member.party} · {member.district}</small></span>
        </div> : <>
          <small>{profile.kind}</small>
          <strong>{profileNode.node.label}</strong>
          <p>{profile.summary}</p>
        </>}
        <div>{profile.stats.map(stat => <span key={stat.label}><b>{stat.value}</b> {stat.value === 1 ? stat.label.slice(0, -1) : stat.label}</span>)}</div>
      </div>}
      {labelNode && labelNode.node.id !== profileNode?.node.id && !dragging && <div className="nexus-tooltip" aria-hidden="true">
        <strong>{labelNode.node.label}</strong>
        {labelNode.node.detail && <span>{labelNode.node.detail}</span>}
      </div>}
    </div>
    <div className="nexus-map-foot">
      <p className="nexus-orbit-hint" id="nexus-orbit-hint">Select a node to explore. Select a line for its sources. Drag or use arrow keys to orbit.</p>
      <span>{nodes.length} nodes / {view.edges.size} links</span>
    </div>
  </div>
}
