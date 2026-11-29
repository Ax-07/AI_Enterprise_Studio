"""Narrow, auditable recovery of explicit upstream failures. No network here."""
import re
from departments import incident_diagnostics
TRANSIENT=('HTTP 502','HTTP 503','HTTP 504')
LIMIT='Une reprise par campagne de plan, réservations conservées. Timeout, HTTP 429, refus, authentification, quota, résultat incertain et effet outil non rejoués automatiquement.'

def classify(state,error,pending,unreconciled):
    return incident_diagnostics.classify(state,error,pending,unreconciled,re=re)

def init(c):
    c.execute("""CREATE TABLE IF NOT EXISTS incident_recoveries(
        campaign INTEGER PRIMARY KEY REFERENCES campaigns(id),mission INTEGER NOT NULL REFERENCES missions(id),
        task INTEGER NOT NULL REFERENCES tasks(id),ledger INTEGER NOT NULL UNIQUE REFERENCES ledger(id),
        diagnostic TEXT NOT NULL,created TEXT DEFAULT CURRENT_TIMESTAMP)""")

def eligible(c,mid,cfg):
    return incident_diagnostics.eligible(c,mid,cfg,transient=TRANSIENT)

def record(c,mid,cfg):
    x=eligible(c,mid,cfg)
    if not x:raise ValueError('Incident non éligible à la reprise')
    c.execute('INSERT INTO incident_recoveries(campaign,mission,task,ledger,diagnostic) VALUES(:campaign,:mission,:task,:ledger,:diagnostic)',x)

def history(c,cid):
    return [dict(x) for x in c.execute('SELECT * FROM incident_recoveries WHERE campaign=?',(cid,))]
