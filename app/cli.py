"""Local bridge for imports and validated analysis completion. Prints metadata only."""
import argparse
import json
import os
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.store import Store


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument('--data')
    commands = parser.add_subparsers(dest='command', required=True)
    ingest = commands.add_parser('ingest')
    ingest.add_argument('file')
    ingest.add_argument('--name')
    ingest.add_argument('--source', choices=['browser', 'telegram', 'recorder', 'test'], default='telegram')
    complete = commands.add_parser('complete')
    complete.add_argument('id')
    complete.add_argument('--version', type=int, required=True)
    complete.add_argument('--result', required=True)
    commands.add_parser('status')
    args = parser.parse_args()
    store = Store(args.data)
    if args.command == 'ingest':
        row, duplicate = store.ingest(args.file, args.name or Path(args.file).name, args.source)
        print(json.dumps({'id': row['id'], 'duplicate': duplicate, 'status': row['status'], 'deleted': bool(row['deleted_at'])}))
    elif args.command == 'complete':
        path = Path(args.result)
        if path.is_symlink() or path.stat().st_size > 250000:
            raise ValueError('Недопустимый файл результата.')
        row = store.complete(args.id, args.version, json.loads(path.read_text()))
        print(json.dumps({'id': row['id'], 'status': row['status']}))
    else:
        rows = store.list()
        print(json.dumps({'recordings': len(rows), 'states': {s: sum(r['status']==s for r in rows)
            for s in sorted({r['status'] for r in rows})}}))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError):
        print(json.dumps({'error': 'Операция не выполнена: проверь файл, версию и состояние записи.'}))
        raise SystemExit(1)
