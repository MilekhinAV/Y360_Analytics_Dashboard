import tempfile, unittest, os
from datetime import date
from pathlib import Path
from unittest.mock import patch
from cache_store import cache_download
from export_statistics import get

class CacheTests(unittest.TestCase):
    def test_resume_and_reuse(self):
        a,b=date(2026,10,1),date(2026,10,3)
        with tempfile.TemporaryDirectory() as root:
            with patch('cache_store.get',side_effect=[{'items':[{'x':1}],'iteration_key':'cursor'},RuntimeError('HTTP 429')]):
                with self.assertRaises(RuntimeError):cache_download('123','secret',a,b,root)
            with patch('cache_store.get',return_value={'items':[{'x':2}]}) as g:
                paths=cache_download('123','secret',a,b,root)
                self.assertEqual(g.call_args.args[2]['iteration_key'],'cursor'); self.assertEqual(len(paths),2)
            with patch('cache_store.get') as g:
                self.assertEqual(len(cache_download('123',None,a,b,root,offline=True)),2); g.assert_not_called()
                with self.assertRaises(RuntimeError):cache_download('456',None,a,b,root,offline=True)
            with patch('cache_store.get',return_value={'items':[]}) as g:
                cache_download('123','secret',a,date(2026,10,5),root)
                self.assertEqual(g.call_args.args[2]['start_date'],'2026-10-04'); self.assertEqual(g.call_count,1)
    def test_error_redaction(self):
        from unittest.mock import Mock
        s=Mock(); s.headers={'Authorization':'OAuth secret'}; r=s.get.return_value; r.status_code=400; r.headers={'X-Request-ID':'id'}; r.text='bad secret cursor'
        with patch.dict(os.environ,{'Y360_REQUEST_DELAY':'0'}):
            with self.assertRaises(RuntimeError) as e:get(s,'https://example.test',{'iteration_key':'cursor'})
        self.assertIn('HTTP 400',str(e.exception)); self.assertNotIn('secret',str(e.exception)); self.assertIn('id',str(e.exception))
if __name__=='__main__':unittest.main()
