"""检索器：有 embedding 用向量，没有则用中文 2-gram TF-IDF 兜底。"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from ..db import get_conn

_CN_RE = re.compile(r"[\u4e00-\u9fa5]+")
_EN_RE = re.compile(r"[a-zA-Z]+|\d+")

# 中文虚词与疑问词：参与 2-gram 会制造大量噪声。
# 例如「挂科了怎么办」会产生「了怎」「怎么」「么办」三个 token，
# 而「课程时间冲突了怎么办」也含后两个，导致真正的关键词「挂科」被稀释。
_STOP_CHARS = set("的了怎么办呢吗吧啊呀哦嗯是不在有和与或就都也很还"
                  "这那个些什么如何为何多少几请问一下能可以要会")
# 成对出现的虚词组合（2-gram 层直接丢弃）
_STOP_BIGRAMS = {
    "怎么", "么办", "了怎", "什么", "如何", "为什", "可以", "能可",
    "是不", "不是", "这个", "那个", "哪些", "一下", "请问",
}


def tokenize(text: str) -> list[str]:
    """中文按 2-gram 切分，英文/数字按词切分。不依赖 jieba。

    关键处理：过滤含虚词的 2-gram。这些词在几乎所有中文问句里都出现，
    IDF 很低，保留它们只会稀释实词的权重。
    """
    tokens: list[str] = []
    for seg in _CN_RE.findall(text):
        if len(seg) == 1:
            if seg not in _STOP_CHARS:
                tokens.append(seg)
            continue
        for i in range(len(seg) - 1):
            gram = seg[i:i + 2]
            if gram in _STOP_BIGRAMS:
                continue
            # 两端都是虚词的组合直接丢弃（如「了怎」「么办」）
            if gram[0] in _STOP_CHARS and gram[1] in _STOP_CHARS:
                continue
            tokens.append(gram)
    tokens.extend(t.lower() for t in _EN_RE.findall(text))
    return tokens


class Retriever:
    def __init__(self) -> None:
        self._docs: list[dict[str, Any]] = []
        self._df: Counter = Counter()
        self._tf: list[Counter] = []
        self._loaded = False

    def _load(self) -> None:
        if self._loaded:
            return
        with get_conn() as conn:
            rows = conn.execute(
                "SELECT id,title,category,content,chunk_index,"
                "COALESCE(heading_path,'') AS heading_path,"
                "COALESCE(parent_id,0) AS parent_id "
                "FROM kb_documents ORDER BY id"
            ).fetchall()
        self._docs = [dict(r) for r in rows]
        for doc in self._docs:
            # 标题路径拼进索引文本：关键词只出现在标题里时也能召回
            index_text = f"{doc['heading_path']} {doc['title']} {doc['content']}"
            tf = Counter(tokenize(index_text))
            self._tf.append(tf)
            for term in tf:
                self._df[term] += 1
        self._loaded = True

    def reload(self) -> None:
        self._loaded = False
        self._docs = []
        self._df = Counter()
        self._tf = []
        self._load()

    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        self._load()
        if not self._docs:
            return []

        q_tokens = tokenize(query)
        if not q_tokens:
            return []
        q_tf = Counter(q_tokens)
        n_docs = len(self._docs)
        scores: list[float] = []

        for tf in self._tf:
            score = 0.0
            length = sum(tf.values()) or 1
            for term, qn in q_tf.items():
                if term not in tf:
                    continue
                idf = math.log((n_docs + 1) / (self._df[term] + 1)) + 1.0
                score += (tf[term] / length) * idf * qn
            scores.append(score)

        ranked = sorted(
            zip(self._docs, scores), key=lambda x: x[1], reverse=True
        )[:top_k]

        max_score = ranked[0][1] if ranked and ranked[0][1] > 0 else 1.0
        results: list[dict[str, Any]] = []
        seen_parents: set[tuple[str, int]] = set()

        for d, s in ranked:
            if s <= 0:
                continue
            key = (d["title"], d.get("parent_id", 0))
            # 父子索引：同一小节只返回一次，内容用整节拼接，保证上下文完整
            if key in seen_parents:
                continue
            seen_parents.add(key)
            results.append(
                {
                    "title": d["title"],
                    "category": d["category"],
                    "content": self._parent_text(d["title"], d.get("parent_id", 0)),
                    "heading_path": d.get("heading_path", ""),
                    "chunk_index": d["chunk_index"],
                    "score": round(s / max_score, 4),
                    "raw_score": round(s, 6),
                }
            )
            if len(results) >= top_k:
                break
        return results

    def _parent_text(self, title: str, parent_id: int) -> str:
        """取同属一个小节的全部块，拼成完整上下文。"""
        parts = [
            d["content"]
            for d in self._docs
            if d["title"] == title and d.get("parent_id", 0) == parent_id
        ]
        return "\n".join(parts) if parts else ""


retriever = Retriever()
