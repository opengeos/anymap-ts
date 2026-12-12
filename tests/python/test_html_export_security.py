"""Tests that ``to_html()`` exports cannot be broken out of by map data."""

from __future__ import annotations

import json
import re

import pytest

from anymap_ts import (
    CesiumMap,
    DeckGLMap,
    KeplerGLMap,
    LeafletMap,
    MapboxMap,
    MapLibreMap,
    OpenLayersMap,
    PotreeViewer,
)
from anymap_ts.base import json_for_script

PAYLOAD = "</script><script>alert(1)</script><!--"
ALL_MAPS = [
    MapLibreMap,
    MapboxMap,
    LeafletMap,
    OpenLayersMap,
    DeckGLMap,
    CesiumMap,
    KeplerGLMap,
    PotreeViewer,
]
GEOAGENT_ENV_VARS = [
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "GOOGLE_GENERATIVE_AI_API_KEY",
    "AWS_BEARER_TOKEN_BEDROCK",
    "BEDROCK_API_KEY",
    "AWS_BEDROCK_API_KEY",
    "GEE_OAUTH_CLIENT_ID",
    "GEE_PROJECT_ID",
]


def _extract_state(html: str) -> dict:
    """Parse the ``const state = ...;`` object out of an exported page.

    Args:
        html: The exported HTML document.

    Returns:
        The decoded state object.
    """
    match = re.search(r"const state = (\{.*?\n\});", html, re.DOTALL)
    assert match, "exported page should define the state object"
    return json.loads(match.group(1))


def test_json_for_script_round_trips_and_has_no_markup() -> None:
    """The escaped JSON decodes to the original value and has no raw markup."""
    value = {"a": PAYLOAD, "b": "{{title}} &  ", "c": [1, {"d": None}]}

    text = json_for_script(value)

    assert json.loads(text) == value
    for raw in ("<", ">", "&", "{{", " "):
        assert raw not in text


@pytest.mark.parametrize("map_cls", ALL_MAPS, ids=lambda c: c.__name__)
def test_data_cannot_close_the_state_script(map_cls) -> None:
    """A string in map data must not end the inline state script.

    Args:
        map_cls: The map widget class under test.
    """
    m = map_cls()
    m.call_js_method("addMarker", 0, 0, popup=PAYLOAD)

    html = m.to_html()

    assert PAYLOAD not in html
    assert "<script>alert(1)" not in html
    assert html.count("</script>") == map_cls().to_html().count("</script>")
    calls = _extract_state(html)["js_calls"]
    assert calls[-1]["kwargs"]["popup"] == PAYLOAD


@pytest.mark.parametrize("map_cls", ALL_MAPS, ids=lambda c: c.__name__)
def test_title_is_html_escaped(map_cls) -> None:
    """The page title is text, not markup.

    Args:
        map_cls: The map widget class under test.
    """
    html = map_cls().to_html(title="A & B </title><script>alert(1)</script>")

    assert "<script>alert(1)" not in html
    assert "A &amp; B &lt;/title&gt;" in html


@pytest.mark.parametrize("map_cls", ALL_MAPS, ids=lambda c: c.__name__)
def test_title_placeholder_in_data_is_not_replaced(map_cls) -> None:
    """Data that contains ``{{title}}`` keeps its value in the export.

    Args:
        map_cls: The map widget class under test.
    """
    m = map_cls()
    m.call_js_method("addMarker", 0, 0, popup="{{title}}")

    state = _extract_state(m.to_html(title="Injected"))

    assert state["js_calls"][-1]["kwargs"]["popup"] == "{{title}}"


def test_keplergl_repr_html_quotes_cannot_end_srcdoc() -> None:
    """Quotes in KeplerGL data must not end the iframe ``srcdoc`` attribute."""
    m = KeplerGLMap()
    m.datasets = {'o\'hare" onload="alert(1)': {"data": {"fields": [], "rows": []}}}

    html = m._repr_html_()

    srcdoc = re.search(r'srcdoc="([^"]*)"', html)
    assert srcdoc, "srcdoc should be one double-quoted attribute"
    assert 'onload="alert(1)' not in html
    assert "'" not in srcdoc.group(1)


@pytest.mark.parametrize("map_cls", [MapLibreMap])
def test_geoagent_api_keys_are_not_exported(map_cls, monkeypatch) -> None:
    """Provider keys and Earth Engine tokens stay out of exported HTML.

    Args:
        map_cls: The map widget class under test.
        monkeypatch: Pytest fixture to control environment variables.
    """
    for name in GEOAGENT_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env-secret")
    m = map_cls(controls={})

    m.add_geoagent_control(
        api_keys={"anthropic": "sk-explicit-secret"},
        earth_engine={"accessToken": "ya29.token-secret", "projectId": "my-proj"},
    )
    html = m.to_html()

    for secret in ("sk-env-secret", "sk-explicit-secret", "ya29.token-secret"):
        assert secret not in html
    state = _extract_state(html)
    call = [c for c in state["js_calls"] if c["method"] == "addGeoAgentControl"][-1]
    assert call["kwargs"]["earthEngine"] == {"projectId": "my-proj"}
    assert "apiKeys" not in state["controls"]["geoagent-control"]
    # The live widget still receives the keys.
    live = [c for c in m._js_calls if c["method"] == "addGeoAgentControl"][-1]
    assert live["kwargs"]["apiKeys"]["openai-chat"] == "sk-env-secret"


def test_deckgl_html_export_redacts_secret_control_kwargs() -> None:
    """Generic control/call secret fields are redacted from DeckGL HTML exports."""
    m = DeckGLMap(controls={})
    m.add_control(
        "geoagent-control",
        apiKeys={"openai-chat": "sk-deckgl-secret"},
        earthEngine={"accessToken": "ya29.deckgl-secret", "projectId": "my-proj"},
    )
    m.call_js_method(
        "addGeoAgentControl",
        apiKeys={"anthropic": "sk-call-secret"},
        earthEngine={"accessToken": "ya29.call-secret", "projectId": "my-proj"},
    )
    html = m.to_html()

    for secret in (
        "sk-deckgl-secret",
        "ya29.deckgl-secret",
        "sk-call-secret",
        "ya29.call-secret",
    ):
        assert secret not in html
    state = _extract_state(html)
    assert "apiKeys" not in state["controls"]["geoagent-control"]
    assert state["controls"]["geoagent-control"]["earthEngine"] == {
        "projectId": "my-proj"
    }
    call = [c for c in state["js_calls"] if c["method"] == "addGeoAgentControl"][-1]
    assert "apiKeys" not in call["kwargs"]
    assert call["kwargs"]["earthEngine"] == {"projectId": "my-proj"}
