"""Conservative point-in-time event sampling, independent of future outcomes."""
from bisect import bisect_right
from collections import Counter,defaultdict
from datetime import datetime,timedelta
from math import isfinite,log1p
from statistics import mean,stdev
from zoneinfo import ZoneInfo

from . import market
from .hf_disclosures import as_of_day,event_versions_at,utc

NY=ZoneInfo('America/New_York')


def eligible(e):
    low,high=e['amount_min_usd'],e['amount_max_usd']
    return (e['action']=='purchase' and e['asset_type_code']=='ST' and market.SYMBOL.fullmatch(e['ticker'] or '')
            and e['trade_date'] is not None and e['trade_date']<=e['filing_date'] and e['member_id']
            and low is not None and high is not None and isfinite(low) and isfinite(high) and 0<=low<=high)


def select_events(catalog,settings):
    if catalog is None:raise ValueError('Install the pinned event snapshot before running this study.')
    if settings.start>=settings.end:raise ValueError('The first year forms the stock cohort; choose at least one later evaluation year.')
    if settings.start<catalog['coverage']['start_year'] or settings.end>catalog['coverage']['end_year']:
        raise ValueError('Choose years inside the installed five-year event snapshot.')
    cutoff=f'{settings.start}-12-31'
    formation=[e for e in event_versions_at(catalog['events'],as_of_day(cutoff)) if eligible(e)]
    counts=Counter(e['ticker'] for e in formation)
    symbols={s for s,_ in sorted(counts.items(),key=lambda i:(-i[1],i[0]))[:settings.max_symbols]}
    buckets=defaultdict(list);candidates=[]
    for e in catalog['events']:
        year=int(datetime.fromisoformat(e['first_available_at']).astimezone(NY).year)
        if e['version']==1 and settings.start<year<=settings.end and e['ticker'] in symbols and eligible(e):
            candidates.append(e)
    years=list(range(settings.start+1,settings.end+1));selected=[]
    # Fixed quotas are chosen without counting future arrivals within the year.
    for e in sorted(candidates,key=lambda e:(e['available_at'],e['event_id'])):
        buckets[datetime.fromisoformat(e['first_available_at']).astimezone(NY).year].append(e)
    for i,year in enumerate(years):
        quota=settings.max_events//len(years)+int(i<settings.max_events%len(years))
        selected.extend(buckets[year][:quota])
    return selected,{'eligible_rows':len(candidates),'distinct_filing_ticker_events':len(candidates),'sampled_events':len(selected),
                     'selected_symbols':sorted(symbols),'universe_cutoff':cutoff,'formation_events':len(formation),
                     'selection':'Stocks ranked by eligible event counts known at the first year end; evaluate only subsequent years. Fixed annual quotas take earliest eligible arrivals, with no future-outcome or full-year-count selection. This intentionally favors early-year disclosures.',
                     'dataset_revision':catalog['provenance']['revision'],'snapshot_sha256':catalog['provenance']['snapshot_sha256']}


def observations(events,catalog,history,benchmark,horizon):
    output=[];omitted=Counter();versions=defaultdict(list)
    for e in catalog['events']:versions[e['event_id']].append(e)
    benchmark={r['date']:r['close'] for r in benchmark['rows']}
    for anchor in events:
        packet=history.get(anchor['ticker'])
        if not packet:omitted['Unavailable market history']+=1;continue
        rows=packet['rows'];days=[r['date'] for r in rows]
        availability=datetime.fromisoformat(anchor['available_at']).astimezone(NY)
        entry=bisect_right(days,availability.date().isoformat());exit_index=entry+horizon
        if entry<21 or exit_index>=len(rows) or (datetime.fromisoformat(days[entry]).date()-availability.date()).days>7:
            omitted['Incomplete entry or holding window']+=1;continue
        decision=datetime.fromisoformat(days[entry]+'T16:00:00').replace(tzinfo=NY)
        active=event_versions_at(versions[anchor['event_id']],decision)
        if not active:omitted['No active version at entry decision']+=1;continue
        e=active[0]
        if not eligible(e) or e['ticker']!=anchor['ticker']:
            omitted['Correction changed eligibility or ticker before entry']+=1;continue
        first,last=rows[entry],rows[exit_index]
        if first['date'] not in benchmark or last['date'] not in benchmark:
            omitted['Missing matched benchmark']+=1;continue
        # Count all earlier knowable purchases, independent of whether their later prices exist.
        prior=[p for p in event_versions_at(catalog['events'],decision) if p['action']=='purchase'
               and decision-timedelta(days=90)<=datetime.fromisoformat(p['first_available_at'])<availability]
        stock=last['close']/first['close']-1;spy=benchmark[last['date']]/benchmark[first['date']]-1
        features=[log1p(e['amount_min_usd']),log1p(e['amount_max_usd']),
                  (datetime.fromisoformat(e['filing_date'])-datetime.fromisoformat(e['trade_date'])).days,
                  sum(p['member_id']==e['member_id'] for p in prior),sum(p['ticker']==e['ticker'] for p in prior),
                  rows[entry-1]['close']/rows[entry-21]['close']-1]
        output.append(dict(member=e['member_name'],member_id=e['member_id'],district=e['state_district'] or '',ticker=e['ticker'],
            filed=e['filing_date'],trade_date=e['trade_date'],entry=first['date'],exit=last['date'],return_pct=100*stock,
            benchmark_pct=100*spy,excess_pct=100*(stock-spy),target=int(stock>spy),features=features,filing_id=e['filing_id'],rows=[],
            source_url=e['source_url'],sha256=e['source_sha256'],event_id=e['event_id'],event_version=e['version'],owner=e['owner'],
            source_row_index=e['source_row_index'],decision_at=utc(decision),available_at=e['available_at'],
            dataset_revision=catalog['provenance']['revision']))
    return output,dict(omitted)


def cost_and_risk(observed,round_trip_bps):
    """Flat round-trip cost in percentage points for both equal-capital event legs."""
    import numpy as np
    cost=round_trip_bps/100
    for e in observed:
        e['net_return_pct']=e['return_pct']-cost
        e['net_benchmark_pct']=e['benchmark_pct']-cost
        e['net_excess_pct']=e['net_return_pct']-e['net_benchmark_pct']
    values=[e['net_return_pct'] for e in observed]
    return {'round_trip_bps':round_trip_bps,'mean_net_return':mean(values),'mean_net_benchmark':mean(e['net_benchmark_pct'] for e in observed),
            'mean_net_excess':mean(e['net_excess_pct'] for e in observed),'event_standard_deviation':stdev(values) if len(values)>1 else None,
            'event_5th_percentile':float(np.quantile(values,.05)),'worst_event':min(values),'loss_rate':sum(v<0 for v in values)/len(values),
            'meaning':'Distribution of overlapping equal-weight event returns, not portfolio volatility, drawdown or Sharpe. Flat assumed round-trip cost is charged equally to stock and benchmark, so excess return is unchanged; actual spreads, slippage, taxes and borrow constraints are not modeled.'}
