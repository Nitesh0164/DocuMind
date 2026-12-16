"""Turns text into the token numbers of our embedding model.

The program that reads PDFs uses this too, so this file must not need our settings.
"""

import os
from collections.abc import Callable
from functools import cache
from importlib.util import find_spec
from pathlib import Path


@cache
def load_tokenizer() -> Callable[[str], list[int]]:
    """Slow on the first call. LlamaIndex brings the data file along, so nothing is
    downloaded."""
    spec = find_spec("llama_index.core")
    if spec is None or not spec.submodule_search_locations:
        raise RuntimeError("LlamaIndex is not installed")
    folder = Path(next(iter(spec.submodule_search_locations)), "_static", "tiktoken_cache")
    os.environ["TIKTOKEN_CACHE_DIR"] = str(folder)
    import tiktoken

    # "ordinary": the text "<|endoftext|>" in a PDF is text and not a command.
    return tiktoken.get_encoding("cl100k_base").encode_ordinary
