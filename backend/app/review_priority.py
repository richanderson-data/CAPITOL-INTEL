"""Versioned, deterministic research-priority flags; never a misconduct probability."""
from bisect import bisect_left
from collections import defaultdict
from datetime import date,timedelta
from statistics import median
import re

from fastapi import APIRouter,HTTPException,Request

router=APIRouter(prefix='/api/review-priority',tags=['Suspicious Factor'])
VERSION='trade-review-v1'
METHOD={
    'version':VERSION,'label':'Suspicious Factor',
    'meaning':'Unvalidated research-priority heuristic, not a probability or finding of corruption or insider trading.',
    'rules':['Long filing interval: 20 points above 60 calendar days, plus one point per additional day, capped at 70.',
             'Opposite-direction trade: 20 points for an earlier opposite-direction disclosure within 30 days for the same named security and stated owner.',
             'Range outlier: 10 points when the current disclosed minimum exceeds four times the median prior range ceiling; requires five earlier trade dates in 90 days.'],
    'limits':'Imported House records only. No price reaction, nonpublic-information, intent, or complete-position evidence is evaluated. Party, donations and affiliations do not affect this score. Zero flags do not establish that conduct was proper.',
    'timing_note':'The 60-day interval is a research threshold, not a legal deadline or violation determination. Index dates, amendments, exceptions and original documents require review.',
    'guidance_url':'https://ethics.house.gov/financial-disclosure/',
}


def day(value):
    try:
        return date.fromisoformat(value) if isinstance(value,str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}',value) else None
    except ValueError:
        return None


def key(row):
    return f"{row['filing_id']}:{row['row_number']}"


def reference(row):
    if row.get('_event_id'):
        return {'filing_id':row['filing_id'],'row':None,'event_id':row['_event_id'],'event_version':row['_event_version'],'source_row_index':row['_source_row_index'],
                'url':row['source_url'],'sha256':row['source_sha256'],'trade_date':row['trade_date'],'asset_name':row['asset_name'],'action':row['action']}
    return {'filing_id':row['filing_id'],'row':row['row_number'],'url':row['source_url'],'sha256':row['source_sha256'],
            'trade_date':row['trade_date'],'asset_name':row['asset_name'],'action':row['action']}


def member(row):
    if row.get('_member_id'):return row['_member_id'],''
    return re.sub(r'^hon\.\s*','',' '.join(row['member_name'].casefold().split())),row['state_district']


def owner(row):
    value=(row.get('owner_code') or '').upper()
    return value if value in {'SP','JT','DC','SELF'} else None


