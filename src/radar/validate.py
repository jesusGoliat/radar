"""Validación del artefacto que `collect` entrega a `commit` (sección 11.4, 15.1).

`collect` procesa contenido de terceros y tiene secrets; `commit` puede escribir. Por eso `commit` valida
TODO lo que recibe antes de copiarlo a la rama `data`: rutas permitidas, tamaños y esquema.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
from pathlib import Path
from typing import Any

import yaml

from radar.models import (
    CardRecord,
    Change,
    MetricsRecord,
    ResearchConfig,
    ResearchResult,
    StarHistory,
    validate_repo_name,
)

# ruta relativa (regex) -> (tamaño máximo en bytes, tipo)
ALLOWED: dict[str, tuple[int, str]] = {
    r"repos/[a-z0-9-]{1,39}__[a-z0-9._-]{1,100}/stars\.json": (3_000_000, "stars"),
    r"repos/[a-z0-9-]{1,39}__[a-z0-9._-]{1,100}/card\.json": (20_000, "card"),
    r"weeks/\d{4}-W\d{2}\.jsonl": (30_000_000, "week"),
    r"researches/[a-z0-9-]{1,50}/config\.yml": (20_000, "config"),
    r"researches/[a-z0-9-]{1,50}/candidates\.jsonl": (2_000_000, "candidates"),
    r"researches/[a-z0-9-]{1,50}/result\.json": (10_000_000, "result"),
    r"researches/[a-z0-9-]{1,50}/report\.md": (2_000_000, "report"),
    r"changes/\d{4}-\d{2}\.jsonl": (5_000_000, "changes"),
    r"usage/\d{4}-W\d{2}\.json": (100_000, "usage"),
}
MAX_FILES = 20_000
MAX_TOTAL = 300_000_000


class ArtifactError(Exception):
    pass


def _lines(data: bytes) -> list[str]:
    return [x for x in data.decode("utf-8").splitlines() if x.strip()]


def _check_content(rel: str, kind: str, data: bytes) -> None:
    """Lanza ValueError/TypeError (sin contenido en el mensaje) si `data` no cumple el esquema de `kind`."""
    parts = rel.split("/")
    if kind == "stars":
        StarHistory.model_validate_json(data)
    elif kind == "card":
        CardRecord.model_validate_json(data)
    elif kind == "week":
        week = parts[-1].removesuffix(".jsonl")
        for line in _lines(data):
            if MetricsRecord.model_validate_json(line).week != week:
                raise ValueError("la semana de una línea no coincide con el nombre del archivo")
    elif kind == "config":
        cfg = ResearchConfig.model_validate(yaml.safe_load(data.decode("utf-8")))
        if cfg.slug != parts[1]:
            raise ValueError("el slug no coincide con la carpeta")
    elif kind == "candidates":
        for line in _lines(data):
            obj: Any = json.loads(line)
            if not isinstance(obj, dict):
                raise ValueError("línea que no es un objeto")
            validate_repo_name(obj.get("repo", ""))
            src = obj.get("sources")
            if not isinstance(src, list) or not all(isinstance(x, str) for x in src):
                raise ValueError("`sources` debe ser una lista de texto")
    elif kind == "result":
        if ResearchResult.model_validate_json(data).config.slug != parts[1]:
            raise ValueError("el slug no coincide con la carpeta")
    elif kind == "report":
        if b"\x00" in data:
            raise ValueError("bytes nulos")
        data.decode("utf-8")
    elif kind == "changes":
        for line in _lines(data):
            Change.model_validate_json(line)
    elif kind == "usage":
        obj = json.loads(data)
        if not isinstance(obj, dict) or not all(isinstance(k, str) and type(v) is int for k, v in obj.items()):
            raise ValueError("debe ser un objeto {texto: entero}")
    else:  # pragma: no cover
        raise ValueError(f"tipo desconocido {kind}")


def _walk(root: Path) -> list[Path]:
    """Rutas relativas de los archivos regulares bajo `root`; falla ante cualquier otra cosa."""
    files: list[Path] = []
    stack = [root]
    while stack:
        d = stack.pop()
        with os.scandir(d) as it:
            entries = sorted(it, key=lambda e: e.name)
        for e in entries:
            p = Path(e.path)
            rel = p.relative_to(root)
            if ".." in rel.parts:
                raise ArtifactError(f"{rel.as_posix()}: ruta con '..'")
            mode = os.lstat(p).st_mode
            if stat.S_ISDIR(mode):
                stack.append(p)
            elif stat.S_ISREG(mode):
                files.append(rel)
            else:
                raise ArtifactError(f"{rel.as_posix()}: no es archivo regular ni directorio")
    return sorted(files)


def validate_tree(root: Path) -> list[Path]:
    """Recorre `root` y devuelve las rutas relativas válidas (ordenadas). Lanza ArtifactError ante la PRIMERA:
    - entrada que no sea archivo regular o directorio (symlink, dispositivo...), o ruta con `..`;
    - archivo cuya ruta relativa (con `/`) no case exactamente (re.fullmatch) con ALLOWED;
    - tamaño mayor al permitido; más de MAX_FILES archivos o más de MAX_TOTAL bytes;
    - contenido que no valida: stars -> StarHistory; card -> CardRecord; week -> cada línea MetricsRecord con
      `week` igual al nombre del archivo; config -> ResearchConfig (yaml.safe_load) con slug == carpeta;
      candidates -> cada línea JSON objeto con `repo` válido (validate_repo_name) y `sources` lista de str;
      result -> ResearchResult con config.slug == carpeta; report -> UTF-8 válido sin bytes nulos;
      changes -> cada línea Change; usage -> objeto JSON {str: int}.
    El mensaje de error incluye la ruta relativa y el motivo, nunca el contenido.
    """
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ArtifactError(".: la raíz no es un directorio regular")
    files = _walk(root)
    if len(files) > MAX_FILES:
        raise ArtifactError(f".: demasiados archivos ({len(files)} > {MAX_FILES})")
    total = 0
    for rel in files:
        rel_s = rel.as_posix()
        spec = next((v for pat, v in ALLOWED.items() if re.fullmatch(pat, rel_s)), None)
        if spec is None:
            raise ArtifactError(f"{rel_s}: ruta no permitida")
        limit, kind = spec
        size = (root / rel).lstat().st_size
        if size > limit:
            raise ArtifactError(f"{rel_s}: tamaño {size} mayor que el máximo {limit}")
        total += size
        if total > MAX_TOTAL:
            raise ArtifactError(f"{rel_s}: el tamaño total supera {MAX_TOTAL}")
        try:
            _check_content(rel_s, kind, (root / rel).read_bytes())
        except (ValueError, TypeError, yaml.YAMLError, AttributeError) as e:
            raise ArtifactError(f"{rel_s}: contenido inválido ({type(e).__name__})") from None
    return files


def copy_validated(src: Path, dst: Path) -> list[Path]:
    """validate_tree(src) y copia esos archivos a dst (crea directorios; sobrescribe). Devuelve las rutas copiadas."""
    files = validate_tree(src)
    for rel in files:
        target = Path(dst) / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(src) / rel, target)
    return files
