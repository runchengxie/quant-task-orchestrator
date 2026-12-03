"""Opt-in local task cards; external runtimes retain execution ownership."""
import json
import secrets
from datetime import UTC, datetime

from .contracts import canonical, exact, identifier

SCHEMA = """
CREATE TABLE IF NOT EXISTS task_cards(
 id TEXT PRIMARY KEY, title TEXT NOT NULL, criteria TEXT NOT NULL,
 reviewer TEXT NOT NULL, state TEXT NOT NULL, holder TEXT, token TEXT,
 generation INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS task_receipts(
 seq INTEGER PRIMARY KEY AUTOINCREMENT, card_id TEXT NOT NULL,
 generation INTEGER NOT NULL, actor TEXT NOT NULL, kind TEXT NOT NULL,
 payload TEXT NOT NULL, created TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS task_receipts_no_update BEFORE UPDATE ON task_receipts
 BEGIN SELECT RAISE(ABORT, 'APPEND_ONLY_RECEIPTS'); END;
CREATE TRIGGER IF NOT EXISTS task_receipts_no_delete BEFORE DELETE ON task_receipts
 BEGIN SELECT RAISE(ABORT, 'APPEND_ONLY_RECEIPTS'); END;
"""


def text(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 8192:
        raise ValueError('INVALID_CARD_TEXT')
    return value


def strings(values):
    if not isinstance(values, list) or not 1 <= len(values) <= 100:
        raise ValueError('INVALID_CARD_LIST')
    return [text(value) for value in values]


class HandoffStore:
    def _card_row(self, card_id):
        row = self.db.execute('SELECT * FROM task_cards WHERE id=?', (identifier(card_id),)).fetchone()
        if row is None:
            raise ValueError('CARD_NOT_FOUND')
        return row

    def _card_receipt(self, row, actor, kind, payload):
        self.db.execute(
            'INSERT INTO task_receipts(card_id,generation,actor,kind,payload,created) VALUES(?,?,?,?,?,?)',
            (row['id'], row['generation'], actor, kind, canonical(payload), datetime.now(UTC).isoformat()))

    def card(self, card_id):
        result = dict(self._card_row(card_id))
        result.pop('token')
        result['criteria'] = json.loads(result['criteria'])
        result['schema'] = 'quant.task_card.v1'
        result['receipts'] = [dict(row) for row in self.db.execute(
            'SELECT seq,generation,actor,kind,payload,created FROM task_receipts WHERE card_id=? ORDER BY seq',
            (card_id,))]
        for receipt in result['receipts']:
            receipt['payload'] = json.loads(receipt['payload'])
        return result

    def create_card(self, card_id, title, criteria, reviewer):
        identifier(card_id)
        identifier(reviewer)
        text(title)
        strings(criteria)
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            if self.db.execute('SELECT 1 FROM task_cards WHERE id=?', (card_id,)).fetchone():
                raise ValueError('CARD_EXISTS')
            self.db.execute('INSERT INTO task_cards(id,title,criteria,reviewer,state) VALUES(?,?,?,?,?)',
                            (card_id, title, canonical(criteria), reviewer, 'OPEN'))
            self._card_receipt(self._card_row(card_id), reviewer, 'created',
                               {'title': title, 'criteria': criteria})
        return self.card(card_id)

    def claim_card(self, card_id, worker):
        identifier(worker)
        token = secrets.token_urlsafe(32)
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            row = self._card_row(card_id)
            if row['state'] != 'OPEN' or worker == row['reviewer']:
                raise ValueError('CARD_NOT_CLAIMABLE')
            self.db.execute("UPDATE task_cards SET state='CLAIMED',holder=?,token=?,generation=generation+1 WHERE id=?",
                            (worker, token, card_id))
            self._card_receipt(self._card_row(card_id), worker, 'claimed', {})
        return {'card': self.card(card_id), 'token': token}

    def card_action(self, card_id, worker, token, action, payload):
        identifier(worker)
        if action == 'progress':
            exact(payload, {'summary'})
        elif action == 'submit':
            exact(payload, {'summary', 'artifacts', 'checks'})
            strings(payload['artifacts'])
            strings(payload['checks'])
        else:
            raise ValueError('INVALID_CARD_ACTION')
        text(payload['summary'])
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            row = self._card_row(card_id)
            if (row['state'] != 'CLAIMED' or row['holder'] != worker
                    or not isinstance(token, str) or not token.isascii()
                    or not secrets.compare_digest(row['token'], token)):
                raise ValueError('STALE_OR_UNAUTHORIZED_CLAIM')
            self._card_receipt(row, worker, action, payload)
            if action == 'submit':
                self.db.execute("UPDATE task_cards SET state='SUBMITTED',token=NULL WHERE id=?", (card_id,))
        return self.card(card_id)

    def review_card(self, card_id, reviewer, action, reason, expected_generation):
        identifier(reviewer)
        text(reason)
        if type(expected_generation) is not int or expected_generation < 1:
            raise ValueError('INVALID_CARD_GENERATION')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            row = self._card_row(card_id)
            valid = (action in {'accept', 'reject'} and row['state'] == 'SUBMITTED') or (
                action == 'recover' and row['state'] == 'CLAIMED')
            if (row['reviewer'] != reviewer or not valid
                    or row['generation'] != expected_generation):
                raise ValueError('INVALID_CARD_REVIEW')
            self._card_receipt(row, reviewer, action, {'reason': reason})
            state = 'ACCEPTED' if action == 'accept' else 'OPEN'
            self.db.execute('UPDATE task_cards SET state=?,holder=NULL,token=NULL WHERE id=?', (state, card_id))
        return self.card(card_id)
