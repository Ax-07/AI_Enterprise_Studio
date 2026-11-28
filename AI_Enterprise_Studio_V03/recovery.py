"""Explicit, bounded administrative recovery of an exhausted Shopify audit.
Never fabricate an agent report, reset counters or call a provider.
"""
import hashlib,json
import verification
from departments import audit_recovery

def candidate(c,mid,cfg):
    return audit_recovery.candidate(c,mid,cfg,verification=verification,hashlib=hashlib,json=json)


def close(c,mid,task,proof,cfg):
    # Caller holds a SQLite write transaction. Recompute eligibility inside it.
    if any(type(x) is not int or not 0<x<=9007199254740991 for x in (mid,task,proof)): raise ValueError('Identifiants invalides')
    if c.execute("SELECT 1 FROM missions WHERE state='en cours'").fetchone(): raise ValueError('Une mission est déjà en cours')
    p=candidate(c,mid,cfg)
    if not p or (p['task'],p['proof'])!=(task,proof): raise ValueError('Clôture impossible : preuve ou état modifié; actualiser le diagnostic')
    report=(f"SYNTHÈSE TECHNIQUE DU MOTEUR — clôture administrative partielle, confirmée par le propriétaire. "
            f"SENTINEL, tâche #{task}, a exécuté test_file (événement #{p['event']}) : preuve #{proof}, "
            f"fichier #{p['artifact']} {p['name']} V{p['version']}, SHA-256 {p['sha256']}. "
            "Résultat observé : 4 cas de test sur 4 réussis. Cas : "+'; '.join(p['checks'])+". "
            f"Le plafond de {p['turns']} tours est atteint; aucun rapport de conclusion rédigé par SENTINEL. "
            "Cette clôture conserve la preuve, ne certifie pas les autres critères de la tâche (notamment repli sur date, langues et autres cas non couverts), "
            "ni les exports réels, la sécurité générale ou la validité commerciale. ATLAS doit distinguer ces limites dans sa conclusion et prévoir les tests manquants si nécessaires. Aucun appel IA pour cette clôture.")
    c.execute("UPDATE tasks SET state='terminée',result=? WHERE id=?",(report,task))
    seq=c.execute('SELECT COALESCE(MAX(step),-1)+1 FROM reports WHERE mission=?',(mid,)).fetchone()[0]
    body={'rapport':report,'requetes':[],'demandes':[],'provenance':'systeme_cloture_partielle','task':task,'proof':proof,'event':p['event']}
    c.execute('INSERT INTO reports(mission,step,agent,report,sources) VALUES(?,?,?,?,?)',(mid,seq,'SYSTEME',json.dumps(body,ensure_ascii=False),'[]'))
    c.execute("INSERT INTO events(mission,task,agent,action,args,result,ok) VALUES(?,?,'SYSTEME','close_audit',?,?,1)",(mid,task,json.dumps({'proof':proof,'confirm':True}),json.dumps({'status':'clôture partielle','rapport_systeme':seq,'proof':proof})))
    # Do not start worker. Separate user confirmation needed for any Cloud resume.
    c.execute("UPDATE missions SET state='prête',error='Audit clôturé partiellement par le moteur; conclusion ATLAS à reprendre.' WHERE id=?",(mid,))
    return {'id':mid,'task':task,'proof':proof,'status':'clôture partielle','paid_call':False}
