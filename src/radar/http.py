"""Clientes HTTP compartidos: GitHub (REST + GraphQL) y ecosyste.ms.

Reglas:
- Los tokens solo viven en memoria (cabecera Authorization). Nunca se registran.
- Los errores se resumen sin cabeceras ni cuerpo de la petición.
- Reintentos con espera exponencial en 5xx, 429 y 403 de rate limit secundario.
- Se siguen redirecciones (repos renombrados devuelven 301).
"""

from __future__ import annotations

import threading
import time
from collections import Counter
from typing import Any

import httpx

GITHUB_API = "https://api.github.com"
ECOSYSTEMS_API = "https://packages.ecosyste.ms/api/v1"
USER_AGENT = "radar/0.1 (+https://github.com/jesusGoliat/radar)"


class RadarHTTPError(Exception):
    """Error HTTP resumido (sin cabeceras ni token)."""

    def __init__(self, status: int, url: str, message: str = "") -> None:
        # Solo la ruta, sin query string, para no filtrar nada.
        path = httpx.URL(url).path
        super().__init__(f"HTTP {status} en {path}{': ' + message[:120] if message else ''}")
        self.status = status
        self.path = path


class UsageCounter:
    """Cuenta peticiones por recurso: core, search, graphql, core_304, ecosystems, ..."""

    def __init__(self) -> None:
        self._c: Counter[str] = Counter()
        self._lock = threading.Lock()

    def add(self, key: str, n: int = 1) -> None:
        with self._lock:
            self._c[key] += n

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(self._c)


def _sleep_backoff(attempt: int, retry_after: str | None = None) -> None:
    if retry_after and retry_after.isdigit():
        time.sleep(min(int(retry_after), 60))
    else:
        time.sleep(min(2**attempt, 30))


class GitHubClient:
    """Cliente síncrono y seguro entre hilos (httpx.Client lo es)."""

    def __init__(
        self,
        token: str | None,
        *,
        base_url: str = GITHUB_API,
        timeout: float = 30.0,
        max_retries: int = 3,
        usage: UsageCounter | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": USER_AGENT,
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self._client = httpx.Client(
            base_url=base_url,
            headers=headers,
            timeout=timeout,
            follow_redirects=True,
            transport=transport,
        )
        self.max_retries = max_retries
        self.usage = usage or UsageCounter()
        self.last_rate: dict[str, str] = {}

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> GitHubClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------ núcleo
    def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        headers: dict[str, str] | None = None,
        allow_404: bool = False,
    ) -> httpx.Response:
        """Hace la petición con reintentos. Devuelve la respuesta (200, 304 o 404 si allow_404)."""
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                resp = self._client.request(method, url, params=params, json=json, headers=headers)
            except httpx.TransportError as e:
                last_exc = e
                if attempt < self.max_retries:
                    _sleep_backoff(attempt)
                    continue
                raise RadarHTTPError(0, url, type(e).__name__) from None
            self._count(resp)
            if resp.status_code in (200, 201, 204, 304):
                return resp
            if resp.status_code == 404 and allow_404:
                return resp
            retryable = resp.status_code in (429, 500, 502, 503, 504) or (
                resp.status_code == 403 and (resp.headers.get("retry-after") or resp.headers.get("x-ratelimit-remaining") == "0")
            )
            if retryable and attempt < self.max_retries:
                _sleep_backoff(attempt, resp.headers.get("retry-after"))
                continue
            msg = ""
            try:
                msg = str(resp.json().get("message", ""))
            except Exception:
                msg = ""
            raise RadarHTTPError(resp.status_code, url, msg)
        raise RadarHTTPError(0, url, type(last_exc).__name__ if last_exc else "")

    def _count(self, resp: httpx.Response) -> None:
        resource = resp.headers.get("x-ratelimit-resource", "core")
        if resp.status_code == 304:
            self.usage.add(f"{resource}_304")
        else:
            self.usage.add(resource)
        for k in ("x-ratelimit-remaining", "x-ratelimit-used", "x-ratelimit-limit"):
            if k in resp.headers:
                self.last_rate[f"{resource}:{k}"] = resp.headers[k]

    # ------------------------------------------------------------------ atajos
    def get_json(self, url: str, params: dict[str, Any] | None = None, allow_404: bool = False) -> Any:
        resp = self.request("GET", url, params=params, allow_404=allow_404)
        if resp.status_code == 404:
            return None
        return resp.json()

    def get_pages(self, url: str, params: dict[str, Any] | None = None, max_pages: int = 5) -> tuple[list[Any], bool]:
        """Pagina siguiendo `Link: rel=next`. Devuelve (elementos, truncado)."""
        items: list[Any] = []
        next_url: str | None = url
        first = True
        pages = 0
        while next_url and pages < max_pages:
            resp = self.request("GET", next_url, params=params if first else None)
            first = False
            pages += 1
            data = resp.json()
            if isinstance(data, list):
                items.extend(data)
            next_url = resp.links.get("next", {}).get("url")
        return items, bool(next_url)

    def graphql(self, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        """POST /graphql. Devuelve `data` (los errores parciales por alias se toleran: el alias queda en None)."""
        resp = self.request("POST", "/graphql", json={"query": query, "variables": variables or {}})
        body = resp.json()
        data = body.get("data")
        if data is None:
            errs = body.get("errors") or []
            msg = errs[0].get("message", "") if errs else ""
            raise RadarHTTPError(resp.status_code, "/graphql", msg)
        return dict(data)


class EcosystemsClient:
    """Cliente de packages.ecosyste.ms (pool anónimo, 5000/h por IP)."""

    def __init__(
        self,
        *,
        base_url: str = ECOSYSTEMS_API,
        timeout: float = 30.0,
        max_retries: int = 2,
        usage: UsageCounter | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._client = httpx.Client(
            base_url=base_url,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            timeout=timeout,
            follow_redirects=True,
            transport=transport,
        )
        self.max_retries = max_retries
        self.usage = usage or UsageCounter()

    def close(self) -> None:
        self._client.close()

    def get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        for attempt in range(self.max_retries + 1):
            try:
                resp = self._client.get(path, params=params)
            except httpx.TransportError as e:
                if attempt < self.max_retries:
                    _sleep_backoff(attempt)
                    continue
                raise RadarHTTPError(0, str(self._client.base_url) + path, type(e).__name__) from None
            self.usage.add("ecosystems")
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code == 404:
                return None
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                _sleep_backoff(attempt, resp.headers.get("retry-after"))
                continue
            raise RadarHTTPError(resp.status_code, str(self._client.base_url) + path)
        return None
