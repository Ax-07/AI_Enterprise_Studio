"""Transverse portfolio and commercial contracts on temporary SQLite, no real demand."""
import json
import unittest
from unittest.mock import patch

import acquisition as ac
import autopilot as a
import business as b
import commercial as co
import moteur as m
import portfolio as p
import serveur as s
import test_business as tb


class CommerceFlowTests(unittest.TestCase):
    setUp=tb.BusinessTests.setUp
    historical=tb.BusinessTests.historical
    start=tb.BusinessTests.start
    prepare=tb.BusinessTests.prepare
    fixture=tb.BusinessTests.fixture
    grant_body=tb.BusinessTests.grant_body
    authorize=tb.BusinessTests.authorize
    observation=tb.BusinessTests.observation
    T=tb.BusinessTests.T

    def start_followup(self,oid,pid):
        self.cfg['mission_search_limit']=2
        self.cfg['limit']=10
        return self.prepare(pid,search_cap=2,commercial_followup=oid)

    def followup_mission(self,c,cid,pid,aid):
        mid=m.create(s,c,'Complément documentaire','cloud',aid)
        c.execute("INSERT INTO campaign_missions(campaign,mission,kind,artifact) VALUES(?,?,'commercial',?)",(cid,mid,aid))
        p.attach(c,mid,pid,'fixture')
        return mid

    def add_signal(self,c,mid,domain,kind,quote):
        url='https://'+domain+'/document'
        raw={'url':url,'texte':quote+' '+('Extrait documentaire synthétique de test. '*5)}
        page=c.execute("INSERT INTO fetched(mission,url,state,content) VALUES(?,?,'reçue',?)",
                       (mid,url,json.dumps(raw))).lastrowid
        spec={'kind':kind,'quote':quote,'interpretation':'Indice documentaire uniquement.'}
        sid=co.execute(c,{'mission':mid,'agent':'ORION'},'commercial_signal',str(page),json.dumps(spec),'')['signal']
        return sid,page

    def sources(self,c,mid):
        sid,page=self.add_signal(c,mid,'buyer.example','buyer_problem','Les erreurs coûtent du temps.')
        other,_=self.add_signal(c,mid,'vendor.example','competitor_price','Forfait annoncé de 100 EUR.')
        task=m.add_task(c,mid,'ORION','Recherche synthétique')
        c.execute("UPDATE tasks SET state='terminée' WHERE id=?",(task,))
        return [sid,other],page

    def extend(self,c,mid,oid,ids,agent='SENTINEL'):
        spec={'signal_ids':ids,'verdict':'propose_future_test','gaps':'Indices synthétiques; demande non vérifiée.',
              'risks':'Vérifier la demande et le consentement.'}
        return co.execute(c,{'mission':mid,'agent':agent},'commercial_extend',str(oid),json.dumps(spec),'')

    def finish(self,c,cid,mid):
        c.execute("UPDATE missions SET state='terminée' WHERE id=?",(mid,))
        c.execute("UPDATE campaigns SET state='terminé' WHERE id=?",(cid,))

    def test_enrichment_preserves_history_and_invalidates_old_protocol(self):
        oid,aid,pid=self.fixture()
        tid=self.authorize(oid)
        with s.db() as c:
            old=co.project_status(c,pid)['offer']
            original=tuple(c.execute('SELECT * FROM commercial_offers WHERE id=?',(oid,)).fetchone())
            cost=s.used(c)
            b.observe(c,self.observation(tid),self.T+2)
        with patch.object(s,'request',side_effect=AssertionError('No provider')) as request:
            cid=self.start_followup(oid,pid)
            with s.db() as c:
                mid=self.followup_mission(c,cid,pid,aid)
                ids,page=self.sources(c,mid)
                result=self.extend(c,mid,oid,ids)
                new=result['offer']
                self.assertEqual(result['base_offer'],oid)
                self.assertEqual(result['economics_reused_from'],old['economics']['id'])
                self.assertFalse(result['external_authorized'])
                self.assertEqual(co.project_status(c,pid)['offer']['id'],oid)
                self.finish(c,cid,mid)
                offer=co.project_status(c,pid)['offer']
                self.assertEqual(offer['id'],new)
                self.assertEqual(offer['base_offer'],oid)
                self.assertEqual(offer['state'],'proposition_a_examiner')
                self.assertEqual(offer['artifact_sha256'],old['artifact_sha256'])
                self.assertEqual(offer['plan']['signal_ids'],ids)
                for key in old['plan']:
                    if key not in ('signal_ids','risks'):
                        self.assertEqual(offer['plan'][key],old['plan'][key])
                for key in ('assumptions','result'):
                    self.assertEqual(offer['economics'][key],old['economics'][key])
                self.assertEqual(tuple(c.execute('SELECT * FROM commercial_offers WHERE id=?',(oid,)).fetchone()),original)
                self.assertEqual(b.trial_state(c,b.trial_row(c,tid),self.T+3),'reference_changed')
                self.assertEqual(b.trial_status(c,b.trial_row(c,tid),self.T+3)['observations'],1)
                self.assertIsNone(co.eligible_followup(c,pid,aid))
                self.assertEqual(s.used(c),cost)
                self.assertFalse(b.status(c,self.T+3)['external_authorized'])
            request.assert_not_called()

    def test_refused_extension_and_caller_rollback_preserve_original(self):
        oid,aid,pid=self.fixture()
        cid=self.start_followup(oid,pid)
        with s.db() as c:
            mid=self.followup_mission(c,cid,pid,aid)
            ids,page=self.sources(c,mid)
            tables=('commercial_offers','commercial_economics','commercial_reviews')
            before=[c.execute('SELECT COUNT(*) FROM '+table).fetchone()[0] for table in tables]
            for agent,signals in (('HERMES',ids),('SENTINEL',[]),('SENTINEL',[999999])):
                with self.subTest(agent=agent,signals=signals),self.assertRaises(ValueError):
                    self.extend(c,mid,oid,signals,agent)
            self.assertEqual([c.execute('SELECT COUNT(*) FROM '+table).fetchone()[0] for table in tables],before)
            self.assertIsNone(co.followup(c,cid)['resulting_offer'])
            c.execute('SAVEPOINT extension_fixture')
            result=self.extend(c,mid,oid,ids)
            self.assertEqual(co.followup(c,cid)['resulting_offer'],result['offer'])
            c.execute('ROLLBACK TO extension_fixture')
            c.execute('RELEASE extension_fixture')
            self.assertEqual([c.execute('SELECT COUNT(*) FROM '+table).fetchone()[0] for table in tables],before)
            self.assertIsNone(co.followup(c,cid)['resulting_offer'])
            self.assertEqual(co.project_status(c,pid)['offer']['id'],oid)

    def test_corrupted_document_invalidates_new_offer_protocol_and_preview(self):
        oid,aid,pid=self.fixture()
        cid=self.start_followup(oid,pid)
        with s.db() as c:
            mid=self.followup_mission(c,cid,pid,aid)
            ids,page=self.sources(c,mid)
            new=self.extend(c,mid,oid,ids)['offer']
            self.finish(c,cid,mid)
            v=co.project_status(c,pid)['offer']
            snap=b.digest(b.frozen(v))
            did=ac.prepare(c,{'confirm':True,'offer':new,'snapshot_sha256':snap,'language':'fr'},self.T)
            saved=c.execute('SELECT payload FROM acquisition_drafts WHERE id=?',(did,)).fetchone()[0]
        tid=self.authorize(new)
        with s.db() as c:
            c.execute("UPDATE fetched SET content='{}' WHERE id=?",(page,))
            v=co.project_status(c,pid)['offer']
            self.assertIn(ids[0],v['invalid_signal_ids'])
            self.assertIn('signaux_invalides',v['gaps'])
            self.assertEqual(b.trial_state(c,b.trial_row(c,tid),self.T+1),'reference_changed')
            self.assertEqual(ac.state(c,ac._row(c,did)),'reference_changed')
            self.assertEqual(c.execute('SELECT payload FROM acquisition_drafts WHERE id=?',(did,)).fetchone()[0],saved)
            with self.assertRaises(ValueError):b.observe(c,self.observation(tid),self.T+2)
            status=b.status(c,self.T+2)
            self.assertEqual(status['receipts'],[])
            self.assertEqual(status['verified_live_cents'],0)
            self.assertFalse(status['catalog'][0]['observation_eligible'])

    def test_portfolio_pause_preserves_costs_and_revoked_protocol_history(self):
        oid,aid,pid=self.fixture()
        tid=self.authorize(oid)
        flags=dict.fromkeys(a.FLAGS,True)
        with s.db() as c:
            old=p.status(c)
            cost=s.used(c)
            p.set_state(c,pid,'paused')
            self.assertIsNone(p.next_step(c,pid,flags)[0])
            self.assertNotEqual(p.recommend(c,flags)['id'],pid)
            self.assertFalse(b.status(c,self.T)['catalog'][0]['observation_eligible'])
            self.assertEqual(b.trial_state(c,b.trial_row(c,tid),self.T),'reference_changed')
            b.close(c,{'confirm':True,'trial':tid},self.T)
            p.set_state(c,pid,'active')
            self.assertEqual(b.trial_state(c,b.trial_row(c,tid),self.T),'closed')
            self.assertEqual(b.trial_row(c,tid)['close_reason'],'reference_changed')
            self.assertFalse(b.status(c,self.T)['catalog'][0]['observation_eligible'])
            new=p.status(c)
            self.assertEqual([x['spent'] for x in old['projects']],[x['spent'] for x in new['projects']])
            self.assertEqual(s.used(c),cost)
            self.assertEqual(new['unallocated'],old['unallocated'])
            self.assertFalse(b.status(c,self.T)['verified_live_available'])


if __name__=='__main__':
    unittest.main()
