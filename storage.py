"""SQLite recipient and settings storage; no customer/payment history."""
import json
from pathlib import Path
import re
import sqlite3
from stdnum import iban as iban_check

DEFAULTS = {
    'language': 'en', 'default_text': 'Restaurant',
    'bic_url': 'https://openiban.com/validate/{iban}?getBIC=true&validateBankCode=true',
    'online_bic': False, 'update_remittance': False,
}


def compact(value):
    return re.sub(r'\s+', '', value).upper()


def formatted_iban(value):
    value = compact(value)
    return ' '.join(value[i:i+4] for i in range(0, len(value), 4))


class Store:
    @staticmethod
    def validate_existing(path):
        """Reject unrelated or damaged databases before opening them for writes."""
        path = Path(path).expanduser().resolve()
        if not path.is_file():
            raise ValueError('Select an existing SEPA QR database.')
        db = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
        try:
            if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise ValueError('Invalid SEPA QR database.')
            version = db.execute('PRAGMA user_version').fetchone()[0]
            required = {'id', 'name', 'iban', 'bic', 'bank', 'favorite', 'updated_at'}
            columns = {row[1] for row in db.execute('PRAGMA table_info(recipients)')}
            setting_columns = {row[1] for row in db.execute('PRAGMA table_info(settings)')}
            if version not in (1, 2) or not required <= columns or not {'key', 'value'} <= setting_columns:
                raise ValueError('Invalid SEPA QR database.')
            if version == 2 and 'remittance' not in columns:
                raise ValueError('Invalid SEPA QR database.')
            for key, raw in db.execute('SELECT key,value FROM settings'):
                value = json.loads(raw)
                if key in DEFAULTS and type(value) is not type(DEFAULTS[key]):
                    raise ValueError('Invalid SEPA QR database.')
        finally:
            db.close()

    def __init__(self, path, existing=False):
        self.path = Path(path)
        if existing:
            self.validate_existing(self.path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = (sqlite3.connect(self.path.resolve().as_uri() + '?mode=rw', uri=True)
                   if existing else sqlite3.connect(self.path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS recipients (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                iban TEXT NOT NULL UNIQUE,
                bic TEXT NOT NULL DEFAULT '',
                bank TEXT NOT NULL DEFAULT '',
                favorite INTEGER UNIQUE CHECK(favorite BETWEEN 0 AND 9),
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);

        ''')
        columns = {r['name'] for r in self.db.execute('PRAGMA table_info(recipients)')}
        if 'remittance' not in columns:
            self.db.execute("ALTER TABLE recipients ADD COLUMN remittance TEXT NOT NULL DEFAULT ''")
        self.db.execute('PRAGMA user_version=2')
        self.db.commit()

    def setting(self, key):
        row = self.db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
        return json.loads(row[0]) if row else DEFAULTS.get(key)

    def set_settings(self, settings):
        with self.db:
            self.db.executemany('INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                                [(k, json.dumps(v, ensure_ascii=False)) for k, v in settings.items()])

    def recipients(self):
        return [dict(r) for r in self.db.execute('SELECT * FROM recipients ORDER BY favorite IS NULL, favorite, name COLLATE NOCASE, id')]

    def get(self, recipient_id):
        row = self.db.execute('SELECT * FROM recipients WHERE id=?', (recipient_id,)).fetchone()
        return dict(row) if row else None

    def by_iban(self, iban):
        row = self.db.execute('SELECT * FROM recipients WHERE iban=?', (compact(iban),)).fetchone()
        return dict(row) if row else None

    def default(self):
        row = self.db.execute('SELECT * FROM recipients WHERE favorite=0').fetchone()
        return dict(row) if row else None

    def save(self, name, iban, bic='', bank='', favorite=None, recipient_id=None, remittance=None):
        name, iban, bic = name.strip(), compact(iban), compact(bic)
        if not name or len(name) > 70 or any(ord(c) < 32 for c in name):
            raise ValueError('Invalid beneficiary name.')
        if not iban_check.is_valid(iban):
            raise ValueError('Invalid IBAN.')
        if bic and not re.fullmatch(r'[A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?', bic):
            raise ValueError('Invalid BIC.')
        if favorite is not None and (type(favorite) is not int or not 0 <= favorite <= 9):
            raise ValueError('Favorite must be 00–09.')
        if remittance is not None:
            self.validate_remittance(remittance)
        # A favorite slot is unique. Never silently displace another recipient.
        with self.db:
            if recipient_id is None:
                existing = self.by_iban(iban)
                if existing:
                    recipient_id = existing['id']
            if recipient_id is None:
                cursor = self.db.execute('INSERT INTO recipients(name,iban,bic,bank,favorite,remittance) VALUES(?,?,?,?,?,?)',
                                         (name, iban, bic, bank, favorite, remittance or ''))
                return cursor.lastrowid
            self.db.execute('UPDATE recipients SET name=?,iban=?,bic=?,bank=?,favorite=?,remittance=COALESCE(?,remittance),updated_at=CURRENT_TIMESTAMP WHERE id=?',
                            (name, iban, bic, bank, favorite, remittance, recipient_id))
            return recipient_id

    @staticmethod
    def validate_remittance(text):
        if len(text) > 140 or any(ord(c) < 32 or ord(c) == 127 for c in text):
            raise ValueError('Text is too long or contains unsupported control characters.')

    def update_remittance(self, recipient_id, text):
        self.validate_remittance(text)
        with self.db:
            self.db.execute('UPDATE recipients SET remittance=?,updated_at=CURRENT_TIMESTAMP WHERE id=? AND remittance<>?',
                            (text, recipient_id, text))

    def cache_bic(self, iban, bic, bank):
        with self.db:
            self.db.execute('UPDATE recipients SET bic=?,bank=?,updated_at=CURRENT_TIMESTAMP WHERE iban=? AND (bic="" OR bic=?)',
                            (bic, bank, compact(iban), bic))

    def delete(self, recipient_id):
        with self.db:
            self.db.execute('DELETE FROM recipients WHERE id=?', (recipient_id,))

    def close(self):
        self.db.close()
