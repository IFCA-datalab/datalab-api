from unittest.mock import MagicMock

from fastapi.testclient import TestClient
from kubernetes import client
from kubernetes.client.rest import ApiException


def _ns(name: str) -> client.V1Namespace:
    return client.V1Namespace(metadata=client.V1ObjectMeta(name=name))


def _info(app: str, group: str, **data: str) -> client.V1ConfigMap:
    return client.V1ConfigMap(
        metadata=client.V1ObjectMeta(name=f"{app}-info"),
        data={
            "app": app,
            "group": group,
            "openUrl": f"https://{group}.example/hub/oauth_login",
            "label": f"{app} {group}",
            **data,
        },
    )


def _cluster(kube: MagicMock, apps: dict[str, list[client.V1ConfigMap]]) -> None:
    kube.core.list_namespace.return_value = client.V1NamespaceList(
        items=[_ns(name) for name in apps]
    )
    kube.core.list_namespaced_config_map.side_effect = (
        lambda namespace, label_selector=None: client.V1ConfigMapList(items=apps[namespace])
    )


def _types(app_client: TestClient, headers: dict[str, str]) -> set[str]:
    response = app_client.get("/deployments/types", headers=headers)
    assert response.status_code == 200
    return {item["type"] for item in response.json()}


def test_user_sees_only_the_apps_of_their_groups(
    app_client: TestClient, kube: MagicMock, token_for
) -> None:
    _cluster(kube, {"cms": [_info("jupyterhub", "cms")], "meteo": [_info("jupyterhub", "meteo")]})
    types = _types(app_client, token_for(groups=["cms"]))
    assert "cms" in types
    assert "meteo" not in types


def test_visible_to_general_is_seen_by_everyone(
    app_client: TestClient, kube: MagicMock, token_for
) -> None:
    _cluster(kube, {"datasciencehub": [_info("jupyterhub", "datasciencehub", visibleTo="general")]})
    assert "datasciencehub" in _types(app_client, token_for(groups=["cms"]))


def test_disabled_card_is_hidden(app_client: TestClient, kube: MagicMock, token_for) -> None:
    _cluster(kube, {"cms": [_info("jupyterhub", "cms", portalEnabled="false")]})
    assert "cms-jupyterhub" not in _types(app_client, token_for(groups=["cms"]))


def test_admin_sees_every_app(app_client: TestClient, kube: MagicMock, token_for) -> None:
    _cluster(kube, {"meteo": [_info("jupyterhub", "meteo")]})
    assert "meteo" in _types(app_client, token_for(login="admin"))


def test_discovered_app_is_a_link_card(app_client: TestClient, kube: MagicMock, token_for) -> None:
    _cluster(kube, {"cms": [_info("jupyterhub", "cms", icon="⚛️")]})
    response = app_client.get("/deployments/types", headers=token_for(groups=["cms"]))
    card = next(item for item in response.json() if item["type"] == "cms-jupyterhub")
    assert card["kind"] == "link"
    assert card["available"] is True
    assert card["url"] == "https://cms.example/hub/oauth_login"
    assert card["icon"] == "⚛️"


def test_anonymous_does_not_query_the_cluster(app_client: TestClient, kube: MagicMock) -> None:
    app_client.get("/deployments/types")
    kube.core.list_namespaced_config_map.assert_not_called()


def test_cluster_errors_do_not_break_the_catalog(
    app_client: TestClient, kube: MagicMock, token_for
) -> None:
    kube.core.list_namespace.side_effect = ApiException(status=403, reason="Forbidden")
    response = app_client.get("/deployments/types", headers=token_for(groups=["cms"]))
    assert response.status_code == 200
