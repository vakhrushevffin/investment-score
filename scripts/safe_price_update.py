"""Safe append-only daily-price update. Never writes the repository baseline."""
import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path

import pandas as pd
import numpy as np
if __package__:
    from .reconcile_prices import normalize, reconcile, same, NUM as RECON_NUM
else:
    from reconcile_prices import normalize, reconcile, same, NUM as RECON_NUM

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from engine.research_instruments import BENCHMARK, PRICE_ONLY

COLS = ['date', 'ticker', 'open', 'high', 'low', 'close', 'adj_close', 'volume']
NUM = ['open', 'high', 'low', 'close', 'adj_close', 'volume']
ACTION_FIELDS = ['dividends', 'splits', 'capital_gains']


def registry_symbols(path, research=False):
    r = pd.read_csv(path, dtype={'ticker': 'string'})
    required = {'ticker', 'enabled', 'technical_enabled'}
    if not required.issubset(r.columns):
        raise ValueError(f'Registry missing: {sorted(required - set(r.columns))}')
    r['ticker'] = r.ticker.str.strip().str.upper()
    if r.ticker.isna().any() or r.ticker.eq('').any() or r.ticker.duplicated().any():
        raise ValueError('Invalid/duplicate ticker in registry')
    for c in ('enabled', 'technical_enabled'):
        r[c] = r[c].astype(str).str.strip().str.lower().isin(('true', '1', 'yes'))
    stocks = r.loc[r.enabled & r.technical_enabled, 'ticker'].tolist()
    if research:
        stocks = [ticker for ticker in stocks if ticker not in PRICE_ONLY]
    if not 1 <= len(stocks) <= 1000 or BENCHMARK in stocks:
        raise ValueError('Expected 1–1000 active stocks excluding SPY')
    return sorted(set(stocks) | (PRICE_ONLY if research else {BENCHMARK}))


def archive_coverage(requested, old):
    available = set(old.ticker)
    if 'SPY' not in available:
        raise ValueError('Missing SPY in baseline')
    covered = [ticker for ticker in requested if ticker in available]
    if len(covered) < 2:
        raise ValueError('No active stocks in baseline')
    return covered, sorted(set(requested) - available)


def dates(s):
    d = pd.to_datetime(s, errors='coerce', utc=True)
    return d.dt.tz_localize(None).dt.normalize()


def check_prices(df, label, symbols=None):
    if df.empty:
        raise ValueError(f'{label}: empty dataset')
    if df[['date', 'ticker']].isna().any().any() or df.duplicated(['ticker', 'date']).any():
        raise ValueError(f'{label}: invalid/duplicate ticker-date')
    if not np.isfinite(df[NUM]).all().all():
        raise ValueError(f'{label}: missing numeric fields')
    if (df[NUM[:-1]] <= 0).any().any() or (df.volume < 0).any():
        raise ValueError(f'{label}: invalid price/volume')
    if ((df.high < df.low) | (df.high < df[['open', 'close']].max(axis=1)) |
            (df.low > df[['open', 'close']].min(axis=1))).any():
        raise ValueError(f'{label}: invalid OHLC relationship')
    if symbols is not None and set(df.ticker) != set(symbols):
        raise ValueError(f'{label}: ticker coverage mismatch')


def load_archive(path):
    if not path.is_file():
        raise FileNotFoundError(f'Archive missing: {path}')
    old = pd.read_csv(path)
    if len(old.columns) != len(set(old.columns)):
        raise ValueError('Archive contains duplicate column names')
    missing = set(COLS) - set(old.columns)
    if missing:
        raise ValueError(f'Archive missing required columns: {sorted(missing)}')
    # Preserve the exact existing schema and column order.
    old = old.copy()
    old['date'] = dates(old.date)
    old['ticker'] = old.ticker.astype('string').str.strip().str.upper()
    for c in NUM:
        old[c] = pd.to_numeric(old[c], errors='coerce')
    check_prices(old, 'Baseline')
    return old


