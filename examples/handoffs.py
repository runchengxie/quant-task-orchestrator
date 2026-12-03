"""Synthetic two-worker handoff, restart and explicit review. Pass an external DB path."""
import sys
from quant_task_orchestrator.store import Store


def run(path):
    with Store(path) as store:
        store.create_card('synthetic-check', 'Verify synthetic result', ['Result equals 4'], 'reviewer')
        claim = store.claim_card('synthetic-check', 'worker-a')
        store.card_action('synthetic-check', 'worker-a', claim['token'], 'progress',
                          {'summary': 'Prepared synthetic input: 2 + 2'})
        store.review_card('synthetic-check', 'reviewer', 'recover',
                          'Worker A stopped after preparation', claim['card']['generation'])
    # A fresh connection models coordinator restart. Worker B executes externally.
    with Store(path) as store:
        claim = store.claim_card('synthetic-check', 'worker-b')
        result = 2 + 2
        store.card_action('synthetic-check', 'worker-b', claim['token'], 'submit',
                          {'summary': f'Synthetic result: {result}',
                           'artifacts': ['synthetic:inline-result-4'], 'checks': ['2 + 2 == 4']})
    with Store(path) as store:
        card = store.card('synthetic-check')
        assert card['state'] == 'SUBMITTED'
        assert card['receipts'][-1]['payload']['summary'] == 'Synthetic result: 4'
        return store.review_card('synthetic-check', 'reviewer', 'accept',
                                 'Reviewed synthetic arithmetic against criterion', card['generation'])


if __name__ == '__main__':
    import json
    print(json.dumps(run(sys.argv[1]), indent=2))
