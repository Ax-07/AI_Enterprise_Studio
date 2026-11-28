"""Improvement tracking contracts on isolated SQLite fixtures."""
import json
import sqlite3
import unittest
from unittest.mock import patch

import improvement as i
from departments import improvement_tracking as it


class ImprovementTrackingTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:')
        self.c.row_factory=sqlite3.Row
        self.addCleanup(self.c.close)
        self.c.executescript("""
            CREATE TABLE artifacts(id INTEGER PRIMARY KEY,mission INTEGER,agent TEXT,name TEXT,version INTEGER,content TEXT);
            CREATE TABLE missions(id INTEGER PRIMARY KEY,state TEXT);
            CREATE TABLE project_missions(mission INTEGER,project INTEGER);
            CREATE TABLE verification_results(id INTEGER PRIMARY KEY,artifact INTEGER,agent TEXT,spec TEXT,result TEXT);
            CREATE TABLE ledger(id INTEGER PRIMARY KEY,mission INTEGER,actual INTEGER,reserved INTEGER);
            CREATE TABLE campaign_missions(campaign INTEGER,mission INTEGER);
            INSERT INTO missions VALUES(1,'terminée'),(2,'terminée'),(3,'en cours'),(4,'terminée');
            INSERT INTO project_missions VALUES(1,1),(2,1),(3,1),(4,2);
            INSERT INTO artifacts VALUES(1,1,'NEXUS','kit.csv',1,'a,b');
            INSERT INTO campaign_missions VALUES(10,2);
            INSERT INTO ledger VALUES(1,2,30,50),(2,2,NULL,20),(3,4,99,99);
        """)
        self.base=i.row(self.c,1)
        self.cy={'id':1,'campaign':10,'project':1,'baseline':1,'baseline_sha':i.sha(self.base),
                 'candidate':None,'profile':'generic','goal':'Fixture','state':'pending','created':'fixture','result':'{}'}

    def proof(self,spec=None,agent='SENTINEL',**changes):
        spec={'checks':[{'op':'row_count','expected':1}]} if spec is None else spec
        result={'sha256':i.sha(self.base),'status':'passed','checks':[{'passed':True}],**changes}
        return self.c.execute('INSERT INTO verification_results(artifact,agent,spec,result) VALUES(1,?,?,?)',
                              (agent,json.dumps(spec),json.dumps(result))).lastrowid

    def add(self,mid=2,name='kit.csv',version=2,content='a,b\n1,2',agent='NEXUS'):
        return self.c.execute('INSERT INTO artifacts(mission,agent,name,version,content) VALUES(?,?,?,?,?)',
                              (mid,agent,name,version,content)).lastrowid

    def test_replays_exact_hash_agent_and_boolean(self):
        good=self.proof()
        self.proof(agent='ORION',spec={'other':1})
        self.proof(spec={'other':2},sha256='different')
        self.proof(spec={'other':3},status='failed')
        self.proof(spec={'other':4},checks=[])
        self.proof(spec={'other':5},checks=[{'passed':1}])
        owner=self.proof(spec={'other':6},agent='PROPRIETAIRE')
        self.c.execute("INSERT INTO verification_results(artifact,agent,spec,result) VALUES(1,'SENTINEL','{}','{')")
        self.assertEqual([x['proof'] for x in i.replays(self.c,self.base)],[good,owner])

    def test_replays_deduplicate_and_cap_distinct_protocols(self):
        first=self.proof({'b':1,'a':2})
        self.proof({'a':2,'b':1},agent='PROPRIETAIRE')
        self.assertEqual([x['proof'] for x in i.replays(self.c,self.base)],[first])
        for n in range(5):self.proof({'fixture':n})
        self.assertEqual(len(i.replays(self.c,self.base)),6)
        self.proof({'fixture':6})
        with self.assertRaisesRegex(ValueError,'Plus de six'):
            i.replays(self.c,self.base)

    def test_plan_requires_evidence_and_valid_format(self):
        with patch.object(i.laboratory,'supports',return_value=False):
            with self.assertRaisesRegex(ValueError,'Aucune preuve'):
                i.plan(self.c,self.base,'generic')
            proof=self.proof()
            frozen=i.plan(self.c,self.base,'generic')
            self.assertEqual(frozen,{'replays':i.replays(self.c,self.base),'lab':None,'profile':'generic'})
            self.assertEqual(frozen['replays'][0]['proof'],proof)
            self.assertEqual(i.available(self.c,self.base),['generic'])
            self.assertEqual(i.available(self.c,None),[])
            for artifact,profile in ((None,'generic'),({**dict(self.base),'name':'kit.exe'},'generic'),
                                     (self.base,'unknown'),(self.base,i.CSV_PROFILE)):
                with self.subTest(profile=profile),self.assertRaises(ValueError):
                    i.plan(self.c,artifact,profile)

    def test_laboratory_required_and_failed_reference_blocks(self):
        with patch.object(i.laboratory,'supports',return_value=True):
            with patch.object(i.laboratory,'canonical',return_value={'id':9,'status':'passed'}):
                self.assertEqual(i.plan(self.c,self.base,i.CSV_PROFILE),
                                 {'replays':[],'lab':9,'profile':i.CSV_PROFILE})
                self.assertEqual(i.available(self.c,self.base),['generic',i.CSV_PROFILE])
            with patch.object(i.laboratory,'canonical',return_value={'id':9,'status':'failed'}):
                self.proof()
                self.assertEqual(i.available(self.c,self.base),[])
            with patch.object(i.laboratory,'canonical',return_value=None):
                self.assertEqual(i.available(self.c,self.base),['generic'])

    def test_candidate_exact_completed_project_mission_name_and_agent(self):
        good=self.add()
        latest=self.add(version=3,content='new')
        tie=self.add(version=3,content='newer')
        self.add(name='other.csv',version=99)
        self.add(agent='HERMES',version=99)
        self.add(mid=3,version=99)
        self.add(mid=4,version=99)
        self.assertEqual(i.candidate(self.c,self.cy,2)['id'],tie)
        self.assertIsNone(i.candidate(self.c,self.cy,3))
        self.assertIsNone(i.candidate(self.c,self.cy,4))
        self.c.execute('DELETE FROM artifacts WHERE id=?',(tie,))
        self.assertEqual(i.candidate(self.c,self.cy,2)['id'],latest)

    def test_identical_latest_candidate_not_replaced_by_older(self):
        self.add()
        self.add(version=3,content=self.base['content'])
        self.assertIsNone(i.candidate(self.c,self.cy,2))
        self.assertIsNone(i.candidate(self.c,{**self.cy,'baseline':999},2))

    def test_summary_costs_and_projections_read_only(self):
        result={'replays':[{'proof':7,'result':{'status':'passed'}}],
                'laboratory':{'baseline_metrics':{'recall':1},'candidate':{'metrics':{'recall':.98}},
                              'non_regression':False},
                'feature':{'baseline':{'status':'failed'},'candidate':{'status':'passed'}},
                'reason':'fixture'}
        cy={**self.cy,'state':'rejected','candidate':2,'result':json.dumps(result)}
        before=self.c.total_changes
        self.c.execute('PRAGMA query_only=ON')
        report=i.summary(self.c,cy)
        self.assertEqual(report['spent'],50)
        self.assertEqual(report['replays'],[{'proof':7,'status':'passed'}])
        self.assertEqual(report['baseline_metrics'],{'recall':1})
        self.assertEqual(report['candidate_metrics'],{'recall':.98})
        self.assertFalse(report['non_regression'])
        self.assertEqual((report['feature_before'],report['feature_after']),('failed','passed'))
        self.assertEqual(report['reason'],'fixture')
        self.assertEqual(self.c.total_changes,before)

    def test_live_legacy_callbacks(self):
        with patch.object(it,'replays',return_value=[]) as call:
            self.assertEqual(i.replays(self.c,self.base),[])
            call.assert_called_once_with(self.c,self.base,json=i.json,sha=i.sha,max_replays=i.MAX_REPLAYS)
        with patch.object(it,'plan',return_value={}) as call:
            self.assertEqual(i.plan(self.c,self.base,'generic'),{})
            call.assert_called_once_with(self.c,self.base,'generic',laboratory=i.laboratory,replays=i.replays,csv_profile=i.CSV_PROFILE)
        with patch.object(it,'candidate',return_value=None) as call:
            self.assertIsNone(i.candidate(self.c,self.cy,2))
            call.assert_called_once_with(self.c,self.cy,2,row=i.row,sha=i.sha)
        with patch.object(it,'summary',return_value={}) as call:
            self.assertEqual(i.summary(self.c,self.cy),{})
            call.assert_called_once_with(self.c,self.cy,json=i.json)
        with patch.object(it,'available',return_value=[]) as call:
            self.assertEqual(i.available(self.c,self.base),[])
            call.assert_called_once_with(self.c,self.base,plan=i.plan,csv_profile=i.CSV_PROFILE)


if __name__=='__main__':
    unittest.main()
