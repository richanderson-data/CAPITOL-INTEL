from datetime import date,timedelta
from fastapi.testclient import TestClient
from app import main
from app.review_priority import build_index


def row(key,trade='2025-01-01',action='Purchase',owner='SP',lower=1000,upper=1000,**extra):
    return {'filing_id':str(key),'row_number':1,'member_name':'Hon. Alex Example','state_district':'AA01',
            'asset_name':'Example Corporation Common Stock','asset_type_code':'ST','ticker':'EXM','action':action,
            'trade_date':trade,'owner_code':owner,'amount_min_usd':lower,'amount_max_usd':upper,'comments':None,
            'source_url':f'https://example.gov/{key}.pdf','source_sha256':f'fingerprint-{key}',**extra}


def score(rows,filings):
    return build_index(rows,[{'filing_id':str(key),'filed':day} for key,day in filings.items()])


def test_long_interval_is_not_a_legal_verdict_and_has_explicit_boundaries():
    items=[row(i) for i in range(1,5)]
    days=[60,61,110,111]
    result=score(items,{i:(date(2025,1,1)+timedelta(days=lag)).isoformat() for i,lag in zip(range(1,5),days)})
    assert [result[f'{i}:1']['score'] for i in range(1,5)]==[0,20,69,70]
    assert 'not a legal determination' in result['2:1']['checks'][0]['detail']


def test_three_independent_flags_sum_to_100_with_exact_supporting_rows():
    prior=[row(i,f'2024-12-{i:02}',action='Sale') for i in range(1,6)]
    current=row(10,lower=8000,upper=10000)
    result=score([*prior,current],{**{i:f'2024-12-{i+1:02}' for i in range(1,6)},10:'2025-05-01'})['10:1']
    assert result['score']==100 and result['checks_available']==3
    assert [c['points'] for c in result['checks']]==[70,20,10]
    assert result['checks'][1]['references'][1]['filing_id']=='5'
    assert {r['filing_id'] for r in result['checks'][2]['references']}=={'1','2','3','4','5','10'}
    assert result['checks'][2]['references'][0]['sha256']=='fingerprint-10'


def test_amendments_invalid_dates_and_missing_owner_do_not_turn_into_accusations():
    amended=row(1,comments='Filing status: Amended')
    another=row(1,row_number=2)
    missing=row(2,trade='bad')
    impossible=row(3)
    ownerless=row(4,owner=None)
    result=score([amended,another,missing,impossible,ownerless],{1:'2025-06-01',2:'2025-02-01',3:'2024-01-01',4:'2025-01-02'})
    for key in ['1:1','1:2','2:1','3:1']:
        assert result[key]['score'] is None and result[key]['status']=='unscored'
    assert result['4:1']['score']==0 and result['4:1']['checks_available']==1
    assert result['4:1']['checks'][1]['available'] is False


def test_comparisons_respect_owner_identity_security_date_and_publication_cutoffs():
    current=row(20,trade='2025-02-01')
    others=[row(1,'2025-01-31',action='Sale',owner='JT'),
            row(2,'2025-01-31',action='Sale',member_name='Alex Different'),
            row(3,'2025-01-31',action='Sale',asset_name='Different Company'),
            row(4,'2025-02-01',action='Sale'),row(5,'2025-02-02',action='Sale'),
            row(6,'2025-01-31',action='Sale')]
    filings={i:'2025-02-01' for i in range(1,6)}
    filings.update({6:'2025-02-04',20:'2025-02-03'})
    result=score([current,*others],filings)['20:1']
    assert result['score']==0 and result['checks'][1]['points']==0


def test_duplicate_rows_on_one_date_cannot_manufacture_a_range_baseline():
    earlier=[row(i,'2024-12-10') for i in range(1,9)]
    current=row(10,lower=100000,upper=250000)
    result=score([*earlier,current],{**{i:'2024-12-11' for i in range(1,9)},10:'2025-01-02'})['10:1']
    assert not result['checks'][2]['available'] and result['checks'][2]['points']==0


def test_api_scores_match_detail_and_return_404_for_missing_rows():
    with TestClient(main.app) as client:
        result=client.get('/api/review-priority').json()
        assert result['method']['version']=='trade-review-v1'
        assert len(result['scores'])==44
        for key,value in result['scores'].items():
            filing,row_number=key.split(':')
            detail=client.get(f'/api/review-priority/{filing}/{row_number}').json()
            assert detail['score']==value
            if value is not None:assert value==sum(c['points'] for c in detail['checks'])
        assert client.get('/api/review-priority/missing/1').status_code==404
