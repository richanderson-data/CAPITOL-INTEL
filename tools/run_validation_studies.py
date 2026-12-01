#!/usr/bin/env python3
"""Run the predeclared 20/60-session examples, preserving costs and exclusions."""
from argparse import ArgumentParser
from copy import deepcopy
import gzip,hashlib,json,sys
from pathlib import Path
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from app.hf_disclosures import load_catalog
from app.laboratory import StudyRequest,run_study
from app.event_laboratory import cost_and_risk


def main():
    p=ArgumentParser(description=__doc__);p.add_argument('--online',action='store_true',help='Explicitly permit missing public price downloads')
    p.add_argument('--output',type=Path,required=True,help='Output directory for the two JSON reports')
    args=p.parse_args();c=load_catalog()
    if c is None:p.error('Install the pinned event snapshot first.')
    args.output.mkdir(parents=True,exist_ok=True)
    store=SimpleNamespace(event_catalog=c,archive_sha256=hashlib.sha256(gzip.decompress((ROOT/'data/snapshots/2021-2025.json.gz').read_bytes())).hexdigest())
    for horizon in (20,60):
        settings=StudyRequest(data_source='events',dataset_revision=c['provenance']['revision'],horizon=horizon,max_events=200,max_symbols=20,online=args.online)
        report=run_study(settings,store,lambda s:print(horizon,s,flush=True))
        report['cost_sensitivity']=[cost_and_risk(deepcopy(report['events']),bps) for bps in (0,20,100)]
        output=args.output/f'laboratory-{horizon}-sessions.json'
        output.write_text(json.dumps(report,indent=2)+'\n');print(output)
if __name__=='__main__':main()
