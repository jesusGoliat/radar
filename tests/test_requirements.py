from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
import respx

from radar.http import GitHubClient
from radar.requirements import (
    MAX_FILE_BYTES,
    evaluate,
    fetch_requirements,
    is_gpu_package,
    normalize_name,
    parse_package_json,
    parse_pyproject,
    parse_requirements_txt,
)

FIX = Path(__file__).parent / "fixtures"
GQL = "https://api.github.com/graphql"


def f(text: str | None, truncated: bool = False, size: int | None = None) -> tuple[str | None, bool, int]:
    return (text, truncated, len(text or "") if size is None else size)


PEP621 = """
[project]
name = "x"
requires-python = ">=3.9"
dependencies = ["requests>=2", "Torch", "not a valid req!!"]
[project.optional-dependencies]
gpu = ["nvidia-cublas-cu12", "cupy"]
"""


def test_normalize_name() -> None:
    assert normalize_name("Foo_Bar.baz") == "foo-bar-baz"
    assert normalize_name("A--B") == "a-b"


def test_is_gpu_package() -> None:
    assert is_gpu_package("nvidia-cublas-cu12")
    assert is_gpu_package("Flash_Attn")
    assert is_gpu_package("vllm")
    assert not is_gpu_package("torch")


def test_parse_pyproject_pep621() -> None:
    deps, extras, rp = parse_pyproject(PEP621)
    assert deps == ["requests", "torch"]
    assert extras == {"gpu": ["nvidia-cublas-cu12", "cupy"]}
    assert rp == ">=3.9"


def test_parse_pyproject_poetry() -> None:
    text = """
[tool.poetry.dependencies]
python = ">=3.10,<4.0"
Requests = "^2"
textual = { version = "^1", optional = true }
[tool.poetry.extras]
ui = ["textual"]
[tool.poetry.group.dev.dependencies]
pytest = "*"
"""
    deps, extras, rp = parse_pyproject(text)
    assert deps == ["requests"]
    assert extras == {"ui": ["textual"]}
    assert rp == ">=3.10,<4.0"


def test_parse_pyproject_invalid() -> None:
    with pytest.raises(ValueError):
        parse_pyproject("[project\nname=")


def test_parse_requirements_txt() -> None:
    text = """
# comentario
-r other.txt
-e .
--index-url https://example.com/simple
requests>=2  # inline
Foo_Bar==1.0 ; python_version < "3.9"
pytest ; extra == "test"
???invalid
numpy
"""
    assert parse_requirements_txt(text) == ["requests", "foo-bar", "numpy"]


def test_parse_package_json() -> None:
    text = json.dumps(
        {"dependencies": {"openai": "^4", "@scope/x": "1"}, "devDependencies": {"vitest": "1"}, "engines": {"node": ">=20"}}
    )
    assert parse_package_json(text) == (["openai", "@scope/x"], ">=20")
    assert parse_package_json("{}") == ([], None)
    with pytest.raises(ValueError):
        parse_package_json("{nope")


def test_evaluate_gpu_states() -> None:
    opt = evaluate({"pyproject.toml": f(PEP621)}, ["no_gpu"])
    assert opt.gpu == "opcional"
    assert opt.checks == {"no_gpu": "cumple"}
    assert opt.files == ["pyproject.toml"]
    req = evaluate({"requirements.txt": f("vllm\nnvidia-nccl-cu12")}, ["no_gpu"])
    assert req.gpu == "obligatoria"
    assert req.checks["no_gpu"] == "no cumple"
    assert evaluate({"requirements.txt": f("torch\n")}, ["no_gpu"]).gpu == "no"
    assert evaluate({}, ["no_gpu"]).checks == {"no_gpu": "desconocido"}
    # package.json por sí solo no permite concluir "no GPU"
    assert evaluate({"package.json": f('{"dependencies": {}}')}, ["no_gpu"]).gpu == "desconocido"


def test_evaluate_ignored_files() -> None:
    truncated = evaluate({"requirements.txt": f("openai", truncated=True)}, ["no_openai"])
    assert truncated.files == [] and truncated.gpu == "desconocido"
    assert truncated.checks == {"no_openai": "desconocido"}
    big_text = "openai\n" + "x" * MAX_FILE_BYTES
    big = evaluate({"requirements.txt": f(big_text)}, ["no_openai"])
    assert big.files == [] and big.checks == {"no_openai": "desconocido"}
    big2 = evaluate({"requirements.txt": f("openai", size=MAX_FILE_BYTES + 1)}, ["no_openai"])
    assert big2.files == []
    bad = evaluate({"pyproject.toml": f("[broken"), "requirements.txt": f("requests")}, [])
    assert bad.files == ["requirements.txt"]
    assert evaluate({"requirements.txt": (None, False, 0)}, []).files == []


