import { createContext, useContext, type ReactNode } from 'react'
import { safeSourceUrl, type InspectorTarget, type MemberIdentity, type OrganizationIdentity, type SourceDocument } from './inspectorModel'
export const InspectorContext = createContext<{ open: (target: InspectorTarget) => void }>({ open: () => {} })
export const useInspector = () => useContext(InspectorContext)
export function SourceLink({ source, children, className, label }: { source: SourceDocument; children?: ReactNode; className?: string; label?: string }) {
  const { open } = useInspector()
  if (!safeSourceUrl(source.url)) return <span>{children ?? source.title} (source unavailable)</span>
  return <button type="button" className={`inspect-link ${className ?? ''}`} aria-label={label} aria-haspopup="dialog" onClick={() => open({ type:'source', source })}>{children ?? source.title}</button>
}
export function MemberLink({ member, children }: { member: MemberIdentity; children?: ReactNode }) {
  const { open } = useInspector()
  return <button type="button" className="inspect-link" aria-haspopup="dialog" onClick={() => open({ type:'member', member })}>{children ?? member.name}</button>
}
export function OrganizationLink({ organization, children }: { organization: OrganizationIdentity; children?: ReactNode }) {
  const { open } = useInspector()
  return <button type="button" className="inspect-link" aria-haspopup="dialog" onClick={() => open({ type:'organization', organization })}>{children ?? organization.name}</button>
}
