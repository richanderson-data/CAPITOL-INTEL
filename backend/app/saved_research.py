"""Read-only links between immutable saved answers and THREAD case families."""
from .argus_storage import decode_packet


def _families(db):
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'thread_research' not in tables:
        return {}
    roots = {row['case_id']: row['root_id'] for row in db.execute('SELECT case_id,root_id FROM thread_versions')} if 'thread_versions' in tables else {}
    families = {}
    for row in db.execute('SELECT id,topic,status,board_id,created_at,request FROM thread_research ORDER BY created_at DESC,rowid DESC'):
        family = families.setdefault(roots.get(row['id'],row['id']), {'runs':[], 'notes':set()})
        family['runs'].append(dict(row))
        try:
            request = decode_packet(row['request'])
            note = request.get('note') if isinstance(request,dict) else None
            if isinstance(note,str) and note:
                family['notes'].add(note)
        except (ValueError,TypeError,UnicodeError):
            continue
    return families


def cases_for_answer(db, note_id):
    cases = []
    for root, family in _families(db).items():
        if note_id not in family['notes']:
            continue
        latest = family['runs'][0]
        completed = next((row for row in family['runs'] if row['status']=='completed' and row['board_id']), None)
        cases.append({'id':root,'job_id':latest['id'],'title':(completed or latest)['topic'], 'status':latest['status'],
                      'board_id':completed['board_id'] if completed else None,'updated_at':latest['created_at']})
    return sorted(cases,key=lambda item:item['updated_at'],reverse=True)


def answers_for_case(db, case_id):
    family = next((value for value in _families(db).values() if any(row['id']==case_id or row['board_id']==case_id for row in value['runs'])), None)
    tables={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not family or not family['notes'] or 'argus_research_log' not in tables:
        return []
    placeholders = ','.join('?' for _ in family['notes'])
    return [dict(row) for row in db.execute(f'SELECT id,question,saved_at FROM argus_research_log WHERE id IN ({placeholders}) ORDER BY saved_at DESC,id',tuple(family['notes']))]
