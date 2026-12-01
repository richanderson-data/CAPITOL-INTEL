export type NetworkPerson = { name: string; district: string; candidate_id?: string; source: string }
export type NetworkProfile = { name: string; district: string; bioguide: string; fec_source: string }
export type NetworkNode = { id: string; label: string; detail: string; kind: string }
export type NetworkSubject = { name: string; district: string; rankingId?: string; mapId?: string }

function nameKey(name: string) {
  // FEC names use LAST, FIRST; retain all given names and initials to avoid fuzzy joins.
  const [last, ...given] = name.split(',')
  const ordered = given.length ? `${given.join(' ')} ${last}` : name
  return ordered.toLowerCase().match(/[a-z]+/g)?.filter(word => !['hon', 'honorable', 'jr', 'sr', 'ii', 'iii', 'iv'].includes(word)).join(' ') ?? ''
}

export function rankingForProfile(profile: NetworkProfile, people: Record<string, NetworkPerson>) {
  const candidate = /\/candidate\/(H[A-Z0-9]{8})(?:\/|\?|$)/.exec(profile.fec_source)?.[1]
  const matches = Object.entries(people).filter(([, person]) => candidate
    ? person.candidate_id === candidate
    : Boolean(nameKey(profile.name)) && person.district === profile.district && nameKey(person.name) === nameKey(profile.name))
  return matches.length === 1 ? matches[0][0] : undefined
}

export function subjectFromMap(node: NetworkNode, profiles: NetworkProfile[], people: Record<string, NetworkPerson>): NetworkSubject {
  const profilesForNode = profiles.filter(profile => node.id === `member:${profile.bioguide}`)
  const profile = profilesForNode.length === 1 ? profilesForNode[0] : undefined
  return { name: node.label, district: node.detail, mapId: node.id,
    rankingId: profile ? rankingForProfile(profile, people) : undefined }
}

export function subjectFromRanking(id: string, person: NetworkPerson, profiles: NetworkProfile[], nodes: NetworkNode[]): NetworkSubject {
  const profileMatches = profiles.filter(profile => rankingForProfile(profile, { [id]: person }) === id)
  const matches = nodes.filter(node => node.kind === 'member' && profileMatches.some(profile => node.id === `member:${profile.bioguide}`))
  return { name: person.name, district: person.district, rankingId: id, mapId: matches.length === 1 ? matches[0].id : undefined }
}
