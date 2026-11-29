"""Historical commercial follow-up selection and documentary validation.
No campaign authorization, migration, or offer writes are performed here.
"""

def followup(c,cid):
    return c.execute("""SELECT campaign,base_offer,resulting_offer,created,NULL AS recovery_of FROM commercial_followups WHERE campaign=?
        UNION ALL SELECT r.campaign,f.base_offer,r.resulting_offer,r.created,r.original_campaign AS recovery_of
        FROM commercial_followup_retries r JOIN commercial_followups f ON f.campaign=r.original_campaign WHERE r.campaign=?""",(cid,cid)).fetchone()


def followup_mission(c,mid,*,followup):
    link=c.execute('SELECT campaign FROM campaign_missions WHERE mission=?',(mid,)).fetchone()
    return followup(c,link['campaign']) if link else None


def followup_outcome(c,mid,follow):
    attempts=c.execute('SELECT COUNT(*) FROM searches WHERE mission=?',(mid,)).fetchone()[0]
    state=c.execute('SELECT state FROM missions WHERE id=?',(mid,)).fetchone()[0]
    return {'search_attempts':attempts,'state':'offre_enrichie' if follow['resulting_offer'] is not None else
        'en_cours' if state=='en cours' else 'recherche_sans_nouvelle_offre' if attempts else 'recherche_non_commencee',
        'legacy_retry_available':bool(c.execute('SELECT 1 FROM commercial_followup_retries WHERE original_campaign=? AND campaign IS NULL',(follow['campaign'],)).fetchone())}


def eligible_followup(c,pid,aid,*,project_status):
    if not aid:return None
    offer=project_status(c,pid)['offer']
    if not offer or offer['artifact']!=aid or offer['state']!='preparation_incomplete':return None
    if set(offer['gaps'])!={'indices_documentaires_insuffisants','revue_independante_manquante_ou_reserves'}:return None
    if not offer['review'] or offer['review']['verdict']!='study_further':return None
    if not offer['economics'] or offer['economics']['result']['monthly_result_cents']<=0:return None
    # No repeat except a migration-captured, proven zero-attempt legacy case.
    past=list(c.execute("""SELECT f.*,r.original_campaign,r.campaign AS retry_campaign FROM commercial_followups f
        JOIN commercial_offers o ON o.id=f.base_offer LEFT JOIN commercial_followup_retries r ON r.original_campaign=f.campaign
        WHERE o.project=? AND o.artifact=?""",(pid,aid)))
    if not past:return offer
    if len(past)==1 and past[0]['base_offer']==offer['id'] and past[0]['original_campaign'] is not None and past[0]['retry_campaign'] is None and past[0]['resulting_offer'] is None:
        return {**offer,'recovery_of':past[0]['campaign']}
    return None


def validate_signals(c,pid,mid,d,base,*,signal_lookup,intel,research):
    ids=d['signal_ids']
    if not isinstance(ids,list) or not 1<=len(ids)<=10 or any(type(x) is not int or x<=0 or x>9007199254740991 for x in ids) or len(set(ids))!=len(ids):raise ValueError('IDs de signaux invalides')
    new=False
    for sid in ids:
        signal,proof=signal_lookup(c,pid,sid,mid)
        if signal['mission']==mid:
            raw=intel.decode(c.execute('SELECT content FROM fetched WHERE id=?',(signal['page'],)).fetchone()[0])
            if research.excerpt_quality(raw['texte'])=='text_available' and not c.execute("""SELECT 1 FROM commercial_signals s JOIN fetched f ON f.id=s.page
                WHERE s.project=? AND s.mission<>? AND s.kind=? AND s.quote=? AND f.url=?""",(pid,mid,signal['kind'],signal['quote'],proof['url'])).fetchone():new=True
    if not new:raise ValueError('Au moins un nouvel indice documentaire exploitable requis')
    plan=intel.decode(base['plan'])
    if not set(plan['signal_ids']).issubset(ids):raise ValueError('Conserver les signaux historiques de l’offre')
    return ids,plan
