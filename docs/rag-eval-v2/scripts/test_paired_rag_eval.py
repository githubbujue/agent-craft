import json
from pathlib import Path
import tempfile
import unittest
from paired_rag_eval import sample,plan,row_score,aggregate,verify_plan,reserved,finish_reservation

class Spy(dict):
    def __getitem__(self,key):
        if key not in ("id","category","group","split"):
            raise AssertionError("gold leakage")
        return super().__getitem__(key)

def synthetic():
    return [Spy(id=f"{s}-{c}-{i}", category=c, group=f"{s}-{c}-{i}", split=s)
            for s in ("dev","heldout") for c in ("L1","L2","L3","unanswerable") for i in range(6)]

class TestEval(unittest.TestCase):
    def test_sample_balanced_no_gold(self):
        rows=synthetic()
        actual=sample(rows,"heldout",12,"fixed")
        self.assertEqual(actual,sample(list(reversed(rows)),"heldout",12,"fixed"))
        self.assertEqual({c:sum(r["category"]==c for r in actual) for c in ("L1","L2","L3","unanswerable")},
                         dict.fromkeys(("L1","L2","L3","unanswerable"),3))
        self.assertEqual(len({r["group"] for r in actual}),12)

    def test_group_leak_fails(self):
        rows=[dict(x) for x in synthetic()]
        rows[24]["group"]=rows[0]["group"]
        with tempfile.TemporaryDirectory() as t:
            d=Path(t)/"data.json";d.write_text(json.dumps(rows))
            with self.assertRaises(ValueError):plan(d,Path(t)/"exp")

    def test_budget_no_repeat_and_abort(self):
        with tempfile.TemporaryDirectory() as t:
            d=Path(t)/"data.json";d.write_text(json.dumps([dict(x) for x in synthetic()]))
            exp=Path(t)/"exp";p=plan(d,exp,2)
            x=reserved(exp,p,"baseline","dev","one");finish_reservation(x,"failed")
            with self.assertRaises(FileExistsError):reserved(exp,p,"baseline","dev","one")
            x=reserved(exp,p,"baseline","dev","two");finish_reservation(x,"failed")
            with self.assertRaises(RuntimeError):reserved(exp,p,"optimized","dev","one")
            self.assertEqual(verify_plan(d,exp)["max_sse_requests"],8)

    def test_literal_and_source_scoring_are_not_semantic(self):
        gold={"id":"q","split":"dev","category":"L1","expected_sources":["a","b"],
              "required_facts":["4 days"],"forbidden_facts":["8 days"],"answerable":True,
              "expected_answer":"4 days","evidence":["a"]}
        row=row_score(gold,{"answer":"not 4 days, 8 days","success":False,"source_files":["a","other"]})
        self.assertEqual(row["literal_fact_recall"],1)
        self.assertFalse(row["literal_all_required_no_forbidden"])
        self.assertEqual(row["source_precision"],.5);self.assertEqual(row["source_recall"],.5)
        self.assertEqual(row["semantic_grade"],"manual_required")
        self.assertEqual(aggregate([row])["completion_rate"],0)

if __name__=="__main__":unittest.main()
