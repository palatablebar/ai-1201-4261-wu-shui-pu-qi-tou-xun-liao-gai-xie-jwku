from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
import time

from .schema import ContractError, checksum, encode


DDL = '''
CREATE TABLE IF NOT EXISTS heads (id INTEGER PRIMARY KEY CHECK (id=1), revision INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS releases (
    revision INTEGER PRIMARY KEY, parent INTEGER NOT NULL, restored_from INTEGER,
    reason TEXT NOT NULL, published INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS profiles (
    stage TEXT NOT NULL, revision INTEGER NOT NULL, digest TEXT NOT NULL, rows TEXT NOT NULL,
    PRIMARY KEY (stage, revision));
CREATE TABLE IF NOT EXISTS bindings (
    release INTEGER NOT NULL REFERENCES releases(revision), stage TEXT NOT NULL, profile INTEGER NOT NULL,
    PRIMARY KEY (release, stage), FOREIGN KEY (stage, profile) REFERENCES profiles(stage, revision));
CREATE TABLE IF NOT EXISTS postings (
    stage TEXT NOT NULL, profile INTEGER NOT NULL, token TEXT NOT NULL, ref TEXT NOT NULL,
    PRIMARY KEY(stage, profile, token, ref), FOREIGN KEY (stage, profile) REFERENCES profiles(stage, revision));
CREATE TABLE IF NOT EXISTS release_manifest (
    revision INTEGER PRIMARY KEY REFERENCES releases(revision), encoded TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS withdrawals (
    ref TEXT PRIMARY KEY, blocked INTEGER NOT NULL CHECK (blocked IN (0, 1)), revision INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS commands (command_id TEXT PRIMARY KEY, digest TEXT NOT NULL, receipt TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS lookups (
    id INTEGER PRIMARY KEY, actor TEXT NOT NULL, revision INTEGER NOT NULL, thread TEXT,
    clue TEXT, scope TEXT NOT NULL, search_at INTEGER NOT NULL, count INTEGER NOT NULL,
    experiment TEXT, arm TEXT, outcome_epoch TEXT);
CREATE INDEX IF NOT EXISTS conversation_latest ON lookups(actor, thread, id DESC);
CREATE TABLE IF NOT EXISTS exposure_details (
    lookup INTEGER PRIMARY KEY REFERENCES lookups(id),
    segment TEXT,
    shown TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS install_receipts (
    receipt TEXT PRIMARY KEY,
    digest TEXT NOT NULL,
    exposure INTEGER NOT NULL REFERENCES lookups(id),
    ref TEXT NOT NULL,
    actor TEXT NOT NULL,
    recorded_at INTEGER NOT NULL,
    outcome TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS receipt_exposure ON install_receipts(exposure);



INSERT OR IGNORE INTO heads VALUES (1, 0);
INSERT OR IGNORE INTO releases VALUES (0, 0, NULL, 'initial', 0);
'''


