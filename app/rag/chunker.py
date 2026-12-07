"""文档分块：标题优先 + 句子兜底 + 父子索引。

设计原则（来自实际踩坑）
------------------------
1. **按句子切，不按字符切**
   中文一个句子往往就是一个完整语义单元。按字符硬切会产生半句残片，
   在 2-gram 检索里反而是噪声。按 。！？； 切分，语义边界天然保留。

2. **标题路径拼进块首**
   检索是 2-gram + TF-IDF，把「培养方案 > 专业核心 > 机器学习」放在块首，
   能显著提升相关查询的召回——尤其当关键词只出现在标题里的时候。
   这是低成本高收益的一步。

3. **父子索引（small-to-big）**
   矛盾在于：块要小才好检索，上下文要大才完整。
   解法是索引粒度小（句子组），返回粒度大（整个小节）。
   命中任一子块，就把父块整体交给下游。

4. **overlap 用句子而非字符**
   字符重叠会产生半句残片；句子重叠不会。有了父子索引后，
   上下文由父块补齐，overlap 甚至可以取消。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
# 按中文句末标点切分，保留标点
_SENT_RE = re.compile(r"[^。！？；\n]+[。！？；]?")

MAX_CHUNK_LEN = 800   # 单块上限，超过则另起
MIN_CHUNK_LEN = 150   # 过短的块并入前一块


@dataclass
class Chunk:
    text: str
    heading_path: str          # 如「培养方案 > 专业核心 > 机器学习」
    parent_id: int             # 所属小节 ID
    char_len: int = field(init=False)

    def __post_init__(self) -> None:
        self.char_len = len(self.text)


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT_RE.findall(text) if s.strip()]


def _chunk_section(
    heading_path: str, body: str, parent_id: int
) -> list[Chunk]:
    """把一个小节按句子累积切块，过短尾块并入前一块。"""
    sentences = split_sentences(body)
    if not sentences:
        return []

    blocks: list[list[str]] = []
    buf: list[str] = []
    for sent in sentences:
        if buf and len("".join(buf)) + len(sent) > MAX_CHUNK_LEN:
            blocks.append(buf)
            buf = [sent]
        else:
            buf.append(sent)
    if buf:
        blocks.append(buf)

    # 过短的尾块并入前一块（同小节内，允许略超上限）
    if len(blocks) > 1 and len("".join(blocks[-1])) < MIN_CHUNK_LEN:
        blocks[-2].extend(blocks.pop())

    return [
        Chunk(text="".join(b), heading_path=heading_path, parent_id=parent_id)
        for b in blocks
        if "".join(b).strip()
    ]


def chunk_document(text: str) -> list[Chunk]:
    """按 markdown 标题层级切小节，小节内再按句子切块。

    每个小节分配一个 parent_id，用于父子索引：检索时用小块，
    交给下游时用同一 parent_id 的所有块拼接。
    """
    lines = text.splitlines()
    chunks: list[Chunk] = []

    heading_stack: list[tuple[int, str]] = []   # (level, title)
    current_body: list[str] = []
    current_path = ""
    parent_id = 0

    def flush() -> None:
        nonlocal current_body, parent_id
        body = "\n".join(current_body).strip()
        if body:
            path = current_path or "正文"
            chunks.extend(_chunk_section(path, body, parent_id))
            parent_id += 1
        current_body = []

    for line in lines:
        m = _HEADING_RE.match(line.strip())
        if m:
            flush()
            level = len(m.group(1))
            title = m.group(2).strip()
            # 维护标题栈，构造完整路径
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, title))
            current_path = " > ".join(t for _, t in heading_stack)
            continue
        current_body.append(line)

    flush()
    return chunks


def chunk_text(text: str, chunk_size: int = MAX_CHUNK_LEN, overlap: int = 0) -> list[str]:
    """兼容旧接口：返回纯文本块列表（带标题前缀）。

    新代码建议用 chunk_document()，能拿到 heading_path 与 parent_id。
    """
    out: list[str] = []
    for c in chunk_document(text):
        prefix = f"[{c.heading_path}] " if c.heading_path else ""
        out.append(prefix + c.text)
    return out
