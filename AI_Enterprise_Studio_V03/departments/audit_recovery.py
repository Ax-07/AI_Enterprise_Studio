"""Read-only eligibility for a narrowly scoped administrative audit closure.
No writes, provider calls, or certification of untested criteria.
"""

def candidate(c,mid,cfg,*,verification,hashlib,json):
    mission=c.execute("SELECT * FROM missions WHERE id=? AND mode='cloud' AND engine='dynamic' AND state='bloquée'",(mid,)).fetchone()
    if not mission: return None
    if c.execute("SELECT 1 FROM requests WHERE mission=? AND state='en attente'",(mid,)).fetchone(): return None
    t=c.execute("""SELECT * FROM tasks t WHERE mission=? AND state='prête'
        AND NOT EXISTS(SELECT 1 FROM tasks ch WHERE ch.parent=t.id AND ch.state!='terminée')
        ORDER BY CASE WHEN parent IS NULL THEN 1 ELSE 0 END,id LIMIT 1""",(mid,)).fetchone()
    if not t or t['agent']!='SENTINEL' or t['turns']<cfg.get('turn_limit',10) or mission['error']!='Plafond de tours atteint pour la tâche #'+str(t['id']): return None
    # Restrict this recovery to an exact known four-case contract. Not a generic audit approval.
    artifact=c.execute("SELECT * FROM artifacts WHERE mission=? AND agent='NEXUS' ORDER BY id DESC LIMIT 1",(mid,)).fetchone()
    if not artifact or not artifact['name'].lower().endswith('.html'): return None
    v=c.execute('SELECT * FROM verification_results WHERE artifact=? ORDER BY id DESC LIMIT 1',(artifact['id'],)).fetchone()
    if not v or v['mission']!=mid or v['agent']!='SENTINEL': return None
    try:
        spec=json.loads(v['spec']); result=json.loads(v['result'])
        if spec!=verification.shopify_spec(): return None
        sha=hashlib.sha256(artifact['content'].encode('utf-8')).hexdigest()
        if result.get('sha256')!=sha or result.get('kind')!='html' or result.get('status')!='passed': return None
        checks=result['checks']; names=[x['name'] for x in spec['cases']]
        if [x['name'] for x in checks]!=names or not all(x.get('passed') is True for x in checks): return None
        # Require a tool event from THIS task, not another auditor or owner proof.
        event=None
        for e in c.execute("SELECT id,result FROM events WHERE mission=? AND task=? AND agent='SENTINEL' AND action='test_file' AND ok=1 ORDER BY id DESC",(mid,t['id'])):
            observed=json.loads(e['result'])
            if observed.get('verification_id')==v['id'] and observed.get('fichier')==artifact['id'] and all(observed.get(k)==result.get(k) for k in ('sha256','status','checks','kind')):
                event=e['id'];break
        if event is None:return None
    except (KeyError,ValueError,TypeError,AttributeError): return None
    return {'mission':mid,'task':t['id'],'artifact':artifact['id'],'name':artifact['name'],'version':artifact['version'],
            'proof':v['id'],'event':event,'sha256':sha,'checks':names,'turns':t['turns']}
