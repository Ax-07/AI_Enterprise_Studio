"""Task-local memory reconstructed from historical untrusted records.
No new storage, provider transport, or authorization.
"""

def obj(raw,*,json):
    try:
        v=json.loads(raw)
        return v if isinstance(v,dict) else {}
    except (TypeError,ValueError):return {}


def snapshot(c,t,*,obj,json,max_file_bytes):
    mid=t['mission'];tid=t['id'];files=[];reports=[];hits=[];seen=set();remaining=max_file_bytes
    mem_count=0;read_counts={};report_counts={};memory_queries=[]
    for e in c.execute("SELECT action,args,result,ok FROM events WHERE mission=? AND task=? AND agent=? ORDER BY id DESC",(mid,tid,t['agent'])):
        action=e['action'];r=obj(e['result']);args=obj(e['args'])
        if action=='memory':
            mem_count+=1
            q=args.get('text','')
            if isinstance(q,str):memory_queries.append(q[:200])
        if not e['ok']:continue
        if action=='read_file':
            aid=r.get('fichier');data=r.get('contenu')
            if type(aid) is not int or not isinstance(data,str):continue
            row=c.execute("""SELECT * FROM artifacts WHERE id=? AND (mission=? OR id IN
                (SELECT artifact FROM mission_artifact_refs WHERE mission=?))""",(aid,mid,mid)).fetchone()
            if not row or row['content']!=data:continue
            read_counts[aid]=read_counts.get(aid,0)+1
            if len(files)<2 and aid not in {x['fichier'] for x in files} and len(data.encode('utf8'))<=min(24000,remaining):
                files.append({'fichier':aid,'nom':row['name'],'version':row['version'],'contenu':data})
                remaining-=len(data.encode('utf8'))
        elif action=='read_report':
            rid=r.get('rapport_id')
            if type(rid) is not int:continue
            report_counts[rid]=report_counts.get(rid,0)+1
            if len(reports)<2 and rid not in {x['rapport_id'] for x in reports}:
                raw=json.dumps(r,ensure_ascii=False)
                reports.append({'rapport_id':rid,'extrait':raw[:4000],'partiel':len(raw)>4000})
        elif action=='memory':
            for hit in r.get('résultats',[]) if isinstance(r.get('résultats'),list) else []:
                if not isinstance(hit,dict):continue
                key=(str(hit.get('type')),str(hit.get('id')))
                if key in seen or len(hits)>=8:continue
                seen.add(key)
                hits.append({**{k:hit.get(k) for k in ('type','id','mission','mode')},'extrait':str(hit.get('extrait',''))[:700],'partiel':True})
    return {'files':files,'reports':reports,'hits':hits,'memory_count':mem_count,'queries':memory_queries[:3],
            'read_counts':read_counts,'report_counts':report_counts}
