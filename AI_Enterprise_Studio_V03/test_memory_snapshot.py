"""Working-memory reconstruction contracts on isolated SQLite records."""
import json
import sqlite3
import unittest
from unittest.mock import patch

import working_memory as w
from departments import memory_snapshot as ms


class MemorySnapshotTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:')
        self.c.row_factory=sqlite3.Row
        self.addCleanup(self.c.close)
        self.c.executescript("""
            CREATE TABLE events(id INTEGER PRIMARY KEY,mission INTEGER,task INTEGER,agent TEXT,
                action TEXT,args TEXT,result TEXT,ok INTEGER);
            CREATE TABLE artifacts(id INTEGER PRIMARY KEY,mission INTEGER,name TEXT,version INTEGER,content TEXT);
            CREATE TABLE mission_artifact_refs(mission INTEGER,artifact INTEGER);
            INSERT INTO artifacts VALUES(1,1,'local.csv',1,'a,b');
            INSERT INTO artifacts VALUES(2,2,'reference.csv',3,'c,d');
            INSERT INTO artifacts VALUES(3,2,'private.csv',1,'x,y');
            INSERT INTO mission_artifact_refs VALUES(1,2);
        """)
        self.t={'mission':1,'id':1,'agent':'ORION'}

    def event(self,action,result,args=None,ok=1,mission=1,task=1,agent='ORION'):
        self.c.execute('INSERT INTO events(mission,task,agent,action,args,result,ok) VALUES(?,?,?,?,?,?,?)',
                       (mission,task,agent,action,json.dumps(args or {}),json.dumps(result),ok))

    def read(self,aid,data,**kw):
        self.event('read_file',{'fichier':aid,'contenu':data},**kw)

    def test_json_object_only(self):
        for raw in ('{','null','[]','1','"text"',None):
            self.assertEqual(w.obj(raw),{})
        self.assertEqual(w.obj('{"x":1}'),{'x':1})

    def test_task_agent_mission_isolation_and_failed_reads(self):
        self.read(1,'a,b')
        self.read(2,'c,d',mission=2)
        self.read(2,'c,d',task=2)
        self.read(2,'c,d',agent='MIDAS')
        self.read(2,'c,d',ok=0)
        self.read(3,'x,y')
        self.read(True,'a,b')
        self.read(1,'changed')
        v=w.snapshot(self.c,self.t)
        self.assertEqual(v['files'],[{'fichier':1,'nom':'local.csv','version':1,'contenu':'a,b'}])
        self.assertEqual(v['read_counts'],{1:1})

    def test_reference_exact_content_newest_first_and_counts(self):
        self.read(1,'a,b')
        self.read(2,'c,d')
        self.read(1,'a,b')
        self.read(2,'wrong')
        v=w.snapshot(self.c,self.t)
        self.assertEqual([x['fichier'] for x in v['files']],[1,2])
        self.assertEqual(v['read_counts'],{1:2,2:1})
        self.c.execute('DELETE FROM mission_artifact_refs')
        self.assertEqual([x['fichier'] for x in w.snapshot(self.c,self.t)['files']],[1])
        self.c.execute("UPDATE artifacts SET content='modified' WHERE id=1")
        self.assertEqual(w.snapshot(self.c,self.t)['files'],[])

    def test_utf8_and_combined_file_limit(self):
        for aid,count in ((1,3000),(2,12000)):
            content='é'*count
            self.c.execute('UPDATE artifacts SET content=? WHERE id=?',(content,aid))
            self.read(aid,content)
        v=w.snapshot(self.c,self.t)
        self.assertEqual([x['fichier'] for x in v['files']],[2])
        self.assertEqual(v['read_counts'],{1:1,2:1})
        content='é'*12001
        self.c.execute('UPDATE artifacts SET content=? WHERE id=2',(content,))
        self.read(2,content)
        self.assertEqual([x['fichier'] for x in w.snapshot(self.c,self.t)['files']],[1])
        with patch.object(w,'MAX_FILE_BYTES',5999):
            self.assertEqual(w.snapshot(self.c,self.t)['files'],[])

    def test_report_bounds_and_counts(self):
        self.event('read_report',{'rapport_id':1,'rapport':'small'})
        self.event('read_report',{'rapport_id':2,'rapport':'x'*4100})
        self.event('read_report',{'rapport_id':1,'rapport':'latest'})
        self.event('read_report',{'rapport_id':3},ok=0)
        self.event('read_report',{'rapport_id':True})
        v=w.snapshot(self.c,self.t)
        self.assertEqual(v['report_counts'],{1:2,2:1})
        self.assertEqual([x['rapport_id'] for x in v['reports']],[1,2])
        self.assertFalse(v['reports'][0]['partiel'])
        self.assertIn('latest',v['reports'][0]['extrait'])
        self.assertTrue(v['reports'][1]['partiel'])
        self.assertEqual(len(v['reports'][1]['extrait']),4000)

    def test_memory_hits_queries_and_attempts_are_bounded(self):
        for n in range(10):
            hit={'type':'reports','id':n,'mission':1,'mode':'cloud','extrait':'x'*800}
            self.event('memory',{'résultats':[hit,hit,None]},args={'text':str(n)*220})
        self.event('memory',{'résultats':[{'type':'private','id':99}]},args={'text':'failed'},ok=0)
        self.event('memory',{'résultats':'malformed'},args={'text':123})
        v=w.snapshot(self.c,self.t)
        self.assertEqual(v['memory_count'],12)
        self.assertEqual(v['queries'],['failed','9'*200,'8'*200])
        self.assertEqual([x['id'] for x in v['hits']],list(range(9,1,-1)))
        self.assertTrue(all(x['partiel'] and len(x['extrait'])==700 for x in v['hits']))

    def test_read_only_and_live_legacy_callbacks(self):
        self.read(1,'a,b')
        before=self.c.total_changes
        self.c.execute('PRAGMA query_only=ON')
        self.assertEqual(len(w.snapshot(self.c,self.t)['files']),1)
        self.assertEqual(self.c.total_changes,before)
        with patch.object(ms,'obj',return_value={}) as call:
            self.assertEqual(w.obj('{}'),{})
            call.assert_called_once_with('{}',json=w.json)
        with patch.object(ms,'snapshot',return_value={}) as call:
            self.assertEqual(w.snapshot(self.c,self.t),{})
            call.assert_called_once_with(self.c,self.t,obj=w.obj,json=w.json,max_file_bytes=w.MAX_FILE_BYTES)


if __name__=='__main__':
    unittest.main()
