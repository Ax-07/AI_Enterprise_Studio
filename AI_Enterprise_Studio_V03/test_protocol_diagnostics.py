"""Protocol recovery contracts using synthetic local SQLite records."""
import json
import sqlite3
import unittest
from unittest.mock import patch

import protocol_recovery as pr
from departments import protocol_diagnostics as pd


class ProtocolDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:')
        self.c.row_factory=sqlite3.Row
        self.addCleanup(self.c.close)
        self.c.executescript("""
            CREATE TABLE missions(id INTEGER PRIMARY KEY,state TEXT,engine TEXT,mode TEXT,error TEXT);
            CREATE TABLE tasks(id INTEGER PRIMARY KEY,mission INTEGER,state TEXT,parent INTEGER,agent TEXT,turns INTEGER);
            CREATE TABLE artifacts(id INTEGER PRIMARY KEY,mission INTEGER,name TEXT,version INTEGER,content TEXT);
            CREATE TABLE mission_artifact_refs(mission INTEGER,artifact INTEGER);
            CREATE TABLE events(id INTEGER PRIMARY KEY,mission INTEGER,task INTEGER,action TEXT,ok INTEGER,result TEXT);
            CREATE TABLE verification_results(id INTEGER PRIMARY KEY,mission INTEGER,artifact INTEGER,agent TEXT,result TEXT);
            INSERT INTO missions VALUES(1,'bloquée','dynamic','cloud',
                'Action identique répétée trois fois; tâche #1 ; outil read_file ; cible ref:1');
            INSERT INTO tasks VALUES(1,1,'prête',NULL,'SENTINEL',4);
            INSERT INTO artifacts VALUES(1,2,'fixture.html',2,'<html>Fixture</html>');
            INSERT INTO mission_artifact_refs VALUES(1,1);
        """)
        self.cfg={'turn_limit':6,'call_limit':3}
        self.task={'id':1,'mission':1,'agent':'SENTINEL'}
        self.read={'fichier':1,'contenu':'<html>Fixture</html>'}
        self.invalid={'kind':'html','status':'invalid','verification_id':1,'error':'Fixture'}
        self.event('read_file',self.read,1)
        self.event('test_file',self.invalid,0)
        self.c.execute("INSERT INTO verification_results VALUES(1,1,1,'SENTINEL',?)",(json.dumps(self.invalid),))

    def event(self,action,result,ok=1,mission=1,task=1):
        return self.c.execute('INSERT INTO events(mission,task,action,ok,result) VALUES(?,?,?,?,?)',
                              (mission,task,action,ok,json.dumps(result))).lastrowid

    def test_invalid_events_scope_order_and_window(self):
        self.event('test_file',self.invalid,0,mission=2)
        self.event('test_file',self.invalid,0,task=2)
        self.event('test_file',{'status':'passed'})
        newest=self.event('test_file',{'status':'invalid'})
        self.assertEqual(pr.invalid_events(self.c,1,1),[
            {'event':newest,'proof':None,'error':'Protocole invalide'},
            {'event':2,'proof':1,'error':'Fixture'}])
        for _ in range(8):self.event('test_file',{'status':'passed'})
        self.assertEqual(pr.invalid_events(self.c,1,1),[])

    def test_pinned_read_exact_scope_content_and_size(self):
        expected={**self.read,'nom':'fixture.html','version':2}
        self.assertEqual(pr.last_read(self.c,self.task),expected)
        self.event('read_file',{'fichier':1,'contenu':'different'})
        self.assertEqual(pr.last_read(self.c,self.task),expected)
        self.c.execute('DELETE FROM mission_artifact_refs')
        self.assertIsNone(pr.last_read(self.c,self.task))
        self.c.execute('UPDATE artifacts SET mission=1')
        self.assertEqual(pr.last_read(self.c,self.task),expected)
        self.c.execute("UPDATE artifacts SET content=content||' '")
        self.assertIsNone(pr.last_read(self.c,self.task))
        for count in (12000,12001):
            content='é'*count
            self.c.execute('UPDATE artifacts SET content=?',(content,))
            self.event('read_file',{'fichier':1,'contenu':content})
            result=pr.last_read(self.c,self.task)
            self.assertEqual(result is not None,count==12000)

    def test_corrective_latest_test_and_agent(self):
        self.assertTrue(pr.corrective(self.c,self.task))
        self.assertTrue(pr.corrective(self.c,{**self.task,'agent':'NEXUS'}))
        self.assertFalse(pr.corrective(self.c,{**self.task,'agent':'HERMES'}))
        self.event('read_file',self.read)
        self.assertTrue(pr.corrective(self.c,self.task))
        for value,expected in (({'kind':'csv','status':'invalid'},False),
                               (self.invalid,True),({'kind':'html','status':'passed'},False),
                               (None,False)):
            self.event('test_file',value)
            self.assertEqual(pr.corrective(self.c,self.task),expected)

    def test_exact_recovery_is_read_only(self):
        before=self.c.total_changes
        self.c.execute('PRAGMA query_only=ON')
        self.assertEqual(pr.recovery_task(self.c,1,self.cfg),1)
        self.assertIsNone(pr.recovery_task(self.c,999,self.cfg))
        self.assertEqual(self.c.total_changes,before)

    def test_mission_task_target_and_limits(self):
        updates=[
            "UPDATE missions SET state='prête'",
            "UPDATE missions SET engine='legacy'",
            "UPDATE missions SET mode='demo'",
            "UPDATE missions SET error='other'",
            "UPDATE missions SET error=replace(error,'ref:1','ref:2')",
            "UPDATE tasks SET agent='NEXUS'",
            "UPDATE tasks SET turns=5",
            "UPDATE tasks SET state='terminée'",
            "INSERT INTO tasks VALUES(2,1,'prête',1,'NEXUS',0)",
            "UPDATE artifacts SET name='fixture.csv'",
            "UPDATE artifacts SET content='changed'",
            "DELETE FROM mission_artifact_refs"]
        for sql in updates:
            with self.subTest(sql=sql):
                self.c.execute('SAVEPOINT fixture')
                self.c.execute(sql)
                self.assertIsNone(pr.recovery_task(self.c,1,self.cfg))
                self.c.execute('ROLLBACK TO fixture')
                self.c.execute('RELEASE fixture')
        self.assertIsNone(pr.recovery_task(self.c,1,{**self.cfg,'turn_limit':5}))
        self.assertIsNone(pr.recovery_task(self.c,1,{**self.cfg,'call_limit':2}))

    def test_exact_invalid_proof_and_latest_event(self):
        for sql in ("UPDATE verification_results SET mission=2",
                    "UPDATE verification_results SET artifact=2",
                    "UPDATE verification_results SET agent='NEXUS'",
                    "UPDATE verification_results SET result='{}'",
                    "DELETE FROM verification_results"):
            with self.subTest(sql=sql):
                self.c.execute('SAVEPOINT fixture')
                self.c.execute(sql)
                self.assertIsNone(pr.recovery_task(self.c,1,self.cfg))
                self.c.execute('ROLLBACK TO fixture')
                self.c.execute('RELEASE fixture')
        self.event('test_file',{'kind':'html','status':'invalid','verification_id':999},0)
        self.assertIsNone(pr.recovery_task(self.c,1,{**self.cfg,'call_limit':10}))

    def test_malformed_read_and_eight_event_bound(self):
        self.c.execute("INSERT INTO events(mission,task,action,ok,result) VALUES(1,1,'read_file',1,'{')")
        self.assertIsNotNone(pr.last_read(self.c,self.task))
        for _ in range(8):self.event('read_file',{'fichier':1,'contenu':None})
        self.assertIsNone(pr.last_read(self.c,self.task))

    def test_live_legacy_callbacks(self):
        for name,args,value in (('invalid_events',(self.c,1,1),[]),
                                ('last_read',(self.c,self.task),None),
                                ('corrective',(self.c,self.task),False)):
            with patch.object(pd,name,return_value=value) as call:
                self.assertEqual(getattr(pr,name)(*args),value)
                call.assert_called_once_with(*args,json=pr.json)
        with patch.object(pd,'recovery_task',return_value=None) as call:
            self.assertIsNone(pr.recovery_task(self.c,1,self.cfg))
            call.assert_called_once_with(self.c,1,self.cfg,last_read=pr.last_read,corrective=pr.corrective,json=pr.json)
        with patch.object(pr,'last_read',return_value=None) as call:
            self.assertIsNone(pr.recovery_task(self.c,1,self.cfg))
            call.assert_called_once()


if __name__=='__main__':
    unittest.main()