def build_index(rows,entries,*,delay_threshold=60,reverse_window=30,range_window=90,range_multiple=4,weights=(70,20,10)):
    """Alternative settings support sensitivity analysis; production defaults stay versioned above."""
    delay_cap,reverse_points,range_points=weights
    filed={entry['filing_id']:day(entry.get('filed')) for entry in entries}
    amended={row['filing_id'] for row in rows if re.search(r'Filing status:\s*Amended',row.get('comments') or '',re.I)}
    eligible=[]; results={}; by_owner=defaultdict(list); by_security=defaultdict(list)
    for row in rows:
        trade=day(row.get('trade_date')); filing=filed.get(row['filing_id'])
        reason=('Amended filing: original disclosure timing and duplicate lineage must be verified first.' if row['filing_id'] in amended else
                'Missing or invalid trade/filing date.' if not trade or not filing else
                'Filing index date precedes the trade date; verify the original source.' if filing<trade else None)
        if reason:
            results[key(row)]={'score':None,'status':'unscored','reason':reason,'checks':[],'reference':reference(row)}
            continue
        item=(trade,filing,row)
        eligible.append(item)
        if owner(row) and row['action'] in {'Purchase','Sale'}:
            base=(*member(row),owner(row),row['asset_type_code'])
            by_owner[base].append(item)
            by_security[(*base,(row.get('ticker') or '').upper(),' '.join(row['asset_name'].casefold().split()))].append(item)
    # Identical economic observations can be repeated across reports. Retain every original row,
    # but count only one representative per observation in comparison baselines.
    for grouping in (by_owner,by_security):
        for group,items in grouping.items():
            unique={}
            for item in sorted(items,key=lambda i:(i[1],i[2]['filing_id'],i[2]['row_number'])):
                row=item[2]
                observation=(item[0],row['action'],' '.join(row['asset_name'].casefold().split()),row.get('ticker'),row['amount_min_usd'],row['amount_max_usd'])
                unique.setdefault(observation,item)
            grouping[group]=sorted(unique.values(),key=lambda i:i[0])
    def earlier(group,trade,filing,window):
        return [item for item in group[bisect_left(group,trade-timedelta(days=window),key=lambda i:i[0]):bisect_left(group,trade,key=lambda i:i[0])] if item[1]<=filing]
    for trade,filing,row in eligible:
        lag=(filing-trade).days
        points=min(delay_cap,20+lag-delay_threshold-1) if lag>delay_threshold else 0
        checks=[{'label':'Long filing interval','points':points,'maximum':delay_cap,'available':True,
                 'detail':f'{lag} calendar days from reported trade to the House index filing date ({filing.isoformat()}). Research threshold: more than {delay_threshold} days; not a legal determination.',
                 'references':[reference(row)]}]
        comparable=bool(owner(row) and row['action'] in {'Purchase','Sale'})
        base=(*member(row),owner(row),row['asset_type_code'])
        security=(*base,(row.get('ticker') or '').upper(),' '.join(row['asset_name'].casefold().split()))
        prior=earlier(by_security.get(security,[]),trade,filing,reverse_window) if comparable else []
        reverse=next((item[2] for item in reversed(prior) if item[2]['action']!=row['action']),None)
        checks.append({'label':'Opposite-direction trade','points':reverse_points if reverse else 0,'maximum':reverse_points,'available':comparable,
                       'detail':(f"An earlier {reverse['action'].lower()} was reported on {reverse['trade_date']} for the same named security and stated owner. This does not establish a closed position or profit." if reverse else
                                 f'No opposite-direction row observed in the preceding {reverse_window} days for the same named security and stated owner.' if comparable else 'A stated owner and a purchase/sale are required; no pattern points assigned.'),
                       'references':[reference(row),*([reference(reverse)] if reverse else [])]})
        prior=earlier(by_owner.get(base,[]),trade,filing,range_window) if comparable else []
        # Compare against prior daily medians so a large batch of one-day rows cannot dominate.
        daily=defaultdict(list)
        for _,_,other in prior:
            if other['amount_max_usd'] is not None and other['amount_min_usd'] is not None and other['amount_max_usd']>=other['amount_min_usd']>0:daily[other['trade_date']].append(other)
        baseline=median(median(r['amount_max_usd'] for r in values) for values in daily.values()) if len(daily)>=5 else None
        large=baseline is not None and row['amount_max_usd'] is not None and row['amount_min_usd'] is not None and row['amount_max_usd']>=row['amount_min_usd']>range_multiple*baseline
        refs=[reference(r) for values in daily.values() for r in values] if large else []
        checks.append({'label':'Disclosed-range outlier','points':range_points if large else 0,'maximum':range_points,'available':baseline is not None and row['amount_min_usd'] is not None and row['amount_max_usd'] is not None,
                       'detail':(f"Current disclosed minimum ${row['amount_min_usd']:,}; prior daily-median range-ceiling baseline ${baseline:,.0f} across {len(daily)} earlier trade dates ({range_window}-day window). {'Exceeds' if large else 'Does not exceed'} {range_multiple} times the baseline. These are reported ranges, not execution values." if baseline is not None and row['amount_min_usd'] is not None and row['amount_max_usd'] is not None else
                                 'At least five earlier trade dates for the same reporting name, district, stated owner and asset class are required. No size points assigned.'),
                       'references':[reference(row),*refs]})
        score=sum(check['points'] for check in checks)
        results[key(row)]={'score':score,'status':'scored' if all(c['available'] for c in checks) else 'partial',
                           'reason':None,'checks':checks,'reference':reference(row),'filing_date':filing.isoformat(),
                           'checks_available':sum(c['available'] for c in checks),'checks_total':3}
    return results


@router.get('')
def scores(request:Request):
    return {'method':METHOD,'scores':{k:v['score'] for k,v in request.app.state.review_priorities.items()}}


@router.get('/{filing_id}/{row_number}')
def detail(filing_id:str,row_number:int,request:Request):
    result=request.app.state.review_priorities.get(f'{filing_id}:{row_number}')
    if result is None:raise HTTPException(404,'This imported transaction is unavailable.')
    return {**result,'method':METHOD}
