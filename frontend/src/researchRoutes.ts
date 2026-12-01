const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i
export function researchRouteIssue(view:string, params:URLSearchParams): {message:string;href:string;label:string}|null {
  const invalid=(key:string,pattern:RegExp)=>params.has(key) && !pattern.test(params.get(key) ?? '')
  if(view==='lab' && invalid('run',uuid))return {message:'This saved-study link is invalid. No other study has been substituted.',href:'#lab',label:'Open Research Laboratory →'}
  if(view!=='thread')return null
  if(invalid('event',/^house:[A-Za-z0-9:_-]+$/) || (params.has('asof') && (!/^\d{4}-\d{2}-\d{2}$/.test(params.get('asof')??'') || Number.isNaN(Date.parse(params.get('asof')!)))))return {message:'This event research link is invalid.',href:'#transactions?records=events',label:'Open reconciled events →'}
  if(['case','note','prior'].some(key=>invalid(key,uuid)))return {message:'This investigation link is invalid. Choose a saved case or start from an existing source.',href:'#thread',label:'Open saved investigations →'}
  if(invalid('group',/^(?:C[0-9]{8}|lda-[a-f0-9]{16})$/) ||
    (params.has('year') && (!/^\d{4}$/.test(params.get('year') ?? '') || Number(params.get('year'))<2000 || Number(params.get('year'))>2100)))
    return {message:'The organization or year in this research link is invalid. Its requested filters have not been dropped.',href:'#thread',label:'Open saved investigations →'}
  if(params.has('filing') || params.has('row')) {
    const row=Number(params.get('row'))
    if(!/^\d{1,16}$/.test(params.get('filing') ?? '') || !/^\d+$/.test(params.get('row') ?? '') || !Number.isSafeInteger(row) || row<1)
      return {message:'This filing-row research link is incomplete or invalid. Open the trade and start the investigation from its source.',href:'#transactions',label:'Open disclosed transactions →'}
  }
  return null
}
