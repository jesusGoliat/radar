"""Acciones confirmadas por el usuario y operaciones de GitHub de la app (escriben; solo tras confirmación)."""

from __future__ import annotations

import base64
import re
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from radar.agent.tools import PendingAction, Session
from radar.http import GitHubClient, RadarHTTPError
from radar.models import Change, ResearchConfig, iso_week, validate_repo_name
from radar.validate import ALLOWED, ArtifactError, validate_tree

WORKFLOW_FILE = "update.yml"
DATA_BRANCH = "data"
_RESEARCH_FILES = ("result.json", "config.yml")
_RAW = {"Accept": "application/vnd.github.raw+json"}


def _config_yaml(cfg: ResearchConfig) -> str:
    return yaml.safe_dump(cfg.model_dump(mode="json"), allow_unicode=True, sort_keys=False)


def _upload_config(gh: GitHubClient, repo: str, cfg: ResearchConfig) -> None:
    path = f"/repos/{repo}/contents/researches/{cfg.slug}/config.yml"
    existing = gh.get_json(path, {"ref": "main"}, allow_404=True)
    body: dict[str, Any] = {
        "message": f"radar: guarda la investigación {cfg.slug}",
        "content": base64.b64encode(_config_yaml(cfg).encode("utf-8")).decode("ascii"),
        "branch": "main",
    }
    if isinstance(existing, dict) and existing.get("sha"):
        body["sha"] = existing["sha"]
    gh.request("PUT", path, json=body)


def execute_pending(session: Session) -> str:
    """Ejecuta session.pending (tras el clic de confirmación) y lo limpia. Devuelve un mensaje para el usuario.
    - save_research: guarda config.yml en el almacén local (Store.save_config) y, si hay tracking_repo y
      github_token, lo sube a `researches/<slug>/config.yml` de la rama main con la API de contenidos
      (GET para obtener sha si existe; PUT con message "radar: guarda la investigación <slug>"). La ruta se
      construye en código desde el slug validado. YAML con yaml.safe_dump(cfg.model_dump(mode="json")).
    - update_now: dispatch_workflow.
    Sin pending -> "No hay ninguna acción pendiente"."""
    action = session.pending
    session.pending = None
    if action is None:
        return "No hay ninguna acción pendiente"
    if action.kind == "save_research":
        cfg = action.config
        if cfg is None:
            return "La acción pendiente no tiene configuración que guardar"
        session.store.save_config(cfg)
        msg = f"Investigación «{cfg.slug}» guardada en el almacén local."
        if not session.tracking_repo:
            return msg
        if not session.github_token:
            return msg + " No se subió a GitHub: falta el token."
        try:
            validate_repo_name(session.tracking_repo)
            _upload_config(GitHubClient(session.github_token), session.tracking_repo, cfg)
        except (RadarHTTPError, ValueError) as e:
            detail = f"HTTP {e.status}" if isinstance(e, RadarHTTPError) else "repositorio inválido"
            return msg + f" No se pudo subir a {session.tracking_repo} ({detail})."
        return msg + f" Subida a {session.tracking_repo} en researches/{cfg.slug}/config.yml."
    if action.kind == "update_now":
        if not session.tracking_repo or not session.github_token:
            return "No se puede disparar el workflow: falta el repositorio o el token."
        try:
            validate_repo_name(session.tracking_repo)
            dispatch_workflow(GitHubClient(session.github_token), session.tracking_repo)
        except (RadarHTTPError, ValueError) as e:
            detail = f"HTTP {e.status}" if isinstance(e, RadarHTTPError) else "repositorio inválido"
            return f"No se pudo disparar el workflow ({detail})."
        return f"Workflow de {session.tracking_repo} disparado."
    return "Acción desconocida"


def cancel_pending(session: Session) -> str:
    """Limpia session.pending sin ejecutar nada."""
    had = session.pending is not None
    session.pending = None
    return "Acción cancelada" if had else "No hay ninguna acción pendiente"


