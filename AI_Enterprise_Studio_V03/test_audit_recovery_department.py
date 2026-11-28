"""Exact audit recovery evidence, using synthetic local records only."""
import hashlib
import json
import sqlite3
import unittest
from unittest.mock import patch

import recovery as r
from departments import audit_recovery as ar


class AuditRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:')
        self.c.row_factory=sqlite3.Row
        self.addCleanup(self.c.close)
        self.c.executescript("""
            CREATE TABLE missions(id INTEGER PRIMARY KEY,mode TEXT,engine TEXT,state TEXT,error TEXT);
            CREATE TABLE requests(mission INTEGER,state TEXT);
            CREATE TABLE tasks(id INTEGER PRIMARY KEY,mission INTEGER,state TEXT,parent INTEGER,
                agent TEXT,turns INTEGER,result TEXT);
            CREATE TABLE artifacts(id INTEGER PRIMARY KEY,mission INTEGER,agent TEXT,name TEXT,version INTEGER,content TEXT);
            CREATE TABLE verification_results(id INTEGER PRIMARY KEY,artifact INTEGER,mission INTEGER,agent TEXT,spec TEXT,result TEXT);
            CREATE TABLE events(id INTEGER PRIMARY KEY,mission INTEGER,task INTEGER,agent TEXT,action TEXT,args TEXT,result TEXT,ok INTEGER);
            CREATE TABLE reports(mission INTEGER,step INTEGER,agent TEXT,report TEXT,sources TEXT);
            INSERT INTO missions VALUES(1,'cloud','dynamic','bloquée','Plafond de tours atteint pour la tâche #1');
            INSERT INTO tasks VALUES(1,1,'prête',NULL,'SENTINEL',10,'');
            INSERT INTO artifacts VALUES(1,1,'NEXUS','fixture.html',2,'<html>Fixture</html>');
        """)
        self.cfg={'turn_limit':10}
        self.spec=r.verification.shopify_spec()
        self.names=[x['name'] for x in self.spec['cases']]
        self.sha=hashlib.sha256(b'<html>Fixture</html>').hexdigest()
        self.result={'sha256':self.sha,'kind':'html','status':'passed',
                     'checks':[{'name':n,'passed':True} for n in self.names]}
        self.observed={**self.result,'verification_id':1,'fichier':1}
        self.c.execute("INSERT INTO verification_results VALUES(1,1,1,'SENTINEL',?,?)",
                       (json.dumps(self.spec),json.dumps(self.result)))
        self.c.execute("INSERT INTO events VALUES(1,1,1,'SENTINEL','test_file','{}',?,1)",(json.dumps(self.observed),))

    def test_exact_candidate_read_only(self):
        before=self.c.total_changes
        self.c.execute('PRAGMA query_only=ON')
        self.assertEqual(r.candidate(self.c,1,self.cfg),{'mission':1,'task':1,'artifact':1,
            'name':'fixture.html','version':2,'proof':1,'event':1,'sha256':self.sha,'checks':self.names,'turns':10})
        self.assertEqual(self.c.total_changes,before)

    def test_mission_task_and_dependency_guards(self):
        updates=[
            "UPDATE missions SET state='prête'",
            "UPDATE missions SET mode='demo'",
            "UPDATE missions SET engine='legacy'",
            "UPDATE missions SET error='autre incident'",
            "INSERT INTO requests VALUES(1,'en attente')",
            "UPDATE tasks SET turns=9",
            "UPDATE tasks SET agent='NEXUS'",
            "UPDATE tasks SET state='terminée'",
            "INSERT INTO tasks VALUES(2,1,'prête',1,'NEXUS',0,'')"]
        for sql in updates:
            with self.subTest(sql=sql):
                self.c.execute('SAVEPOINT fixture')
                self.c.execute(sql)
                self.assertIsNone(r.candidate(self.c,1,self.cfg))
                self.c.execute('ROLLBACK TO fixture')
                self.c.execute('RELEASE fixture')
        self.assertIsNone(r.candidate(self.c,1,{'turn_limit':11}))

    def test_exact_artifact_and_latest_proof_only(self):
        updates=[
            "UPDATE artifacts SET content=content||' '",
            "UPDATE artifacts SET name='fixture.csv'",
            "UPDATE verification_results SET mission=2",
            "UPDATE verification_results SET agent='NEXUS'",
            "INSERT INTO verification_results SELECT 2,artifact,mission,agent,spec,'{}' FROM verification_results WHERE id=1",
            "INSERT INTO artifacts VALUES(2,1,'NEXUS','new.html',3,'other')"]
        for sql in updates:
            with self.subTest(sql=sql):
                self.c.execute('SAVEPOINT fixture')
                self.c.execute(sql)
                self.assertIsNone(r.candidate(self.c,1,self.cfg))
                self.c.execute('ROLLBACK TO fixture')
                self.c.execute('RELEASE fixture')

    def test_exact_four_case_contract_and_strict_boolean(self):
        self.c.execute("UPDATE verification_results SET spec='{}'")
        self.assertIsNone(r.candidate(self.c,1,self.cfg))
        self.c.execute('UPDATE verification_results SET spec=?',(json.dumps(self.spec),))
        for changes in ({'status':'failed'},{'kind':'csv'},{'checks':[]},
                        {'checks':list(reversed(self.result['checks']))},
                        {'checks':[{'name':n,'passed':1} for n in self.names]}):
            self.c.execute('UPDATE verification_results SET result=?',(json.dumps({**self.result,**changes}),))
            self.assertIsNone(r.candidate(self.c,1,self.cfg))

    def test_event_exact_task_success_and_payload(self):
        updates=[
            "UPDATE events SET task=2","UPDATE events SET mission=2",
            "UPDATE events SET agent='NEXUS'","UPDATE events SET action='read_file'",
            "UPDATE events SET ok=0","UPDATE events SET result='{}'"]
        for sql in updates:
            with self.subTest(sql=sql):
                self.c.execute('SAVEPOINT fixture')
                self.c.execute(sql)
                self.assertIsNone(r.candidate(self.c,1,self.cfg))
                self.c.execute('ROLLBACK TO fixture')
                self.c.execute('RELEASE fixture')
        for changes in ({'verification_id':2},{'fichier':2},{'sha256':'bad'},{'status':'failed'}):
            self.c.execute('UPDATE events SET result=?',(json.dumps({**self.observed,**changes}),))
            self.assertIsNone(r.candidate(self.c,1,self.cfg))

    def test_partial_closure_preserves_evidence_and_counters(self):
        original=tuple(self.c.execute('SELECT * FROM verification_results').fetchone())
        self.c.execute('SAVEPOINT closure_fixture')
        result=r.close(self.c,1,1,1,self.cfg)
        self.assertEqual(result,{'id':1,'task':1,'proof':1,'status':'clôture partielle','paid_call':False})
        task=self.c.execute('SELECT * FROM tasks').fetchone()
        self.assertEqual((task['state'],task['turns']),('terminée',10))
        self.assertIn('aucun rapport de conclusion rédigé par SENTINEL',task['result'])
        self.assertIn('ni les exports réels',task['result'])
        report=self.c.execute('SELECT * FROM reports').fetchone()
        self.assertEqual(report['agent'],'SYSTEME')
        self.assertEqual(json.loads(report['report'])['provenance'],'systeme_cloture_partielle')
        self.assertEqual(self.c.execute('SELECT state FROM missions').fetchone()[0],'prête')
        self.assertEqual(tuple(self.c.execute('SELECT * FROM verification_results').fetchone()),original)
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM events WHERE action='close_audit'").fetchone()[0],1)
        with self.assertRaises(ValueError):r.close(self.c,1,1,1,self.cfg)
        self.c.execute('ROLLBACK TO closure_fixture')
        self.c.execute('RELEASE closure_fixture')
        self.assertIsNotNone(r.candidate(self.c,1,self.cfg))
        self.assertEqual(self.c.execute('SELECT COUNT(*) FROM reports').fetchone()[0],0)

    def test_closure_rechecks_and_rejects_other_active_mission(self):
        for args in ((True,1,1),(1,2,1),(1,1,2)):
            with self.assertRaises(ValueError):r.close(self.c,*args,self.cfg)
        self.c.execute("INSERT INTO missions VALUES(2,'cloud','dynamic','en cours','')")
        with self.assertRaisesRegex(ValueError,'Une mission est déjà en cours'):
            r.close(self.c,1,1,1,self.cfg)
        self.assertEqual(self.c.execute('SELECT COUNT(*) FROM reports').fetchone()[0],0)

    def test_live_facade_and_close_reuses_candidate(self):
        with patch.object(ar,'candidate',return_value=None) as call:
            self.assertIsNone(r.candidate(self.c,1,self.cfg))
            call.assert_called_once_with(self.c,1,self.cfg,verification=r.verification,hashlib=r.hashlib,json=r.json)
        with patch.object(r,'candidate',return_value=None) as call:
            with self.assertRaisesRegex(ValueError,'Clôture impossible'):
                r.close(self.c,1,1,1,self.cfg)
            call.assert_called_once_with(self.c,1,self.cfg)


if __name__=='__main__':
    unittest.main()
