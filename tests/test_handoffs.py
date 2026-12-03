import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from quant_task_orchestrator.store import Store


class HandoffsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'state.sqlite'
        with Store(self.path) as store:
            store.create_card('task', 'Synthetic check', ['check output'], 'reviewer')

    def test_restart_reject_recover_accept(self):
        with Store(self.path) as store:
            first = store.claim_card('task', 'worker-a')
            with self.assertRaises(ValueError):
                store.card_action('task', 'worker-b', first['token'], 'progress', {'summary': 'x'})
            store.card_action('task', 'worker-a', first['token'], 'submit',
                              {'summary': 'done', 'artifacts': ['synthetic:output'], 'checks': ['passed']})
            with self.assertRaises(ValueError):
                store.review_card('task', 'worker-a', 'accept', 'self review', store.card('task')['generation'])
            store.review_card('task', 'reviewer', 'reject', 'needs another check', store.card('task')['generation'])
        with Store(self.path) as store:
            second = store.claim_card('task', 'worker-b')
            with self.assertRaises(ValueError):
                store.card_action('task', 'worker-a', first['token'], 'progress', {'summary': 'late'})
            store.review_card('task', 'reviewer', 'recover', 'worker stopped', store.card('task')['generation'])
            with self.assertRaises(ValueError):
                store.card_action('task', 'worker-b', second['token'], 'progress', {'summary': 'late'})
            third = store.claim_card('task', 'worker-b')
            store.card_action('task', 'worker-b', third['token'], 'submit',
                              {'summary': 'verified', 'artifacts': ['synthetic:output'], 'checks': ['passed']})
            store.review_card('task', 'reviewer', 'accept', 'criteria checked', store.card('task')['generation'])
            self.assertEqual(store.card('task')['state'], 'ACCEPTED')
            self.assertEqual(len(store.card('task')['receipts']), 9)

    def test_concurrent_single_holder(self):
        def claim(worker):
            with Store(self.path) as store:
                try:
                    store.claim_card('task', worker)
                    return True
                except ValueError:
                    return False
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(claim, ['one', 'two'])), 1)

    def test_schema_and_transition(self):
        with Store(self.path) as store:
            claim = store.claim_card('task', 'worker')
            for action, payload in [('submit', {'summary': 'missing'}),
                                    ('progress', {'summary': ''}), ('accept', {})]:
                with self.assertRaises(ValueError):
                    store.card_action('task', 'worker', claim['token'], action, payload)
            with self.assertRaises(ValueError):
                store.review_card('task', 'reviewer', 'accept', 'premature', store.card('task')['generation'])
            self.assertEqual(len(store.card('task')['receipts']), 2)

    def test_receipts_append_only_and_tokens_private(self):
        import sqlite3
        with Store(self.path) as store:
            claim = store.claim_card('task', 'worker')
            self.assertNotIn(claim['token'], str(store.card('task')))
            for sql in ['DELETE FROM task_receipts', "UPDATE task_receipts SET actor='other'"]:
                with self.assertRaises(sqlite3.IntegrityError):
                    with store.db:
                        store.db.execute(sql)

    def test_cli_roundtrip(self):
        import contextlib
        import io
        import json
        from quant_task_orchestrator.cli import main
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(main(['--database', str(self.path), 'card', 'claim', 'task',
                                   '--actor', 'cli-worker']), 0)
        self.assertTrue(json.loads(output.getvalue())['token'])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(['--database', str(self.path), 'card', 'show', 'task']), 0)

    def test_synthetic_demo(self):
        import runpy
        demo = runpy.run_path('examples/handoffs.py')
        result = demo['run'](Path(self.tmp.name) / 'demo.sqlite')
        self.assertEqual(result['state'], 'ACCEPTED')
        self.assertEqual({r['actor'] for r in result['receipts']},
                         {'reviewer', 'worker-a', 'worker-b'})

    def test_accepted_is_terminal_and_unicode_token_rejected(self):
        with Store(self.path) as store:
            claim = store.claim_card('task', 'worker')
            with self.assertRaises(ValueError):
                store.card_action('task', 'worker', '秘密', 'progress', {'summary': 'bad token'})
            store.card_action('task', 'worker', claim['token'], 'submit',
                              {'summary': 'done', 'artifacts': ['synthetic:value'], 'checks': ['passed']})
            store.review_card('task', 'reviewer', 'accept', 'verified', store.card('task')['generation'])
            for action in ('reject', 'recover', 'accept'):
                with self.assertRaises(ValueError):
                    store.review_card('task', 'reviewer', action, 'too late', store.card('task')['generation'])
            with self.assertRaises(ValueError):
                store.claim_card('task', 'worker')
            with self.assertRaises(ValueError):
                store.create_card('task', 'changed', ['different criterion'], 'reviewer')

    def test_stale_reviews_cannot_affect_new_generation(self):
        with Store(self.path) as old, Store(self.path) as current:
            first = old.claim_card('task', 'worker-a')
            generation = first['card']['generation']
            old.review_card('task', 'reviewer', 'recover', 'stopped', generation)
            second = current.claim_card('task', 'worker-b')
            with self.assertRaises(ValueError):
                old.review_card('task', 'reviewer', 'recover', 'delayed', generation)
            current.card_action('task', 'worker-b', second['token'], 'submit',
                                {'summary': 'done', 'artifacts': ['synthetic:x'], 'checks': ['passed']})
            for action in ('accept', 'reject'):
                with self.assertRaises(ValueError):
                    old.review_card('task', 'reviewer', action, 'delayed', generation)
            self.assertEqual(current.card('task')['state'], 'SUBMITTED')
            current.review_card('task', 'reviewer', 'accept', 'verified',
                                second['card']['generation'])

    def test_same_worker_old_token_and_invalid_review_generation(self):
        with Store(self.path) as old, Store(self.path) as current:
            first = old.claim_card('task', 'worker')
            for generation in (None, True, 0, -1, 1.0, '1'):
                with self.assertRaises(ValueError):
                    old.review_card('task', 'reviewer', 'recover', 'invalid', generation)
            old.review_card('task', 'reviewer', 'recover', 'restart worker', 1)
            second = current.claim_card('task', 'worker')
            for action, payload in [('progress', {'summary': 'late'}),
                                    ('submit', {'summary': 'late', 'artifacts': ['x'], 'checks': ['x']})]:
                with self.assertRaises(ValueError):
                    old.card_action('task', 'worker', first['token'], action, payload)
            current.card_action('task', 'worker', second['token'], 'progress', {'summary': 'current'})
            self.assertEqual(current.card('task')['receipts'][-1]['payload']['summary'], 'current')
