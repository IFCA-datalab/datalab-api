"""Apps desplegadas con los charts de DataLab, descubiertas en el clúster.

Cada chart del catálogo crea, en el namespace de su grupo, un ConfigMap
``<release>-info`` con la label ``datalab.ifca.es/app-info=true``. De ahí
salen las tarjetas de las apps ya desplegadas, sin mantener ningún catálogo.
"""

import logging
import time

from kubernetes.client.rest import ApiException

from ..catalog import CatalogEntry
from ..k8s import KubeClient

log = logging.getLogger(__name__)

GROUP_LABEL = "sciencelab.ifca.es/group"
APP_INFO_SELECTOR = "sciencelab.ifca.es/app-info=true"
CACHE_SECONDS = 30.0

_cache: tuple[float, list[CatalogEntry]] | None = None


def _split(value: str | None) -> frozenset[str]:
    """'cms, /admin' -> {'cms', 'admin'} (sin '/', como los grupos del token)."""
    return frozenset(
        item.strip().strip("/") for item in (value or "").split(",") if item.strip()
    )


def _entry(namespace: str, name: str, data: dict[str, str]) -> CatalogEntry | None:
    if data.get("portalEnabled", "true").strip().lower() != "true":
        return None
    url = data.get("openUrl") or data.get("url")
    if not url:
        return None
    app = data.get("app") or name
    groups = _split(data.get("visibleTo")) or _split(data.get("group"))
    return CatalogEntry(
        id=f"{namespace}-{app}",
        kind="link",
        groups=groups,
        label=data.get("label") or f"{app} ({namespace})",
        description=data.get("description") or None,
        icon=data.get("icon") or None,
        url=url,
    )


def discover_apps(kube: KubeClient) -> list[CatalogEntry]:
    """Lee los ConfigMaps *-info de los namespaces de grupo."""
    entries: list[CatalogEntry] = []
    for ns in kube.core.list_namespace(label_selector=GROUP_LABEL).items:
        namespace = ns.metadata.name
        configmaps = kube.core.list_namespaced_config_map(
            namespace, label_selector=APP_INFO_SELECTOR
        ).items
        for cm in configmaps:
            entry = _entry(namespace, cm.metadata.name, cm.data or {})
            if entry is not None:
                entries.append(entry)
    return sorted(entries, key=lambda e: (e.label or e.id).lower())


def discovered_apps(kube: KubeClient) -> list[CatalogEntry]:
    """``discover_apps`` con caché. Si Kubernetes falla, devuelve lo último conocido."""
    global _cache
    now = time.monotonic()
    if _cache is not None and now - _cache[0] < CACHE_SECONDS:
        return _cache[1]
    try:
        entries = discover_apps(kube)
    except ApiException as exc:
        log.warning("App discovery failed: %s %s", exc.status, exc.reason)
        return _cache[1] if _cache is not None else []
    _cache = (now, entries)
    return entries


def clear_cache() -> None:
    global _cache
    _cache = None
