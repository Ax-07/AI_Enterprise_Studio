"""Collective audit contracts with local synthetic records and no provider transport."""
import hashlib
import json
import sqlite3
import unittest
from unittest.mock import patch

import collective_evidence as e
from departments import collective_audit as ca


class CollectiveAuditDepartmentTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:')
        self.c.row_factory=sqlite3.Row
        self.addCleanup(self.c.close)
        self.c.executescript("""
            CREATE TABLE missions(id INTEGER PRIMARY KEY,mode TEXT);
            CREATE TABLE campaign_missions(mission INTEGER,kind TEXT);
            CREATE TABLE connector_runs(id INTEGER PRIMARY KEY,mission INTEGER,capability TEXT,actor TEXT,task INTEGER,state TEXT,diagnostic TEXT);
            CREATE TABLE connector_workflow_results(run INTEGER,request_id TEXT,execution_id TEXT,result TEXT);
            CREATE TABLE opportunities(id INTEGER PRIMARY KEY,mission INTEGER,title TEXT,body TEXT,next_test TEXT,status TEXT);
            CREATE TABLE market_assessments(id INTEGER PRIMARY KEY,opportunity INTEGER,mission INTEGER,agent TEXT,opportunity_sha256 TEXT,assumptions TEXT,source_runs TEXT,result TEXT);
            CREATE TABLE reports(id INTEGER PRIMARY KEY,mission INTEGER,agent TEXT,report TEXT);
            CREATE TABLE tasks(id INTEGER PRIMARY KEY,mission INTEGER,agent TEXT,state TEXT);
            INSERT INTO missions VALUES(1,'cloud'),(2,'demo');
            INSERT INTO campaign_missions VALUES(1,'opportunity');
            INSERT INTO opportunities VALUES(1,1,'Fixture','Hypothèse','Test','nouvelle');
            INSERT INTO tasks VALUES(1,1,'SENTINEL','terminée'),(2,1,'ORION','terminée');
        """)
        self.assumptions={'price_cents':10000,'variable_cost_cents':4500,'fixed_month_cents':11000,
                          'monthly_units':10,'automation_pct':80,'risk':4,'source_runs':[],
                          'rationale':'Hypothèses synthétiques sans demande vérifiée.'}

    def assess(self,**changes):
        return e.intel.assess(self.c,1,'MIDAS','1',json.dumps({**self.assumptions,**changes}))

    def connector(self,cap,state='received',result=None,mission=1):
        rid=self.c.execute("INSERT INTO connector_runs(mission,capability,actor,task,state,diagnostic) VALUES(?,?,'ORION',2,?,'fixture')",
                           (mission,cap,state)).lastrowid
        if result is not None:
            self.c.execute("INSERT INTO connector_workflow_results VALUES(?,'req','exec',?)",(rid,json.dumps(result)))
        return rid

    def test_independent_economic_recomputation_and_tampering(self):
        self.assess()
        v=e.registry(self.c,1)['opportunities'][0]['assessment']
        self.assertEqual(v['result']['monthly_result_cents'],44000)
        self.assertEqual(v['result']['breakeven_units'],2)
        self.assertTrue(v['result']['scenario_viable'])
        raw=json.loads(self.c.execute('SELECT result FROM market_assessments').fetchone()[0])
        raw['monthly_result_cents']+=1
        self.c.execute('UPDATE market_assessments SET result=?',(json.dumps(raw),))
        facts=e.registry(self.c,1)
        self.assertEqual(facts['assessed_count'],0)
        self.assertEqual(facts['findings'][0]['code'],'assessment_integrity')

    def test_latest_assessment_only_and_nonviable_scenario(self):
        self.assess()
        latest=self.assess(variable_cost_cents=11000)
        facts=e.registry(self.c,1)
        v=facts['opportunities'][0]['assessment']
        self.assertEqual(v['id'],latest['assessment'])
        self.assertFalse(v['result']['scenario_viable'])
        self.assertEqual(v['result']['score'],0)
        self.c.execute("UPDATE opportunities SET body='changed'")
        self.assertEqual(e.registry(self.c,1)['assessed_count'],0)

    def test_scope_and_unconfirmed_connector_states(self):
        ids=[self.connector('fixture',state) for state in ('failed','unknown','reserved')]
        self.connector('fixture','failed',mission=2)
        facts=e.registry(self.c,1)
        self.assertEqual([x['run'] for x in facts['findings'] if x['code']=='connector_unconfirmed'],ids)
        self.assertEqual(facts['connector_count'],3)
        self.assertEqual(facts['sentinel_tasks'],[{'id':1,'state':'terminée'}])
        self.assertEqual(e.registry(self.c,2)['connector_count'],1)
        self.assertEqual(e.registry(self.c,2)['opportunity_count'],0)
        with self.assertRaisesRegex(ValueError,'Mission absente'):e.registry(self.c,999)

    def test_health_result_does_not_claim_recomputation(self):
        result={'request_id':'req','execution_id':'exec','protocol':e.n8n.PROTOCOL,'result':{'fixture':True}}
        self.connector(e.n8n.HEALTH,result=result)
        self.connector(e.n8n.METRICS,result={**result,'execution_id':'different'})
        facts=e.registry(self.c,1)
        self.assertNotIn('integrity',facts['connectors'][0])
        self.assertEqual(facts['connectors'][0]['result'],{'fixture':True})
        self.assertFalse(facts['connectors'][1]['integrity'])
        self.assertEqual(facts['findings'][0]['code'],'connector_integrity')

    def test_lexical_contradiction_requires_valid_comparison(self):
        payload='fixture-payload'
        result={'markets':[]}
        data={'request_id':'req','execution_id':'exec','protocol':e.n8n.PROTOCOL,
              'source_run':7,'payload_sha256':hashlib.sha256(payload.encode()).hexdigest(),'result':result}
        rid=self.connector(e.n8n.COMPARE,result=data)
        self.c.execute("INSERT INTO reports VALUES(1,1,'ATLAS',?)",(json.dumps({'rapport':'Aucun résultat n8n n’est attesté.'}),))
        self.c.execute("INSERT INTO reports VALUES(2,1,'MIDAS','{}')")
        with patch.object(e.intel,'compare_input',return_value=payload),patch.object(e.n8n,'expected',return_value=result):
            facts=e.registry(self.c,1)
            self.assertTrue(facts['connectors'][0]['integrity'])
            self.assertEqual([x['code'] for x in facts['findings']],
                ['opportunity_unassessed','possible_n8n_report_contradiction','report_unreadable'])
            self.assertEqual(facts['findings'][1]['runs'],[rid])
            self.c.execute("UPDATE connector_workflow_results SET execution_id='wrong'")
            facts=e.registry(self.c,1)
            self.assertEqual([x['code'] for x in facts['findings']],['connector_integrity','opportunity_unassessed'])

    def test_compact_preserves_counts_and_newest_rows_read_only(self):
        for _ in range(21):self.connector('fixture','failed')
        for n in range(2,24):
            self.c.execute("INSERT INTO opportunities VALUES(?,1,'Fixture','Hypothèse','Test','nouvelle')",(n,))
        for n in range(3,10):
            self.c.execute("INSERT INTO tasks VALUES(?,1,'SENTINEL','prête')",(n,))
        before=self.c.total_changes
        self.c.execute('PRAGMA query_only=ON')
        full=e.registry(self.c,1)
        compact=e.registry(self.c,1,True)
        for key,cap in (('connectors',12),('opportunities',20),('findings',16),('sentinel_tasks',6)):
            self.assertEqual(compact[key],full[key][-cap:])
            self.assertEqual(compact[key+'_omitted'],len(full[key])-cap)
        for key in ('connector_count','opportunity_count','assessed_count','finding_count','review_required'):
            self.assertEqual(compact[key],full[key])
        self.assertEqual(self.c.total_changes,before)

    def test_campaign_summary_filters_and_legacy_callbacks(self):
        campaign={'missions':[{'id':1,'kind':'opportunity'},{'id':2,'kind':'create'}]}
        result=e.campaign_summary(self.c,campaign)
        self.assertEqual(len(result['missions']),1)
        self.assertEqual(result['finding_count'],1)
        self.assertTrue(result['review_required'])
        self.assertIsNone(e.campaign_summary(self.c,{'missions':[]}))
        with patch.object(ca,'assessment',return_value={}) as call:
            self.assertEqual(e.assessment(self.c,{}),{})
            call.assert_called_once_with(self.c,{},intel=e.intel)
        with patch.object(ca,'registry',return_value={}) as call:
            self.assertEqual(e.registry(self.c,1,True),{})
            call.assert_called_once_with(self.c,1,True,intel=e.intel,n8n=e.n8n,hashlib=e.hashlib,
                                         re=e.re,finding=e._finding,assessment=e.assessment,limit=e.LIMIT)
        with patch.object(ca,'campaign_summary',return_value=None) as call:
            self.assertIsNone(e.campaign_summary(self.c,campaign))
            call.assert_called_once_with(self.c,campaign,registry=e.registry,limit=e.LIMIT)


if __name__=='__main__':
    unittest.main()
