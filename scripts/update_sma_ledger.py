"""Publish an append-only model ledger beside the validated price archive."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile

import numpy as np
import pandas as pd

from engine.sma_strategy import MODELS, VERSION, model_run, prepare


def records(path):
    if path.exists():
        with path.open(encoding='utf-8') as file:
            for line in file:
                yield json.loads(line)


def current_records(path, ticker=None):
    latest = {}
    for row in records(path):
        symbol = row['ticker']
        if ticker is not None and symbol != ticker:
            continue
        previous = latest.get(symbol, {})
        events = dict(previous.get('events', {}))
        registered = dict(previous.get('registered', {}))
        for key in row['retired']:
            events.pop(key, None)
        for key, event in row['changes'].items():
            events[key] = event
            registered.setdefault(key, row['timestamp'])
        latest[symbol] = dict(row, events=events, registered=registered)
    return latest


def digest(q):
    return sha256(q.to_csv(float_format='%.17g').encode()).hexdigest()


def json_scalar(value):
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(f"Unsupported ledger value: {type(value).__name__}")


def update(history, path, symbols):
    latest = current_records(path)
    pending = []
    stamp = datetime.now(timezone.utc).isoformat()
    for ticker in sorted(set(symbols)):
        try:
            q = prepare(history, ticker)
            current = q.index[-1].date().isoformat()
            checksum = digest(q)
            prior = latest.get(ticker)
            if prior and prior['hash'] == checksum and prior['methodology'] == VERSION:
                continue
            if prior and current < prior['through']:
                raise ValueError('Refusing to replace the ledger with a shorter archive')
            revised = bool(prior and digest(q.loc[:prior['through']]) != prior['hash'])
            events = {}
            for model in MODELS:
                _, items, _ = model_run(q, ticker, model)
                events.update((item['id'], item) for item in items)
        except ValueError as error:
            print(f'{ticker}: {error}')
            continue
        old = prior['events'] if prior else {}
        changed = {key:item for key,item in events.items() if item != old.get(key)}
        new = [key for key,item in events.items()
               if prior and not revised and key not in old and item['event_date'] > prior['through']]
        pending.append(dict(ticker=ticker, timestamp=stamp, through=current, hash=checksum,
                            methodology=VERSION, previous_hash=prior['hash'] if prior else None,
                            kind='INITIAL' if not prior else 'REVISION' if revised else 'UPDATE',
                            changes=changed, retired=sorted(old.keys()-events.keys()), new=new))
    if not pending:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as out:
        temporary = Path(out.name)
        try:
            if path.exists():
                with path.open(encoding='utf-8') as previous:
                    for line in previous:
                        out.write(line)
            for row in pending:
                out.write(json.dumps(row, default=json_scalar, allow_nan=False, separators=(',',':'))+'\n')
            out.flush()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    return len(pending)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--registry', type=Path, default=Path('data/tickers.csv'))
    parser.add_argument('--ledger', type=Path, default=Path('data/sma_strategy_ledger.jsonl'))
    args = parser.parse_args()
    from scripts.update_data import registry

    instruments = registry(args.registry)
    tickers = instruments.loc[instruments.enabled & instruments.technical_enabled, 'ticker']
    print('Updated tickers:', update(pd.read_csv(args.archive), args.ledger, tickers))
