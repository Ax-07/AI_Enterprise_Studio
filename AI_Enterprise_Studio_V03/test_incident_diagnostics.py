"""Incident diagnosis and recovery eligibility on isolated SQLite fixtures."""
import sqlite3
import unittest
from unittest.mock import patch

import incidents as i
from departments import incident_diagnostics as diag


class IncidentDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:')
        self.c.row_factory=sqlite3.Row
        self.addCleanup(self.c.close)
        self.c.executescript("""
            CREATE TABLE missions(id INTEGER PRIMARY KEY,error TEXT,state TEXT,mode TEXT,engine TEXT);
            CREATE TABLE campaigns(id INTEGER PRIMARY KEY,state TEXT,budget INTEGER);
            CREATE TABLE campaign_missions(campaign INTEGER,mission INTEGER);
            CREATE TABLE tasks(id INTEGER PRIMARY KEY,mission INTEGER,state TEXT,parent INTEGER,agent TEXT,turns INTEGER);
            CREATE TABLE ledger(id INTEGER PRIMARY KEY,mission INTEGER,state TEXT,actual INTEGER,
                reserved INTEGER,diagnostic TEXT,stage INTEGER,agent TEXT);
            INSERT INTO missions VALUES(1,'ORION : appel OpenAI non confirmé; réservation conservée. HTTP 503',
                'bloquée','cloud','dynamic');
            INSERT INTO campaigns VALUES(1,'bloqué',200);
            INSERT INTO campaign_missions VALUES(1,1);
            INSERT INTO tasks VALUES(1,1,'prête',NULL,'ORION',1);
            INSERT INTO ledger VALUES(1,1,'à rapprocher',NULL,100,'HTTP 503',1,'ORION');
        """)
        i.init(self.c)
        self.cfg={'turn_limit':3,'call_limit':2,'mission_budget':200,'budget':200}

    def test_diagnostic_categories_and_no_automatic_permission(self):
        cases=[
            ('bloquée','Budget logiciel insuffisant pour réserver cet appel.','budget'),
            ('bloquée','Budget de mission insuffisant pour réserver cet appel.','budget'),
            ('bloquée','Enveloppe Autopilote insuffisante pour réserver cet appel.','budget'),
            ('bloquée','Clé OpenAI manquante.','configuration'),
            ('bloquée','Plafond de tours atteint pour la tâche #42','limit'),
            ('bloquée','Plafond des appels IA de mission atteint.','limit'),
            ('bloquée','Plafond d’actions de mission atteint','limit'),
            ('bloquée','Trois outils refusés/échoués de suite sur tâche #42','repeated_failure'),
            ('bloquée','Action identique répétée trois fois; tâche #42','repeated_failure'),
            ('bloquée','Tâches non résolues.','dependency'),
            ('bloquée','HTTP 503','unknown'),('bloquée',None,'unknown')]
        for state,error,category in cases:
            with self.subTest(error=error):
                self.assertEqual(i.classify(state,error,0,0),{'category':category,
                    'pending_requests':0,'unreconciled_calls':0,'automatic_retry_authorized':False})

    def test_diagnostic_priority(self):
        error='Clé OpenAI manquante'
        for state,pending,unreconciled,category in (
            ('interrompue',1,2,'decision'),('en attente',0,2,'decision'),
            ('interrompue',0,2,'interrupted'),('bloquée',0,2,'unreconciled'),
            ('bloquée',0,0,'configuration')):
            self.assertEqual(i.classify(state,error,pending,unreconciled),
                {'category':category,'pending_requests':pending,'unreconciled_calls':unreconciled,
                 'automatic_retry_authorized':False})

    def test_exact_eligible_and_read_only(self):
        before=self.c.total_changes
        self.c.execute('PRAGMA query_only=ON')
        self.assertEqual(i.eligible(self.c,1,self.cfg),
            {'campaign':1,'mission':1,'task':1,'ledger':1,'diagnostic':'HTTP 503'})
        self.assertEqual(self.c.total_changes,before)
        self.assertIsNone(i.eligible(self.c,999,self.cfg))

    def test_mission_campaign_and_provider_guards(self):
        updates=[
            "UPDATE missions SET state='en cours'",
            "UPDATE missions SET mode='demo'",
            "UPDATE missions SET engine='legacy'",
            "UPDATE campaigns SET state='actif'",
            "UPDATE ledger SET actual=100",
            "UPDATE ledger SET state='mesuré'",
            "UPDATE ledger SET diagnostic='HTTP 429'",
            "UPDATE ledger SET diagnostic='timeout'",
            "UPDATE ledger SET stage=99",
            "UPDATE ledger SET agent='ATLAS'",
            "UPDATE missions SET error='HTTP 503'",
            "UPDATE tasks SET turns=2",
            "UPDATE tasks SET state='terminée'"]
        for sql in updates:
            with self.subTest(sql=sql):
                self.c.execute('SAVEPOINT fixture')
                self.c.execute(sql)
                self.assertIsNone(i.eligible(self.c,1,self.cfg))
                self.c.execute('ROLLBACK TO fixture')
                self.c.execute('RELEASE fixture')

    def test_only_exact_transient_diagnostics(self):
        for value in ('HTTP 502','HTTP 503','HTTP 504','HTTP 429','HTTP 401','timeout','HTTP 503 extra'):
            self.c.execute('UPDATE ledger SET diagnostic=?',(value,))
            self.c.execute('UPDATE missions SET error=?',
                ('ORION : appel OpenAI non confirmé; réservation conservée. '+value,))
            self.assertEqual(i.eligible(self.c,1,self.cfg) is not None,value in i.TRANSIENT)

    def test_budget_and_call_bounds_with_reservations_preserved(self):
        for key,value in (('call_limit',1),('mission_budget',199),('budget',199)):
            self.assertIsNone(i.eligible(self.c,1,{**self.cfg,key:value}))
        self.c.execute('UPDATE campaigns SET budget=199')
        self.assertIsNone(i.eligible(self.c,1,self.cfg))
        self.c.execute('UPDATE campaigns SET budget=200')
        self.c.execute("INSERT INTO ledger VALUES(2,NULL,'à rapprocher',NULL,1,'fixture',NULL,NULL)")
        self.assertIsNone(i.eligible(self.c,1,self.cfg))
        self.assertIsNotNone(i.eligible(self.c,1,{**self.cfg,'budget':201}))
        self.assertIsNone(self.c.execute('SELECT actual FROM ledger WHERE id=1').fetchone()[0])

    def test_pending_dependency_and_record_once(self):
        self.c.execute("INSERT INTO tasks VALUES(2,1,'prête',1,'NEXUS',0)")
        self.assertIsNone(i.eligible(self.c,1,self.cfg))
        self.c.execute("UPDATE tasks SET state='terminée' WHERE id=2")
        i.record(self.c,1,self.cfg)
        self.assertEqual(len(i.history(self.c,1)),1)
        self.assertEqual(i.history(self.c,1)[0]['ledger'],1)
        self.assertIsNone(i.eligible(self.c,1,self.cfg))
        with self.assertRaisesRegex(ValueError,'Incident non éligible'):
            i.record(self.c,1,self.cfg)
        self.assertEqual(self.c.execute('SELECT reserved FROM ledger WHERE id=1').fetchone()[0],100)
        self.assertEqual(self.c.execute('SELECT state FROM missions WHERE id=1').fetchone()[0],'bloquée')

    def test_live_legacy_callbacks(self):
        with patch.object(diag,'classify',return_value={'fixture':True}) as call:
            self.assertEqual(i.classify('bloquée','',0,0),{'fixture':True})
            call.assert_called_once_with('bloquée','',0,0,re=i.re)
        with patch.object(diag,'eligible',return_value=None) as call:
            self.assertIsNone(i.eligible(self.c,1,self.cfg))
            call.assert_called_once_with(self.c,1,self.cfg,transient=i.TRANSIENT)
        with patch.object(i,'TRANSIENT',('HTTP 502',)):
            self.assertIsNone(i.eligible(self.c,1,self.cfg))


if __name__=='__main__':
    unittest.main()
