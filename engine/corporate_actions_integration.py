"""Conservative candidate extraction. Never authorizes live calculations."""
import re, hashlib
from decimal import Decimal
from html.parser import HTMLParser
class Plain(HTMLParser):
    def __init__(self): super().__init__(); self.parts=[]; self.hidden=0
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style'): self.hidden+=1
    def handle_endtag(self,tag):
        if tag in ('script','style'): self.hidden=max(0,self.hidden-1)
    def handle_data(self,data):
        if not self.hidden: self.parts.append(data)

def extract(raw, filing):
    p=Plain(); p.feed(raw.decode('utf-8',errors='replace')); text=' '.join(' '.join(p.parts).split())
    patterns=[('split',r'\b(\d+)[ -]+for[ -]+(\d+)\s+(?:reverse\s+)?(?:stock\s+)?split\b'),('dividend',r'\b(?:cash\s+)?dividend\s+of\s+\$([0-9]+(?:\.[0-9]+)?)\s+per\s+share\b'),('spinoff',r'\b(\d+)\s+shares?\s+of\s+([A-Za-z][A-Za-z .-]{0,60}?)\s+for\s+every\s+(\d+)\s+shares?\b')]
    out=[]
    for kind,pattern in patterns:
        for m in re.finditer(pattern,text,re.I):
            try:
                amount=Decimal(m[1])/(Decimal(m[2]) if kind=='split' else Decimal(m[3]) if kind=='spinoff' else Decimal(1))
            except ArithmeticError: continue
            if amount<=0: continue
            out.append(dict(kind=kind,amount=str(amount),child_name=m[2] if kind=='spinoff' else '',evidence=m[0],source=filing['source'],accepted=filing['accepted'],observed=filing['observed'],document_sha256=hashlib.sha256(raw).hexdigest(),effective=None,status='UNVERIFIED',coverage_complete=False))
    return out

def stage(registry, cutoff, raw, filing):
    return {'existing_confirmed':len(registry.asof(cutoff)), 'candidates':extract(raw,filing),'live_enabled':False}
