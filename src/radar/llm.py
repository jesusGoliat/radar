"""Acceso al LLM (API compatible con OpenAI). Un cliente por rol."""

from __future__ import annotations

import json
from typing import Any, TypeVar

from openai import OpenAI
from pydantic import BaseModel, ValidationError

from radar.config import LLMRole

T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    pass


class LLM:
    def __init__(self, role: LLMRole, *, client: Any | None = None, timeout: float = 90.0) -> None:
        self.role = role
        self.model = role.model
        if client is not None:
            self.client = client
        else:
            key = role.api_key()
            if not key:
                raise LLMError(f"falta la variable {role.api_key_env}")
            self.client = OpenAI(base_url=role.base_url, api_key=key, timeout=timeout, max_retries=2)

    def chat(self, messages: list[dict[str, Any]], *, tools: list[dict[str, Any]] | None = None, **kw: Any) -> Any:
        """Devuelve el `message` de la primera opción (objeto del SDK)."""
        args: dict[str, Any] = {"model": self.model, "messages": messages, **kw}
        if tools:
            args["tools"] = tools
        resp = self.client.chat.completions.create(**args)
        return resp.choices[0].message

    def json(self, system: str, user: str, schema: type[T], *, retries: int = 2) -> T:
        """Pide JSON, lo valida con pydantic y reintenta hasta `retries` veces enviando el error."""
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system + "\n\nEsquema JSON:\n" + json.dumps(schema.model_json_schema())},
            {"role": "user", "content": user},
        ]
        last = ""
        for _ in range(retries + 1):
            msg = self.chat(messages, response_format={"type": "json_object"})
            content = msg.content or ""
            try:
                return schema.model_validate_json(content)
            except ValidationError as e:
                last = str(e)[:500]
                messages.append({"role": "assistant", "content": content[:4000]})
                messages.append({"role": "user", "content": "El JSON no es válido: " + last + "\nDevuelve solo el JSON corregido."})
        raise LLMError("JSON inválido tras reintentos: " + last[:200])
