"""Commercial follow-up evidence and historical eligibility on temporary SQLite."""
import json
import unittest
from unittest.mock import patch

import commercial as co
import moteur as m
import serveur as s
import test_business as tb
from departments import commercial_followups as cf


class CommercialFollowupDepartmentTests(unittest.TestCase):
    setUp=tb.BusinessTests.setUp
    historical=tb.BusinessTests.historical
    start=tb.BusinessTests.start
    prepare=tb.BusinessTests.prepare
    fixture=tb.BusinessTests.fixture

    def link(self,c,cid,oid,aid):
        co.authorize_followup(c,cid,c.execute('SELECT project FROM commercial_offers WHERE id=?',(oid,)).fetchone()[0],aid,oid)
        mid=m.create(s,c,'Complément documentaire','cloud',aid)
        c.execute("INSERT INTO campaign_missions(campaign,mission,kind,artifact) VALUES(?,?,'commercial',?)",(cid,mid,aid))
        return mid

    def signal(self,c,pid,mid,quote='Les erreurs coûtent du temps.',text=None):
        url='https://fixture.example/document'
        raw={'url':url,'texte':text if text is not None else quote+' '+('Extrait synthétique uniquement. '*8)}
        page=c.execute("INSERT INTO fetched(mission,url,state,content) VALUES(?,?,'reçue',?)",
                       (mid,url,json.dumps(raw))).lastrowid
        proof=co.intel.page_reference(c,mid,page)
        return c.execute('INSERT INTO commercial_signals(project,mission,page,kind,quote,interpretation,proof) VALUES(?,?,?,?,?,?,?)',
            (pid,mid,page,'buyer_problem',quote,'Indice documentaire seulement.',co.intel.canonical(proof))).lastrowid

    def validate(self,c,pid,mid,ids,base):
        return cf.validate_signals(c,pid,mid,{'signal_ids':ids},base,
                                   signal_lookup=co._signal,intel=co.intel,research=co.research)

    def test_eligible_exact_offer_read_only_and_no_automatic_authority(self):
        oid,aid,pid=self.fixture()
        with s.db() as c:
            before=c.total_changes
            c.execute('PRAGMA query_only=ON')
            try:
                offer=co.eligible_followup(c,pid,aid)
                self.assertEqual(offer['id'],oid)
                self.assertFalse(offer['external_authorized'])
                self.assertIsNone(co.eligible_followup(c,pid,None))
                self.assertIsNone(co.eligible_followup(c,pid,aid+999))
                self.assertEqual(c.total_changes,before)
            finally:
                c.execute('PRAGMA query_only=OFF')

    def test_review_and_extra_gaps_block_followup(self):
        oid,aid,pid=self.fixture(review='revise')
        with s.db() as c:
            self.assertIsNone(co.eligible_followup(c,pid,aid))
            c.execute("UPDATE commercial_reviews SET review=? WHERE offer=?",
                      (json.dumps({'verdict':'study_further','gaps':'Étude supplémentaire requise.'}),oid))
            self.assertEqual(co.eligible_followup(c,pid,aid)['id'],oid)
            c.execute("UPDATE artifacts SET content=content||' ' WHERE id=?",(aid,))
            self.assertIsNone(co.eligible_followup(c,pid,aid))

    def test_followup_history_and_outcome(self):
        oid,aid,pid=self.fixture()
        cid=self.prepare(pid,search_cap=0)
        with s.db() as c:
            mid=self.link(c,cid,oid,aid)
            f=co.followup(c,cid)
            self.assertEqual(dict(co.followup_mission(c,mid)),dict(f))
            self.assertEqual(f['base_offer'],oid)
            self.assertIsNone(f['recovery_of'])
            self.assertIsNone(co.eligible_followup(c,pid,aid))
            self.assertEqual(co.followup_outcome(c,mid,f),{'search_attempts':0,'state':'en_cours','legacy_retry_available':False})
            c.execute("UPDATE missions SET state='terminée' WHERE id=?",(mid,))
            self.assertEqual(co.followup_outcome(c,mid,f)['state'],'recherche_non_commencee')

    def test_only_recorded_legacy_retry_is_reusable_once(self):
        oid,aid,pid=self.fixture()
        cid=self.prepare(pid,search_cap=0)
        with s.db() as c:
            mid=self.link(c,cid,oid,aid)
            c.execute("UPDATE missions SET state='terminée' WHERE id=?",(mid,))
            c.execute("UPDATE campaigns SET state='terminé' WHERE id=?",(cid,))
            self.assertIsNone(co.eligible_followup(c,pid,aid))
            c.execute('INSERT INTO commercial_followup_retries(original_campaign,reason) VALUES(?,?)',(cid,'fixture historique'))
            self.assertEqual(co.eligible_followup(c,pid,aid)['recovery_of'],cid)
            self.assertTrue(co.followup_outcome(c,mid,co.followup(c,cid))['legacy_retry_available'])
        retry=self.prepare(pid,search_cap=0)
        with s.db() as c:
            co.authorize_followup(c,retry,pid,aid,oid)
            f=co.followup(c,retry)
            self.assertEqual((f['base_offer'],f['recovery_of']),(oid,cid))
            self.assertIsNone(co.eligible_followup(c,pid,aid))
            self.assertFalse(co.followup_outcome(c,mid,co.followup(c,cid))['legacy_retry_available'])

    def test_new_documentary_signal_and_retention_of_historical_ids(self):
        oid,aid,pid=self.fixture()
        cid=self.prepare(pid,search_cap=0)
        with s.db() as c:
            mid=self.link(c,cid,oid,aid)
            base=dict(c.execute('SELECT * FROM commercial_offers WHERE id=?',(oid,)).fetchone())
            old=self.signal(c,pid,base['mission'])
            duplicate=self.signal(c,pid,mid)
            short=self.signal(c,pid,mid,quote='Extrait bref.',text='Extrait bref.')
            new=self.signal(c,pid,mid,quote='Un nouveau besoin est décrit.')
            plan=json.loads(base['plan']);plan['signal_ids']=[old]
            base['plan']=json.dumps(plan)
            for ids in ([old],[duplicate],[short]):
                with self.subTest(ids=ids),self.assertRaisesRegex(ValueError,'nouvel indice'):
                    self.validate(c,pid,mid,ids,base)
            with self.assertRaisesRegex(ValueError,'Conserver les signaux historiques'):
                self.validate(c,pid,mid,[new],base)
            before=c.total_changes
            ids,snapshot=self.validate(c,pid,mid,[old,new],base)
            self.assertEqual(ids,[old,new])
            self.assertEqual(snapshot,plan)
            self.assertEqual(c.total_changes,before)

    def test_invalid_signal_ids_fail_before_lookup(self):
        with s.db() as c:
            for ids in (None,[],[True],[0],[9007199254740992],[1,1],list(range(1,12))):
                with self.subTest(ids=ids),patch.object(co,'_signal',side_effect=AssertionError('no lookup')):
                    with self.assertRaisesRegex(ValueError,'IDs de signaux invalides'):
                        self.validate(c,1,1,ids,{'plan':'{}'})

    def test_legacy_callbacks(self):
        with s.db() as c:
            with patch.object(cf,'followup',return_value={'fixture':True}) as call:
                self.assertEqual(co.followup(c,1),{'fixture':True})
                call.assert_called_once_with(c,1)
            with patch.object(cf,'followup_mission',return_value=None) as call:
                self.assertIsNone(co.followup_mission(c,1))
                call.assert_called_once_with(c,1,followup=co.followup)
            with patch.object(cf,'eligible_followup',return_value=None) as call:
                self.assertIsNone(co.eligible_followup(c,1,2))
                call.assert_called_once_with(c,1,2,project_status=co.project_status)
            with patch.object(cf,'followup_outcome',return_value={'fixture':True}) as call:
                self.assertEqual(co.followup_outcome(c,1,{}),{'fixture':True})
                call.assert_called_once_with(c,1,{})


if __name__=='__main__':
    unittest.main()
