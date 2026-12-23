import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from test_batch import TestBatch as BatchFixture

class FileLinkTest(BatchFixture):
    def get(self,path,headers=None):
        try:
            with urlopen(Request(self.host+path,headers=headers or {}),timeout=2) as r:
                return r.status,r.headers,r.read()
        except HTTPError as e:return e.code,e.headers,e.read()

    def test_private_scoped_exact_link_and_inline_headers(self):
        name=next(iter(self.originals))
        other=list(self.originals)[1]
        self.assertEqual(self.post("/photo-ticket",{"photo":name},auth=False)[0],403)
        self.assertEqual(self.get("/photo/"+name)[0],403)
        self.assertEqual(self.post("/photo-ticket",{"photo":"../"+name})[0],404)
        _,_,body=self.post("/photo-ticket",{"photo":name})
        links=json.loads(body)
        self.assertNotIn(self.key, links["inline"])
        self.assertNotIn(name, links["inline"])
        self.assertEqual(self.get(links["inline"]+"/"+other)[0],403)
        self.assertEqual(self.get(links["inline"], {"Sec-Fetch-Site":"cross-site"})[0],403)
        status,headers,body=self.get(links["inline"]+"?photo="+other)
        self.assertEqual(status,200)
        self.assertEqual(headers["Content-Type"],"image/png")
        self.assertEqual(headers["Content-Disposition"],f'inline; filename="{name}"')
        self.assertEqual(headers["Cross-Origin-Resource-Policy"],"same-origin")
        self.assertEqual(body,self.originals[name])
        status,headers,body=self.get(links["download"])
        self.assertEqual(headers["Content-Disposition"],f'attachment; filename="{name}"')
        self.assertEqual(body,self.originals[name])
        with patch("viewfinder.SINGLE_PHOTO_TTL",0):
            _,_,body=self.post("/photo-ticket",{"photo":name})
        self.assertEqual(self.get(json.loads(body)["inline"])[0],403)
