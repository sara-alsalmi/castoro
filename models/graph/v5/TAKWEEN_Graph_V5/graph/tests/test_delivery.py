import unittest
import numpy as np
from .test_synthetic import crossing_doc
from graph.graph_builder import build_graph
from graph.evaluation import semantic_metrics

class Delivery(unittest.TestCase):
    def test_mask_crossing(self):
        d=crossing_doc()
        d['lines']=[]
        m=np.zeros((120,200),np.uint8)
        m[60,40:161]=1
        m[10:111,100]=1
        g=build_graph(d,mask=m)['graph']
        self.assertEqual(g['stats']['line_provenance']['solid'],'mask')
        self.assertEqual(len(g['semantic_edges']),1)
        self.assertEqual({g['semantic_edges'][0][k] for k in ('source','target')},{'EQ-000','EQ-001'})
    def test_unmatched_penalty(self):
        a,b,*_=semantic_metrics({('a','b'),('b','c')},{('1','2'),('2','3')},{'a':'1','b':'2'})
        self.assertEqual(a['f1'],1)
        self.assertEqual(b['f1'],0.5)