def test_evaluate_llm_checks() -> None:
    files = {"requirements.txt": f("openai\nrequests\n")}
    r = evaluate(files, ["no_openai", "no_anthropic", "no_llm_provider"])
    assert r.llm_providers == ["openai"]
    assert r.checks == {"no_openai": "no cumple", "no_anthropic": "cumple", "no_llm_provider": "no cumple"}
    clean = evaluate({"requirements.txt": f("requests")}, ["no_openai", "no_llm_provider"])
    assert clean.checks == {"no_openai": "cumple", "no_llm_provider": "cumple"}
    unk = evaluate({}, ["no_openai", "no_anthropic", "no_llm_provider"])
    assert set(unk.checks.values()) == {"desconocido"}
    # proveedor solo en extras: no es obligatorio
    extra = evaluate(
        {"pyproject.toml": f('[project]\nname="x"\n[project.optional-dependencies]\nllm=["anthropic"]')}, ["no_anthropic"]
    )
    assert extra.checks == {"no_anthropic": "cumple"} and extra.llm_providers == []


def test_evaluate_python_check() -> None:
    def chk(spec: str | None) -> str:
        body = '[project]\nname="x"\n' + (f'requires-python = "{spec}"\n' if spec else "")
        return evaluate({"pyproject.toml": f(body)}, ["python>=3.12"]).checks["python>=3.12"]

    assert chk(">=3.8,<3.12") == "no cumple"
    assert chk(">=3.9") == "cumple"
    assert chk(None) == "desconocido"
    assert chk("^3.9") == "desconocido"  # no es un SpecifierSet válido
    assert chk(">=3.13") == "no cumple"


def test_evaluate_node_engine() -> None:
    r = evaluate({"package.json": f('{"dependencies": {"openai": "1"}, "engines": {"node": ">=20"}}')}, ["no_openai"])
    assert r.node_engine == ">=20" and r.checks == {"no_openai": "no cumple"}


@respx.mock
def test_fetch_requirements_fixture() -> None:
    data = json.loads((FIX / "graphql_reqfiles.json").read_text())
    route = respx.post(GQL).mock(return_value=httpx.Response(200, json=data))
    repos = ["confident-ai/deepeval", "promptfoo/promptfoo", "vllm-project/vllm"]
    with GitHubClient(token=None) as client:
        res = fetch_requirements(client, repos, ["no_gpu", "no_openai", "python>=3.12"])
    assert route.call_count == 1
    query = json.loads(route.calls[0].request.content)["query"]
    assert 'r2: repository(owner: "vllm-project", name: "vllm")' in query
    assert "HEAD:pyproject.toml" in query and "isTruncated" in query

    # deepeval: pyproject poetry, `openai = "*"` obligatorio; anthropic/google-genai solo en el grupo dev (ignorado)
    d = res["confident-ai/deepeval"]
    assert d.files == ["pyproject.toml"]
    assert d.llm_providers == ["openai"]
    assert d.gpu == "no"
    assert d.requires_python == ">=3.10, <4.0"
    assert d.checks == {"no_gpu": "cumple", "no_openai": "no cumple", "python>=3.12": "cumple"}

    # promptfoo: solo package.json (openai en dependencies); sin archivo Python no se puede afirmar "sin GPU"
    p = res["promptfoo/promptfoo"]
    assert p.files == ["package.json"]
    assert p.llm_providers == ["anthropic", "openai"]  # @anthropic-ai/sdk se mapea a anthropic
    assert p.node_engine == "^22.22.2 || ^24.15.0 || >=26"
    assert p.gpu == "desconocido"
    assert p.checks["no_gpu"] == "desconocido" and p.checks["no_openai"] == "no cumple"
    assert p.checks["python>=3.12"] == "desconocido"

    # vllm: su pyproject declara `dynamic = ["dependencies", ...]` (las deps viven en requirements/*.txt, no
    # pedidos) y `vllm` solo aparece como [project].name. No hay señal de GPU en los archivos leídos, así que el
    # resultado real es gpu "no" (la heurística solo ve dependencias declaradas), no "obligatoria".
    v = res["vllm-project/vllm"]
    assert v.files == ["pyproject.toml"]
    assert v.gpu == "no"
    assert v.requires_python == ">=3.11,<3.15"
    assert v.checks["python>=3.12"] == "cumple"


@respx.mock
def test_fetch_requirements_null_repo_and_invalid_name() -> None:
    route = respx.post(GQL).mock(return_value=httpx.Response(200, json={"data": {"r0": None}}))
    with GitHubClient(token=None) as client:
        res = fetch_requirements(client, ["bad name/x", "ghost/repo"], ["no_gpu", "no_openai"])
    assert list(res) == ["ghost/repo"]
    assert res["ghost/repo"].gpu == "desconocido"
    assert res["ghost/repo"].checks == {"no_gpu": "desconocido", "no_openai": "desconocido"}
    assert "bad name" not in json.loads(route.calls[0].request.content)["query"]


@respx.mock
def test_fetch_requirements_batches() -> None:
    route = respx.post(GQL).mock(return_value=httpx.Response(200, json={"data": {}}))
    repos = [f"o/r{i}" for i in range(31)]
    with GitHubClient(token=None) as client:
        res = fetch_requirements(client, repos, [])
    assert route.call_count == 2
    assert len(res) == 31


def test_npm_provider_aliases():
    from radar.requirements import evaluate

    pj = '{"dependencies": {"@anthropic-ai/sdk": "^0.30.0", "react": "18"}}'
    r = evaluate({"package.json": (pj, False, len(pj))}, ["no_anthropic"])
    assert r.llm_providers == ["anthropic"]
    assert r.checks["no_anthropic"] == "no cumple"
