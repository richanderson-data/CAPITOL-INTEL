import { useEffect, useRef, useState } from 'react'
import { connectionKindKey, connectionKindLabel, pinDate, pinKinds, PIN_WIDTH, relationships, WALL_HEIGHT, WALL_WIDTH,
  type Board, type EvidenceStep, type Pin } from './threadModel'

export function ThreadWall({ board, active, activeConnection, trail, generated, rootLabel = 'Research question', onSelect, onConnection }: {
  board: Board; active: string; activeConnection: string; trail: EvidenceStep[]; generated: boolean; rootLabel?: string
  onSelect: (id: string) => void; onConnection: (id: string) => void
}) {
  const windowRef = useRef<HTMLDivElement>(null)
  const elements = useRef(new Map<string, HTMLElement>())
  const [scale, setScale] = useState(1)
  const pins = board.pins
  const width = Math.max(WALL_WIDTH, ...pins.map(pin => pin.x + PIN_WIDTH + 48))
  const height = Math.max(WALL_HEIGHT, ...pins.map(pin => pin.y + 215))
  const positions = new Map(pins.map(pin => [pin.id, { x: pin.x + PIN_WIDTH / 2, y: pin.y + 7 }]))
  const lineage = new Set(trail.map(step => step.connection.id))
  const selectedLink = board.connections.find(link => link.id === activeConnection)
  const traced = new Set(selectedLink ? [selectedLink.source, selectedLink.target] : trail.flatMap(step => [step.from, step.to]))
  const lineTypes = [...new Map(board.connections.flatMap(link => {
    const name = connectionKindLabel(link.type)
    return name ? [[name, connectionKindKey(link.type)] as const] : []
  }))]

  useEffect(() => {
    const viewport = windowRef.current
    if (!viewport) return
    const resize = new ResizeObserver(([entry]) => setScale(Math.min(1, Math.max(0.7, entry.contentRect.width / WALL_WIDTH))))
    resize.observe(viewport)
    return () => resize.disconnect()
  }, [])

  useEffect(() => {
    if (active) elements.current.get(active)?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }, [active, board.id])

  return <div className="thread-wall-frame">
    {lineTypes.length > 0 && <details className="thread-wall-legend">
      <summary>Relationship types</summary>
      <ul>{lineTypes.map(([name, key]) => <li key={name}><span aria-hidden="true" data-type={key} />{name}</li>)}</ul>
    </details>}
    <div className="thread-wall-viewport" ref={windowRef} aria-label="Evidence wall" tabIndex={0} data-tracing={traced.size > 0}>
    <div className="thread-wall-space" style={{ width: width * scale, height: height * scale }}>
      <div className="thread-wall" style={{ width, height, transform: `scale(${scale})` }}>
        <svg className="thread-strings" width={width} height={height} aria-label="Evidence connections">
          {board.connections.map(link => {
            const from = positions.get(link.source)
            const to = positions.get(link.target)
            if (!from || !to) return null
            const x = (from.x + to.x) / 2
            const y = (from.y + to.y) / 2
            const span = Math.abs(from.x - to.x)
            const slack = span > 1.3 * Math.abs(from.y - to.y) ? -Math.min(55, y - 8) : Math.min(42, 10 + span / 14)
            const gutter = Math.max(to.x, from.x) + PIN_WIDTH / 2 + 15
            const lane = generated && from.y > 200 && to.y > from.y
            const path = lane
              ? `M ${from.x} ${from.y} Q ${gutter} ${from.y - 28} ${gutter} ${from.y + 10} V ${to.y - 17} Q ${gutter} ${to.y - 12} ${to.x} ${to.y}`
              : `M ${from.x} ${from.y} Q ${x} ${y + slack} ${to.x} ${to.y}`
            const selected = link.id === activeConnection
            const kind = connectionKindLabel(link.type)
            return <g key={link.id} className="thread-string" data-active={selected} data-lineage={lineage.has(link.id)} data-kind={link.relationship}
              data-type={connectionKindKey(link.type)}>
              <path className="thread-string-shadow" d={path} />
              <path className="thread-string-line" d={path} />
              <path className="thread-string-hit" d={path} onClick={() => onConnection(link.id)}>
                <title>{[kind ?? relationships[link.relationship], link.note].filter(Boolean).join(' · ')}</title>
              </path>
            </g>
          })}
        </svg>
        {pins.map((pin, i) => <article key={pin.id} className="thread-pin" data-kind={pin.kind}
          data-active={pin.id === active} data-traced={traced.has(pin.id)} data-root={generated && i === 0}
          ref={node => { if (node) elements.current.set(pin.id, node); else elements.current.delete(pin.id) }}
          style={{ left: pin.x, top: pin.y, width: PIN_WIDTH, rotate: `${[0.8, -1.8, 1.25, -0.9][i % 4]}deg` }}>
          <span className="thread-tack" aria-hidden="true" />
          <button className="thread-pin-paper" type="button" aria-pressed={pin.id === active} onClick={() => onSelect(pin.id)}>
            {pin.kind === 'photo' && pin.image && <img src={pin.image} alt="" draggable={false} />}
            <span className="thread-pin-kind">{generated && i === 0 ? rootLabel : pinKinds[pin.kind]}</span>
            <strong>{pin.title}</strong>
            {pin.kind !== 'photo' && pin.body && <span className="thread-pin-excerpt">{pin.body}</span>}
            <small>{pin.date ? pinDate(pin.date) : pin.source}</small>
          </button>
        </article>)}
      </div>
    </div>
    </div>
  </div>
}

export function ThreadTimeline({ pins, selected, onSelect }: { pins: Pin[]; selected: string; onSelect: (id: string) => void }) {
  const sorted = pins.filter(pin => pin.date).sort((a, b) => (a.date ?? '').localeCompare(b.date ?? ''))
  return <section className="thread-timeline" aria-label="Evidence timeline">
    {!sorted.length && <p>No dated records are available for this timeline.</p>}
    <ol>{sorted.map(pin => <li key={pin.id}>
      {pin.date && <time dateTime={pin.date}>{pinDate(pin.date)}</time>}
      <button type="button" aria-pressed={pin.id === selected} onClick={() => onSelect(pin.id)}>
        <strong>{pin.title}</strong><small>{pinKinds[pin.kind]}{pin.filing ? ' · trade date' : ''}</small>
      </button>
    </li>)}</ol>
  </section>
}
