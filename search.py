from pathlib import Path

import numpy as np
from fastembed import TextEmbedding

DATA = Path(__file__).parent / "data"
model = TextEmbedding("BAAI/bge-small-en-v1.5")


def chunk(text: str, size: int = 800) -> list[str]:
    chunks, buf = [], ""
    for para in text.split("\n\n"):
        if buf and len(buf) + len(para) > size:
            chunks.append(buf)
            buf = ""
        buf = f"{buf}\n\n{para}" if buf else para
    if buf:
        chunks.append(buf)
    return chunks


def embed(texts: list[str]) -> np.ndarray:
    vecs = np.array(list(model.embed(texts)))
    return vecs / np.linalg.norm(vecs, axis=1, keepdims=True)


chunks = [
    {"id": f"{path.stem}#{i}", "text": text}
    for path in sorted(DATA.glob("*.md"))
    for i, text in enumerate(chunk(path.read_text(encoding="utf-8")))
]
vectors = embed([c["text"] for c in chunks])


def search(query: str, k: int = 4) -> list[dict]:
    scores = vectors @ embed([query])[0]
    top = np.argsort(scores)[::-1][:k]
    return [{**chunks[i], "score": round(float(scores[i]), 3)} for i in top]
