export function savedAnswerLink(id = '', query = '', offset = 0) {
  const params=new URLSearchParams()
  if (id) params.set('answer',id)
  if (query.trim()) params.set('q',query.trim().slice(0,200))
  if (offset>0) params.set('offset',String(Math.min(1_000_000,Math.floor(offset))))
  return '#argus-saved' + (params.size ? `?${params}` : '')
}
export function savedAnswerId(value:string) {
  return /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(value) ? value.toLowerCase() : null
}
export function savedOffset(value:string|null) {
  const number=Number(value)
  return Number.isFinite(number) ? Math.min(1_000_000,Math.max(0,Math.floor(number))) : 0
}
export const savedQuestionKey=(value:string)=>value.trim().toLowerCase()
