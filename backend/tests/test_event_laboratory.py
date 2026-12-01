from copy import deepcopy
from datetime import date
from types import SimpleNamespace
import pytest
from app import event_laboratory as lab
from app.hf_disclosures import as_of_day
from test_laboratory import history


def event(identifier,year=2022,**changes):
    return dict(event_id=identifier,version=1,member_id='E000001',member_name='Example Member',state_district='NY01',
                action='purchase',asset_type_code='ST',ticker='AAA',trade_date=f'{year}-01-01',filing_date=f'{year}-02-01',
                available_at=as_of_day(f'{year}-02-01'),first_available_at=as_of_day(f'{year}-02-01'),superseded_at=None,
                amount_min_usd=1001,amount_max_usd=15000,owner='not_indicated',filing_id='20000001',source_row_index=0,
                source_url='https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/2022/20000001.pdf',source_sha256='a'*64)|changes


def catalog(events):
    return {'events':events,'coverage':{'start_year':2021,'end_year':2025},'provenance':{'revision':'a'*40,'snapshot_sha256':'b'*64}}


def test_formation_year_is_excluded_and_sampling_never_uses_future_arrival_counts():
    settings=SimpleNamespace(start=2021,end=2023,max_symbols=3,max_events=20)
    early=event('early');base=catalog([event('formation',2021),early,*[event(f'next-{i}',2023) for i in range(8)]])
    selected,coverage=lab.select_events(base,settings)
    more=catalog(base['events']+[event('late',available_at=as_of_day('2022-12-01'),first_available_at=as_of_day('2022-12-01'))])
    updated,_=lab.select_events(more,settings)
    assert selected[0]['event_id']==updated[0]['event_id']=='early'
    assert 'formation' not in {e['event_id'] for e in selected} and coverage['universe_cutoff']=='2021-12-31'
    with pytest.raises(ValueError):lab.select_events(base,SimpleNamespace(start=2021,end=2021))


def test_entry_uses_historical_version_and_cost_risk_preserves_gross_numbers():
    original=event('target');corrected=event('target',version=2,amount_min_usd=50001,amount_max_usd=100000,
        available_at=as_of_day('2022-03-01'))
    original['superseded_at']=corrected['available_at']
    c=catalog([original,corrected]);prices=history(start=date(2022,1,1));spy=history('SPY',start=date(2022,1,1),growth=0)
    observed,omitted=lab.observations([original],c,{'AAA':prices},spy,20)
    assert not omitted and observed[0]['event_version']==1
    assert observed[0]['entry']=='2022-02-02' and observed[0]['rows']==[]
    assert observed[0]['source_row_index']==0
    assert observed[0]['features'][0]<9  # Corrected future amount is not projected backward.
    gross=observed[0]['return_pct'];risk=lab.cost_and_risk(observed,20)
    assert observed[0]['return_pct']==gross and observed[0]['net_return_pct']==gross-.2
    assert abs(observed[0]['net_excess_pct']-observed[0]['excess_pct'])<1e-9
    assert risk['event_standard_deviation'] is None
    missing=deepcopy(original);missing['amount_max_usd']=None
    assert not lab.eligible(missing)


def test_correction_before_entry_cannot_change_ticker_silently():
    original=event('target');corrected=event('target',version=2,ticker='BBB',available_at='2022-02-02T15:00:00+00:00')
    original['superseded_at']=corrected['available_at']
    observed,omitted=lab.observations([original],catalog([original,corrected]),{'AAA':history(start=date(2022,1,1))},history('SPY',start=date(2022,1,1)),20)
    assert observed==[] and omitted=={'Correction changed eligibility or ticker before entry':1}
