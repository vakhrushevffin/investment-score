"""Read-only review queue; no price changes or publication authorization."""
import math

def review_rows(rows, observations=(), threshold=0.001):
    if not math.isfinite(threshold) or threshold <= 0: raise ValueError('threshold')
    result={}
    for row in rows:
        ticker=row['ticker']
        if ticker in result: raise ValueError('duplicate ticker')
        reasons=[]
        if row['price_reconciliation']=='UNRESOLVED': reasons.append('UNRESOLVED_RECONCILIATION')
        result[ticker]=dict(ticker=ticker,reasons=reasons,coverage=row['corporate_actions_coverage'],financial_results_allowed=False)
    for obs in observations:
        item=result[obs['ticker']]
        if obs.get('unknown_event'): item['reasons'].append('UNKNOWN_EVENT')
        if 'relative_difference' in obs:
            diff=obs['relative_difference']
            if not isinstance(diff,(int,float)) or not math.isfinite(diff): item['reasons'].append('INVALID_COMPARISON')
            elif abs(diff)>threshold: item['reasons'].append('PRICE_DISCREPANCY')
    for item in result.values():
        item['reasons']=sorted(set(item['reasons']))
        item['status']='Требует проверки' if item['reasons'] else 'Нет выявленных предупреждений'
    return list(result.values())
