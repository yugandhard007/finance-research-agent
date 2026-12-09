"""Thin wrapper around the Anthropic Messages API with structured outputs."""
from __future__ import annotations

from typing import TypeVar

from pydantic import BaseModel

from . import config

T = TypeVar("T", bound=BaseModel)


class LLMRefused(RuntimeError):
    pass


def parse(system: str, user: str, schema: type[T], *, max_tokens: int = 16000) -> tuple[T, dict]:
    import anthropic  # imported lazily so offline mode needs no SDK

    client = anthropic.Anthropic()
    resp = client.beta.messages.parse(
        model=config.MODEL,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
        output_format=schema,
        output_config={"effort": config.EFFORT},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # re-run on the server-chosen fallback model if the request is declined
    )
    if resp.stop_reason == "refusal" or resp.parsed_output is None:
        raise LLMRefused(f"model stopped with {resp.stop_reason}")
    usage = {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens,
             "model": resp.model}
    return resp.parsed_output, usage
