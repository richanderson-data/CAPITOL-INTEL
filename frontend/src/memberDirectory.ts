import profiles from './memberProfiles.json'
import roster from './memberRoster.json'

export type Reference = { label: string; detail: string; source: string }
type Payment = Reference & { amount: number; date: string }
type LobbyReport = Payment & { contributor: string }
type CampaignPayment = Payment & { committee: string }

export type MemberProfile = {
  name: string
  bioguide: string
  party: 'Democrat' | 'Republican' | 'Independent' | 'Other'
  roster_date?: string
  district: string
  portrait: string
  portrait_source: string
  profile_source: string
  fec_source: string
  committees: Reference[]
  groups: Reference[]
  officials: Reference[]
  campaign_groups: CampaignPayment[]
  lobby_reports: LobbyReport[]
  lobby_checked: boolean
}

export const memberDirectory: Record<string, MemberProfile> = { ...roster, ...profiles } as Record<string, MemberProfile>

export function matchesMemberName(reported: string, official: string) {
  const aliases: Record<string, string> = { mike: 'michael', rick: 'richard', brad: 'bradley', buddy: 'earl', bob: 'robert' }
  const parts = (name: string) => name.toLowerCase().replace(/^hon\.\s+/, '')
    .match(/[a-z]+/g)?.filter(part => !['jr', 'sr', 'ii', 'iii', 'iv'].includes(part)) ?? []
  const a = parts(reported)
  const b = parts(official)
  if (a.length < 2 || b.length < 2) return false
  return (aliases[a[0]] ?? a[0]) === (aliases[b[0]] ?? b[0]) && a.at(-1) === b.at(-1)
}
