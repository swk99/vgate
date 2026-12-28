import unittest
from itertools import product
from threading import Thread
from http.client import HTTPConnection
from gate import *
from server import make

class Tests(unittest.TestCase):
    def test_all_masks(self):
        for n in range(6):
            for mask in product(ABC+'?',repeat=n):
                scores=[run(word)[-1] for word in product(*(ABC if x=='?' else x for x in mask))]
                for tight in (True,False):
                    self.assertEqual(bounds(mask,tight=tight),(min(scores),max(scores)))

    def test_resolution(self):
        for seq in product(ABC,repeat=5):
            for newest in (True,False):
                result,num=resolve(run(seq[:1]),3,seq[-1],seq[1:4].__getitem__,newest)
                self.assertEqual(result,decide(seq))
                self.assertLessEqual(num,3)

    def test_timeout(self):
        def fail(i):
            raise TimeoutError
        self.assertEqual(resolve(run('R'),1,'S',fail),('HOLD',0))
        self.assertEqual(resolve(START,1,'S',fail),('ALLOW',0))

    def test_order_and_peak(self):
        self.assertEqual(decide('RASNNNN'),'BLOCK')
        self.assertEqual(decide('ARS'),'ALLOW')
        self.assertEqual(decide('R?S'),'HOLD')
        self.assertEqual(decide('RNAS'),'BLOCK') # equality at 9

    def exercise(self,check,requests):
        with make(0,check) as srv:
            thread=Thread(target=srv.serve_forever,args=(.02,))
            thread.start()
            try:
                for method,path,body,code in requests:
                    with_client=HTTPConnection(*srv.server_address,timeout=2)
                    with_client.request(method,path,body)
                    reply=with_client.getresponse()
                    self.assertEqual(reply.status,code)
                    reply.read()
                    with_client.close()
                return srv.origin_calls
            finally:
                srv.shutdown()
                thread.join()

    def test_pre_origin(self):
        self.assertEqual(self.exercise(False,[('GET','/catalog',None,200),
          ('POST','/identity',b'',200),('POST','/export',b'',403),
          ('GET','/',None,403)]),['R','A'])

    def test_checker(self):
        self.exercise(True,[('POST','/check',s,c) for s,c in
          [('N',200),('RAS',403),('R?S',503),('X',400)]])

if __name__=='__main__':
    unittest.main()
