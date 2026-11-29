"""Restrictive memory policy contracts on local SQLite records."""
import sqlite3
import unittest
from unittest.mock import Mock, patch

import working_memory as w
from departments import memory_policy as mp


class MemoryPolicyTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:')
        self.c.row_factory=sqlite3.Row
        self.addCleanup(self.c.close)
        self.c.executescript("""
            CREATE TABLE searches(id INTEGER PRIMARY KEY,mission INTEGER,status TEXT);
            CREATE TABLE artifacts(id INTEGER PRIMARY KEY,mission INTEGER,name TEXT,version INTEGER,content TEXT);
            CREATE TABLE mission_artifact_refs(mission INTEGER,artifact INTEGER);
            INSERT INTO artifacts VALUES(1,1,'kit.csv',1,'a,b');
            INSERT INTO artifacts VALUES(2,2,'reference.csv',1,'c,d');
            INSERT INTO mission_artifact_refs VALUES(1,2);
        """)
        self.t={'mission':1,'id':1,'agent':'ORION'}
        self.cfg={'brave':'fixture','limit':3,'mission_search_limit':2}
        self.allowed={'memory','search','read','read_file','read_report','finish'}
        self.work={'memory_count':0,'files':[],'reports':[]}

    def policy(self,**changes):
        return w.policy(self.c,self.t,self.cfg,self.allowed,{**self.work,**changes})

    def test_policy_never_adds_permission_or_mutates_input(self):
        before=set(self.allowed)
        self.assertEqual(self.policy(),before-{'read'})
        self.assertEqual(self.allowed,before)
        self.assertEqual(w.policy(self.c,self.t,self.cfg,{'finish'},self.work),{'finish'})
        self.assertEqual(w.policy(self.c,self.t,{},set(),self.work),set())

    def test_memory_attempt_ceiling_and_live_limit(self):
        self.assertIn('memory',self.policy(memory_count=2))
        self.assertNotIn('memory',self.policy(memory_count=3))
        self.assertNotIn('memory',self.policy(memory_count=7))
        with patch.object(w,'MAX_MEMORY',1):
            self.assertNotIn('memory',self.policy(memory_count=1))

    def test_search_and_read_quotas_are_distinct(self):
        self.c.execute("INSERT INTO searches(mission,status) VALUES(2,'reçue')")
        self.assertIn('search',self.policy())
        self.assertNotIn('read',self.policy())
        self.c.execute("INSERT INTO searches(mission,status) VALUES(1,'failed')")
        self.assertIn('search',self.policy())
        self.assertNotIn('read',self.policy())
        self.c.execute("INSERT INTO searches(mission,status) VALUES(1,'reçue')")
        self.assertNotIn('search',self.policy())
        self.assertIn('read',self.policy())
        self.cfg['limit']=4
        self.assertNotIn('search',self.policy())
        self.cfg['mission_search_limit']=3
        self.assertIn('search',self.policy())
        self.cfg['brave']=''
        self.assertNotIn('search',self.policy())
        self.assertIn('read',self.policy())

    def test_all_current_versions_and_exact_references_required(self):
        self.assertIn('read_file',self.policy(files=[{'fichier':1}]))
        files=[{'fichier':1},{'fichier':2}]
        self.assertNotIn('read_file',self.policy(files=files))
        self.c.execute("INSERT INTO artifacts VALUES(3,1,'kit.csv',2,'new')")
        self.assertIn('read_file',self.policy(files=files))
        self.assertNotIn('read_file',self.policy(files=[{'fichier':3},{'fichier':2}]))
        self.c.execute('DELETE FROM mission_artifact_refs')
        self.c.execute('DELETE FROM artifacts WHERE mission=1')
        self.assertIn('read_file',self.policy(files=[]))

    def test_redundant_file_uses_live_resolver_and_exact_identity(self):
        work={**self.work,'files':[{'fichier':1}]}
        action={'action':'read_file','target':'  kit.csv  '}
        resolve=Mock(return_value=({'id':1},None))
        self.assertTrue(w.redundant(self.c,self.t,action,work,resolve))
        resolve.assert_called_once_with(self.c,1,'kit.csv')
        for result in (({'id':2},None),(None,None)):
            resolve.return_value=result
            self.assertFalse(w.redundant(self.c,self.t,action,work,resolve))
        resolve.side_effect=ValueError('reference unavailable')
        self.assertFalse(w.redundant(self.c,self.t,action,work,resolve))

    def test_partial_report_can_be_read_again(self):
        work={**self.work,'reports':[{'rapport_id':7,'partiel':False},{'rapport_id':8,'partiel':True}]}
        resolve=Mock(side_effect=AssertionError('not a file'))
        for target,expected in [(' 7 ',True),('8',False),('9',False),('ref:7',False),
                                ('0000000000007',False),('',False)]:
            with self.subTest(target=target):
                self.assertEqual(w.redundant(self.c,self.t,{'action':'read_report','target':target},work,resolve),expected)
        self.assertFalse(w.redundant(self.c,self.t,{'action':'finish','target':'7'},work,resolve))
        resolve.assert_not_called()

    def test_read_only_and_legacy_callbacks(self):
        before=self.c.total_changes
        self.c.execute('PRAGMA query_only=ON')
        self.policy()
        self.assertEqual(self.c.total_changes,before)
        with patch.object(mp,'policy',return_value=set()) as call:
            self.assertEqual(self.policy(),set())
            call.assert_called_once_with(self.c,self.t,self.cfg,self.allowed,self.work,max_memory=w.MAX_MEMORY)
        action={'action':'finish','target':''}
        resolve=Mock()
        with patch.object(mp,'redundant',return_value=False) as call:
            self.assertFalse(w.redundant(self.c,self.t,action,self.work,resolve))
            call.assert_called_once_with(self.c,self.t,action,self.work,resolve)


if __name__=='__main__':
    unittest.main()
