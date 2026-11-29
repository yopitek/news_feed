"""
GX10 local vLLM summarizer (T-288 design §1.2).

Enabled only when LOCAL_LLM_BASE_URL is set, so CI keeps its cloud chain.
When it fails too often it disables itself and summarize_by_category falls
through to the cloud providers.
"""
import logging
import os
import threading
from typing import Optional

from .summarizer import BaseSummarizer

logger = logging.getLogger(__name__)

LOCAL_LLM_MODEL = "qwen3.8-flash-next"
LOCAL_LLM_CONCURRENCY = 3
# Give up on the local server once more than this share of articles fail,
# measured after at least ERROR_RATE_MIN_CALLS articles.
ERROR_RATE_LIMIT = 0.2
ERROR_RATE_MIN_CALLS = 10


class LocalVLLMSummarizer(BaseSummarizer):
    # Qwen3 in thinking mode can spend the whole max_tokens on reasoning.
    extra_payload = {"chat_template_kwargs": {"enable_thinking": False}}

    def __init__(self):
        base = os.environ["LOCAL_LLM_BASE_URL"].rstrip("/")
        if not base.endswith("/chat/completions"):
            base += "/chat/completions"
        super().__init__(
            os.environ.get("LOCAL_LLM_API_KEY", ""),
            base,
            os.environ.get("LOCAL_LLM_MODEL") or LOCAL_LLM_MODEL,
        )
        self.concurrency = int(os.environ.get("LOCAL_LLM_CONCURRENCY") or LOCAL_LLM_CONCURRENCY)
        self._calls = 0
        self._failures = 0
        self._lock = threading.Lock()
        logger.info("Using local vLLM %s at %s (concurrency %d)",
                    self.model, self.api_base, self.concurrency)

    def _call_api(self, system_prompt: str, user_prompt: str) -> Optional[str]:
        if self.disabled:
            return None
        result = super()._call_api(system_prompt, user_prompt)
        with self._lock:
            self._calls += 1
            self._failures += result is None
            if (self._calls >= ERROR_RATE_MIN_CALLS
                    and self._failures / self._calls > ERROR_RATE_LIMIT):
                self.disabled = True
                logger.error(
                    "local vLLM failed %d of %d articles; disabling it and using "
                    "the cloud providers for the rest", self._failures, self._calls)
        return result