def fetch_one(ticker, start, *, rate_retries=True, cutoff=None, observe=None, period=None):
    import yfinance as yf
    from yfinance.exceptions import YFRateLimitError

    window = dict(start=start)
    if cutoff is not None:
        window = (dict(period=period) if period else
                  dict(start=start, end=(pd.Timestamp(cutoff) + pd.Timedelta(days=1)).date().isoformat()))
    for delay in ((0, 60) if rate_retries else (0,)):
        time.sleep(delay or (0.5 if cutoff is not None else 2))
        try:
            raw = yf.Ticker(ticker).history(
                **window, interval="1d",
                auto_adjust=False, actions=True, raise_errors=True, timeout=15,
            )
            break
        except YFRateLimitError:
            if delay or not rate_retries:
                raise
    if raw is None or raw.empty:
        raise ValueError('Empty Yahoo response')
    x = raw.reset_index()
    x.columns = [str(c).strip().lower().replace(' ', '_') for c in x.columns]
    if 'date' not in x and 'datetime' in x:
        x = x.rename(columns={'datetime': 'date'})
    needed = set(COLS) - {'ticker'}
    if not needed.issubset(x.columns):
        raise ValueError(f'Missing Yahoo fields: {sorted(needed - set(x.columns))}')
    x['ticker'] = ticker
    # Keep exchange-local session dates; don't convert them to UTC first.
    x['date'] = pd.to_datetime(x.date, errors='coerce').dt.tz_localize(None).dt.normalize()
    for c in NUM:
        x[c] = pd.to_numeric(x[c], errors='coerce')
    if cutoff is not None:
        if x.date.isna().any():
            raise ValueError("Invalid provider date")
        if observe is not None:
            observe(ticker, x)
        x = x.loc[x.date.between(pd.Timestamp(start), pd.Timestamp(cutoff))].copy()
        if x.empty:
            raise ValueError("Empty Yahoo response")
    # Keep available corporate-action columns for candidate schema alignment.
    return normalize(x)


def retryable(exc):
    message = str(exc)
    return (message in {'Nonfinite prices', 'Empty Yahoo response', 'Incomplete or unexpected completed sessions'}
            or 'invalid OHLC relationship' in message or 'invalid price/volume' in message
            or getattr(getattr(exc, 'response', None), 'status_code', None) in {429, 500, 502, 503, 504}
            or isinstance(exc, (TimeoutError, ConnectionError))
            or type(exc).__name__ in {'YFRateLimitError', 'Timeout', 'ConnectTimeout', 'ReadTimeout'})


def verification_fetch(fetch, output, delays, sleep=time.sleep):
    """Retry transient transport or malformed response during independent verification."""
    def checked(ticker, start):
        for attempt, delay in enumerate((0, *delays), 1):
            if delay:
                sleep(delay)
            began = dt.datetime.now(dt.timezone.utc).isoformat()
            event = dict(attempt=attempt, ticker=ticker, start_utc=began, stage='verification_fetch')
            try:
                frame = normalize(fetch(ticker, start))
                check_prices(frame, ticker, [ticker])
            except Exception as exc:
                transient = retryable(exc)
                event.update(status='FAIL', category='temporary' if transient else 'permanent',
                             error=str(exc) if isinstance(exc, ValueError) else type(exc).__name__,
                             fields=getattr(exc, 'invalid_fields', ''), dates=getattr(exc, 'invalid_dates', ''))
                if not transient or attempt > len(delays):
                    raise ValueError(f'{ticker}: independent provider check failed ({event["error"]})') from exc
            else:
                event.update(status='PASS', recovered=attempt > 1)
                return frame
            finally:
                event['end_utc'] = dt.datetime.now(dt.timezone.utc).isoformat()
                with output.open('a') as handle:
                    handle.write(json.dumps(event) + '\n')
    return checked


