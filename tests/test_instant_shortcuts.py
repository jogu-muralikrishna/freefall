"""Local shortcuts (find bar, back, forward, reload, new tab, undo), English
and Spanish: one key chord each, matched without a model, and still decided
by the safety gate like any line a model writes. No TCP, model or real input."""

import asyncio

import pytest

from brain_host import as_brain_host
from test_instant import NoNetwork, ack, client, send, until

from freefall import instant
from freefall.commands import parse_line
from freefall.safety.gate import SafetyGate, Verdict

MAC = {
    "find": ("cmd", "f"),
    "back": ("cmd", "["),
    "forward": ("cmd", "]"),
    "reload": ("cmd", "r"),
    "new_tab": ("cmd", "t"),
    "close_tab": ("cmd", "w"),
    "undo": ("cmd", "z"),
}
OTHER = {
    "find": ("control", "f"),
    "back": ("alt", "left"),
    "forward": ("alt", "right"),
    "reload": ("control", "r"),
    "new_tab": ("control", "t"),
    "close_tab": ("control", "w"),
    "undo": ("control", "z"),
}

PHRASES = [
    ("Open the find bar.", "find"),
    ("find", "find"),
    ("Find on this page", "find"),
    ("search this page", "find"),
    ("show find", "find"),
    ("Abre la barra de búsqueda", "find"),
    ("abre la barra de busqueda", "find"),  # no accent
    ("buscar en esta página", "find"),
    ("Go back", "back"),
    ("back", "back"),
    ("Atrás", "back"),
    ("atras", "back"),
    ("volver atrás", "back"),
    ("go forward", "forward"),
    ("adelante", "forward"),
    ("Reload the page", "reload"),
    ("refresh", "reload"),
    ("Recarga la página", "reload"),
    ("actualizar", "reload"),
    ("New tab", "new_tab"),
    ("open a new tab", "new_tab"),
    ("Nueva pestaña", "new_tab"),
    ("abre una nueva pestana", "new_tab"),
    ("Close tab", "close_tab"),
    ("Close tab.", "close_tab"),
    ("close the tab", "close_tab"),
    ("Close this tab.", "close_tab"),
    ("close current tab please", "close_tab"),
    ("close that tab", "close_tab"),
    ("Cierra la pestaña", "close_tab"),
    ("cerrar pestana", "close_tab"),
    ("undo", "undo"),
    ("Undo that, please", "undo"),
    ("Deshacer", "undo"),
    ("¡Deshaz eso!", None),  # imperative "deshaz" is not in the list: the model decides
]


@pytest.mark.parametrize("text, name", PHRASES)
def test_shortcut_phrases_map_to_one_chord_per_platform(text, name):
    # In a browser (all but undo match only there: test_instant_browser_only).
    mac = instant.match(text, platform="macos", app="Safari")
    win = instant.match(text, platform="windows", app="chrome.exe")
    if name is None:
        assert mac is None and win is None
        return
    assert mac is not None and mac.kind == "press" and mac.keys == MAC[name], text
    assert win is not None and win.kind == "press" and win.keys == OTHER[name], text
    assert instant.match(text, platform="linux", app="Firefox").keys == OTHER[name]


@pytest.mark.parametrize(
    "text",
    [
        "find Jev on this page",  # text to search for: the model types it into a field it checked
        "find the cheapest flight to Lisbon",
        "go back to the inbox",
        "go back and close it",
        "undo the last three edits",
        "forward",  # could mean forwarding an email
        "forward this to Anna",
        "reload the app",
        "new tab with gmail",
        "close all tabs",  # many tabs: the model decides
        "close the tab with Gmail",
        "close the tab and open YouTube",
        "close tabs",
        '"undo"',  # quoted: words to act on, never a shortcut
        "search 'this page'",
        "“go back”",
        "¿Puedes volver atrás?",
        "busca Jev en esta página",
    ],
)
def test_ambiguous_quoted_or_longer_requests_go_to_the_model(text):
    assert instant.match(text, platform="macos", app="Safari") is None


@pytest.mark.parametrize("platform", ["macos", "windows"])
def test_every_shortcut_line_gets_the_gate_verdict_a_model_line_gets(monkeypatch, platform):
    """One `press` line each, decided by the same gate as the same line from
    a model (the gate's own key policy, unchanged here), never denied."""
    as_brain_host(monkeypatch, platform)
    gate = SafetyGate(platform=platform)
    for text in ("find", "go back", "go forward", "reload", "new tab", "undo"):
        line = instant.plan(instant.match(text, platform=platform, app="Google Chrome"), 640, 400)
        assert len(line) == 1 and line[0].startswith("press ")
        cmd = parse_line(line[0], width=640, height=400)
        assert asyncio.run(gate.check(cmd)).action == "allow", line


