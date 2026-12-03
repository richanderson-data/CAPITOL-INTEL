export const houseAssetCodes = 'https://fd.house.gov/reference/asset-type-codes.aspx'

// Source: House Clerk asset-type definitions. Preserve the reported code;
// these labels do not infer an issuer, ticker, or independently verified asset.
export const houseAssetTypeNames: Readonly<Record<string,string>> = {
  '4K':'401K and Other Non-Federal Retirement Accounts',
  '5C':'529 College Savings Plan', '5F':'529 Portfolio', '5P':'529 Prepaid Tuition Plan',
  AB:'Asset-Backed Securities', BA:'Bank Accounts, Money Market Accounts and CDs',
  BK:'Brokerage Accounts', CO:'Collectibles', CS:'Corporate Securities (Bonds and Notes)',
  CT:'Cryptocurrency', DB:'Defined Benefit Pension', DO:'Debts Owed to the Filer',
  DS:'Delaware Statutory Trust', EF:'Exchange Traded Funds (ETF)', EQ:'Excepted/Qualified Blind Trust',
  ET:'Exchange Traded Notes', FA:'Farms', FE:'Foreign Exchange Position (Currency)',
  FN:'Fixed Annuity', FU:'Futures', GS:'Government Securities and Agency Debt',
  HE:'Hedge Funds & Private Equity Funds (EIF)', HN:'Hedge Funds & Private Equity Funds (non-EIF)',
  IC:'Investment Club', IH:'IRA (Held in Cash)', IP:'Intellectual Property & Royalties', IR:'IRA',
  MA:'Managed Accounts (e.g., SMA and UMA)', MF:'Mutual Funds', MO:'Mineral/Oil/Solar Energy Rights',
  OI:'Ownership Interest (Holding Investments)', OL:'Ownership Interest (Engaged in a Trade or Business)',
  OP:'Options', OT:'Other', PE:'Pensions', PM:'Precious Metals', PS:'Stock (Not Publicly Traded)',
  RE:'Real Estate Invest. Trust (REIT)', RF:'REIT (EIF)', RN:'REIT (non-EIF)', RP:'Real Property',
  RS:'Restricted Stock Units (RSUs)', SA:'Stock Appreciation Right', ST:'Stocks (including ADRs)',
  TR:'Trust', VA:'Variable Annuity', VI:'Variable Insurance', WU:'Whole/Universal Insurance',
}

export function assetTypeLabel(code: string | null | undefined) {
  if (!code?.trim()) return 'Classification not supplied'
  return `${Object.hasOwn(houseAssetTypeNames,code) ? houseAssetTypeNames[code] : 'Unrecognized classification'} (${code})`
}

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
