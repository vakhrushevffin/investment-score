import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import pandas as pd
from engine.live_research import store, verify, sha
class LiveResearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.frame=pd.DataFrame({'ticker':['A','SPY'],'score':[None,1]}); self.meta={'session':'2026-12-23','input_hashes':{'a':'x'}}
    def tearDown(self): self.tmp.cleanup()
    def test_repeat(self):
        p=store(self.root,self.frame,self.meta); h=sha(p/'manifest.json'); self.assertEqual(p,store(self.root,self.frame,self.meta)); self.assertEqual(h,sha(p/'manifest.json'))
    def test_conflict_revision(self):
        p=store(self.root,self.frame,self.meta); h=sha(p/'manifest.json'); m={**self.meta,'input_hashes':{'a':'y'}}
        with self.assertRaises(ValueError): store(self.root,self.frame,m)
        r=store(self.root,self.frame,m,1); self.assertEqual(verify(r)['supersedes'],h); self.assertEqual(sha(p/'manifest.json'),h)
    def test_duplicate(self):
        with self.assertRaises(ValueError): store(self.root,pd.concat([self.frame,self.frame]),self.meta)
    def test_atomic_failure(self):
        with patch('engine.live_research.os.rename',side_effect=OSError('failure')):
            with self.assertRaises(OSError): store(self.root,self.frame,self.meta)
        self.assertEqual(list(self.root.iterdir()),[])
    def test_checksum(self):
        p=store(self.root,self.frame,self.meta); (p/'snapshot.csv.gz').write_bytes(b'bad')
        with self.assertRaises(ValueError): verify(p)
    def test_missing(self):
        p=store(self.root,self.frame,self.meta); self.assertTrue(pd.isna(pd.read_csv(p/'snapshot.csv.gz').score.iloc[0]))
    def test_restore(self):
        import shutil
        p=store(self.root,self.frame,self.meta); q=self.root/'restored'; shutil.copytree(p,q); self.assertEqual(verify(p),verify(q))