def test_spoken_find_runs_with_no_model_and_through_the_gate(monkeypatch):
    """The done check: "Open the find bar" posts `press cmd+f` after the
    gate's decision, with no model built and no network."""
    as_brain_host(monkeypatch, "macos")
    net = NoNetwork(monkeypatch)

    async def run():
        async with client("background") as (ws, s):
            await send(ws, "client.state", held=[], frontmost_app="Safari")
            await send(ws, "input.text.append", text="Open the find bar.")
            started = await until(ws, "computer.safety.started")
            finished = await until(ws, "computer.safety.finished", cmd_id=started["cmd_id"])
            assert finished["outcome"] == "allow"
            c = (await until(ws, "computer.commands"))["cmds"][0]
            assert c["line"] == "press cmd+f" and c["mode"] == "background"
            await ack(ws, c)
            assert (await until(ws, "task.updated", state="done"))["title"] == "Open the find bar."
            await asyncio.wait_for(s.job, 1)

    asyncio.run(run())
    assert net.calls == []


def test_a_denied_shortcut_posts_nothing(monkeypatch):
    as_brain_host(monkeypatch, "macos")
    NoNetwork(monkeypatch)

    async def deny(self, cmd, frame=None, context="", under="", targets=(), held=(), app=None):
        return Verdict("deny", "test: denied", 1.0)

    monkeypatch.setattr(SafetyGate, "assess", deny)

    async def run():
        async with client("background") as (ws, s):
            await send(ws, "input.text.append", text="undo")
            assert (await until(ws, "computer.safety.finished"))["outcome"] == "block"
            err = await until(ws, "error", code="instant")
            assert "did not run" in err["message"]
            await asyncio.wait_for(s.job, 1)
            assert not s.acted

    asyncio.run(run())


@pytest.mark.parametrize(
    "text, name",
    [
        ("Atrás", "back"),
        ("Nueva pestaña", "new_tab"),
        ("buscar en esta página", "find"),
        ("Recarga la página", "reload"),
    ],
)
def test_decomposed_accent_forms_match_too(text, name):
    """Dictation and some keyboards emit NFD (a + combining accent); the
    NFC-only phrase regexes must still match it (public #1170, Jackzigen)."""
    import unicodedata

    decomposed = unicodedata.normalize("NFD", text)
    assert decomposed != text
    mac = instant.match(decomposed, platform="macos", app="Safari")
    assert mac is not None and mac.kind == "press" and mac.keys == MAC[name], text


@pytest.mark.parametrize("body", ["Ω", "R = 4.7 kΩ", "atrás"])
def test_typed_text_is_not_normalised(body):
    """Only the copy matched against the shortcut phrases is normalised: the
    text that gets typed stays as sent. NFC turns the Ohm sign (U+2126) into
    Greek capital omega (U+03A9) and composes "a" + U+0301; neither may change."""
    import unicodedata

    assert unicodedata.normalize("NFC", body) != body
    for text in (f"type {body}", f'type "{body}"'):
        got = instant.match(text, platform="macos", app="Safari")
        assert got is not None and got.kind == "type", text
        assert got.text == body, (text, got.text)


@pytest.mark.parametrize("platform", ["macos", "windows"])
def test_spoken_close_tab_does_not_ask_again_but_a_models_close_chord_does(monkeypatch, platform):
    """ "Close tab" said in a browser is the user's own request for exactly that
    chord. The same chord from a model still asks, and so does any longer one."""
    as_brain_host(monkeypatch, platform)
    intent = instant.match("close tab", platform=platform, app="chrome.exe")
    assert intent is not None and intent.shortcut == "close_tab"
    line = instant.plan(intent, 640, 400)
    assert line == ["press cmd+w" if platform == "macos" else "press control+w"]
    cmd = parse_line(line[0], width=640, height=400)

    for confirmations in (True, False):
        gate = SafetyGate(platform=platform, confirmations=confirmations)
        if confirmations:
            assert asyncio.run(gate.check(cmd)).action == "confirm"  # a model's line asks
        assert gate.closes(cmd) is not None  # and it asks even with confirmations off
        gate.spoken_close = True
        assert asyncio.run(gate.check(cmd)).action == "allow"
        assert gate.closes(cmd) is None
        longer = parse_line(
            "press " + ("cmd+option+w" if platform == "macos" else "control+shift+w"), width=640, height=400
        )
        if confirmations:
            assert asyncio.run(gate.check(longer)).action == "confirm"  # more than the one chord still asks
        assert gate.closes(longer) is not None


def test_close_tab_outside_a_browser_goes_to_the_model():
    assert instant.match("close tab", platform="windows", app="WINWORD.EXE") is None
    assert instant.match("close tab", platform="windows", app=None) is None
