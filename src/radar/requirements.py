"""Filtro de requisitos (sección 8): parseo determinista de archivos de dependencias de los finalistas."""

from __future__ import annotations

import json
import re
import tomllib
from typing import Any

from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import Version

from radar.http import GitHubClient
from radar.models import ReqState, Requirements, validate_repo_name

MAX_FILE_BYTES = 100_000
GPU_PACKAGES = frozenset({"cupy", "tensorflow-gpu", "vllm", "flash-attn", "bitsandbytes"})  # + prefijo "nvidia-"
LLM_PROVIDERS = frozenset({"openai", "anthropic", "google-genai", "cohere"})
# SDK de npm equivalentes (decisión 2026-12-05, ver docs/decisiones.md)
NPM_PROVIDER_ALIASES = {"@anthropic-ai/sdk": "anthropic", "@google/genai": "google-genai", "cohere-ai": "cohere"}
GRAPHQL_BATCH = 30


_BLOB = 'object(expression: "HEAD:%s") { ... on Blob { text isTruncated byteSize } }'
_ALIASES = {"pyproject": "pyproject.toml", "requirements": "requirements.txt", "packagejson": "package.json"}


def _names(entries: Any) -> list[str]:
    """Nombres normalizados de una lista de especificaciones PEP 508; ignora entradas inválidas."""
    out: list[str] = []
    if isinstance(entries, list):
        for e in entries:
            if isinstance(e, str):
                try:
                    out.append(normalize_name(Requirement(e).name))
                except InvalidRequirement:
                    continue
    return out


def _check(req: str, gpu: str, providers: list[str], has_files: bool, requires_python: str | None) -> ReqState:
    if req == "no_gpu":
        return "no cumple" if gpu == "obligatoria" else "desconocido" if gpu == "desconocido" else "cumple"
    if req in ("no_openai", "no_anthropic", "no_llm_provider"):
        if not has_files:
            return "desconocido"
        hit = bool(providers) if req == "no_llm_provider" else req.removeprefix("no_") in providers
        return "no cumple" if hit else "cumple"
    m = re.fullmatch(r"python>=(3\.\d{1,2})", req)
    if m:
        if requires_python is None:
            return "desconocido"
        try:
            spec = SpecifierSet(requires_python)
        except InvalidSpecifier:
            return "desconocido"
        ver = m.group(1)
        return "cumple" if (Version(ver) in spec or Version(ver + ".0") in spec) else "no cumple"
    return "desconocido"


def normalize_name(name: str) -> str:
    """Nombre canónico PEP 503 (minúsculas, `_`/`.` -> `-`)."""
    return re.sub(r"[-_.]+", "-", name).lower()


def is_gpu_package(name: str) -> bool:
    """En GPU_PACKAGES o empieza por `nvidia-` (tras normalizar). `torch` NO implica GPU."""
    n = normalize_name(name)
    return n in GPU_PACKAGES or n.startswith("nvidia-")


def parse_pyproject(text: str) -> tuple[list[str], dict[str, list[str]], str | None]:
    """tomllib. Devuelve (dependencias obligatorias, extras {nombre: deps}, requires-python).
    Lee [project].dependencies, [project].optional-dependencies, [project].requires-python; si no hay [project],
    intenta [tool.poetry].dependencies (claves; ignora "python", cuyo valor se usa como requires-python si es str)
    y [tool.poetry].extras. Devuelve NOMBRES normalizados (packaging.requirements.Requirement(...).name);
    entradas inválidas se ignoran. TOML inválido -> ValueError."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError("TOML inválido") from exc
    project = data.get("project")
    if isinstance(project, dict):
        deps = _names(project.get("dependencies"))
        extras: dict[str, list[str]] = {}
        opt = project.get("optional-dependencies")
        if isinstance(opt, dict):
            for key, vals in opt.items():
                extras[str(key)] = _names(vals)
        rp = project.get("requires-python")
        return deps, extras, rp if isinstance(rp, str) else None
    poetry = data.get("tool", {}).get("poetry") if isinstance(data.get("tool"), dict) else None
    if not isinstance(poetry, dict):
        return [], {}, None
    deps = []
    requires_python: str | None = None
    pdeps = poetry.get("dependencies")
    if isinstance(pdeps, dict):
        for key, val in pdeps.items():
            if normalize_name(str(key)) == "python":
                if isinstance(val, str):
                    requires_python = val
                continue
            if isinstance(val, dict) and val.get("optional") is True:
                continue  # opcional: solo cuenta vía [tool.poetry].extras
            deps.append(normalize_name(str(key)))
    extras = {}
    pextras = poetry.get("extras")
    if isinstance(pextras, dict):
        for key, vals in pextras.items():
            if isinstance(vals, list):
                extras[str(key)] = [normalize_name(v) for v in vals if isinstance(v, str)]
    return deps, extras, requires_python


def parse_requirements_txt(text: str) -> list[str]:
    """Nombres normalizados con packaging.requirements; ignora comentarios, líneas vacías, opciones (`-r`, `-e`,
    `--index-url`...) y líneas inválidas. Dependencias con marcador `extra == ...` no cuentan como obligatorias."""
    names: list[str] = []
    for raw in text.splitlines():
        line = re.sub(r"(^|\s)#.*$", "", raw).strip()
        if not line or line.startswith("-"):
            continue
        try:
            req = Requirement(line)
        except InvalidRequirement:
            continue
        if req.marker is not None and re.search(r"\bextra\b", str(req.marker)):
            continue
        names.append(normalize_name(req.name))
    return names


def parse_package_json(text: str) -> tuple[list[str], str | None]:
    """json. Devuelve (nombres de `dependencies`, `engines.node`). `devDependencies` no cuenta. JSON inválido -> ValueError."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("JSON inválido") from exc
    if not isinstance(data, dict):
        raise ValueError("package.json no es un objeto")
    deps = data.get("dependencies")
    names = [str(k) for k in deps] if isinstance(deps, dict) else []
    engines = data.get("engines")
    node = engines.get("node") if isinstance(engines, dict) else None
    return names, node if isinstance(node, str) else None


