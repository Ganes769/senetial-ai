"""Local embeddings via Ollama.

Default model is nomic-embed-text (768 dims). If you change the model,
EMBED_DIM and the vector(...) column in scripts/setup_memory.py must match.
"""

import os
from functools import lru_cache

from dotenv import load_dotenv
from langchain_ollama import OllamaEmbeddings

load_dotenv()

EMBED_DIM = int(os.getenv("OLLAMA_EMBED_DIM", "768"))


@lru_cache(maxsize=1)
def get_embedder() -> OllamaEmbeddings:
    return OllamaEmbeddings(
        model=os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text"),
        base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
    )


def memory_text(title: str | None, content: str | None) -> str:
    """What we embed: title + summary, not the full raw text."""
    title = (title or "").strip()
    content = (content or "").strip()[:2000]
    return f"{title}\n\n{content}".strip()


def embed_texts(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    return get_embedder().embed_documents(texts)


def embed_query(query: str) -> list[float]:
    return get_embedder().embed_query(query)


def to_pgvector(vec: list[float]) -> str:
    """Format a vector as a pgvector literal, used with CAST(:x AS vector)."""
    return "[" + ",".join(f"{v:.7f}" for v in vec) + "]"
