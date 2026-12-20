"""Optional streaming capability for LLM adapters.

Adapters that implement `stream_text` let the engine emit incremental `token`
events. The mock implements it deterministically. The OpenAI and Anthropic
adapters do not stream yet, so the engine emits one `token` event with the full
text for them; that difference is documented rather than hidden.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol, runtime_checkable


@runtime_checkable
class StreamingLlmAdapter(Protocol):
    def stream_text(self, text: str) -> AsyncIterator[str]: ...
