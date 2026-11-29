"""Restrictive working-memory policy and redundant action detection.
Never adds permissions or grants network access.
"""

def policy(c,t,cfg,allowed,w,*,max_memory):
    allowed=set(allowed);mid=t['mission']
    if w['memory_count']>=max_memory:allowed.discard('memory')
    if 'search' in allowed and (not cfg.get('brave') or
       c.execute('SELECT COUNT(*) FROM searches').fetchone()[0]>=cfg['limit'] or
       c.execute('SELECT COUNT(*) FROM searches WHERE mission=?',(mid,)).fetchone()[0]>=cfg['mission_search_limit']):
        allowed.discard('search')
    # Reading a public page requires a previously retrieved search result.
    if 'read' in allowed and not c.execute("SELECT 1 FROM searches WHERE mission=? AND status='reçue'",(mid,)).fetchone():
        allowed.discard('read')
    ids={r[0] for r in c.execute("""SELECT a.id FROM artifacts a WHERE a.mission=? AND a.version=
        (SELECT MAX(b.version) FROM artifacts b WHERE b.mission=a.mission AND b.name=a.name)
        UNION SELECT artifact FROM mission_artifact_refs WHERE mission=?""",(mid,mid))}
    if ids and ids<={x['fichier'] for x in w['files']}:allowed.discard('read_file')
    return allowed


def redundant(c,t,v,w,resolve):
    action=v['action'];target=v['target'].strip()
    if action=='read_file':
        try:row,_=resolve(c,t['mission'],target)
        except ValueError:return False
        return bool(row and row['id'] in {x['fichier'] for x in w['files']})
    if action=='read_report' and target.isdigit() and len(target)<=12:
        return any(x['rapport_id']==int(target) and not x['partiel'] for x in w['reports'])
    return False
