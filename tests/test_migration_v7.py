"""模拟升级前 SQLite 结构，验证草稿列迁移幂等且历史单据视为已过账。"""
import os
import sqlite3
import tempfile

from utils.db_migrate import upgrade_sqlite_v7


def _create_legacy_db(path):
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE users (
            id INTEGER PRIMARY KEY,
            username VARCHAR(80)
        );
        CREATE TABLE locations (
            id INTEGER PRIMARY KEY,
            name VARCHAR(100)
        );
        CREATE TABLE items (
            id INTEGER PRIMARY KEY,
            item_code VARCHAR(100)
        );
        CREATE TABLE in_out_docs (
            id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
            doc_no VARCHAR(80) NOT NULL UNIQUE,
            doc_type VARCHAR(10) NOT NULL,
            location_id INTEGER NOT NULL,
            doc_date DATE NOT NULL,
            invoice_number VARCHAR(120),
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            created_by_id INTEGER
        );
        CREATE TABLE in_out_lines (
            id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
            doc_id INTEGER NOT NULL,
            item_id INTEGER NOT NULL,
            qty_case INTEGER DEFAULT 0,
            qty_inner INTEGER DEFAULT 0,
            notes TEXT
        );
        CREATE TABLE raw_in_out_docs (
            id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
            doc_no VARCHAR(120) NOT NULL UNIQUE,
            doc_type VARCHAR(10) NOT NULL,
            doc_date DATE NOT NULL,
            notes TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            created_by_id INTEGER
        );
        INSERT INTO in_out_docs (doc_no, doc_type, location_id, doc_date, invoice_number, created_at, created_by_id)
        VALUES ('20260101-001', 'in', 1, '2026-01-01', 'INV-OLD', '2026-01-01 10:00:00', 1);
        INSERT INTO in_out_lines (doc_id, item_id, qty_case, qty_inner, notes)
        VALUES (1, 1, 3, 1, 'legacy');
        INSERT INTO raw_in_out_docs (doc_no, doc_type, doc_date, notes, created_at, created_by_id)
        VALUES ('RM-OLD-1', 'in', '2026-01-02', 'legacy raw', '2026-01-02 11:00:00', 1);
    """)
    conn.commit()
    conn.close()


def test_upgrade_sqlite_v7_marks_legacy_docs_posted_and_is_idempotent():
    fd, path = tempfile.mkstemp(suffix='.db')
    os.close(fd)
    try:
        _create_legacy_db(path)
        upgrade_sqlite_v7(path)
        upgrade_sqlite_v7(path)

        conn = sqlite3.connect(path)
        fg_cols = [row[1] for row in conn.execute('PRAGMA table_info(in_out_docs)')]
        raw_cols = [row[1] for row in conn.execute('PRAGMA table_info(raw_in_out_docs)')]
        for col in ('status', 'updated_at', 'posted_at', 'posted_by_id'):
            assert col in fg_cols
            assert col in raw_cols

        fg = conn.execute(
            'SELECT doc_no, status, posted_at, qty_case FROM in_out_docs '
            'JOIN in_out_lines ON in_out_lines.doc_id = in_out_docs.id'
        ).fetchone()
        raw = conn.execute(
            'SELECT doc_no, status, posted_at, notes FROM raw_in_out_docs'
        ).fetchone()
        conn.close()

        assert fg[0] == '20260101-001'
        assert fg[1] == 'posted'
        assert fg[2] == '2026-01-01 10:00:00'
        assert fg[3] == 3
        assert raw[0] == 'RM-OLD-1'
        assert raw[1] == 'posted'
        assert raw[2] == '2026-01-02 11:00:00'
        assert raw[3] == 'legacy raw'
    finally:
        os.remove(path)
