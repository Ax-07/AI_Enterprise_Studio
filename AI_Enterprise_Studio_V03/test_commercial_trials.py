"""Observation protocol lifecycle contracts on the real temporary database."""
import json
import unittest
from unittest.mock import patch

import business as b
import serveur as s
import test_business as tb
from departments import commercial_trials as ct


class CommercialTrialTests(unittest.TestCase):
    setUp=tb.BusinessTests.setUp
    historical=tb.BusinessTests.historical
    start=tb.BusinessTests.start
    prepare=tb.BusinessTests.prepare
    fixture=tb.BusinessTests.fixture
    grant_body=tb.BusinessTests.grant_body
    authorize=tb.BusinessTests.authorize
    observation=tb.BusinessTests.observation
    T=tb.BusinessTests.T

    def test_read_only_state_and_exact_time_boundaries(self):
        oid,aid,pid=self.fixture()
        tid=self.authorize(oid)
        with s.db() as c:
            row=b.trial_row(c,tid)
            before=c.total_changes
            c.execute('PRAGMA query_only=ON')
            try:
                for t,state in ((self.T-1,'clock_error'),(self.T,'open'),
                                (self.T+86399,'open'),(self.T+86400,'expired')):
                    self.assertEqual(b.trial_state(c,row,t),state)
                    self.assertEqual(b.trial_status(c,row,t)['effective_state'],state)
                self.assertEqual(c.total_changes,before)
            finally:
                c.execute('PRAGMA query_only=OFF')

    def test_threshold_does_not_complete_sample_or_certify_demand(self):
        oid,aid,pid=self.fixture()
        tid=self.authorize(oid)
        with s.db() as c:
            b.observe(c,self.observation(tid),self.T+2)
            v=b.trial_status(c,b.trial_row(c,tid),self.T+2)
            self.assertEqual(v['effective_state'],'open')
            self.assertTrue(v['threshold_reached'])
            self.assertFalse(v['sample_complete'])
            self.assertEqual((v['observations'],v['positive']),(1,1))
            self.assertIn('non vérifiées',v['classification'])
            self.assertIn('aucun verdict automatique',v['classification'])
            b.observe(c,self.observation(tid,2,outcome='no_interest'),self.T+2)
            v=b.trial_status(c,b.trial_row(c,tid),self.T+2)
            self.assertTrue(v['sample_complete'])
            self.assertEqual(v['effective_state'],'sample_complete')
            self.assertEqual((v['observations'],v['positive']),(2,1))
            self.assertEqual([x['outcome'] for x in v['items']],['interest','no_interest'])
            with self.assertRaises(ValueError):
                b.observe(c,self.observation(tid,3),self.T+2)
            report=b.status(c,self.T+2)
            self.assertFalse(report['external_authorized'])
            self.assertEqual(report['verified_live_cents'],0)
            self.assertEqual(report['receipts'],[])

    def test_expiry_and_sample_completion_precede_reference_check(self):
        oid,aid,pid=self.fixture()
        tid=self.authorize(oid)
        with s.db() as c:
            row=b.trial_row(c,tid)
            for i in (1,2):b.observe(c,self.observation(tid,i),self.T+2)
            c.execute("UPDATE artifacts SET content=content||' ' WHERE id=?",(aid,))
            with patch.object(b,'gate',side_effect=AssertionError('unexpected qualification')):
                self.assertEqual(b.trial_state(c,row,self.T+2),'sample_complete')
                self.assertEqual(b.trial_state(c,row,self.T+86400),'expired')
                self.assertEqual(b.trial_state(c,row,self.T-1),'clock_error')
            b.close(c,{'confirm':True,'trial':tid},self.T+2)
            closed=b.trial_row(c,tid)
            self.assertEqual(closed['close_reason'],'sample_complete')
            self.assertEqual(b.trial_state(c,closed,self.T-1),'closed')

    def test_changed_reference_and_qualification_error_fail_closed(self):
        oid,aid,pid=self.fixture()
        tid=self.authorize(oid)
        with s.db() as c:
            row=b.trial_row(c,tid)
            for error in (ValueError,KeyError,TypeError,AttributeError):
                with patch.object(b,'gate',side_effect=error('fixture')):
                    self.assertEqual(b.trial_state(c,row,self.T),'reference_changed')
            c.execute("UPDATE artifacts SET content=content||' ' WHERE id=?",(aid,))
            self.assertEqual(b.trial_state(c,row,self.T),'reference_changed')
            with self.assertRaises(ValueError):b.observe(c,self.observation(tid),self.T+2)
            self.assertEqual(b.trial_status(c,row,self.T)['observations'],0)
            b.close(c,{'confirm':True,'trial':tid},self.T+2)
            self.assertEqual(b.trial_row(c,tid)['close_reason'],'reference_changed')

    def test_owner_revocation_and_pseudonymous_observations(self):
        oid,aid,pid=self.fixture()
        tid=self.authorize(oid)
        with s.db() as c:
            for changes in ({'consent_attested':1},{'consent_attested':False},
                            {'evidence_ref':'opaque-participant-1'},
                            {'outcome':'paid_order'},{'observed_at':self.T+3}):
                with self.subTest(changes=changes),self.assertRaises(ValueError):
                    b.observe(c,self.observation(tid,**changes),self.T+2)
            b.observe(c,self.observation(tid),self.T+2)
            with self.assertRaises(ValueError):
                b.observe(c,self.observation(tid,2,evidence_ref='opaque-evidence-1'),self.T+2)
            b.close(c,{'confirm':True,'trial':tid},self.T+2)
            row=b.trial_row(c,tid)
            self.assertEqual(row['close_reason'],'owner_revoked')
            v=b.trial_status(c,row,self.T+2)
            self.assertEqual(v['effective_state'],'closed')
            self.assertEqual(v['observations'],1)
            self.assertNotIn('opaque-participant-1',json.dumps(v))
            self.assertNotIn('opaque-evidence-1',json.dumps(v))
            self.assertEqual(v['items'][0]['participant_hash'],b.opaque('opaque-participant-1'))
            with self.assertRaises(ValueError):b.close(c,{'confirm':True,'trial':tid},self.T+3)

    def test_historical_facades_and_callbacks(self):
        oid,aid,pid=self.fixture()
        tid=self.authorize(oid)
        with s.db() as c:
            row=b.trial_row(c,tid)
            with patch.object(ct,'trial_state',return_value='fixture') as state:
                self.assertEqual(b.trial_state(c,row,self.T),'fixture')
                state.assert_called_once_with(c,row,self.T,gate=b.gate,offer_row=b.offer_row,digest=b.digest,frozen=b.frozen)
            with patch.object(ct,'trial_status',return_value={'fixture':True}) as status:
                self.assertEqual(b.trial_status(c,row,self.T),{'fixture':True})
                status.assert_called_once_with(c,row,self.T,trial_state=b.trial_state,json=b.json)
            with patch.object(b,'trial_state',return_value='fixture') as state:
                self.assertEqual(b.trial_status(c,row,self.T)['effective_state'],'fixture')
                state.assert_called_once_with(c,row,self.T)


if __name__=='__main__':
    unittest.main()
