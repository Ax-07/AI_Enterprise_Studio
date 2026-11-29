"""Task-local working memory reconstructed from persisted, untrusted tool results.
No model, network, new storage, or modification of historical events.
"""
import json,re
import protocol_recovery
from departments import memory_snapshot, memory_policy

MAX_MEMORY=3
MAX_FILE_BYTES=28000
def obj(raw):
    return memory_snapshot.obj(raw,json=json)

def snapshot(c,t):
    return memory_snapshot.snapshot(c,t,obj=obj,json=json,max_file_bytes=MAX_FILE_BYTES)

def policy(c,t,cfg,allowed,w):
    return memory_policy.policy(c,t,cfg,allowed,w,max_memory=MAX_MEMORY)

def redundant(c,t,v,w,resolve):
    return memory_policy.redundant(c,t,v,w,resolve)

def recovery_task(c,mid,cfg):
    mission=c.execute("SELECT * FROM missions WHERE id=? AND state='bloquée' AND mode='cloud' AND engine='dynamic'",(mid,)).fetchone()
    if not mission:return None
    t=c.execute("""SELECT * FROM tasks t WHERE mission=? AND state='prête' AND NOT EXISTS
        (SELECT 1 FROM tasks ch WHERE ch.parent=t.id AND ch.state!='terminée')
        ORDER BY CASE WHEN parent IS NULL THEN 1 ELSE 0 END,id LIMIT 1""",(mid,)).fetchone()
    if not t or t['turns']>=cfg['turn_limit'] or protocol_recovery.corrective(c,t):return None
    match=re.fullmatch(r'Action identique répétée trois fois; tâche #(\d+) ; outil read_file ; cible (.+)',mission['error'] or '')
    if not match or int(match[1])!=t['id']:return None
    if t['agent']=='ATLAS' and not c.execute('SELECT 1 FROM tasks WHERE parent=?',(t['id'],)).fetchone():return None
    w=snapshot(c,t);target=match[2]
    # Match successful identical target events to the same immutable file currently pinned.
    for f in w['files']:
        aid=f['fichier']
        if w['read_counts'].get(aid,0)<2:continue
        if target.startswith('ref:'):
            if target!='ref:'+str(aid):continue
            if not c.execute('SELECT 1 FROM mission_artifact_refs WHERE mission=? AND artifact=?',(mid,aid)).fetchone():continue
        else:
            current=c.execute('SELECT id FROM artifacts WHERE mission=? AND name=? ORDER BY version DESC LIMIT 1',(mid,target)).fetchone()
            if not current or current[0]!=aid:continue
        count=0
        for e in c.execute("SELECT args,result FROM events WHERE mission=? AND task=? AND agent=? AND action='read_file' AND ok=1",(mid,t['id'],t['agent'])):
            if obj(e['args']).get('target')==target and obj(e['result']).get('fichier')==aid:count+=1
        if count<2:continue
        if c.execute('SELECT COUNT(*) FROM events WHERE mission=?',(mid,)).fetchone()[0]>=cfg['call_limit']:return None
        calls,spent=c.execute('SELECT COUNT(*),COALESCE(SUM(COALESCE(actual,reserved)),0) FROM ledger WHERE mission=?',(mid,)).fetchone()
        if calls>=cfg['call_limit'] or spent>=cfg['mission_budget']:return None
        return t['id']
    return None
