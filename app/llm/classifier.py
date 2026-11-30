"""LiteLLM client wrapper and strict LLM output validation boundary."""

from __future__ import annotations

import os
import re
from typing import Protocol

from pydantic import ValidationError

from app.db.schemas import ClassificationResult
from app.llm.prompts import SYSTEM_PROMPT, build_user_prompt

_CODE_FENCE_RE = re.compile(
    r"^```(?:json)?\s*\n?(.*?)\n?```$", re.DOTALL | re.IGNORECASE
)


class LLMValidationError(Exception):
    """Raised when the model returns empty, malformed, or out-of-schema output."""


class LLMClient(Protocol):
    async def complete(self, system_prompt: str, user_prompt: str) -> str: ...


def parse_and_validate(raw_text: str) -> ClassificationResult:
    cleaned = raw_text.strip()
    fence_match = _CODE_FENCE_RE.match(cleaned)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    try:
        return ClassificationResult.model_validate_json(cleaned)
    except ValidationError as exc:
        raise LLMValidationError(f"Invalid model output: {exc}") from exc


class LiteLLMClient:
    """Thin LiteLLM wrapper using structured outputs, with retries left to the worker."""

    def __init__(
        self, model: str, api_key: str | None, *, timeout: float = 15.0
    ) -> None:
        self.model = model
        self.api_key = api_key
        self.timeout = timeout

    async def complete(self, system_prompt: str, user_prompt: str) -> str:
        # Lazy import avoids LiteLLM's startup overhead and cost-map fetch in offline tests.
        os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
        from litellm import acompletion

        response = await acompletion(
            model=self.model,
            api_key=self.api_key,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            response_format=ClassificationResult,
            temperature=0,
            timeout=self.timeout,
            num_retries=0,
        )

        content = response.choices[0].message.content
        if not isinstance(content, str):
            raise LLMValidationError("Model response contained no text content.")
        return content


class LLMClassifier:
    def __init__(self, client: LLMClient) -> None:
        self.client = client

    async def classify(self, subject: str, body: str) -> ClassificationResult:
        user_prompt = build_user_prompt(subject, body)
        raw_output = await self.client.complete(SYSTEM_PROMPT, user_prompt)
        return parse_and_validate(raw_output)
