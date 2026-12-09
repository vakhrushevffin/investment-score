import pandas as pd
from engine.drawdown import history

COLUMNS = 'peak_date peak_value trough_date trough_value drawdown recovery_date duration_days recovery_days status'.split()


def cycles(values):
    result = []
    episode = None
    for day, row in history(values).iterrows():
        if row.current_drawdown < 0:
            if episode is None:
                episode = dict(peak_date=row.hwm_date,peak_value=row.hwm,drawdown=0.)
            if row.current_drawdown < episode['drawdown']:
                episode.update(trough_date=day,trough_value=row.value,drawdown=row.current_drawdown)
        elif episode:
            result.append(finish(episode,day,True))
            episode = None
    if episode:
        result.append(finish(episode,values.index[-1],False))
    return pd.DataFrame(result,columns=COLUMNS)


def finish(episode, through, recovered):
    return dict(episode,recovery_date=through if recovered else None,
                duration_days=(through-episode['peak_date']).days,
                recovery_days=(through-episode['trough_date']).days if recovered else None,
                status='RECOVERED' if recovered else 'OPEN')


def high_low(high, low):
    history(high)
    history(low)
    if not high.index.equals(low.index) or (low > high).any():
        raise ValueError('Invalid High/Low inputs')
    return (low / high.cummax().shift() - 1).clip(upper=0)
