"""Static regression checks for the 2026-07-18 UI round.

These pin the packaged browser assets' load-bearing mechanisms: the
contextual app bar, the theme system, the table indicators, the host-status
banner, the hand-order race fix, and the incremental event log.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from uno.web.app import create_app
from uno.web.session import GameService


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(GameService()))


@pytest.fixture
def script(client: TestClient) -> str:
    return client.get("/assets/app.js").text


@pytest.fixture
def styles(client: TestClient) -> str:
    return client.get("/assets/styles.css").text


@pytest.fixture
def markup(client: TestClient) -> str:
    return client.get("/").text


def test_app_bar_is_contextual(script: str, markup: str) -> None:
    """Game-scoped controls exist only over a live table."""

    assert "function updateAppBar(mode)" in script
    # Menu screens hide the rule guide and the log toggle.
    assert 'elements["open-rules-button"].hidden = !inGame;' in script
    assert 'elements["toggle-log-button"].hidden = !inGame;' in script
    # There is no in-game New game button; new games start from Home or the
    # round-end dialog.
    assert 'id="new-game-button"' not in markup
    assert '"new-game-button"' not in script
    for mode, caller in [
        ('updateAppBar("home")', "showHome"),
        ('updateAppBar("online")', "showOnlineScreen"),
        ('updateAppBar("lobby")', "showLobby"),
        ('updateAppBar("game")', "showPlayLayout"),
    ]:
        caller_at = script.index(f"function {caller}(")
        block = script[caller_at : script.index("\n}", caller_at)]
        assert mode in block, f"{caller} must call {mode}"
    # The buttons start hidden so menus never flash game controls.
    rules_tag = markup.index('id="open-rules-button"')
    assert "hidden" in markup[rules_tag : markup.index(">", rules_tag)]


def test_theme_system_is_complete(
    script: str, styles: str, markup: str
) -> None:
    """Four persisted themes, applied at boot, switchable from Settings."""

    assert (
        'const THEMES = ["midnight", "daylight", "contrast", "cherry"];'
        in script
    )
    assert 'const THEME_KEY = "uno.theme.v1";' in script
    assert "document.documentElement.dataset.theme = state.theme;" in script
    # Boot applies the stored theme before the first render.
    assert "applyTheme();\napplyAnimationSettings();" in script
    for theme in ("daylight", "contrast", "cherry"):
        assert f':root[data-theme="{theme}"]' in styles
        assert f'value="{theme}"' in markup
    assert 'id="settings-theme-control"' in markup


def test_direction_ring_loops_the_table(
    script: str, styles: str, markup: str
) -> None:
    """A rotating arrow ring shows play direction and mirrors when reversed."""

    assert 'id="direction-ring"' in markup
    assert "direction-ring__arc" in markup
    assert (
        'elements["direction-ring"].dataset.direction = String(direction);'
        in script
    )
    assert '.direction-ring[data-direction="-1"]' in styles
    assert "direction-ring-spin" in styles
    # Reduced motion parks the ring.
    reduce_at = styles.index(
        "@media (prefers-reduced-motion: reduce) {\n  .direction-ring__svg"
    )
    assert (
        "animation: none"
        in styles[reduce_at : styles.index("}", reduce_at) + 1]
    )
    # The ring is the only direction display; the redundant text indicator
    # above the deck is gone.
    assert 'id="direction-status"' not in markup
    assert "direction-status" not in script


def test_turn_indicator_is_persistent_and_pulses_every_turn(
    script: str, styles: str, markup: str
) -> None:
    """Whose turn it is always shows in the status strip; your turn pulses.

    The pulse keys on the turn identity, not on a was-it-my-turn edge:
    local play resolves every bot turn inside one response, so the view is
    "your turn" both before and after acting and an edge would fire only
    once per game (the original bug).
    """

    assert 'id="turn-indicator"' in markup
    # It lives in the round-status strip, not floating over the seats.
    status_at = markup.index('class="round-status"')
    indicator_at = markup.index('id="turn-indicator"')
    assert status_at < indicator_at < markup.index('id="active-color"')
    assert "function updateTurnSignal(isYourTurn)" in script
    assert "${game.game_id}#${game.round ?? 0}#${game.turn_count}" in script
    assert "state.turnPulseKey === key" in script
    assert 'indicator.dataset.pulse = "true";' in script
    assert "zone.dataset.yourTurn = String(Boolean(isYourTurn));" in script
    # Playback keeps the label live while flights land.
    assert 'elements["turn-indicator"].textContent = label;' in script
    assert '.turn-indicator[data-you="true"]' in styles
    assert '.turn-indicator[data-pulse="true"]' in styles
    assert "turn-indicator-pulse" in styles
    reduce_at = styles.index(
        "@media (prefers-reduced-motion: reduce) {\n  .turn-indicator"
    )
    assert (
        "animation: none"
        in styles[reduce_at : styles.index("}", reduce_at) + 1]
    )
    assert '.hand-zone[data-your-turn="true"]' in styles
    # The old overlay banner is fully retired.
    assert "turn-banner" not in script
    assert "turn-banner" not in styles
    assert "turn-banner" not in markup


def test_active_color_is_prominent_near_the_piles(styles: str) -> None:
    """The active color reads as a glowing pill beside the discard pile."""

    for color in "RYGB":
        assert f'.active-color[data-color="{color}"] {{' in styles


def test_host_status_banner_is_wired(script: str, markup: str) -> None:
    """Players see host absence, a countdown, and a reasoned close."""

    assert 'id="host-status-banner"' in markup
    assert "function renderHostStatus()" in script
    assert "status.connected === false && !isRoomHost()" in script
    assert (
        "state.hostBannerTimer = window.setInterval(update, 30_000);" in script
    )
    assert "seconds_until_close * 1000" in script
    # Close pushes translate their reason for the player.
    assert 'if (reason === "host_timeout") {' in script
    assert "roomClosedMessage(message.reason)" in script
    # Presence changes must never be skipped by the fingerprint gate.
    assert "host_status: view.host_status," in script


def test_hand_order_survives_races_and_reloads(script: str) -> None:
    """The played instance is removed by reconcile, not the response path."""

    # Registered before the request goes out, in both submit paths.
    assert script.count("state.pendingPlayedHandId = playedHandId;") == 2
    # The reconcile drops exactly the clicked duplicate once the play is
    # reflected, so a WS view racing the HTTP response cannot swap copies.
    assert "if (serverCopies < orderedCopies) {" in script
    assert (
        "state.handOrder = state.handOrder.filter(\n          (entry) => entry.id !== pendingId,\n        );"
        in script
    )
    # The old post-response filter is gone.
    assert "entry.id !== playedHandId" not in script
    # Arrangement persists per game and deal across reloads.
    assert 'const HAND_ORDER_KEY = "uno.hand-order.v1";' in script
    assert "function persistHandOrder()" in script
    assert "function restoreHandOrder(game)" in script
    assert "restoreHandOrder(game);" in script
    assert "${game.game_id}#${game.round ?? 0}" in script
    # A mismatched transition hint is discarded instead of replaying
    # another player's move with our flight metadata.
    assert "function hintMatchesEvents(hint, events)" in script
    assert "hintMatchesEvents(hint, view.recent_events || [])" in script


def test_event_log_renders_incrementally(script: str) -> None:
    """Long rounds append log entries instead of rebuilding the panel."""

    assert "function syncEventLog(game)" in script
    # Broadcast views without a history append their transition only.
    assert "if (Array.isArray(game.events)) {" in script
    assert "state.eventLog.push(...game.recent_events);" in script
    # The DOM append path guards identity and monotonic growth.
    assert "dom.identity === state.logIdentity" in script
    assert "events.length >= dom.count" in script
    assert "for (const event of events.slice(dom.count)) {" in script


def test_points_mode_ui_is_complete(script: str, markup: str) -> None:
    """The Official match: typed limit, Endless switch, and scoring copy."""

    # Both setup surfaces offer the Official (points) mode with a typed
    # limit and an Endless checkbox instead of a fixed option list.
    assert markup.count('value="points"') == 2
    assert 'id="local-point-limit-input"' in markup
    assert 'id="lobby-point-limit-input"' in markup
    assert 'id="local-endless-input"' in markup
    assert 'id="lobby-endless-input"' in markup
    assert "Endless</option>" not in markup
    limit_at = markup.index('id="local-point-limit-input"')
    assert 'type="number"' in markup[limit_at : limit_at + 200]
    assert 'max="1000000"' in markup[limit_at : limit_at + 200]
    # The hint explains the limit or endless play in plain language.
    assert "function pointLimitHint(limit)" in script
    assert "First to ${limit} points wins the match." in script
    assert "Endless: no target score" in script
    # Requests carry the limit only in points mode; 0 encodes Endless.
    assert 'elements["local-endless-input"].checked' in script
    assert 'elements["lobby-endless-input"].checked' in script
    # Round end: points summary, running totals, and a match winner.
    assert 'if (match?.mode === "points") {' in script
    assert "wins the match" in script
    assert (
        'elements["play-again-button"].textContent = "Start a new match";'
        in script
    )
    assert '["koth", "points"].includes(state.game?.match?.mode)' in script


def test_presets_and_seed_are_retired(script: str, markup: str) -> None:
    """House rules are simply the defaults; no preset picker, no seed."""

    assert 'name="preset"' not in markup
    assert 'name="lobby-preset"' not in markup
    assert 'id="seed-input"' not in markup
    assert "seed-input" not in script
    assert "lobbyPresetFromRules" not in script
    assert "function applyHouseRules()" in script
    # Choosing the Official match mode no longer rewrites the rule fields.
    assert 'setRadio("preset"' not in script


def test_setup_and_settings_dialogs_are_paged(script: str, markup: str) -> None:
    """Both dialogs page their content with back/next controls."""

    # Three setup pages (Players, Match, Advanced) + two settings pages.
    assert markup.count('class="modal-page"') == 5
    for control in (
        "setup-prev-button",
        "setup-next-button",
        "setup-page-label",
        "settings-prev-button",
        "settings-next-button",
        "settings-page-label",
    ):
        assert f'id="{control}"' in markup
    assert "function createPager(prefix, dialog, names)" in script
    assert (
        'setupPager = createPager("setup", elements["setup-dialog"]' in script
    )
    assert (
        'settingsPager = createPager("settings", elements["settings-dialog"]'
        in script
    )
    # Opening a dialog always lands on its first page.
    assert script.count(".show(0);") >= 2


def test_hand_size_and_deck_editor_are_wired(script: str, markup: str) -> None:
    """Advanced options: starting hand count and per-card deck weights."""

    assert 'id="hand-size-input"' in markup
    assert 'id="lobby-hand-size-input"' in markup
    assert 'id="deck-editor-grid"' in markup
    assert 'id="lobby-deck-editor-grid"' in markup
    assert "function buildDeckEditor(grid)" in script
    assert "function readDeckEditorWeights(grid, { finiteDeck })" in script
    assert "function defaultCardWeights()" in script
    # The key vocabulary matches the server's card_weight_key contract.
    assert "${color}${number}" in script
    assert "${color}-draw_two" in script
    assert '"wild_draw_four"' in script
    # Both payload builders send weights only when customized, plus the
    # starting hand size; the lobby restores both from serialized rules.
    assert script.count("payload.card_weights = weights;") == 2
    assert script.count("hand_size: readWholeNumber(") == 2
    assert "view.rules.card_weights || null" in script
    # Finite decks demand whole numbers; a colored card must stay drawable.
    assert "Finite decks need whole-number card counts" in script
    assert "At least one non-wild card needs a weight above zero" in script


def test_round_summary_and_card_values_guide(script: str, markup: str) -> None:
    """Points rounds end on a leftover-hands page; values are one click."""

    assert 'id="round-summary"' in markup
    assert 'id="round-summary-list"' in markup
    assert 'id="winner-continue-button"' in markup
    assert 'id="points-dialog"' in markup
    assert 'id="points-guide-button"' in markup
    assert "function renderRoundSummary(hands, match)" in script
    assert 'state.winnerStep === "summary"' in script
    # Continue is a local step; a rejoining view must not bounce a player
    # who already moved on to the totals.
    assert "state.winnerSummaryKey !== summaryKey" in script
    assert 'state.winnerStep = "totals";' in script
    # The guide button appears only during Official games.
    assert (
        'elements["points-guide-button"].hidden = match?.mode !== "points";'
        in script
    )


def test_identity_chip_and_rename_are_wired(
    script: str, styles: str, markup: str
) -> None:
    """Players can rename themselves any time; emoji avatars identify them."""

    # An always-available identity chip in the app bar opens the rename dialog.
    assert 'id="identity-chip"' in markup
    assert 'id="identity-avatar"' in markup
    assert 'id="rename-dialog"' in markup
    assert 'id="rename-input"' in markup
    assert (
        'elements["identity-chip"].addEventListener("click", openRenameDialog)'
        in script
    )
    assert (
        'elements["rename-form"].addEventListener("submit", submitRename)'
        in script
    )
    # The rename call hits the PATCH name endpoint and syncs the chip.
    assert "function refreshIdentityChip()" in script
    assert "/name`" in script
    assert 'method: "PATCH"' in script
    assert "view.your_avatar" in script
    # Avatars render beside names, and are omitted when absent (local games).
    assert "function avatarBadge(entry" in script
    assert "function avatarPrefix(entry" in script
    assert 'typeof entry.avatar !== "string"' in script
    assert ".avatar-badge" in styles
    assert ".identity-chip" in styles
    # A no-revision-bump rename must still refresh names, so identity is part
    # of the dedup fingerprint.
    assert "your_avatar: view.your_avatar," in script


def test_host_can_spectate_wiring(script: str) -> None:
    """The host may sit out and watch while keeping every host power."""

    # Host authority rides on you_are_host, so a seatless (spectating) host is
    # still recognized as the host.
    assert "return Boolean(view && view.you_are_host);" in script
    assert "function roomHostName(view" in script
    # The host's own lobby row can now switch to spectating (the old
    # !player.is_host guard is gone).
    assert 'if (ownPlayer && view.phase === "lobby") {' in script
    # Between rounds the winner screen offers a role flip both ways.
    assert 'claimButton.textContent = "Sit out & watch";' in script
    assert 'claimButton.dataset.role = "spectator";' in script
    assert (
        'elements["winner-claim-seat-button"].dataset.role || "player"'
        in script
    )
    # The caller's own spectator row is found by the server flag, not by name
    # (duplicate names are allowed).
    assert "spectator.is_you &&" in script
