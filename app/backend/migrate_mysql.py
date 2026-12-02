"""Copy a stopped Jiahe installation from SQLite into an empty MySQL schema."""

import argparse
import hashlib
import os
import shutil
import sqlite3
from pathlib import Path

from sqlalchemy import MetaData, create_engine, func, select
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import SQLAlchemyError

from backend.main import Base, Report


def snapshot(data_dir, backup_dir):
    source = data_dir / 'health.db'
    if not source.is_file():
        raise ValueError('health.db was not found in the source directory')
    if backup_dir.is_relative_to(data_dir) or data_dir.is_relative_to(backup_dir):
        raise ValueError('use a separate backup directory outside the source')
    backup_dir.mkdir(parents=True, exist_ok=False)
    with sqlite3.connect(source.as_uri() + '?mode=ro', uri=True) as original:
        with sqlite3.connect(backup_dir / source.name) as copy:
            original.backup(copy)
            if copy.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                raise ValueError('SQLite backup failed its integrity check')
    return backup_dir / source.name


def backup_reports(source, data_dir, backup_dir):
    keys = source.execute(select(Report.file_key).distinct()).scalars()
    for key in keys:
        if not key or Path(key).name != key or '/' in key or '\\' in key:
            raise ValueError('A report has an invalid file key')
        original = data_dir / key
        if not original.is_file():
            raise ValueError('A report file referenced by SQLite is missing')
        copy = backup_dir / key
        shutil.copy2(original, copy)
        with original.open('rb') as a, copy.open('rb') as b:
            if hashlib.file_digest(a, 'sha256').digest() != hashlib.file_digest(b, 'sha256').digest():
                raise ValueError('A report file did not match its backup')


def copy_to_mysql(backup, data_dir, target):
    source_engine = create_engine(URL.create('sqlite', database=str(backup)))
    try:
        source_schema = MetaData()
        source_schema.reflect(source_engine)
        if set(source_schema.tables) - set(Base.metadata.tables):
            raise ValueError('SQLite contains tables missing from the current application schema')
        Base.metadata.create_all(target)
        with source_engine.connect() as source, target.begin() as destination:
            backup_reports(source, data_dir, backup.parent)
            for table in Base.metadata.sorted_tables:
                if destination.scalar(select(func.count()).select_from(table)):
                    raise ValueError('The destination must be empty before migration')
            rows_copied = 0
            tables_copied = 0
            for table in Base.metadata.sorted_tables:
                old = source_schema.tables.get(table.name)
                if old is None:
                    continue
                if set(old.c.keys()) - set(table.c.keys()):
                    raise ValueError(f'Columns missing from the current schema for {table.name}')
                columns = [table.c[column.name] for column in old.columns]
                keys = list(table.primary_key.columns)
                original_rows = source.execute(select(old).order_by(*(old.c[key.name] for key in keys)))
                for batch in original_rows.mappings().partitions(200):
                    destination.execute(table.insert(), [dict(row) for row in batch])
                restored_rows = destination.execute(select(*columns).order_by(*keys)).mappings()
                expected_rows = source.execute(select(old).order_by(*(old.c[key.name] for key in keys))).mappings()
                for expected, restored in zip(expected_rows, restored_rows, strict=True):
                    if expected != restored:
                        raise ValueError(f'Row comparison failed for {table.name}')
                    rows_copied += 1
                tables_copied += 1
            return tables_copied, rows_copied
    finally:
        source_engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--backup-dir', type=Path, required=True)
    args = parser.parse_args()
    target_url = os.environ.get('DATABASE_URL', '')
    if not target_url or make_url(target_url).get_backend_name() != 'mysql':
        parser.error('set DATABASE_URL to the empty destination MySQL schema')
    target = create_engine(target_url, hide_parameters=True)
    data_dir = args.data_dir.resolve()
    try:
        backup = snapshot(data_dir, args.backup_dir.resolve())
        tables, rows = copy_to_mysql(backup, data_dir, target)
        print(f'Verified {tables} tables and {rows} rows. Backup: {backup.parent}')
    except SQLAlchemyError as exc:
        error = getattr(exc, 'orig', None)
        code = error.args[0] if error and error.args and isinstance(error.args[0], int) else 'unknown'
        parser.exit(1, f'Migration aborted ({type(exc).__name__}, database error {code}).\n')
    except (OSError, ValueError) as exc:
        parser.exit(1, f'Migration aborted: {exc}\n')
    finally:
        target.dispose()


if __name__ == '__main__':
    main()
