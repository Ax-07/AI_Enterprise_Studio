"""Read-only improvement planning, candidate selection and cycle reporting.
Technical evidence is bounded; promotion and restoration remain caller-owned.
"""

def replays(c,a,*,json,sha,max_replays):
    result=[];seen=set()
    for v in c.execute("""SELECT * FROM verification_results WHERE artifact=?
        AND agent IN ('SENTINEL','PROPRIETAIRE') ORDER BY id""",(a['id'],)):
        try:
            r=json.loads(v['result']);spec=json.loads(v['spec'])
            if r.get('sha256')!=sha(a) or r.get('status')!='passed' or not r.get('checks') or not all(x.get('passed') is True for x in r['checks']):continue
            key=json.dumps(spec,sort_keys=True,ensure_ascii=False)
            if key in seen:continue
            seen.add(key);result.append({'proof':v['id'],'spec':v['spec']})
        except (TypeError,ValueError,AttributeError):continue
    if len(result)>max_replays:raise ValueError('Plus de six protocoles historiques distincts; examen manuel requis')
    return result


def plan(c,a,profile,*,laboratory,replays,csv_profile):
    if not a or not a['name'].lower().endswith(('.html','.csv','.json')):raise ValueError('Produit testable HTML/CSV/JSON requis')
    if profile not in ('generic',csv_profile):raise ValueError('Profil d’amélioration inconnu')
    lab=laboratory.canonical(c,a) if laboratory.supports(a) else None
    if lab and lab['status']!='passed':raise ValueError('Banc d’essai de référence non réussi')
    if profile==csv_profile and (not laboratory.supports(a) or not lab):raise ValueError('Profil CSV : moteur catalogue et banc de référence réussi requis')
    re=replays(c,a)
    if not re and not (lab and lab['status']=='passed'):raise ValueError('Aucune preuve de référence exploitable')
    return {'replays':re,'lab':lab['id'] if lab else None,'profile':profile}


def candidate(c,cy,mid,*,row,sha):
    # Same name and format, latest version within the dedicated production mission only.
    base=row(c,cy['baseline'])
    if not base:return None
    a=c.execute("""SELECT a.* FROM artifacts a JOIN missions m ON m.id=a.mission
        JOIN project_missions pm ON pm.mission=m.id WHERE a.mission=? AND pm.project=?
        AND m.state='terminée' AND a.agent='NEXUS' AND a.name=? ORDER BY a.version DESC,a.id DESC LIMIT 1""",
        (mid,cy['project'],base['name'])).fetchone()
    if not a or sha(a)==cy['baseline_sha']:return None
    return a


def summary(c,cy,*,json):
    r=json.loads(cy['result']);lab=r.get('laboratory') or {};feat=r.get('feature') or {}
    return {**{k:cy[k] for k in ('id','campaign','project','baseline','candidate','profile','goal','state','created')},
        'replays':[{'proof':x['proof'],'status':x['result']['status']} for x in r.get('replays',[])],
        'baseline_metrics':lab.get('baseline_metrics'),'candidate_metrics':(lab.get('candidate') or {}).get('metrics'),
        'non_regression':lab.get('non_regression'),'feature_before':(feat.get('baseline') or {}).get('status'),
        'feature_after':(feat.get('candidate') or {}).get('status'),'reason':r.get('reason'),
        'spent':c.execute("""SELECT COALESCE(SUM(COALESCE(l.actual,l.reserved)),0) FROM ledger l JOIN campaign_missions cm ON cm.mission=l.mission WHERE cm.campaign=?""",(cy['campaign'],)).fetchone()[0]}


def available(c,a,*,plan,csv_profile):
    if not a:return []
    modes=[]
    for mode in ('generic',csv_profile):
        try:plan(c,a,mode);modes.append(mode)
        except ValueError:pass
    return modes
