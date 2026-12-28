"""Physical FAISS partitions; scope is request-local, never global mutable selection."""
import json
import os
import threading
import uuid
from pathlib import Path
from copy import copy, deepcopy
from langchain_core.documents import Document
from langchain_community.vectorstores import FAISS
from core.knowledge_scope import current_scope, active_documents, DEFAULT_KB_ID
from core.retrieval_evaluator import publish_step
import numpy as np

class ScopedVectorStore:
    def __init__(self, legacy):
        self.legacy = legacy
        self._root = Path(legacy.persist_directory).absolute()
        self._partition_root = self._root / "_libraries"
        self._locks = {}
        self._guard = threading.RLock()
        self._cache = {}

    def __getattr__(self, key):
        # Legacy helper/test compatibility; private stores are never exposed here.
        return getattr(self.legacy, key)

    def _lock(self, kb_id):
        with self._guard:
            return self._locks.setdefault(kb_id, threading.RLock())

    def _dir(self, kb_id):
        if not isinstance(kb_id, int) or isinstance(kb_id, bool) or kb_id <= 0:
            raise ValueError("invalid knowledge base id")
        home = self._root if kb_id == DEFAULT_KB_ID else self._partition_root / str(kb_id)
        # Reject symlinks/junction aliases, even when the leaf does not exist.
        if home.resolve() != home.absolute():
            raise RuntimeError("invalid index directory")
        return home

    def _model(self):
        return str(getattr(self.legacy.embeddings, "model", None)
                   or getattr(self.legacy.embeddings, "model_name", None)
                   or type(self.legacy.embeddings).__name__)

    def _load(self, kb_id):
        if self.legacy.use_milvus:
            raise RuntimeError("multi-knowledge-base requires FAISS")
        directory = self._dir(kb_id)
        manifest_path = directory / "kb-manifest.json"
        if not manifest_path.exists():
            if (directory / "generations").exists():
                raise RuntimeError("missing authoritative index manifest")
            if kb_id == DEFAULT_KB_ID:
                return self.legacy.vector_store
            # Never guess ownership/model for an unexpected existing private index.
            if directory.exists() and (directory / "index.faiss").exists():
                raise RuntimeError("unmanifested private index")
            return None
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        generation = manifest.get("generation")
        if (type(manifest.get("kb_id")) is not int or manifest["kb_id"] != kb_id
                or manifest.get("model") != self._model()
                or not isinstance(generation, str) or len(generation) != 32
                or any(c not in "0123456789abcdef" for c in generation)
                or type(manifest.get("dimension")) is not int or manifest["dimension"] <= 0):
            raise RuntimeError("index manifest mismatch")
        if kb_id in self._cache and self._cache[kb_id][0] == generation:
            return self._cache[kb_id][1]
        location = directory / "generations" / generation
        if location.resolve() != location.absolute():
            raise RuntimeError("invalid index generation")
        store = FAISS.load_local(str(location), self.legacy.embeddings, allow_dangerous_deserialization=True)
        if store.index.d != manifest["dimension"]:
            raise RuntimeError("index dimension mismatch")
        self._cache[kb_id] = (generation, store)
        return store

    def _save(self, kb_id, store):
        directory = self._dir(kb_id)
        generation = uuid.uuid4().hex
        location = directory / "generations" / generation
        location.mkdir(parents=True)
        temp = directory / ("manifest-" + generation + ".tmp")
        manifest_path = directory / "kb-manifest.json"
        old_generation = self._cache.get(kb_id)
        try:
            # No mutation of the previous snapshot or historical default files.
            store.save_local(str(location))
            manifest = {"kb_id": kb_id, "model": self._model(), "dimension": int(store.index.d),
                        "generation": generation}
            temp.write_text(json.dumps(manifest), encoding="utf-8")
            os.replace(temp, manifest_path)
        except BaseException:
            # Only delete exact files created by this failed publish, never original data.
            try:
                temp.unlink(missing_ok=True)
                for name in ("index.faiss", "index.pkl"):
                    (location / name).unlink(missing_ok=True)
                location.rmdir()
                try:
                    location.parent.rmdir()  # only if empty; leaves existing snapshots intact
                except OSError:
                    pass
            except OSError:
                pass
            raise
        if old_generation and old_generation[0] != generation:
            previous = directory / "generations" / old_generation[0]
            try:
                if previous.resolve() == previous.absolute():
                    for name in ("index.faiss", "index.pkl"):
                        (previous / name).unlink(missing_ok=True)
                    previous.rmdir()
            except OSError:
                pass  # stale generation is never selected; operator cleanup documented
        self._cache[kb_id] = (generation, store)
    @staticmethod
    def _doc_id(doc):
        value = doc.metadata.get("doc_id")
        if isinstance(value, bool) or not str(value).isascii() or not str(value).isdecimal():
            return None
        return int(value)

    @staticmethod
    def _clone(store):
        result = copy(store)
        result.index = deepcopy(store.index)
        result.docstore = deepcopy(store.docstore)
        result.index_to_docstore_id = dict(store.index_to_docstore_id)
        return result

    @staticmethod
    def _delete_from(store, doc_id):
        if store is None:
            return False
        ids = [key for key, doc in store.docstore._dict.items()
               if ScopedVectorStore._doc_id(doc) == doc_id]
        if ids:
            if store.delete(ids) is not True:
                raise RuntimeError("vector deletion failed")
        return bool(ids)

    def replace_document(self, kb_id, doc_id, documents):
        """Idempotent copy-on-write replacement; publish after successful embeddings."""
        if any(self._doc_id(doc) != doc_id or doc.metadata.get("kb_id") != kb_id for doc in documents):
            raise ValueError("document index identity mismatch")
        with self._lock(kb_id):
            old = self._load(kb_id)
            if not documents:
                raise ValueError("empty document")
            if old is None:
                store = FAISS.from_documents(documents, self.legacy.embeddings)
            else:
                store = self._clone(old)
                # Retain the shared client, not a copied telemetry or HTTP client.
                store.embedding_function = self.legacy.embeddings
                self._delete_from(store, doc_id)
                store.add_documents(documents)
            self._save(kb_id, store)

    def delete_scoped_document(self, kb_id, doc_id):
        with self._lock(kb_id):
            old = self._load(kb_id)
            if old is None:
                return
            store = self._clone(old)
            store.embedding_function = self.legacy.embeddings
            if self._delete_from(store, doc_id):
                self._save(kb_id, store)

    @staticmethod
    def _rank(store, query_vector, k, kb, active):
        eligible = []
        docs = []
        for index, key in store.index_to_docstore_id.items():
            doc = store.docstore.search(key)
            if not isinstance(doc, Document):
                continue
            doc_id = ScopedVectorStore._doc_id(doc)
            if active.get(doc_id, (None, None))[0] != kb.id:
                continue
            claimed = doc.metadata.get("kb_id")
            if claimed is not None and str(claimed) != str(kb.id):
                continue
            if kb.id != DEFAULT_KB_ID and claimed is None:
                continue
            eligible.append(int(index))
            docs.append(doc)
        if not eligible:
            return []
        vectors = np.stack([store.index.reconstruct(i) for i in eligible]).astype("float32")
        q = np.asarray(query_vector, dtype="float32").reshape(-1)
        if q.shape[0] != vectors.shape[1] or not np.isfinite(q).all():
            raise RuntimeError("query embedding dimension/model mismatch")
        norm = np.linalg.norm(vectors, axis=1)
        scores = (vectors @ q) / np.maximum(norm * np.linalg.norm(q), 1e-12)
        out = []
        for i in np.argsort(-scores, kind="stable")[:k]:
            d = docs[int(i)]
            score = float(scores[i])
            if not np.isfinite(score):
                continue
            doc_id = ScopedVectorStore._doc_id(d)
            md = dict(d.metadata)
            md.update(doc_id=doc_id, kb_id=kb.id, kb_name=kb.name, score=score, source=active[doc_id][1])
            out.append(Document(page_content=d.page_content, metadata=md))
        return out

    def _scoped_candidates(self, query, k, scope):
        libraries, active = active_documents(scope)
        query_vector = None
        combined = []
        for kb_id in scope.ids:
            if not any(value[0] == kb_id for value in active.values()):
                continue
            with self._lock(kb_id):
                store = self._load(kb_id)
                if store is None or not store.index.ntotal:
                    continue
                if query_vector is None:
                    query_vector = self.legacy.embeddings.embed_query(query)
                combined.extend(self._rank(store, query_vector, k, libraries[kb_id], active))
        # Recheck after I/O and ranking: no stale/deleted/moved document is served.
        refreshed_libraries, refreshed_docs = active_documents(scope)
        combined = [d for d in combined if refreshed_docs.get(d.metadata["doc_id"], (None,))[0] == d.metadata["kb_id"]]
        for d in combined:
            d.metadata["kb_name"] = refreshed_libraries[d.metadata["kb_id"]].name
            d.metadata["source"] = refreshed_docs[d.metadata["doc_id"]][1]
        combined.sort(key=lambda d: d.metadata["score"], reverse=True)
        # This is a candidate stage trace, not a claim of final evidence/citations.
        publish_step("knowledge_scope", {"mode": scope.mode,
                     "candidate_libraries": [{"kb_id": kb.id, "kb_name": kb.name} for kb in refreshed_libraries.values()],
                     "retrieved_library_ids": sorted({d.metadata["kb_id"] for d in combined[:k]})})
        return combined[:k]

    def search(self, query, k=3, filter_dict=None, similarity_threshold=0.45, use_rerank=True):
        scope = current_scope()
        if scope is None:
            # Direct legacy tooling only; incoming HTTP requests always install scope.
            return self.legacy.search(query, k=k, filter_dict=filter_dict,
                                      similarity_threshold=similarity_threshold, use_rerank=use_rerank)
        if filter_dict:
            raise ValueError("unsupported scoped filter")
        reranker = self.legacy.reranker if use_rerank else None
        candidates = self._scoped_candidates(query, k * 3 if reranker else k, scope)
        if reranker and candidates:
            try:
                results = reranker.rerank(query, candidates, top_k=k)
                docs = []
                allowed = {id(d) for d in candidates}
                for result in results:
                    doc = result.document
                    if id(doc) not in allowed:
                        raise ValueError("invalid reranker output")
                    doc.metadata["rerank_score"] = float(result.score)
                    docs.append(doc)
                return docs[:k]
            except Exception:
                pass
        return [d for d in candidates if d.metadata["score"] >= similarity_threshold][:k]

    def search_strict(self, query, k=3, similarity_threshold=0.45):
        scope = current_scope()
        if scope is None:
            raise RuntimeError("strict scoped retrieval outside request")
        return [d for d in self._scoped_candidates(query, k, scope)
                if d.metadata["score"] >= similarity_threshold][:k]

    def get_stats(self):
        # Management stats retain legacy default only, not all users' private stores.
        with self._lock(DEFAULT_KB_ID):
            store = self._load(DEFAULT_KB_ID)
            return {"using_milvus": False, "doc_count": int(store.index.ntotal) if store is not None else 0}

    def delete_collection(self):
        raise RuntimeError("bulk vector collection deletion is disabled")

    def migrate_faiss_to_milvus(self):
        raise RuntimeError("multi-library migration is not supported")
