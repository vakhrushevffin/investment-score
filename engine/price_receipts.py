"""Match the published daily bar to a response actually observed by existing provider audit."""
import json
import numpy as np
import pandas as pd
from engine.research_provenance import utc
FIELDS=('open','high','low','close','adj_close','volume')
def receipts(path,bars,session,clock):
    result={}
    index=bars.set_index('ticker')
    for line in path.read_text().splitlines():
        rec=json.loads(line)
        t=rec.get('ticker')
        if rec.get('source')!='yfinance' or t not in index.index: continue
        stamp=utc(rec['utc'])
        if stamp>utc(clock): raise ValueError('future price receipt')
        for row in rec.get('rows',[]):
            if pd.Timestamp(row['date']).date()!=pd.Timestamp(session).date(): continue
            if all(np.isclose(float(row[k]),float(index.loc[t,k]),rtol=1e-8,atol=1e-9) for k in FIELDS):
                result[t]=stamp.isoformat()
    return result
