"""Validation of observation timestamps. No inference from filing or publication dates."""
import re
import pandas as pd

def utc(value):
    t=pd.Timestamp(value)
    if pd.isna(t) or t.tzinfo is None: raise ValueError('missing/timezone-naive receipt')
    return t.tz_convert('UTC')

def validate_sec(row, clock):
    if row.get('status') in ('SEC_PENDING','SEC_REFRESH_FAILED'): return False
    try:
        receipt=utc(row.get('sec_retrieved_utc'))
        if receipt>utc(clock) or not re.fullmatch(r'[a-f0-9]{64}',str(row.get('sec_response_sha256'))): return False
        for name in ('revenue','op_income','net_income','cfo','capex'):
            filed=row.get(name+'_filed')
            if pd.notna(filed) and str(filed).strip() and pd.Timestamp(filed).date()>receipt.date(): return False
        return True
    except (ValueError,TypeError,OverflowError): return False

def validate_shares(row, clock):
    try:
        receipt=utc(row.get('shares_retrieved_utc'))
        filed=row.get('shares_filed')
        return (receipt<=utc(clock) and pd.notna(filed) and str(filed).strip()!=''
                and pd.Timestamp(filed).date()<=receipt.date()
                and bool(re.fullmatch(r'[a-f0-9]{64}',str(row.get('shares_response_sha256')))))
    except (ValueError,TypeError,OverflowError): return False
