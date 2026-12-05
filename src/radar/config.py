"""Configuración global: credenciales desde el entorno (solo en memoria) y LLM por rol."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from dotenv import load_dotenv

LLM_ROLES = ("chat", "cards", "narrate")


@dataclass(frozen=True)
class LLMRole:
    base_url: str = "https://ollama.com/v1"
    api_key_env: str = "OLLAMA_TOKEN"
    model: str = "gpt-oss:120b"

    def api_key(self) -> str | None:
        return os.environ.get(self.api_key_env)


@dataclass(frozen=True)
class Settings:
    github_token: str | None
    data_dir: Path
    llm: dict[str, LLMRole] = field(default_factory=dict)
    deep_dive_enabled: bool = True
    http_concurrency: int = 4

    def role(self, name: str) -> LLMRole:
        return self.llm.get(name, LLMRole())

    def __repr__(self) -> str:  # nunca mostrar el token
        return f"Settings(data_dir={self.data_dir!s}, github_token={'***' if self.github_token else None})"


def load_settings(config_path: str | Path | None = None, *, dotenv: bool = True) -> Settings:
    """Lee `.env` (si existe), variables de entorno y `radar.yml` opcional.

    `radar.yml`:
        data_dir: radar-data
        deep_dive: true   # RADAR_DEEP_DIVE=0 la desactiva
        llm:
          chat:  {base_url: ..., api_key_env: OLLAMA_TOKEN, model: gpt-oss:120b}
          cards: {...}
    Token de GitHub: RADAR_GITHUB_TOKEN > GITHUB_TOKEN.
    """
    if dotenv:
        load_dotenv(override=False)
    cfg: dict = {}
    path = Path(config_path or os.environ.get("RADAR_CONFIG", "radar.yml"))
    if path.is_file():
        cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    roles: dict[str, LLMRole] = {}
    for role in LLM_ROLES:
        raw = (cfg.get("llm") or {}).get(role) or {}
        roles[role] = LLMRole(**{k: str(v) for k, v in raw.items() if k in ("base_url", "api_key_env", "model")})
    data_dir = Path(os.environ.get("RADAR_DATA_DIR") or cfg.get("data_dir") or "radar-data")
    deep = os.environ.get("RADAR_DEEP_DIVE", str(cfg.get("deep_dive", True))).lower() in ("1", "true", "yes")
    return Settings(
        github_token=os.environ.get("RADAR_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN") or None,
        data_dir=data_dir,
        llm=roles,
        deep_dive_enabled=deep,
    )
