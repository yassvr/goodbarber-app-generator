"""Fine surcouche LLM : demande un JSON conforme à un modèle Pydantic (appel d'outil forcé)."""
from __future__ import annotations

import copy
from typing import Type, TypeVar

from pydantic import BaseModel

from .. import config

T = TypeVar("T", bound=BaseModel)


def available() -> bool:
    return bool(config.ANTHROPIC_API_KEY)


def _inline_refs(schema: dict) -> dict:
    """Résout $ref/$defs pour que le schéma de l'outil soit autonome."""
    defs = schema.pop("$defs", {})

    def walk(node):
        if isinstance(node, dict):
            if "$ref" in node:
                name = node["$ref"].split("/")[-1]
                return walk(copy.deepcopy(defs[name]))
            return {k: walk(v) for k, v in node.items() if k != "title"}
        if isinstance(node, list):
            return [walk(x) for x in node]
        return node

    return walk(schema)


def structured(model: Type[T], system: str, prompt: str, max_tokens: int = 8000, tool_name: str = "submit") -> T:
    import anthropic

    client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
    schema = _inline_refs(model.model_json_schema())
    msg = client.messages.create(
        model=config.LLM_MODEL,
        max_tokens=max_tokens,
        system=system,
        tools=[{"name": tool_name, "description": f"Submit the {model.__name__}", "input_schema": schema}],
        tool_choice={"type": "tool", "name": tool_name},
        messages=[{"role": "user", "content": prompt}],
    )
    for block in msg.content:
        if block.type == "tool_use":
            return model.model_validate(block.input)
    raise RuntimeError(f"LLM returned no tool call (stop_reason={msg.stop_reason})")