class RetrofitLedger:
    def __init__(self, filename):
        self.filename = Path(filename)
        self.filename.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript(DDL)

    def connect(self):
        db = sqlite3.connect(self.filename, timeout=6, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        return db

    @contextmanager
    def transaction(self, *, change=False):
        with closing(self.connect()) as db:
            db.execute('BEGIN IMMEDIATE' if change else 'BEGIN')
            try:
                yield db
            except BaseException:
                db.rollback()
                raise
            else:
                db.commit()

    @staticmethod
    def head(db):
        return db.execute('SELECT revision FROM heads WHERE id=1').fetchone()[0]

    @staticmethod
    def read_profiles(db, release):
        try:
            location = db.execute('SELECT encoded FROM release_manifest WHERE revision=?', (release,)).fetchone()[0]
        except TypeError:
            return {}
        result = {}
        for label, edition in json.loads(location).items():
            checksum_value, packed = db.execute('SELECT digest,rows FROM profiles WHERE stage=? AND revision=?',
                                               (label,edition)).fetchone()
            result[label] = (edition,checksum_value,json.loads(packed))
        return result

    @staticmethod
    def find_refs(db, stage, profile, flange_terms):
        if not flange_terms or profile == 0:
            return set()
        requested = frozenset(flange_terms)
        return {ref for token,ref in db.execute('SELECT token,ref FROM postings WHERE stage=? AND profile=?',
                                                (stage,profile)) if token in requested}

    @staticmethod
    def withdrawal_refs(db):
        return {values[0] for values in db.execute('SELECT ref FROM withdrawals WHERE blocked=1 ORDER BY revision DESC,ref')}

    @staticmethod
    def load_replay(db, command_id, digest):
        snapshot = db.execute('SELECT * FROM commands WHERE command_id=?',(command_id,)).fetchone()
        if snapshot is not None:
            if snapshot['digest'] == digest:
                return json.loads(snapshot['receipt'])
            raise ContractError('command_conflict', command_id)
        return None

    @staticmethod
    def build_profile(db, stage, revision, before, rows, index):
        profile, adapter_priors = before
        body = encode(rows)
        stamp = checksum(rows)
        db.execute('INSERT INTO profiles VALUES(:stage,:revision,:digest,:body)',
                   dict(stage=stage,revision=revision,digest=stamp,body=body))
        if index:
            old = {part['ref']:part for part in adapter_priors}
            unchanged = sorted(part['ref'] for part in rows if old.get(part['ref']) == part)
            transfer = 'INSERT INTO postings SELECT stage, ?, token, ref FROM postings WHERE stage=? AND profile=? AND ref=?'
            db.executemany(transfer, ((revision,stage,profile,ref) for ref in unchanged))
            edits = sorted((part for part in rows if old.get(part['ref']) != part), key=lambda part:part['ref'])
            for ref,term in index(edits):
                db.execute('INSERT INTO postings VALUES (?,?,?,?)',[stage,revision,term,ref])
        return stamp

    @staticmethod
    def commit_release(db, revision, adapter_priors, base, reason, bindings, withdrawals):
        release = (revision,adapter_priors,base,reason,int(time.time()))
        db.execute('INSERT INTO releases VALUES(?,?,?,?,?)',release)
        db.execute('INSERT INTO release_manifest(revision,encoded) VALUES (?,?)',(revision,encode(bindings)))
        for stage, profile in bindings.items():
            db.execute('INSERT INTO bindings VALUES (?,?,?)',(revision,stage,profile))
        if withdrawals:
            updates = [(flag,revision,ref) for ref,flag in withdrawals.items()]
            db.executemany('INSERT OR REPLACE INTO withdrawals (blocked,revision,ref) VALUES (?,?,?)',updates)
        db.execute('UPDATE heads SET revision=? WHERE id=1',[release[0]])

    @staticmethod
    def remembered(db, demand):
        if not demand.thread:
            return {}
        row = db.execute('''SELECT clue, scope, search_at FROM lookups
                            WHERE actor=? AND thread=? AND scope=? AND search_at <= ?
                            ORDER BY search_at DESC, id DESC LIMIT 1''',
                         (demand.actor, demand.thread, demand.scope, demand.at)).fetchone()
        return dict(row) if row else {}



    @staticmethod
    def record_lookup(db, demand, revision, clue, results, allocation, shown=()):
        experiment, arm, epoch = allocation or (None, None, None)
        cursor = db.execute('''INSERT INTO lookups(actor, revision, thread, clue, scope, search_at, count,
                                                   experiment, arm, outcome_epoch) VALUES (?,?,?,?,?,?,?,?,?,?)''',
                            (demand.actor, revision, demand.thread, clue if demand.thread else None, demand.scope,
                             demand.at, results, experiment, arm, epoch))
        lookup = cursor.lastrowid
        if experiment is not None:
            segment = demand.compatibility_specs.get('old_connection')
            db.execute('INSERT INTO exposure_details VALUES (?,?,?)', (lookup, segment, encode(sorted(shown))))
        return lookup

    @staticmethod
    def exposure_allocation(db, exposure):
        return db.execute('SELECT experiment, arm, outcome_epoch FROM lookups WHERE id=?',
                          (exposure,)).fetchone()

    @staticmethod
    def shown_refs(db, exposure):
        row = db.execute('SELECT shown FROM exposure_details WHERE lookup=?', (exposure,)).fetchone()
        return set(json.loads(row[0])) if row else set()

    @staticmethod
    def load_receipt(db, receipt):
        return db.execute('SELECT * FROM install_receipts WHERE receipt=?', (receipt,)).fetchone()

    @staticmethod
    def record_receipt(db, receipt, digest, exposure, ref, actor, recorded_at):
        db.execute('INSERT INTO install_receipts VALUES (?,?,?,?,?,?,?)',
                   (receipt, digest, exposure, ref, actor, recorded_at, '{}'))

    @staticmethod
    def store_receipt_outcome(db, receipt, outcome):
        db.execute('UPDATE install_receipts SET outcome=? WHERE receipt=?', (encode(outcome), receipt))

    @staticmethod
    def trial_tallies(db, experiment):
        exposures = [tuple(row) for row in db.execute(
            '''SELECT l.id, l.arm, d.segment, l.search_at FROM lookups l
               JOIN exposure_details d ON d.lookup = l.id WHERE l.experiment=?''', (experiment,))]
        receipts = [tuple(row) for row in db.execute(
            '''SELECT r.exposure, r.ref, r.recorded_at FROM install_receipts r
               JOIN lookups l ON l.id = r.exposure WHERE l.experiment=?''', (experiment,))]
        shown = {row[0]: set(json.loads(row[1])) for row in db.execute(
            '''SELECT d.lookup, d.shown FROM exposure_details d
               JOIN lookups l ON l.id = d.lookup WHERE l.experiment=?''', (experiment,))}
        return exposures, receipts, shown