def run(registry, archive, output, lookback_days, max_stale_days, fetch=fetch_one, *, research=False, now=None, retry_delays=(), sleep=time.sleep):
    output.mkdir(parents=True, exist_ok=True)
    (output / 'candidate_daily_prices.csv.gz').unlink(missing_ok=True)
    summary = {'result': 'FAIL', 'mode': 'DRY_RUN', 'baseline_unchanged': True}
    checks, errors, volume_notes, attempts = [], [], [], []
    try:
        old = load_archive(archive)
        symbols, pending = archive_coverage(registry_symbols(registry, research), old)
        summary['pending_bootstrap'] = pending
        if retry_delays and pending:
            raise ValueError('Active instruments missing from baseline: ' + ', '.join(pending))
        if research and PRICE_ONLY.intersection(pending):
            raise ValueError('Mandatory instruments missing from baseline')
        if research:
            from engine.research_freshness import session_state
            provider = fetch
            clock = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now)

            def fetch(ticker, start):
                live = normalize(provider(ticker, start))
                cutoff, _, _ = session_state(None, clock)
                return live.loc[live.date <= cutoff].copy()
        today = clock.date() if research else dt.datetime.now(dt.timezone.utc).date()
        # Download overlapping recent history, including holidays/weekends.
        start = min(today - dt.timedelta(days=lookback_days), old.date.max().date() - dt.timedelta(days=14)).isoformat()
        additions = []
        archive_columns = list(old.columns)
        def check_ticker(ticker):
            old_t = old.loc[old.ticker.eq(ticker)]
            notes = []
            ticker_start = min(start, (old_t.date.max() - pd.Timedelta(days=14)).date().isoformat()) if research else start
            live = normalize(fetch(ticker, ticker_start))
            check_prices(live, ticker, [ticker])
            newest = live.date.max()
            if newest.date() > today or (today-newest.date()).days > max_stale_days:
                raise ValueError('Future/stale session')
            overlap = old_t.merge(live,on=['ticker','date'],suffixes=('_base','_live'))
            if len(overlap)<3 or newest<old_t.date.max(): raise ValueError('Insufficient overlap')
            expected = old_t[old_t.date>=live.date.min()]
            if set(expected.date)!=set(live.loc[live.date<=old_t.date.max(),'date']): raise ValueError('Historical session mismatch')
            fresh=live[live.date>old_t.date.max()]
            if research:
                cutoff, expected_fresh, status = session_state(old_t.date.max(), clock)
                if status == 'UNVERIFIED' or newest != cutoff or set(fresh.date) != set(expected_fresh):
                    raise ValueError('Incomplete or unexpected completed sessions')
            event=(fresh[ACTION_FIELDS]!=0).any().any()
            if research:
                event |= any(not same(overlap[c+'_base'].fillna(0), overlap[c+'_live']) for c in ACTION_FIELDS)
            for d,base_v,live_v in zip(overlap.date,overlap.volume_base,overlap.volume_live):
                if base_v!=live_v: notes.append({'ticker':ticker,'date':str(d.date()),'baseline_volume':float(base_v),'provider_volume':float(live_v)})
            changed=any(not same(overlap[c+'_base'],overlap[c+'_live'],rtol=5e-5 if c=='adj_close' else 2e-5) for c in NUM if c!='volume')
            if event or changed:
                full=normalize(fetch(ticker,old_t.date.min().date().isoformat()))
                check_prices(full,ticker,[ticker])
                result=reconcile(old_t,full)
            else:
                result=pd.concat([old_t,fresh[archive_columns]],ignore_index=True)
            return result, notes
        pending_tickers = list(symbols)
        by_ticker, failures = {}, {}
        for number, delay in enumerate((0, *retry_delays), 1):
            if not pending_tickers:
                break
            if delay:
                sleep(delay)
            next_round = []
            for index, ticker in enumerate(pending_tickers):
                began = dt.datetime.now(dt.timezone.utc).isoformat()
                note = {'attempt': number, 'ticker': ticker, 'start_utc': began}
                try:
                    result, notes = check_ticker(ticker)
                    by_ticker[ticker] = result
                    volume_notes.extend(notes)
                    failures.pop(ticker, None)
                    note.update(status='PASS', recovered=number > 1)
                except Exception as exc:
                    message = str(exc)
                    # Retrying structural and reconciliation failures cannot repair the baseline.
                    temporary = retryable(exc)
                    fields = getattr(exc, 'invalid_fields', '')
                    dates_bad = getattr(exc, 'invalid_dates', '')
                    failures[ticker] = message if not retry_delays else (
                        message if isinstance(exc, ValueError) else type(exc).__name__)
                    note.update(status='FAIL', error=failures[ticker], category='temporary' if temporary else 'permanent',
                                stage='ticker_validation', fields=fields, dates=dates_bad)
                    if temporary:
                        next_round.append(ticker)
                note['end_utc'] = dt.datetime.now(dt.timezone.utc).isoformat()
                attempts.append(note)
                # A batch-wide outage is likely if all five initial symbols lack
                # both closes on the same required day. Retry the whole pending
                # batch once, including the untouched suffix, before failing.
                if research and retry_delays and index == 4 and len(next_round) == 5:
                    prefix = attempts[-5:]
                    if all(n['error'] == 'Nonfinite prices'
                           and n['fields'] == 'close,adj_close'
                           and n['dates'] == str(session_state(None, clock)[0].date())
                           for n in prefix):
                        rest = pending_tickers[5:]
                        if rest:
                            print(f"Missing closes for first five symbols, round {number}, "
                                  f"deferring {len(rest)} symbols", flush=True)
                            next_round.extend(rest)
                            break
            pending_tickers = next_round
        additions = [by_ticker[ticker] for ticker in symbols if ticker in by_ticker]
        errors = [{'ticker': ticker, 'error': failures[ticker]} for ticker in symbols if ticker in failures]
        checks = [dict(ticker=ticker, status='PASS', appended_rows=len(by_ticker[ticker])-int(old.ticker.eq(ticker).sum()))
                  if ticker in by_ticker else dict(ticker=ticker, status='FAIL', appended_rows=0, error=failures[ticker])
                  if ticker in failures else dict(ticker=ticker, status='SKIPPED', appended_rows=0, error='Batch stopped')
                  for ticker in symbols]
        skipped = len(symbols) - len(by_ticker) - len(errors)
        if errors or skipped:
            summary.update(checked=len(symbols)-skipped, skipped=skipped, passed=len(by_ticker))
            raise ValueError(f'{len(errors)} ticker checks failed, {skipped} skipped; no candidate archive produced')
        candidate = pd.concat([old.loc[~old.ticker.isin(symbols)], *additions], ignore_index=True)
        candidate = candidate.sort_values(['ticker', 'date']).reset_index(drop=True)
        if list(candidate.columns) != archive_columns:
            raise ValueError('Candidate archive schema/order differs from baseline')
        # Legacy archives may contain blank corporate-action cells. Preserve them
        # exactly; require valid values only in newly appended rows.
        for field in ACTION_FIELDS:
            if field in candidate.columns:
                original = candidate[field]
                numeric = pd.to_numeric(original, errors='coerce')
                unexpected = original.notna() & numeric.isna()
                if unexpected.any():
                    raise ValueError(f'Non-numeric {field} in candidate')
                candidate[field] = numeric
        check_prices(candidate, 'Candidate')
        if len(candidate) != len(old) + sum(r['appended_rows'] for r in checks):
            raise ValueError('Unexpected candidate row count')
        # Candidate written only into Actions artifact directory, never into data/.
        target = output / 'candidate_daily_prices.csv.gz'
        candidate.to_csv(target, index=False, compression='gzip', date_format='%Y-%m-%d')
        summary.update(result='PASS', checked=len(symbols), passed=len(symbols),
                       appended_rows=sum(r['appended_rows'] for r in checks), baseline_rows=len(old),
                       candidate_rows=len(candidate), candidate_file=target.name,
                       note='Candidate artifact only; no commit or production update.')
    except Exception as exc:
        summary['error'] = str(exc)[:500]
    if retry_delays:
        pd.DataFrame(attempts).to_csv(output/'retry_attempts.csv', index=False)
    pd.DataFrame(volume_notes,columns=['ticker','date','baseline_volume','provider_volume']).to_csv(output/'volume_revisions.csv',index=False)
    pd.DataFrame(checks).to_csv(output / 'ticker_checks.csv', index=False)
    pd.DataFrame(errors, columns=['ticker', 'error']).to_csv(output / 'errors.csv', index=False)
    summary['date_utc'] = dt.datetime.now(dt.timezone.utc).isoformat()
    (output / 'summary.json').write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding='utf-8')
    print(json.dumps(summary, indent=2, ensure_ascii=False), flush=True)
    return 0 if summary['result'] == 'PASS' else 1


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--registry', type=Path, default=ROOT / 'data/tickers.csv')
    p.add_argument('--archive', type=Path, default=ROOT / 'data/daily_prices.csv.gz')
    p.add_argument('--output-dir', type=Path, default=Path('/tmp/investment-score-safe-update'))
    p.add_argument('--lookback-days', type=int, default=45)
    p.add_argument('--max-stale-days', type=int, default=7)
    a = p.parse_args()
    if a.lookback_days < 14 or a.max_stale_days < 1:
        p.error('lookback-days must be >=14; max-stale-days must be >=1')
    sys.exit(run(a.registry, a.archive, a.output_dir, a.lookback_days, a.max_stale_days))


if __name__ == '__main__':
    main()
