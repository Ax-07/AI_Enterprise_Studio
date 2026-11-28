"""Read-only collective facts, separate from agent reports and commercial evidence."""
import hashlib
import json
import re
import intelligence as intel
import n8n_bridge as n8n
from departments import collective_audit

LIMIT='Faits locaux enregistrés, pas certification externe. Contrôles de texte limités à quelques contradictions explicites; absence d’alerte ne certifie pas un rapport. Aucune preuve de demande ou de vente.'

def _finding(code, **fields):
    return {'code':code, **fields}

def assessment(c,row):
    return collective_audit.assessment(c,row,intel=intel)

def registry(c,mid,compact=False):
    return collective_audit.registry(c,mid,compact,intel=intel,n8n=n8n,hashlib=hashlib,re=re,finding=_finding,assessment=assessment,limit=LIMIT)

def previous_laboratory(c):
    """Recent genuine laboratory evidence, context only; do not infer product equivalence."""
    out=[]
    for row in c.execute("""SELECT l.id,l.artifact,l.profile,l.revision,l.size,l.sha256,l.status,
        a.name,a.version,a.content,a.mission FROM laboratory_runs l JOIN artifacts a ON a.id=l.artifact
        JOIN missions m ON m.id=a.mission WHERE m.mode='cloud' AND m.state='terminée'
        AND a.agent='NEXUS' ORDER BY l.id DESC LIMIT 6"""):
        if hashlib.sha256(row['content'].encode()).hexdigest()!=row['sha256']:continue
        out.append({k:row[k] for k in ('id','artifact','profile','revision','size','sha256','status','name','version','mission')})
    return out

def campaign_summary(c,campaign):
    return collective_audit.campaign_summary(c,campaign,registry=registry,limit=LIMIT)
