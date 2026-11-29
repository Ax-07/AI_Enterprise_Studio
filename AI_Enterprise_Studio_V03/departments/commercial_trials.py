"""Read-only observation protocol state and reporting.
Owner-attested observations are not independently verified demand or sales.
"""

def trial_state(c,row,t,*,gate,offer_row,digest,frozen):
    if row['state']!='open':return row['state']
    if t<row['starts']:return 'clock_error'
    if t>=row['expires']:return 'expired'
    if c.execute('SELECT COUNT(*) FROM business_observations WHERE trial=?',(row['id'],)).fetchone()[0]>=row['sample_size']:return 'sample_complete'
    try:
        v,eligible,_=gate(c,offer_row(c,row['offer']))
        if not eligible or digest(frozen(v))!=row['snapshot_sha256']:return 'reference_changed'
    except (ValueError,KeyError,TypeError,AttributeError):return 'reference_changed'
    return 'open'


def trial_status(c,row,t,*,trial_state,json):
    items=[dict(x) for x in c.execute('SELECT * FROM business_observations WHERE trial=? ORDER BY id',(row['id'],))]
    positive=sum(x['outcome']!='no_interest' for x in items)
    state=trial_state(c,row,t)
    return {**dict(row),'snapshot':json.loads(row['snapshot']),'effective_state':state,'observations':len(items),'positive':positive,
        'sample_complete':len(items)==row['sample_size'],'threshold_reached':positive>=row['success_min'],
        'classification':'observations déclarées, non vérifiées; aucun verdict automatique de demande','items':items}
