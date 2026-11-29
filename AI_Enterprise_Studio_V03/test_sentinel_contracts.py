"""Cross-department audit contracts on the real temporary database.
All records are synthetic; no paid request or external certification.
"""
import json
import unittest
from unittest.mock import patch

import autopilot as a
import collective_evidence as ce
import improvement as imp
import incidents
import intelligence as intel
import moteur as m
import portfolio as p
import protocol_recovery as pr
import recovery
import serveur as s
import test_autopilot


class SentinelFlowTests(unittest.TestCase):
    setUp=test_autopilot.AutopilotTests.setUp
    start=test_autopilot.AutopilotTests.start

    def setUpNetwork(self):
        req=patch.object(s,'request',side_effect=AssertionError('No provider'))
        self.addCleanup(req.stop)
        return req.start()

    def child(self,c,mid,agent,turns):
        root=c.execute("SELECT id FROM tasks WHERE mission=? AND agent='ATLAS'",(mid,)).fetchone()[0]
        tid=m.add_task(c,mid,agent,'Fixture',parent=root)
        c.execute('UPDATE tasks SET turns=? WHERE id=?',(turns,tid))
        return tid

    def blocked(self,c,cid,mid,kind,error,aid=None):
        c.execute('INSERT INTO campaign_missions(campaign,mission,kind,artifact) VALUES(?,?,?,?)',(cid,mid,kind,aid))
        c.execute("UPDATE campaigns SET state='bloqué' WHERE id=?",(cid,))
        c.execute("UPDATE missions SET state='bloquée',error=? WHERE id=?",(error,mid))

    def artifact(self,c,mid,content='<html>Fixture</html>'):
        return c.execute("INSERT INTO artifacts(mission,name,version,agent,content,description) VALUES(?,'fixture.html',1,'NEXUS',?,'Fixture')",(mid,content)).lastrowid

    def event(self,c,mid,tid,agent,action,result,ok):
        return c.execute('INSERT INTO events(mission,task,agent,action,args,result,ok) VALUES(?,?,?,?,?,?,?)',
                         (mid,tid,agent,action,'{}',json.dumps(result),ok)).lastrowid

    def test_transient_resume_preserves_reservation_and_rejects_second_attempt(self):
        req=self.setUpNetwork()
        cid=self.start(project='explore')
        with s.db() as c:
            mid=m.create(s,c,'Incident transitoire','cloud')
            tid=self.child(c,mid,'ORION',2)
            error='ORION : appel OpenAI non confirmé; réservation conservée. HTTP 503'
            self.blocked(c,cid,mid,'opportunity',error)
            lid=c.execute("INSERT INTO ledger(mission,model,agent,stage,reserved,state,diagnostic) VALUES(?,'fixture','ORION',?,100,'à rapprocher','HTTP 503')",(mid,tid)).lastrowid
            saved=tuple(c.execute('SELECT * FROM ledger WHERE id=?',(lid,)).fetchone())
            self.assertEqual(incidents.classify('bloquée',error,0,1)['category'],'unreconciled')
            self.assertFalse(incidents.classify('bloquée',error,0,1)['automatic_retry_authorized'])
            self.assertEqual(a.status(c,self.cfg)['recovery_kind'],'transient')
            a.resume(c,cid,self.cfg)
            self.assertEqual(a.status(c,self.cfg)['state'],'actif')
            self.assertEqual(incidents.history(c,cid)[0]['ledger'],lid)
            self.assertEqual(tuple(c.execute('SELECT * FROM ledger WHERE id=?',(lid,)).fetchone()),saved)
            self.assertEqual(a.costs(c,cid),100)
            self.assertEqual(s.used(c),100)
            self.assertEqual(c.execute('SELECT turns FROM tasks WHERE id=?',(tid,)).fetchone()[0],2)
            c.execute("UPDATE campaigns SET state='bloqué' WHERE id=?",(cid,))
            c.execute("UPDATE missions SET state='bloquée',error=? WHERE id=?",(error,mid))
            with self.assertRaisesRegex(ValueError,'Blocage non récupérable'):
                a.resume(c,cid,self.cfg)
            self.assertEqual(len(incidents.history(c,cid)),1)
            self.assertEqual(a.costs(c,cid),100)
        req.assert_not_called()

    def test_protocol_resume_reuses_exact_read_without_erasing_invalid_proof(self):
        req=self.setUpNetwork()
        cid=self.start(project='explore')
        with s.db() as c:
            source=m.create(s,c,'Produit historique','cloud')
            aid=self.artifact(c,source)
            c.execute("UPDATE missions SET state='terminée' WHERE id=?",(source,))
            mid=m.create(s,c,'Audit bloqué','cloud',aid)
            tid=self.child(c,mid,'SENTINEL',4)
            error=f'Action identique répétée trois fois; tâche #{tid} ; outil read_file ; cible ref:{aid}'
            self.blocked(c,cid,mid,'functional',error,aid)
            content=imp.row(c,aid)['content']
            invalid={'kind':'html','status':'invalid','error':'Fixture'}
            vid=c.execute("INSERT INTO verification_results(artifact,mission,agent,spec,result) VALUES(?,?,'SENTINEL','{}',?)",
                          (aid,mid,json.dumps(invalid))).lastrowid
            self.event(c,mid,tid,'SENTINEL','read_file',{'fichier':aid,'contenu':content},1)
            self.event(c,mid,tid,'SENTINEL','test_file',{**invalid,'verification_id':vid},0)
            t=c.execute('SELECT * FROM tasks WHERE id=?',(tid,)).fetchone()
            before=tuple(c.execute('SELECT * FROM verification_results WHERE id=?',(vid,)).fetchone())
            self.assertTrue(pr.corrective(c,t))
            self.assertEqual(pr.last_read(c,t)['contenu'],content)
            self.assertEqual(a.status(c,self.cfg)['recovery_kind'],'protocol')
            c.execute("UPDATE artifacts SET content='changed' WHERE id=?",(aid,))
            self.assertIsNone(pr.last_read(c,t))
            self.assertIsNone(a.recovery_kind(c,mid,self.cfg))
            with self.assertRaisesRegex(ValueError,'Blocage non récupérable'):
                a.resume(c,cid,self.cfg)
            c.execute('UPDATE artifacts SET content=? WHERE id=?',(content,aid))
            a.resume(c,cid,self.cfg)
            self.assertEqual(a.status(c,self.cfg)['state'],'actif')
            self.assertEqual(tuple(c.execute('SELECT * FROM verification_results WHERE id=?',(vid,)).fetchone()),before)
            self.assertEqual(c.execute('SELECT turns FROM tasks WHERE id=?',(tid,)).fetchone()[0],4)
            self.assertTrue(pr.corrective(c,t))
            self.assertEqual(s.used(c),0)
        req.assert_not_called()

    def test_partial_closure_and_improvement_use_same_exact_proof(self):
        req=self.setUpNetwork()
        with s.db() as c:
            mid=m.create(s,c,'Audit Shopify bloqué','cloud')
            aid=self.artifact(c,mid)
            tid=self.child(c,mid,'SENTINEL',self.cfg['turn_limit'])
            c.execute("UPDATE missions SET state='bloquée',error=? WHERE id=?",
                      (f'Plafond de tours atteint pour la tâche #{tid}',mid))
            art=imp.row(c,aid)
            spec=recovery.verification.shopify_spec()
            result={'kind':'html','sha256':imp.sha(art),'status':'passed',
                    'checks':[{'name':x['name'],'passed':True} for x in spec['cases']]}
            vid=c.execute("INSERT INTO verification_results(artifact,mission,agent,spec,result) VALUES(?,?,'SENTINEL',?,?)",
                          (aid,mid,json.dumps(spec),json.dumps(result))).lastrowid
            self.event(c,mid,tid,'SENTINEL','test_file',{**result,'verification_id':vid,'fichier':aid},1)
            self.assertEqual(recovery.candidate(c,mid,self.cfg)['proof'],vid)
            self.assertEqual(imp.replays(c,art)[0]['proof'],vid)
            closure=recovery.close(c,mid,tid,vid,self.cfg)
            self.assertFalse(closure['paid_call'])
            self.assertEqual(c.execute('SELECT state FROM missions WHERE id=?',(mid,)).fetchone()[0],'prête')
            self.assertEqual(imp.replays(c,art)[0]['proof'],vid)
            self.assertEqual(c.execute('SELECT turns FROM tasks WHERE id=?',(tid,)).fetchone()[0],self.cfg['turn_limit'])
            report=c.execute("SELECT report FROM reports WHERE mission=? AND agent='SYSTEME'",(mid,)).fetchone()
            self.assertEqual(json.loads(report[0])['provenance'],'systeme_cloture_partielle')
            self.assertIsNone(recovery.candidate(c,mid,self.cfg))
            c.execute("UPDATE artifacts SET content=content||' ' WHERE id=?",(aid,))
            self.assertEqual(imp.replays(c,imp.row(c,aid)),[])
            self.assertEqual(s.used(c),0)
        req.assert_not_called()

    def test_collective_recalculation_blocks_loss_making_production(self):
        req=self.setUpNetwork()
        with s.db() as c:
            mid=m.create(s,c,'Opportunité synthétique','cloud')
            oid=c.execute("INSERT INTO opportunities(mission,title,body,next_test) VALUES(?,'Fixture','Hypothèse','Test')",(mid,)).lastrowid
            d={'price_cents':10000,'variable_cost_cents':12000,'fixed_month_cents':1000,
               'monthly_units':10,'automation_pct':80,'risk':4,'source_runs':[],
               'rationale':'Hypothèses synthétiques non validées commercialement.'}
            intel.assess(c,mid,'MIDAS',str(oid),json.dumps(d))
            c.execute("UPDATE missions SET state='terminée' WHERE id=?",(mid,))
            p.sync(c)
            pid=c.execute('SELECT id FROM projects WHERE opportunity=?',(oid,)).fetchone()[0]
            flags=dict.fromkeys(a.FLAGS,True)
            before=c.total_changes
            facts=ce.registry(c,mid)
            self.assertEqual(facts['assessed_count'],1)
            self.assertFalse(facts['opportunities'][0]['assessment']['result']['scenario_viable'])
            self.assertTrue(p.economic_hold(c,oid))
            step,reason=p.next_step(c,pid,flags)
            self.assertIsNone(step)
            self.assertIn('Production suspendue',reason)
            self.assertIsNone(p.recommend(c,flags))
            self.assertEqual(c.total_changes,before)
            self.assertEqual(s.used(c),0)
        req.assert_not_called()


if __name__=='__main__':
    unittest.main()
