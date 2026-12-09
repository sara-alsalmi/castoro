import unittest
import integration_quality as Q
class QualityTests(unittest.TestCase):
    def test_roundtrip(self):
        box=[12.4,50.7,299.1,499.9]
        for a,b in zip(box,Q.transform(Q.transform(box,1.3,1.301),1.3,1.301,True)):
            self.assertAlmostEqual(a,b)
    def test_ownership(self):
        boxes=[dict(box=[0,0,100,100]),dict(box=[200,0,300,100])]
        e=dict(box=[40,40,60,60],confidence=.98,parsed={"equipment_type":"tank"})
        self.assertEqual(Q.tank_evidence(boxes,[e],[]),{0:"tank"})
        self.assertEqual(Q.tank_evidence(boxes,[e,{**e,"parsed":{"equipment_type":"pump"}}],[]),{0:"conflict"})
        self.assertIsNone(Q.nearest_tag([x["box"] for x in boxes],(150,50)))
    def test_coords(self):
        d=dict(size=[100,200],symbols=[dict(box=[1,2,3,4])],text=[],lines=[],points=[])
        self.assertEqual(Q.validate_coordinates(d),[])
        d["points"]=[dict(xy=[101,20])]
        self.assertTrue(Q.validate_coordinates(d))
    def test_eval(self):
        g=[dict(box=[0,0,10,10],**{"class":"tank"})]
        result=Q.evaluate(g+g,g)["tank"]
        self.assertEqual((result["tp"],result["fp"],result["fn"]),(1,1,0))
if __name__=="__main__": unittest.main()