def evaluate(files: dict[str, tuple[str | None, bool, int]], requested: list[str]) -> Requirements:
    """files: {"pyproject.toml"|"requirements.txt"|"package.json": (texto o None, isTruncated, byteSize)}; solo
    incluye los archivos que existen. Reglas:
    - Un archivo truncado, de más de MAX_FILE_BYTES o que no parsea se ignora (no aporta señales).
    - Obligatorias = deps de pyproject ∪ requirements.txt ∪ package.json dependencies. Extras = deps de extras.
    - gpu: "obligatoria" si alguna obligatoria es GPU; "opcional" si solo en extras; "no" si hay al menos un
      archivo de Python parseado y ninguna; "desconocido" si no hay archivo útil.
    - llm_providers: obligatorias ∩ LLM_PROVIDERS (ordenadas).
    - requires_python, node_engine: tal cual.
    - files: nombres de archivo usados (parseados con éxito), ordenados.
    - checks: para cada clave de `requested`:
        no_gpu: gpu "obligatoria" -> "no cumple"; "no"/"opcional" -> "cumple"; "desconocido" -> "desconocido".
        no_openai / no_anthropic: proveedor obligatorio presente -> "no cumple"; sin archivo útil -> "desconocido";
          si no -> "cumple".
        no_llm_provider: cualquier proveedor obligatorio -> "no cumple"; idem.
        python>=3.X: sin requires_python -> "desconocido"; SpecifierSet(requires_python) inválido -> "desconocido";
          si la versión "3.X" (y "3.X.0") está contenida en el SpecifierSet -> "cumple", si no -> "no cumple".
    """
    mandatory: set[str] = set()
    extras_deps: set[str] = set()
    requires_python: str | None = None
    node_engine: str | None = None
    used: list[str] = []
    python_parsed = False
    for fname, (text, truncated, size) in files.items():
        if text is None or truncated or size > MAX_FILE_BYTES or len(text.encode()) > MAX_FILE_BYTES:
            continue
        try:
            if fname == "pyproject.toml":
                deps, extras, rp = parse_pyproject(text)
                mandatory.update(deps)
                for vals in extras.values():
                    extras_deps.update(vals)
                requires_python = rp or requires_python
                python_parsed = True
            elif fname == "requirements.txt":
                mandatory.update(parse_requirements_txt(text))
                python_parsed = True
            elif fname == "package.json":
                deps, node = parse_package_json(text)
                deps = [NPM_PROVIDER_ALIASES.get(d, d) for d in deps]
                mandatory.update(deps)
                node_engine = node
            else:
                continue
        except ValueError:
            continue
        used.append(fname)
    if any(is_gpu_package(d) for d in mandatory):
        gpu = "obligatoria"
    elif any(is_gpu_package(d) for d in extras_deps):
        gpu = "opcional"
    elif python_parsed:
        gpu = "no"
    else:
        gpu = "desconocido"
    providers = sorted(mandatory & LLM_PROVIDERS)
    checks: dict[str, ReqState] = {}
    for req in requested:
        checks[req] = _check(req, gpu, providers, bool(used), requires_python)
    return Requirements(
        gpu=gpu,  # type: ignore[arg-type]
        llm_providers=providers,
        requires_python=requires_python,
        node_engine=node_engine,
        files=sorted(used),
        checks=checks,
    )


def fetch_requirements(client: GitHubClient, repos: list[str], requested: list[str]) -> dict[str, Requirements]:
    """GraphQL por lotes de GRAPHQL_BATCH con alias r0..rN:
        rN: repository(owner: "...", name: "...") {
          pyproject: object(expression: "HEAD:pyproject.toml") { ... on Blob { text isTruncated byteSize } }
          requirements: object(expression: "HEAD:requirements.txt") { ... on Blob { text isTruncated byteSize } }
          packagejson: object(expression: "HEAD:package.json") { ... on Blob { text isTruncated byteSize } }
        }
    Valida nombres con models.validate_repo_name y usa json.dumps para interpolarlos; inválidos se omiten.
    Repo null o sin archivos -> evaluate({}, requested) (todo "desconocido"). Devuelve {repo pedido: Requirements}.
    """
    out: dict[str, Requirements] = {}
    valid: list[tuple[str, str, str]] = []
    for repo in repos:
        try:
            validate_repo_name(repo)
        except ValueError:
            continue
        owner, name = repo.split("/", 1)
        valid.append((repo, owner, name))
    for start in range(0, len(valid), GRAPHQL_BATCH):
        batch = valid[start : start + GRAPHQL_BATCH]
        parts = [
            f"r{i}: repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) {{ "
            f"pyproject: {_BLOB % 'pyproject.toml'} requirements: {_BLOB % 'requirements.txt'} "
            f"packagejson: {_BLOB % 'package.json'} }}"
            for i, (_, owner, name) in enumerate(batch)
        ]
        data = client.graphql("query { " + " ".join(parts) + " }")
        for i, (repo, _, _) in enumerate(batch):
            node = data.get(f"r{i}")
            files: dict[str, tuple[str | None, bool, int]] = {}
            if isinstance(node, dict):
                for alias, fname in _ALIASES.items():
                    blob = node.get(alias)
                    if isinstance(blob, dict):
                        files[fname] = (blob.get("text"), bool(blob.get("isTruncated")), int(blob.get("byteSize") or 0))
            out[repo] = evaluate(files, requested)
    return out