def dispatch_workflow(gh: GitHubClient, repo: str, ref: str = "main") -> None:
    """POST /repos/{repo}/actions/workflows/update.yml/dispatches {"ref": ref}."""
    gh.request("POST", f"/repos/{repo}/actions/workflows/{WORKFLOW_FILE}/dispatches", json={"ref": ref})


def ensure_workflow_enabled(gh: GitHubClient, repo: str) -> bool:
    """Regla de los 60 días: GET /repos/{repo}/actions/workflows/update.yml; si state != "active",
    PUT .../enable y devuelve True (se reactivó). Errores HTTP -> False (nunca rompe la app)."""
    base = f"/repos/{repo}/actions/workflows/{WORKFLOW_FILE}"
    try:
        info = gh.get_json(base, allow_404=True)
        if not isinstance(info, dict) or info.get("state") == "active":
            return False
        gh.request("PUT", base + "/enable")
    except RadarHTTPError:
        return False
    return True


def _list_dir(gh: GitHubClient, repo: str, directory: str) -> list[dict[str, Any]]:
    data = gh.get_json(f"/repos/{repo}/contents/{directory}", {"ref": DATA_BRANCH}, allow_404=True)
    if not isinstance(data, list):
        return []
    return [e for e in data if isinstance(e, dict) and isinstance(e.get("name"), str)]


def _allowed(rel: str) -> bool:
    return any(re.fullmatch(pat, rel) for pat in ALLOWED)


def sync_data(gh: GitHubClient, repo: str, dest: Path) -> int:
    """Descarga de la rama `data` de `repo` lo necesario para la app: `researches/*/result.json`,
    `researches/*/config.yml` y `changes/*.jsonl` (GET /repos/{repo}/contents/<dir>?ref=data y descarga raw de
    cada archivo con Accept application/vnd.github.raw+json), valida las rutas con radar.validate.ALLOWED y el
    contenido con validate_tree sobre un directorio temporal antes de copiar a dest. Devuelve archivos copiados.
    404 (rama o carpeta inexistente) -> 0."""
    try:
        wanted: list[str] = []
        for entry in _list_dir(gh, repo, "researches"):
            if entry.get("type") != "dir":
                continue
            slug = entry["name"]
            for sub in _list_dir(gh, repo, f"researches/{slug}") if re.fullmatch(r"[a-z0-9-]{1,50}", slug) else []:
                if sub.get("type") == "file" and sub["name"] in _RESEARCH_FILES:
                    wanted.append(f"researches/{slug}/{sub['name']}")
        for entry in _list_dir(gh, repo, "changes"):
            if entry.get("type") == "file" and entry["name"].endswith(".jsonl"):
                wanted.append(f"changes/{entry['name']}")
        if not wanted or not all(_allowed(rel) for rel in wanted):
            return 0
        with tempfile.TemporaryDirectory(prefix="radar-sync-") as tmp:
            root = Path(tmp)
            for rel in wanted:
                resp = gh.request("GET", f"/repos/{repo}/contents/{rel}", params={"ref": DATA_BRANCH}, headers=_RAW, allow_404=True)
                if resp.status_code == 404:
                    return 0
                target = root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(resp.content)
            try:
                files = validate_tree(root)
            except ArtifactError:
                return 0
            for rel_path in files:
                out = Path(dest) / rel_path
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes((root / rel_path).read_bytes())
            return len(files)
    except RadarHTTPError:
        return 0


def changes_since(changes: list[Change], last_visit: datetime | None) -> list[Change]:
    """Novedades de semanas ISO posteriores o iguales a la de last_visit (None -> las de la última semana con datos)."""
    if not changes:
        return []
    week = iso_week(last_visit) if last_visit is not None else max(c.week for c in changes)
    if last_visit is None:
        return [c for c in changes if c.week == week]
    return [c for c in changes if c.week >= week]


def load_last_visit(path: Path) -> datetime | None:
    try:
        return datetime.fromisoformat(Path(path).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def save_last_visit(path: Path, when: datetime) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(when.isoformat(), encoding="utf-8")


def describe(action: PendingAction) -> str:
    return action.description
