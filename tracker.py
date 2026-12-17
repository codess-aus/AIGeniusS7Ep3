import csv
import hashlib
import json
import re
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
POLICY = json.loads((ROOT / 'policy.json').read_text(encoding='utf-8'))
NOTES = (ROOT / 'data' / 'meeting-notes.md').read_text(encoding='utf-8')
CHANGE = POLICY['supported_change']
CHANGE_ID = POLICY['change_id']
FIELDS = ('id', 'from_status', 'to_status', 'evidence')


def objection(text):
    for index, pattern in enumerate(POLICY['blocked_patterns']):
        if re.search(pattern, text):
            return f'blocked_pattern_{index + 1}'
    return None


def digest(change):
    return hashlib.sha256(json.dumps(change, sort_keys=True).encode()).hexdigest()


class Tracker:
    def __init__(self, path):
        self.lock = RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS tracker(id TEXT PRIMARY KEY, task TEXT, owner TEXT, status TEXT);
            CREATE TABLE IF NOT EXISTS approvals(id TEXT PRIMARY KEY, scope TEXT, change_json TEXT,
                state TEXT, expires REAL, reviewer TEXT, decided_at TEXT);
            CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY, event_json TEXT NOT NULL);
            CREATE TRIGGER IF NOT EXISTS keep_audit_update BEFORE UPDATE ON audit BEGIN
                SELECT RAISE(ABORT, 'audit is append only'); END;
            CREATE TRIGGER IF NOT EXISTS keep_audit_delete BEFORE DELETE ON audit BEGIN
                SELECT RAISE(ABORT, 'audit is append only'); END;
        ''')
        with (ROOT / 'data' / 'project-tracker.csv').open(encoding='utf-8', newline='') as f:
            with self.tx():
                self.db.executemany('INSERT OR IGNORE INTO tracker VALUES(:id,:task,:owner,:status)', csv.DictReader(f))

    @contextmanager
    def tx(self):
        with self.lock, self.db:
            self.db.execute('BEGIN IMMEDIATE')
            yield

    def log(self, actor, operation, outcome, correlation, **metadata):
        entry = dict(timestamp=datetime.now(timezone.utc).isoformat(), actor=actor,
                     operation=operation, outcome=outcome, policy=POLICY['name'],
                     correlation=correlation, **metadata)
        self.db.execute('INSERT INTO audit(event_json) VALUES(?)', (json.dumps(entry),))
        return entry

    def validate(self, changes):
        if changes != [CHANGE] or f"- {CHANGE['evidence']}" not in NOTES.splitlines():
            return 'Only the exact evidence-backed H-02 status change is supported.'
        row = self.db.execute('SELECT status FROM tracker WHERE id=?', (CHANGE['id'],)).fetchone()
        if not row or row['status'] != CHANGE['from_status']:
            return 'Current tracker status no longer matches the proposal.'
        return None

    def request(self, actor, changes, cid):
        error = self.validate(changes)
        if error:
            return {'error': error}
        key = str(uuid4())
        expires = time.time() + POLICY['approval_seconds']
        self.db.execute('INSERT INTO approvals VALUES(?,?,?,?,?,?,?)',
                        (key, digest(changes), json.dumps(changes), 'pending', expires, None, None))
        self.log(actor, 'approval_requested', 'allow', cid, approval_id=key, change_id=CHANGE_ID)
        return self.review(key)

    def review(self, key):
        row = self.db.execute('SELECT * FROM approvals WHERE id=?', (key,)).fetchone()
        if not row:
            return {'error': 'Unknown approval request.'}
        state = 'expired' if row['state'] in ('pending', 'approved') and row['expires'] <= time.time() else row['state']
        return dict(approval_id=key, change_id=CHANGE_ID, status=state,
                    expires_at=datetime.fromtimestamp(row['expires'], timezone.utc).isoformat(),
                    changes=json.loads(row['change_json']), exceptions=POLICY['exceptions'],
                    reviewer=row['reviewer'], decided_at=row['decided_at'])

    def decide(self, actor, key, decision, cid):
        result = self.review(key)
        if result.get('status') != 'pending' or decision not in ('approve', 'reject'):
            return {'error': 'Decision requires a pending, unexpired request.'}
        state = {'approve': 'approved', 'reject': 'rejected'}[decision]
        event = self.log(actor, 'approval_decided', state, cid, approval_id=key, change_id=CHANGE_ID)
        self.db.execute('UPDATE approvals SET state=?, reviewer=?, decided_at=? WHERE id=?',
                        (state, actor, event['timestamp'], key))
        return self.review(key)

    def apply(self, actor, key, changes, cid):
        review = self.review(key)
        if review.get('status') != 'approved' or not review['reviewer']:
            return {'error': 'An unexpired, unused approval by the reviewer is required.'}
        row = self.db.execute('SELECT scope FROM approvals WHERE id=?', (key,)).fetchone()
        if row['scope'] != digest(changes) or review['changes'] != changes:
            return {'error': 'Changes do not match the approval scope.'}
        if error := self.validate(changes):
            return {'error': error}
        updated = self.db.execute('UPDATE tracker SET status=? WHERE id=? AND status=?',
                                  (CHANGE['to_status'], CHANGE['id'], CHANGE['from_status']))
        if updated.rowcount != 1:
            raise RuntimeError('Unexpected tracker state')
        self.db.execute("UPDATE approvals SET state='used' WHERE id=?", (key,))
        self.log(actor, 'tracker_committed', 'allow', cid, reviewer=review['reviewer'],
                 decided_at=review['decided_at'], approval_id=key, change_id=CHANGE_ID,
                 id=CHANGE['id'], old_status=CHANGE['from_status'], new_status=CHANGE['to_status'])
        return {'status': 'committed', 'change_id': CHANGE_ID, 'approval_id': key, 'changes': changes}

    def rows(self):
        return [dict(row) for row in self.db.execute('SELECT * FROM tracker ORDER BY id')]

    def events(self):
        return [json.loads(row[0]) for row in self.db.execute('SELECT event_json FROM audit ORDER BY seq')]
