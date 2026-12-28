import unittest, tempfile
from pathlib import Path
from types import SimpleNamespace
import retrieval_ablation as r
class TestAblation(unittest.TestCase):
    def test_deduplicate_recall(self):
        xs=[{"file":"a"},{"file":"a"},{"file":"b"}]
        self.assertEqual(r.metrics(xs,["a","c"],True),{"hit":1,"recall":.5,"mrr":1.0,"negative_evidence_fp":None})
        self.assertEqual(r.metrics(xs,[],False)["negative_evidence_fp"],1)
        self.assertEqual(r.metrics([],[],False)["negative_evidence_fp"],0)
    def test_deterministic_group_balanced(self):
        rows=[{"id":str(i),"category":str(i%3),"group":str(i%4)} for i in range(12)]
        first=r.choose(rows,4)
        self.assertEqual(len({x["group"] for x in first}),4)
        self.assertEqual(first,r.choose(list(reversed(rows)),4))
    def test_lexical_rank_and_rrf(self):
        docs=[{"text":"合同保修十天"},{"text":"设备更换期限"},{"text":"天气预报"}]
        self.assertEqual(r.bm25(docs,"设备更换")[0][0],1)
        self.assertEqual(r.rrf([0,1],[1,2])[0],1)
    def test_evidence_only_literal(self):
        xs=[{"file":"a","text":"有效期  三个月"}]
        self.assertEqual(r.ev_hits(xs,[{"file":"a","quote":"有效期三个月"}]),1)
        self.assertIsNone(r.ev_hits(xs,["unknown schema"]))
    def test_plan_excludes_legacy_and_groups(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            ds=root/"ds.json";out=root/"plan.json"
            r.write(ds,[{"id":"l","split":"legacy","category":"x","group":"g0"},{"id":"a","split":"dev","category":"x","group":"g1"},{"id":"b","split":"heldout","category":"y","group":"g2"}])
            r.plan(SimpleNamespace(dataset=ds,out=out,dev=48,heldout=24,dev_rewrite=24,heldout_rewrite=12))
            p=r.read(out)
            self.assertEqual(p["splits"]["dev"]["ids"],["a"])
            self.assertEqual(p["splits"]["heldout"]["ids"],["b"])
            r.validate_plan(p,ds)

    def test_real_faiss_and_search_parity_with_cached_embedding(self):
        # Compile actual two source methods without importing provider dependencies.
        import ast, logging, typing, numpy as np
        source=Path(__file__).resolve().parents[3]/"python-service/core/vector_store.py"
        tree=ast.parse(source.read_text(encoding="utf-8"))
        cls=next(x for x in tree.body if isinstance(x,ast.ClassDef) and x.name=="VectorStoreManager")
        methods=[x for x in cls.body if isinstance(x,ast.FunctionDef) and x.name in ("_faiss_cosine_search","search")]
        code=compile(ast.Module(body=methods,type_ignores=[]),"<production retrieval source>","exec")
        namespace={"List":typing.List,"Optional":typing.Optional,"Dict":typing.Dict,"Any":typing.Any,"Document":object,
                   "config":SimpleNamespace(logger=logging.getLogger("fake"))}
        exec(code,namespace)
        cls=type("FakeManager",(),{x.name:namespace[x.name] for x in methods})
        v=cls()
        docs=[SimpleNamespace(metadata={"doc_id":n}) for n in range(3)]
        vectors=np.array([[1.,0.],[.5,.5],[-1.,0.]],dtype="float32")
        v.vector_store=SimpleNamespace(index=SimpleNamespace(ntotal=3,reconstruct_n=lambda *_:vectors),
            index_to_docstore_id={i:str(i) for i in range(3)},docstore=SimpleNamespace(search=lambda k:docs[int(k)]))
        v.use_milvus=False;v.reranker=None;cache={};paid=[0]
        def embed(q):
            if q not in cache:paid[0]+=1;cache[q]=[1.,0.]
            return cache[q]
        v.embeddings=SimpleNamespace(embed_query=embed)
        pairs=v._faiss_cosine_search("synthetic",3)
        want=[d for d,sim in pairs[:2] if sim>=.45]
        got=v.search("synthetic",k=2,similarity_threshold=.45,use_rerank=False)
        self.assertEqual(want,got);self.assertEqual(paid[0],1)
        self.assertAlmostEqual(pairs[0][1],1.0)

if __name__=="__main__":unittest.main()
