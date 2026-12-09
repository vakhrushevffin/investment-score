"""Generate an offline candidate from verified same-provider CSVs, or request max history."""
import argparse
from pathlib import Path
import shutil
import time

import numpy as np
import pandas as pd

from engine.sma_strategy import prepare
from scripts.safe_price_update import NUM, ACTION_FIELDS, check_prices, load_archive


def extend(old, candidate, ticker):
    archived = old.loc[old.ticker.eq(ticker)].set_index('date')
    incoming = candidate.set_index('date')
    if archived.empty or set(candidate.ticker) != {ticker}:
        raise ValueError('Unknown ticker or mixed history')
    if archived.index.min() <= incoming.index.min():
        return old
    overlap = archived.index.intersection(incoming.index)
    required = [*NUM,*(c for c in ACTION_FIELDS if c in old.columns)]
    if len(overlap) < 20 or not set(required) <= set(incoming):
        raise ValueError('Missing schema or insufficient overlap')
    # Fail closed if either price basis, volume or corporate-action values differ.
    left,right=archived.loc[overlap,required], incoming.loc[overlap,required]
    for field in ACTION_FIELDS:
        if field in required:
            left[field]=left[field].fillna(0)
            right[field]=right[field].fillna(0)
    if not np.allclose(left.to_numpy(float),right.to_numpy(float),rtol=1e-5,atol=1e-7):
        raise ValueError('Overlap differs: reconcile the price vintage before merging')
    prefix = candidate.loc[candidate.date < archived.index.min(),old.columns]
    combined=pd.concat([old,prefix],ignore_index=True).sort_values(['ticker','date'])
    check_prices(combined,'Full-history candidate')
    prepare(combined,ticker)
    return combined


def yahoo(ticker):
    import yfinance as yf
    data=yf.Ticker(ticker).history(period='max',interval='1d',auto_adjust=False,
                                   actions=True,raise_errors=True,timeout=15)
    data=data.reset_index()
    data.columns=[name.lower().replace(' ','_') for name in data]
    data['date']=pd.to_datetime(data.date).dt.tz_localize(None).dt.normalize()
    data['ticker']=ticker
    return data


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--symbols',nargs='+',required=True)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--fetch-yahoo',action='store_true')
    mode.add_argument('--input-dir',type=Path)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    backup=args.output/'baseline.csv.gz'
    candidate=args.output/'full_history_candidate.csv.gz'
    if backup.exists() or candidate.exists():
        parser.error('Use a fresh output directory')
    old=load_archive(args.archive)
    shutil.copy2(args.archive,backup)
    report=[]
    for ticker in sorted(set(args.symbols)):
        if ticker not in set(old.ticker):
            report.append((ticker,'NO_BASELINE',0,None))
            continue
        try:
            if args.fetch_yahoo:
                time.sleep(2)
                incoming=yahoo(ticker)
            else:
                incoming=pd.read_csv(args.input_dir/f'{ticker}.csv',parse_dates=['date'])
            check_prices(incoming,ticker)
            before=len(old)
            old=extend(old,incoming,ticker)
            report.append((ticker,'EXTENDED' if len(old)>before else 'UNCHANGED',
                           len(old)-before,incoming.date.min()))
        except Exception as error:
            report.append((ticker,f'{type(error).__name__}: {error}',0,None))
            if args.fetch_yahoo and ('RateLimit' in type(error).__name__ or '429' in str(error)):
                break
    pd.DataFrame(report,columns=['ticker','status','rows_added','source_start']).to_csv(
        args.output/'backfill_report.csv',index=False)
    if any(row[2] for row in report):
        old.to_csv(candidate,index=False)


if __name__=='__main__':
    main()
