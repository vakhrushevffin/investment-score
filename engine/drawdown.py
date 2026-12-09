"""Peak-to-trough analytics over observed daily marks."""
import numpy as np
import pandas as pd


def history(values):
    index = values.index
    if (not isinstance(index, pd.DatetimeIndex) or index.hasnans or
            index.has_duplicates or not index.is_monotonic_increasing):
        raise ValueError('Expected ordered unique daily dates')
    values = pd.to_numeric(values, errors='coerce')
    if values.empty or not np.isfinite(values).all() or (values <= 0).any():
        raise ValueError('Drawdown requires positive finite daily marks')
    hwm = values.cummax()
    peaks = values.eq(hwm)
    dates = index.to_series().where(peaks).ffill()
    positions = pd.Series(np.arange(len(index)), index=index)
    return pd.DataFrame({
        'value': values, 'hwm': hwm, 'hwm_date': dates,
        'current_drawdown': values / hwm - 1,
        'current_drawdown_usd': values - hwm,
        'recovery_required': hwm / values - 1,
        'underwater_sessions': (positions - positions.where(peaks).ffill()).astype(int),
        'underwater_days': (index.to_series() - dates).dt.days,
    })


def summary(frame):
    result = frame.iloc[-1].to_dict()
    result['max_drawdown'] = frame.current_drawdown.min()
    for years in (1, 3, 5):
        cutoff = frame.index[-1] - pd.DateOffset(years=years)
        values = frame.loc[cutoff:, 'value']
        result[f'max_drawdown_{years}y'] = (
            (values / values.cummax() - 1).min()
            if frame.index[0] <= cutoff and len(values) > 1 else None
        )
    return result
