export const houseAssetCodes = 'https://fd.house.gov/reference/asset-type-codes.aspx'

export const assetClasses = [
  { id: 'stocks', label: 'Stocks' },
  { id: 'fixed-income', label: 'Fixed income' },
  { id: 'funds', label: 'Funds & ETFs' },
  { id: 'crypto', label: 'Crypto' },
  { id: 'private', label: 'Private investments' },
  { id: 'other', label: 'Other' },
] as const

export type AssetClass = typeof assetClasses[number]['id']

type AssetRecord = {
  asset_name: string
  asset_type_code: string
  filing_id?: string
  row_number?: number
}

type AssetAnnotation = {
  name: string
  reportedCode: string
  assetClass: AssetClass
  subtype: string
  source?: string
}

const byHouseCode: Readonly<Partial<Record<string, AssetClass>>> = {
  ST: 'stocks',
  AB: 'fixed-income',
  CS: 'fixed-income',
  ET: 'fixed-income',
  GS: 'fixed-income',
  EF: 'funds',
  MF: 'funds',
  CT: 'crypto',
  HE: 'private',
  HN: 'private',
  PS: 'private',
}

// A row-specific annotation keeps the disclosed name and code intact and avoids
// attaching subtype or identity claims to another asset with a similar name.
const annotations: Readonly<Partial<Record<string, AssetAnnotation>>> = {
  '20030622:1': {
    name: 'Ski Mask Dog',
    reportedCode: 'CT',
    assetClass: 'crypto',
    subtype: 'Meme token',
    source: 'https://bitmart.zendesk.com/hc/en-us/articles/31598527451291-Ski-Mask-Dog-SKI',
  },
  '20030579:1': {
    name: 'OUNZ Van Eck Gold Trust ETF',
    reportedCode: 'OT',
    assetClass: 'funds',
    subtype: 'Gold ETF',
    source: 'https://www.vaneck.com/us/en/investments/merk-gold-etf-ounz-fact-sheet.pdf/',
  },
  '20030630:2': {
    name: 'Matthews International Mutual Fund',
    reportedCode: 'OT',
    assetClass: 'funds',
    subtype: 'Mutual fund',
  },
  '20030611:1': {
    name: 'FIMM MONEY MARKET PORT FUND INSTL CL M/M',
    reportedCode: 'OT',
    assetClass: 'funds',
    subtype: 'Money market fund',
    source: 'https://fundresearch.fidelity.com/mutual-funds/view-all/31607A109',
  },
  '20030611:2': {
    name: 'JPMORGAN U.S. GOVERNMENT MONEY MARKET FD CAPITAL CL M/M (Symbol: OGVXX) TDL: 006682076|4|N|4812C',
    reportedCode: 'OT',
    assetClass: 'funds',
    subtype: 'Money market fund',
    source: 'https://am.jpmorgan.com/us/en/asset-management/liq/products/jpmorgan-u-s-government-money-market-fund-capital-4812c0670',
  },
}

export function classifyAsset(row: AssetRecord) {
  const candidate = annotations[`${row.filing_id}:${row.row_number}`]
  const annotation = candidate?.name === row.asset_name && candidate.reportedCode === row.asset_type_code ? candidate : undefined
  const id = annotation?.assetClass ?? byHouseCode[row.asset_type_code] ?? 'other'
  const label = assetClasses.find(option => option.id === id)!.label
  return { id, label, annotation }
}
