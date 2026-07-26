"use strict";

const STORAGE_KEY = "uno.local.game-id.v1";
const ROOM_STORAGE_KEY = "uno.online.room.v1";
const LOG_VISIBILITY_KEY = "uno.local.log-hidden.v1";
const ANIMATION_INSTANT_KEY = "uno.local.animation-instant.v1";
const ANIMATION_SPEED_KEY = "uno.local.animation-speed.v1";
const HAND_ORDER_KEY = "uno.hand-order.v1";
const THEME_KEY = "uno.theme.v1";
const BASE_FLIGHT_DURATION_MS = 500;
const MIN_ANIMATION_SPEED = 0.5;
const MAX_ANIMATION_SPEED = 2;
const MAX_FLIGHT_CARDS_PER_RESPONSE = 24;
const MAX_ROOM_RECONNECT_DELAY_MS = 8_000;
const ROOM_CODE_LENGTH = 6;

const COLOR_NAMES = {
  R: "Red",
  Y: "Yellow",
  G: "Green",
  B: "Blue",
};

const TYPE_NAMES = {
  number: "Number",
  skip: "Skip",
  reverse: "Reverse",
  draw_two: "Draw Two",
  wild: "Wild",
  wild_draw_four: "Wild Draw Four",
};

const BOT_LABELS = {
  random: "Random",
  greedy: "Greedy",
  aggressive: "Aggressive",
  defensive: "Defensive",
  color: "Color Control",
};

const RULE_LABELS = {
  deck_rule: {
    infinite: "Infinite supply",
    finite: "Finite deck",
  },
  stacking_rule: {
    off: "Off",
    same_type: "Same type",
    any_draw: "Any draw card",
  },
  wd4_rule: {
    always_playable: "Always playable",
    no_color_match: "No matching color",
  },
  draw_rule: {
    draw_one_force_play: "Draw one, play if possible",
    draw_one_may_play: "Draw one, play or pass",
    draw_one_pass: "Draw one, end turn",
    draw_to_match: "Draw until playable",
  },
};

const state = {
  meta: null,
  publicOrigin: readPublicOrigin(),
  game: null,
  // The server's latest complete snapshot. During animation, `game` is the
  // state currently represented on the table and this remains the target we
  // restore once the event flights have landed.
  authoritativeGame: null,
  online: false,
  room: null,
  roomToken: null,
  roomName: null,
  roomSocket: null,
  roomSocketTimer: null,
  roomReconnectAttempt: 0,
  roomSocketIntentionalClose: false,
  roomViewQueue: Promise.resolve(),
  roomLastFingerprint: null,
  roomTransitionHints: new Map(),
  roomSetupBusy: false,
  spectatorPerspectiveBusy: false,
  renameBusy: false,
  roomEpoch: 0,
  busy: false,
  lastPayload: null,
  wildTrigger: null,
  winnerKey: null,
  colorChoiceOpen: false,
  drawnFocusOpen: false,
  logHidden: readStoredLogHidden(),
  handOrder: [],
  nextHandId: 0,
  draggedHandId: null,
  suppressCardClick: false,
  // The hand instance the player just played, set before the request goes
  // out. A view can arrive over the WebSocket before the HTTP response, so
  // the reconcile in orderedHand — not the response handler — is what
  // removes this exact instance, keeping an identical duplicate in place.
  pendingPlayedHandId: null,
  // The hand instance currently flying out of the hand. It leaves the hand
  // as soon as the player presses it and remains tracked until it lands.
  playbackOutgoingHandId: null,
  // Client-side mirror of the round's public event history. Broadcast views
  // omit the full history (only GET/auth/action responses carry it), so the
  // log is maintained incrementally from recent_events.
  eventLog: [],
  logIdentity: null,
  logStamp: null,
  logDom: { identity: null, count: 0, hasStart: false },
  theme: readStoredTheme(),
  // Identity of the last turn the indicator pulsed for. Local play resolves
  // every bot turn inside one response, so "was it my turn last render" can
  // never fall — the pulse must key on the turn itself instead.
  turnPulseKey: null,
  // Points-mode round end shows the leftover-hands page first; "totals"
  // after the player continues to the scoreboard. The key remembers which
  // finished round the step belongs to.
  winnerStep: "summary",
  winnerSummaryKey: null,
  hostBannerTimer: null,
  hostDeadlineAt: null,
  transition: null,
  // True while animated playback is still catching the table up to the view
  // we already hold. The hand belongs to the board on screen, not to the
  // view in flight, so it stays inert until playback lands.
  playback: false,
  // Ordered private-hand entries for the animation target. Future entries
  // get layout slots immediately, but stay hidden until their draw lands.
  playbackHandEntries: null,
  playbackFutureHandIds: new Set(),
  playbackHiddenHandIds: new Set(),
  playbackRemovedHandIds: new Set(),
  animationInstant: readStoredAnimationInstant(),
  animationSpeed: readStoredAnimationSpeed(),
  animationToken: 0,
};

const elements = Object.fromEntries(
  [
    "app",
    "room-code-chip",
    "room-code-value",
    "connection-status",
    "connection-label",
    "home-link",
    "open-rules-button",
    "toggle-log-button",
    "toggle-log-label",
    "open-settings-button",
    "spectator-perspective-control",
    "spectator-perspective-input",
    "home-button",
    "leave-room-button",
    "home-screen",
    "play-layout",
    "home-new-game-button",
    "home-online-button",
    "home-settings-button",
    "home-exit-button",
    "home-exit-note",
    "home-return-button",
    "online-screen",
    "online-error",
    "invite-link-row",
    "invite-link",
    "invite-hint",
    "copy-invite-button",
    "join-room-form",
    "join-code-input",
    "join-name-input",
    "join-spectator-input",
    "join-room-button",
    "host-room-form",
    "host-name-input",
    "host-room-button",
    "online-back-button",
    "lobby-screen",
    "lobby-code",
    "copy-link-button",
    "lobby-leave-button",
    "lobby-error",
    "lobby-players",
    "lobby-spectators",
    "lobby-no-spectators",
    "lobby-add-bot-button",
    "lobby-mode-section",
    "lobby-mode-control",
    "lobby-mode-hint",
    "lobby-crown-field",
    "lobby-crown-input",
    "lobby-crown-hint",
    "lobby-point-limit-field",
    "lobby-point-limit-input",
    "lobby-point-limit-hint",
    "lobby-endless-input",
    "lobby-seat-order-field",
    "lobby-seat-order-input",
    "lobby-seat-order-hint",
    "lobby-rules-section",
    "lobby-advanced",
    "lobby-deck-input",
    "lobby-decks-field",
    "lobby-decks-input",
    "lobby-stacking-input",
    "lobby-wd4-input",
    "lobby-draw-input",
    "lobby-hand-size-input",
    "lobby-deck-editor",
    "lobby-deck-editor-hint",
    "lobby-deck-editor-grid",
    "lobby-deck-editor-reset",
    "lobby-rules-summary",
    "lobby-status",
    "lobby-start-button",
    "game-table",
    "board-message",
    "board-spinner",
    "board-message-title",
    "board-message-detail",
    "board-message-actions",
    "retry-button",
    "recover-button",
    "table-content",
    "seats",
    "turn-indicator",
    "active-color",
    "active-color-label",
    "direction-ring",
    "points-guide-button",
    "penalty-status",
    "penalty-count",
    "draw-pile",
    "draw-pile-count",
    "discard-pile",
    "action-prompt",
    "waiting-note",
    "turn-count",
    "human-turn-label",
    "hand-count",
    "pass-button",
    "draw-button",
    "draw-button-label",
    "hand",
    "hand-zone",
    "hand-title-label",
    "host-status-banner",
    "event-count",
    "event-log",
    "setup-dialog",
    "setup-form",
    "close-setup-button",
    "setup-error",
    "human-name-input",
    "add-opponent-button",
    "opponent-fields",
    "shuffle-seats-input",
    "local-match-fieldset",
    "local-match-mode-control",
    "local-match-mode-hint",
    "local-crown-field",
    "local-crown-input",
    "local-crown-hint",
    "local-point-limit-field",
    "local-point-limit-input",
    "local-point-limit-hint",
    "local-endless-input",
    "deck-rule-input",
    "num-decks-field",
    "num-decks-input",
    "stacking-rule-input",
    "wd4-rule-input",
    "draw-rule-input",
    "hand-size-input",
    "deck-editor",
    "deck-editor-hint",
    "deck-editor-grid",
    "deck-editor-reset",
    "show-log-input",
    "reset-rules-button",
    "start-game-button",
    "setup-prev-button",
    "setup-next-button",
    "setup-page-label",
    "color-dialog",
    "close-color-button",
    "color-choice-context",
    "color-choice-top-card",
    "color-choice-active-color",
    "color-choice-active-color-label",
    "color-choice-direction",
    "color-choice-direction-label",
    "color-choice-next-player",
    "color-options",
    "drawn-dialog",
    "drawn-card-name",
    "drawn-card-stage",
    "drawn-hint",
    "drawn-actions",
    "winner-dialog",
    "winner-mark",
    "winner-title",
    "winner-detail",
    "round-summary",
    "round-summary-list",
    "round-summary-values-button",
    "winner-continue-button",
    "winner-crown-note",
    "winner-scoreboard",
    "play-again-button",
    "change-setup-button",
    "winner-home-button",
    "winner-claim-seat-button",
    "winner-wait-note",
    "winner-leave-button",
    "rules-dialog",
    "close-rules-button",
    "rules-list",
    "points-dialog",
    "close-points-button",
    "settings-dialog",
    "settings-form",
    "settings-theme-control",
    "settings-show-log-input",
    "settings-anim-instant-input",
    "settings-anim-speed-input",
    "settings-anim-speed-label",
    "settings-prev-button",
    "settings-next-button",
    "settings-page-label",
    "close-settings-button",
    "identity-chip",
    "identity-avatar",
    "identity-name",
    "rename-dialog",
    "rename-form",
    "rename-avatar",
    "rename-input",
    "rename-hint",
    "rename-error",
    "rename-cancel-button",
    "rename-save-button",
    "toast-region",
    "fx-layer",
  ].map((id) => [id, document.getElementById(id)]),
);

class ApiError extends Error {
  constructor(status, payload) {
    const detail = payload && payload.detail ? payload.detail : `Request failed (${status})`;
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.payload = payload;
  }
}

async function api(path, options = {}) {
  const { connectionLabel = "Local server", ...requestOptions } = options;
  const headers = { Accept: "application/json", ...(requestOptions.headers || {}) };
  if (requestOptions.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  let response;
  try {
    response = await fetch(path, { ...requestOptions, headers });
  } catch (error) {
    setConnection("offline", "Server unavailable");
    throw error;
  }

  const text = await response.text();
  let payload = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch (_error) {
      payload = { detail: text };
    }
  }
  if (!response.ok) {
    throw new ApiError(response.status, payload);
  }
  setConnection("online", connectionLabel);
  return payload;
}

async function roomApi(path, options = {}) {
  const headers = {
    Authorization: `Bearer ${state.roomToken || ""}`,
    ...(options.headers || {}),
  };
  return api(path, { ...options, headers, connectionLabel: "Room connected" });
}

function setConnection(status, label) {
  elements["connection-status"].dataset.state = status;
  elements["connection-label"].textContent = label;
}

function readStoredGameId() {
  try {
    return window.localStorage.getItem(STORAGE_KEY);
  } catch (_error) {
    return null;
  }
}

function readStoredRoom() {
  try {
    const raw = window.localStorage.getItem(ROOM_STORAGE_KEY);
    if (!raw) {
      return null;
    }
    const stored = JSON.parse(raw);
    if (
      !stored ||
      typeof stored.room_code !== "string" ||
      typeof stored.player_token !== "string" ||
      !stored.room_code ||
      !stored.player_token
    ) {
      return null;
    }
    return {
      room_code: stored.room_code.toUpperCase(),
      player_token: stored.player_token,
      name: typeof stored.name === "string" ? stored.name : "",
    };
  } catch (_error) {
    return null;
  }
}

function storeRoom(roomCode, playerToken, name) {
  try {
    if (roomCode && playerToken) {
      window.localStorage.setItem(
        ROOM_STORAGE_KEY,
        JSON.stringify({
          room_code: roomCode,
          player_token: playerToken,
          name: name || "",
        }),
      );
    } else {
      window.localStorage.removeItem(ROOM_STORAGE_KEY);
    }
  } catch (_error) {
    // Resume is a convenience; the room remains usable without storage.
  }
}

function storeGameId(gameId) {
  try {
    if (gameId) {
      window.localStorage.setItem(STORAGE_KEY, gameId);
    } else {
      window.localStorage.removeItem(STORAGE_KEY);
    }
  } catch (_error) {
    return;
  }
}

function readPublicOrigin() {
  try {
    const value = new URLSearchParams(window.location.search).get("public_url");
    if (!value) {
      return null;
    }
    const url = new URL(value);
    return url.protocol === "https:" ? url.origin : null;
  } catch (_error) {
    return null;
  }
}

function localOrigin() {
  return ["localhost", "127.0.0.1", "[::1]"].includes(window.location.hostname);
}

function publicInviteOrigin() {
  const configured = state.meta?.public_url;
  if (typeof configured === "string" && configured) {
    return configured;
  }
  if (state.publicOrigin) {
    return state.publicOrigin;
  }
  return localOrigin() ? null : window.location.origin;
}

function renderInviteLink() {
  const origin = publicInviteOrigin();
  elements["invite-link-row"].hidden = !origin;
  elements["invite-link"].textContent = origin || "";
  elements["invite-hint"].textContent = origin
    ? "Send this to friends. It opens this same menu on their device: they choose Online, then type the room code."
    : "This page is only reachable on this computer. Start the server with ./scripts/uno-online to publish a link friends can open.";
}

function clearRoomFromLocation() {
  const url = new URL(window.location.href);
  url.searchParams.delete("room");
  window.history.replaceState({}, "", `${url.pathname}${url.search}${url.hash}`);
}

function readStoredLogHidden() {
  try {
    return window.localStorage.getItem(LOG_VISIBILITY_KEY) === "true";
  } catch (_error) {
    return false;
  }
}

const THEMES = ["midnight", "daylight", "contrast", "cherry"];

function readStoredTheme() {
  try {
    const stored = window.localStorage.getItem(THEME_KEY);
    if (THEMES.includes(stored)) {
      return stored;
    }
  } catch (_error) {
    // Display preferences are optional.
  }
  return "midnight";
}

function applyTheme() {
  document.documentElement.dataset.theme = state.theme;
  const picker = elements["settings-theme-control"];
  if (picker) {
    picker
      .querySelectorAll('input[name="theme"]')
      .forEach((input) => {
        input.checked = input.value === state.theme;
      });
  }
}

function setTheme(theme) {
  state.theme = THEMES.includes(theme) ? theme : "midnight";
  try {
    window.localStorage.setItem(THEME_KEY, state.theme);
  } catch (_error) {
    // Display preferences are optional.
  }
  applyTheme();
}

function handOrderStorageKey(game = state.game) {
  if (!game) {
    return null;
  }
  return `${game.game_id}#${game.round ?? 0}`;
}

function persistHandOrder() {
  const key = handOrderStorageKey();
  if (!key || state.game?.spectator) {
    return;
  }
  try {
    window.localStorage.setItem(
      HAND_ORDER_KEY,
      JSON.stringify({ key, keys: state.handOrder.map((entry) => entry.key) }),
    );
  } catch (_error) {
    // Order persistence is a convenience; the hand renders without it.
  }
}

function restoreHandOrder(game) {
  // Refresh and reconnect must keep the player's arrangement: when the
  // in-memory order is empty, reseed it from the stored key sequence of the
  // same game and deal before reconciling against the server hand.
  if (state.handOrder.length > 0 || !game || game.spectator) {
    return;
  }
  try {
    const raw = window.localStorage.getItem(HAND_ORDER_KEY);
    if (!raw) {
      return;
    }
    const stored = JSON.parse(raw);
    if (
      !stored ||
      stored.key !== handOrderStorageKey(game) ||
      !Array.isArray(stored.keys)
    ) {
      return;
    }
    state.handOrder = stored.keys
      .filter((key) => typeof key === "string")
      .map((key) => {
        const id = `hand-${state.nextHandId}`;
        state.nextHandId += 1;
        return { id, key };
      });
  } catch (_error) {
    // Order persistence is a convenience; the hand renders without it.
  }
}

function prefersReducedMotion() {
  try {
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  } catch (_error) {
    return false;
  }
}

function readStoredAnimationInstant() {
  try {
    const stored = window.localStorage.getItem(ANIMATION_INSTANT_KEY);
    if (stored === "true" || stored === "false") {
      return stored === "true";
    }
  } catch (_error) {
    // Display preferences are optional.
  }
  return prefersReducedMotion();
}

function readStoredAnimationSpeed() {
  try {
    const raw = window.localStorage.getItem(ANIMATION_SPEED_KEY);
    if (raw !== null) {
      const stored = Number(raw);
      if (Number.isFinite(stored)) {
        return Math.min(MAX_ANIMATION_SPEED, Math.max(MIN_ANIMATION_SPEED, stored));
      }
    }
  } catch (_error) {
    // Display preferences are optional.
  }
  return 1;
}

function animationDuration() {
  return Math.round(BASE_FLIGHT_DURATION_MS / state.animationSpeed);
}

function animationSpeedLabel(speed = state.animationSpeed) {
  const seconds = (BASE_FLIGHT_DURATION_MS / speed / 1000).toFixed(2);
  const formattedSeconds = seconds.replace(/0$/, "");
  const multiplier = `${speed.toFixed(2).replace(/0$/, "").replace(/\.0$/, "")}x`;
  const pace = speed < 1 ? "Slow" : speed > 1 ? "Fast" : "Normal";
  return `${pace} · ${multiplier} · ${formattedSeconds} s per card`;
}

function applyAnimationSettings() {
  elements.app.dataset.animation = state.animationInstant ? "instant" : "flight";
  elements["settings-anim-instant-input"].checked = state.animationInstant;
  elements["settings-anim-speed-input"].value = String(state.animationSpeed);
  elements["settings-anim-speed-label"].textContent = animationSpeedLabel();
}

function setAnimationSettings(instant, speed) {
  state.animationInstant = Boolean(instant);
  const numericSpeed = Number(speed);
  state.animationSpeed = Number.isFinite(numericSpeed)
    ? Math.min(MAX_ANIMATION_SPEED, Math.max(MIN_ANIMATION_SPEED, numericSpeed))
    : 1;
  try {
    window.localStorage.setItem(ANIMATION_INSTANT_KEY, String(state.animationInstant));
    window.localStorage.setItem(ANIMATION_SPEED_KEY, String(state.animationSpeed));
  } catch (_error) {
    // Display preferences are optional.
  }
  state.animationToken += 1;
  elements["fx-layer"].replaceChildren();
  applyAnimationSettings();
  if (state.authoritativeGame || state.game) {
    // Cancelling a mid-flight playback must not strand the intermediate
    // board; rerender the authoritative server view.
    void renderGame(state.authoritativeGame || state.game);
  }
}

function applyLogVisibility() {
  elements["play-layout"].classList.toggle("play-layout--log-hidden", state.logHidden);
  elements["toggle-log-button"].setAttribute("aria-expanded", String(!state.logHidden));
  elements["toggle-log-label"].textContent = state.logHidden ? "Show log" : "Hide log";
}

function setLogHidden(hidden) {
  state.logHidden = Boolean(hidden);
  try {
    window.localStorage.setItem(LOG_VISIBILITY_KEY, String(state.logHidden));
  } catch (_error) {
    // Local display preferences are optional.
  }
  applyLogVisibility();
}

function updateAppBar(mode) {
  // The top bar is contextual: menu screens keep Settings and the
  // connection dot, while the rule guide, the log toggle, and game-scoped
  // actions appear only over a live table.
  const inGame = mode === "game";
  const gameReady = inGame && Boolean(state.game);
  elements["open-rules-button"].hidden = !inGame;
  elements["open-rules-button"].disabled = !gameReady;
  elements["toggle-log-button"].hidden = !inGame;
  elements["toggle-log-button"].disabled = !gameReady;
  elements["home-button"].hidden = !inGame || state.online;
  elements["leave-room-button"].hidden = !inGame || !state.online;
  refreshIdentityChip();
}

function refreshIdentityChip() {
  // The identity chip is the caller's own avatar + name, shown in the app bar
  // whenever they belong to a room (lobby or table). Tapping it opens the
  // rename dialog, so a player can rename themselves at any time.
  const view = state.room;
  const online = Boolean(
    state.online && view && typeof view.your_avatar === "string",
  );
  const chip = elements["identity-chip"];
  chip.hidden = !online;
  if (!online) {
    return;
  }
  elements["identity-avatar"].textContent = view.your_avatar || "";
  elements["identity-name"].textContent =
    view.your_name || state.roomName || "You";
}

function openRenameDialog() {
  if (!state.online || !state.room) {
    return;
  }
  const view = state.room;
  elements["rename-avatar"].textContent = view.your_avatar || "";
  elements["rename-input"].value = view.your_name || state.roomName || "";
  elements["rename-hint"].textContent = view.your_avatar
    ? `Your avatar ${view.your_avatar} never changes, so friends can tell you apart even if two of you share a name.`
    : "Your name is shown to everyone in the room.";
  elements["rename-error"].hidden = true;
  const dialog = elements["rename-dialog"];
  if (!dialog.open) {
    dialog.showModal();
  }
  const input = elements["rename-input"];
  input.focus();
  input.select();
}

async function submitRename(event) {
  event.preventDefault();
  if (state.renameBusy || !state.online || !state.room) {
    return;
  }
  const name = elements["rename-input"].value.trim();
  if (!name) {
    elements["rename-error"].textContent = "Enter a name.";
    elements["rename-error"].hidden = false;
    return;
  }
  state.renameBusy = true;
  elements["rename-save-button"].disabled = true;
  elements["rename-error"].hidden = true;
  try {
    const view = await roomApi(
      `/api/rooms/${encodeURIComponent(state.room.code)}/name`,
      { method: "PATCH", body: JSON.stringify({ name }) },
    );
    state.roomName = view.your_name || name;
    storeRoom(state.room.code, state.roomToken, state.roomName);
    elements["rename-dialog"].close();
    await enqueueRoomView(view);
  } catch (error) {
    elements["rename-error"].textContent = roomErrorText(
      error,
      "Your name could not be changed.",
    );
    elements["rename-error"].hidden = false;
  } finally {
    state.renameBusy = false;
    elements["rename-save-button"].disabled = false;
  }
}

function showHome() {
  elements["home-screen"].hidden = false;
  elements["online-screen"].hidden = true;
  elements["lobby-screen"].hidden = true;
  elements["play-layout"].hidden = true;
  elements.app.dataset.view = "home";
  updateAppBar("home");
  elements["spectator-perspective-control"].hidden = true;
  setRoomCodeDisplay();
}

function showPlayLayout() {
  elements["home-screen"].hidden = true;
  elements["online-screen"].hidden = true;
  elements["lobby-screen"].hidden = true;
  elements["play-layout"].hidden = false;
  updateAppBar("game");
  setRoomCodeDisplay(state.online ? state.room?.code : null);
}

function showOnlineScreen(message = null) {
  elements["home-screen"].hidden = true;
  elements["online-screen"].hidden = false;
  elements["lobby-screen"].hidden = true;
  elements["play-layout"].hidden = true;
  elements.app.dataset.view = "online";
  updateAppBar("online");
  elements["spectator-perspective-control"].hidden = true;
  setRoomCodeDisplay();
  renderInviteLink();
  elements["online-error"].textContent = message || "";
  elements["online-error"].hidden = !message;
}

function showLobby() {
  elements["home-screen"].hidden = true;
  elements["online-screen"].hidden = true;
  elements["lobby-screen"].hidden = false;
  elements["play-layout"].hidden = true;
  elements.app.dataset.view = "lobby";
  updateAppBar("lobby");
  elements["spectator-perspective-control"].hidden = true;
  setRoomCodeDisplay(state.room?.code);
}

function returnToHome() {
  if (state.online || state.busy) {
    return;
  }
  state.animationToken += 1;
  state.transition = null;
  state.playback = false;
  state.colorChoiceOpen = false;
  state.drawnFocusOpen = false;
  state.wildTrigger = null;
  state.turnPulseKey = null;
  elements["fx-layer"].replaceChildren();
  for (const id of [
    "setup-dialog",
    "color-dialog",
    "drawn-dialog",
    "winner-dialog",
    "rules-dialog",
    "points-dialog",
    "settings-dialog",
  ]) {
    if (elements[id].open) {
      elements[id].close();
    }
  }
  clearRoomFromLocation();
  showHome();
  elements["home-new-game-button"].focus();
}

async function goToMainMenu(event) {
  event.preventDefault();
  if (state.busy) {
    return;
  }
  if (state.online) {
    await leaveOnlineRoom({ returnHome: true });
    return;
  }
  returnToHome();
}

function roomCodeFromLocation() {
  try {
    const code = new URLSearchParams(window.location.search).get("room");
    return (code || "")
      .toUpperCase()
      .replace(/[^A-Z]/g, "")
      .slice(0, ROOM_CODE_LENGTH);
  } catch (_error) {
    return "";
  }
}

function roomFingerprint(view) {
  return JSON.stringify({
    code: view.code,
    revision: view.revision,
    phase: view.phase,
    your_seat: view.your_seat,
    your_role: view.your_role,
    your_name: view.your_name,
    your_avatar: view.your_avatar,
    you_are_host: view.you_are_host,
    host_seat: view.host_seat,
    perspective_seat: view.perspective_seat,
    host_status: view.host_status,
    players: view.players,
    spectators: view.spectators,
    shuffle_seats: view.shuffle_seats,
    match: view.match,
    rules: view.rules,
    hand: view.hand,
    drawn_card: view.drawn_card,
    top_card: view.top_card,
    active_color: view.active_color,
    direction: view.direction,
    pending_draw: view.pending_draw,
    current_player: view.current_player,
    legal_actions: view.legal_actions,
    winner: view.winner,
    recent_events: view.recent_events,
  });
}

function normalizeRoomView(view) {
  const yourSeat = Number.isInteger(view.your_seat) ? view.your_seat : null;
  let status = "playing";
  if (view.phase === "finished") {
    status = view.winner === yourSeat ? "won" : "lost";
  } else if (view.phase !== "playing") {
    status = "lobby";
  }
  return {
    ...view,
    game_id: `room:${view.code}`,
    status,
    human_seat: yourSeat === null ? -1 : yourSeat,
    spectator: view.your_role === "spectator",
  };
}

function setRoomCodeDisplay(code = null) {
  const normalized = typeof code === "string" ? code.toUpperCase() : "";
  elements["room-code-chip"].hidden = !normalized;
  elements["room-code-value"].textContent = normalized || "------";
}

function isRoomHost(view = state.room) {
  // The host keeps their powers even while spectating (host_seat is then
  // null), so authority rides on the server's you_are_host flag, not on
  // whether the caller currently holds the host's seat.
  return Boolean(view && view.you_are_host);
}

function roomHostName(view = state.room) {
  if (!view) {
    return "the host";
  }
  if (Number.isInteger(view.host_seat)) {
    return view.players?.[view.host_seat]?.name || "the host";
  }
  // The host is spectating: find them in the watch list.
  const hostSpectator = (view.spectators || []).find((entry) => entry.is_host);
  return hostSpectator?.name || "the host";
}

function roomErrorText(error, fallback) {
  return error instanceof ApiError && error.message ? error.message : fallback;
}

function closeRoomSocket(intentional = true) {
  state.roomSocketIntentionalClose = intentional;
  if (state.roomSocketTimer !== null) {
    window.clearTimeout(state.roomSocketTimer);
    state.roomSocketTimer = null;
  }
  const socket = state.roomSocket;
  state.roomSocket = null;
  if (socket) {
    socket.onclose = null;
    socket.close();
  }
}

function clearRoomState() {
  closeRoomSocket(true);
  state.animationToken += 1;
  state.roomEpoch += 1;
  state.online = false;
  state.room = null;
  state.hostDeadlineAt = null;
  state.turnPulseKey = null;
  renderHostStatus();
  state.roomToken = null;
  state.roomName = null;
  state.roomLastFingerprint = null;
  state.roomTransitionHints.clear();
  state.roomViewQueue = Promise.resolve();
  state.roomSetupBusy = false;
  storeRoom(null, null, null);
  state.game = null;
  state.authoritativeGame = null;
  state.playback = false;
  state.playbackHandEntries = null;
  state.playbackFutureHandIds = new Set();
  state.playbackHiddenHandIds = new Set();
  state.playbackRemovedHandIds = new Set();
  state.handOrder = [];
  state.nextHandId = 0;
  state.pendingPlayedHandId = null;
  state.playbackOutgoingHandId = null;
  state.winnerKey = null;
  state.eventLog = [];
  state.logIdentity = null;
  state.logStamp = null;
  state.logDom = { identity: null, count: 0, hasStart: false };
  if (elements["drawn-dialog"].open) {
    elements["drawn-dialog"].close();
  }
  if (elements["winner-dialog"].open) {
    elements["winner-dialog"].close();
  }
  elements["fx-layer"].replaceChildren();
}

function handleMissingRoom(message = "That room is no longer available.") {
  clearRoomState();
  showOnlineScreen(message);
}

function scheduleRoomReconnect(epoch) {
  if (!state.online || epoch !== state.roomEpoch || state.roomSocketIntentionalClose) {
    return;
  }
  if (state.roomSocketTimer !== null) {
    return;
  }
  const attempt = state.roomReconnectAttempt;
  const delay = Math.min(
    MAX_ROOM_RECONNECT_DELAY_MS,
    500 * 2 ** Math.min(attempt, 4),
  );
  state.roomReconnectAttempt += 1;
  setConnection("connecting", `Reconnecting in ${Math.ceil(delay / 1000)}s`);
  state.roomSocketTimer = window.setTimeout(() => {
    state.roomSocketTimer = null;
    connectRoomSocket(epoch);
  }, delay);
}

function resyncRoom(epoch = state.roomEpoch) {
  if (!state.online || epoch !== state.roomEpoch || !state.room) {
    return;
  }
  roomApi(`/api/rooms/${encodeURIComponent(state.room.code)}`)
    .then((view) => enqueueRoomView(view))
    .catch((error) => {
      if (error instanceof ApiError && [403, 404].includes(error.status)) {
        handleMissingRoom("Your room session has expired or was closed.");
      }
    });
}

function connectRoomSocket(epoch = state.roomEpoch) {
  if (
    !state.online ||
    epoch !== state.roomEpoch ||
    !state.room ||
    state.roomSocket ||
    state.roomSocketTimer !== null
  ) {
    return;
  }
  if (typeof WebSocket !== "function") {
    setConnection("offline", "Live updates unavailable");
    return;
  }
  state.roomSocketIntentionalClose = false;
  const scheme = window.location.protocol === "https:" ? "wss:" : "ws:";
  const socket = new WebSocket(
    `${scheme}//${window.location.host}/api/rooms/${encodeURIComponent(state.room.code)}/ws`,
  );
  state.roomSocket = socket;
  socket.addEventListener("open", () => {
    if (epoch !== state.roomEpoch || socket !== state.roomSocket) {
      return;
    }
    const wasReconnect = state.roomReconnectAttempt > 0;
    state.roomReconnectAttempt = 0;
    socket.send(JSON.stringify({ type: "auth", token: state.roomToken }));
    setConnection("connecting", "Authenticating room");
    if (wasReconnect) {
      resyncRoom(epoch);
    }
  });
  socket.addEventListener("message", (event) => {
    if (epoch !== state.roomEpoch || socket !== state.roomSocket) {
      return;
    }
    let message;
    try {
      message = JSON.parse(event.data);
    } catch (_error) {
      return;
    }
    if (message.type === "auth_ok" || message.type === "view") {
      if (message.view) {
        enqueueRoomView(message.view);
      }
      setConnection("online", "Room connected");
      return;
    }
    if (message.type === "auth_error") {
      handleMissingRoom(message.detail || "Room authentication failed.");
      return;
    }
    if (message.type === "removed") {
      handleMissingRoom("You were removed from the room.");
    }
    if (message.type === "room_closed") {
      handleMissingRoom(roomClosedMessage(message.reason));
    }
  });
  socket.addEventListener("error", () => {
    if (epoch === state.roomEpoch) {
      setConnection("offline", "Room connection lost");
    }
  });
  socket.addEventListener("close", () => {
    if (socket !== state.roomSocket) {
      return;
    }
    state.roomSocket = null;
    if (state.online && !state.roomSocketIntentionalClose) {
      scheduleRoomReconnect(epoch);
    }
  });
}

function beginRoomSession(response, name) {
  closeRoomSocket(true);
  state.online = true;
  state.roomToken = response.player_token;
  state.roomName = name || "";
  state.roomEpoch += 1;
  state.room = response;
  state.game = null;
  state.authoritativeGame = null;
  state.playback = false;
  state.playbackHandEntries = null;
  state.playbackFutureHandIds = new Set();
  state.playbackHiddenHandIds = new Set();
  state.playbackRemovedHandIds = new Set();
  state.playbackOutgoingHandId = null;
  state.roomLastFingerprint = null;
  state.roomTransitionHints.clear();
  state.roomViewQueue = Promise.resolve();
  state.roomReconnectAttempt = 0;
  storeRoom(response.code, response.player_token, state.roomName);
  enqueueRoomView(response);
  connectRoomSocket(state.roomEpoch);
}

function enqueueRoomView(view, transitionHint = null) {
  if (
    !view ||
    !state.online ||
    (state.room && view.code !== state.room.code)
  ) {
    return state.roomViewQueue;
  }
  if (transitionHint) {
    state.roomTransitionHints.set(view.revision, transitionHint);
  }
  const epoch = state.roomEpoch;
  state.roomViewQueue = state.roomViewQueue
    .catch(() => undefined)
    .then(async () => {
      if (!state.online || epoch !== state.roomEpoch) {
        return;
      }
      const fingerprint = roomFingerprint(view);
      if (fingerprint === state.roomLastFingerprint) {
        if (view.recent_events && view.recent_events.length > 0) {
          state.roomTransitionHints.delete(view.revision);
        }
        return;
      }
      if (state.room && view.code !== state.room.code) {
        return;
      }
      if (state.room && Number(view.revision) < Number(state.room.revision)) {
        return;
      }
      const previous = state.authoritativeGame || state.game;
      state.room = view;
      state.roomLastFingerprint = fingerprint;
      refreshIdentityChip();
      state.hostDeadlineAt =
        view.host_status &&
        Number.isFinite(view.host_status.seconds_until_close)
          ? Date.now() + view.host_status.seconds_until_close * 1000
          : null;
      const game = normalizeRoomView(view);
      const hasRecentEvents =
        Array.isArray(view.recent_events) && view.recent_events.length > 0;
      const hint = hasRecentEvents
        ? state.roomTransitionHints.get(view.revision) || null
        : null;
      if (hasRecentEvents) {
        state.roomTransitionHints.delete(view.revision);
      }
      if (view.phase === "lobby") {
        state.game = null;
        state.authoritativeGame = null;
        state.playback = false;
        state.playbackHandEntries = null;
        state.playbackFutureHandIds = new Set();
        state.playbackHiddenHandIds = new Set();
        state.playbackRemovedHandIds = new Set();
        state.playbackOutgoingHandId = null;
        if (elements["winner-dialog"].open) {
          elements["winner-dialog"].close();
        }
        showLobby();
        renderRoomLobby(view);
        renderHostStatus();
        return;
      }
      let transition =
        hint && hintMatchesEvents(hint, view.recent_events || [])
          ? hint
          : null;
      if (!transition && view.recent_events && view.recent_events.length > 0) {
        transition = previous && previous.status === "playing"
          ? {
              action: null,
              previousGame: previous,
              previousHand: previous.hand,
              keptCard: null,
              sourcePoint: null,
            }
          : openingTransition(game);
      }
      state.game = game;
      await renderGame(game, transition);
      renderHostStatus();
    });
  return state.roomViewQueue;
}

function hintMatchesEvents(hint, events) {
  // A revision race can land another player's transition at the revision we
  // predicted for our own action; a mismatched hint would replay their moves
  // with our flight metadata. Play and draw hints must open with our event.
  if (!hint) {
    return false;
  }
  if (!hint.action) {
    return true;
  }
  const seat = hint.previousGame ? hint.previousGame.human_seat : null;
  const first = events[0];
  if (hint.action.kind === "play") {
    return Boolean(first && first.kind === "card_played" && first.player === seat);
  }
  if (hint.action.kind === "draw") {
    return Boolean(first && first.kind === "cards_drawn" && first.player === seat);
  }
  return true;
}

function syncEventLog(game) {
  // Broadcast views carry only the transition's recent_events; the full
  // history arrives on reads and direct action responses. The client mirror
  // is what the log renders from, appended in place so a long round does not
  // rebuild hundreds of entries on every push.
  const identity = `${game.game_id}#${game.round ?? 0}`;
  const stamp = `${identity}@${game.revision}`;
  if (Array.isArray(game.events)) {
    state.eventLog = game.events.slice();
  } else if (identity !== state.logIdentity) {
    state.eventLog = Array.isArray(game.recent_events)
      ? game.recent_events.slice()
      : [];
  } else if (
    stamp !== state.logStamp &&
    Array.isArray(game.recent_events) &&
    game.recent_events.length > 0
  ) {
    state.eventLog.push(...game.recent_events);
  }
  state.logIdentity = identity;
  state.logStamp = stamp;
}

function isActionLocked() {
  return (
    state.busy ||
    state.playback ||
    state.colorChoiceOpen ||
    state.drawnFocusOpen
  );
}

function setBusy(busy, { rerenderHand = true } = {}) {
  state.busy = busy;
  elements["game-table"].setAttribute("aria-busy", String(busy));
  elements["start-game-button"].disabled = busy;
  if (state.game && rerenderHand) {
    renderHand();
  }
  renderControls();
}

function showBoardMessage(title, detail, { loading = false, actions = false } = {}) {
  showPlayLayout();
  elements["board-message-title"].textContent = title;
  elements["board-message-detail"].textContent = detail;
  elements["board-spinner"].hidden = !loading;
  elements["board-message-actions"].hidden = !actions;
  elements["board-message"].hidden = false;
  elements["table-content"].hidden = true;
  elements["game-table"].setAttribute("aria-busy", String(loading));
}

function showToast(message) {
  const toast = document.createElement("div");
  toast.className = "toast";
  toast.textContent = message;
  elements["toast-region"].append(toast);
  window.setTimeout(() => toast.remove(), 5000);
}

function botLabel(botName) {
  return BOT_LABELS[botName] || botName;
}

function cardKey(card) {
  return `${card.type}|${card.color || ""}|${card.number ?? ""}`;
}

function isWildCard(card) {
  return Boolean(card) && (card.type === "wild" || card.type === "wild_draw_four");
}

function declaredWildColor(view) {
  if (!view || !view.top_card || !view.active_color) {
    return null;
  }
  return isWildCard(view.top_card) ? view.active_color : null;
}

function cardLabel(card) {
  if (card.type === "number") {
    return `${COLOR_NAMES[card.color]} ${card.number}`;
  }
  if (card.type === "wild" || card.type === "wild_draw_four") {
    return TYPE_NAMES[card.type];
  }
  return `${COLOR_NAMES[card.color]} ${TYPE_NAMES[card.type]}`;
}

function cardSymbol(card) {
  if (card.type === "number") {
    return String(card.number);
  }
  if (card.type === "skip") {
    return "⊘";
  }
  if (card.type === "reverse") {
    return "↻";
  }
  if (card.type === "draw_two") {
    return "+2";
  }
  return card.type === "wild_draw_four" ? "+4" : "◆";
}

// ---------------------------------------------------------------------
// Custom deck distribution. Weight keys mirror the server's
// card_weight_key vocabulary: "R0".."B9" for numbers, "R-skip" /
// "R-reverse" / "R-draw_two" for colored actions, and "wild" /
// "wild_draw_four". Defaults are the standard per-deck copy counts.

const WEIGHT_COLORS = ["R", "Y", "G", "B"];
const WEIGHT_ROWS = [
  ...Array.from({ length: 10 }, (_, number) => ({
    label: String(number),
    keys: WEIGHT_COLORS.map((color) => `${color}${number}`),
    defaultWeight: number === 0 ? 1 : 2,
  })),
  {
    label: "Skip",
    keys: WEIGHT_COLORS.map((color) => `${color}-skip`),
    defaultWeight: 2,
  },
  {
    label: "Reverse",
    keys: WEIGHT_COLORS.map((color) => `${color}-reverse`),
    defaultWeight: 2,
  },
  {
    label: "Draw Two",
    keys: WEIGHT_COLORS.map((color) => `${color}-draw_two`),
    defaultWeight: 2,
  },
  { label: "Wild", keys: ["wild"], defaultWeight: 4 },
  { label: "Wild Draw Four", keys: ["wild_draw_four"], defaultWeight: 4 },
];

function defaultCardWeights() {
  const weights = {};
  for (const row of WEIGHT_ROWS) {
    for (const key of row.keys) {
      weights[key] = row.defaultWeight;
    }
  }
  return weights;
}

function weightKeyLabel(key) {
  if (key === "wild") {
    return "Wild";
  }
  if (key === "wild_draw_four") {
    return "Wild Draw Four";
  }
  const colorName = COLOR_NAMES[key[0]] || key[0];
  const rest = key.slice(1);
  if (rest.startsWith("-")) {
    return `${colorName} ${TYPE_NAMES[rest.slice(1)] || rest.slice(1)}`;
  }
  return `${colorName} ${rest}`;
}

function buildDeckEditor(grid) {
  grid.replaceChildren();
  const header = document.createElement("div");
  header.className = "deck-editor__row deck-editor__row--header";
  for (const text of ["Card", "Red", "Yellow", "Green", "Blue"]) {
    const cell = document.createElement("span");
    cell.textContent = text;
    header.append(cell);
  }
  grid.append(header);
  for (const row of WEIGHT_ROWS) {
    const line = document.createElement("div");
    line.className = "deck-editor__row";
    if (row.keys.length === 1) {
      line.classList.add("deck-editor__row--wild");
    }
    const label = document.createElement("span");
    label.className = "deck-editor__label";
    label.textContent = row.label;
    line.append(label);
    for (const key of row.keys) {
      const input = document.createElement("input");
      input.type = "number";
      input.min = "0";
      input.step = "any";
      input.inputMode = "decimal";
      input.dataset.weightKey = key;
      input.value = String(row.defaultWeight);
      input.setAttribute("aria-label", `${weightKeyLabel(key)} weight`);
      line.append(input);
    }
    grid.append(line);
  }
}

function setDeckEditorWeights(grid, weights) {
  const source = weights || defaultCardWeights();
  grid.querySelectorAll("input[data-weight-key]").forEach((input) => {
    const value = source[input.dataset.weightKey];
    input.value = value === undefined ? "0" : String(value);
  });
}

function readDeckEditorWeights(grid, { finiteDeck }) {
  // Returns { weights, error }: weights is null when the grid still holds
  // the standard distribution (the payload then omits the field) or when
  // there is an error to show the player.
  const defaults = defaultCardWeights();
  const weights = {};
  let custom = false;
  let total = 0;
  let nonWildTotal = 0;
  for (const input of grid.querySelectorAll("input[data-weight-key]")) {
    const key = input.dataset.weightKey;
    const raw = input.value.trim();
    const value = raw === "" ? 0 : Number(raw);
    if (!Number.isFinite(value) || value < 0) {
      return {
        weights: null,
        error: `${weightKeyLabel(key)} needs a weight of 0 or more.`,
      };
    }
    if (finiteDeck && !Number.isInteger(value)) {
      return {
        weights: null,
        error:
          "Finite decks need whole-number card counts; " +
          `${weightKeyLabel(key)} is ${value}.`,
      };
    }
    weights[key] = value;
    total += value;
    if (key !== "wild" && key !== "wild_draw_four") {
      nonWildTotal += value;
    }
    if (value !== defaults[key]) {
      custom = true;
    }
  }
  if (!custom) {
    return { weights: null, error: null };
  }
  if (total <= 0) {
    return {
      weights: null,
      error: "Give at least one card a weight above zero.",
    };
  }
  if (nonWildTotal <= 0) {
    return {
      weights: null,
      error:
        "At least one non-wild card needs a weight above zero — the " +
        "opening flip must find a colored card.",
    };
  }
  return { weights, error: null };
}

function updateDeckEditorHint(hint, finiteDeck) {
  hint.textContent = finiteDeck
    ? "Each deck holds this many copies of each card (whole numbers). " +
      "The standard 108-card deck is prefilled."
    : "Infinite supply: each draw picks a card with chance weight ÷ total " +
      "weight. Any non-negative numbers work.";
}

function readWholeNumber(input, min, max, label) {
  const value = Number(input.value);
  if (!Number.isInteger(value) || value < min || value > max) {
    throw new Error(`${label} must be a whole number from ${min} to ${max}.`);
  }
  return value;
}

// ---------------------------------------------------------------------
// Dialog pages: video-game style paged panels with back/next controls.

function createPager(prefix, dialog, names) {
  const pages = Array.from(dialog.querySelectorAll(".modal-page"));
  const label = elements[`${prefix}-page-label`];
  const previousButton = elements[`${prefix}-prev-button`];
  const nextButton = elements[`${prefix}-next-button`];
  let current = 0;
  const show = (index) => {
    current = Math.max(0, Math.min(pages.length - 1, index));
    pages.forEach((page, pageIndex) => {
      page.hidden = pageIndex !== current;
    });
    label.textContent = `${names[current]} · ${current + 1} of ${pages.length}`;
    previousButton.disabled = current === 0;
    nextButton.disabled = current === pages.length - 1;
  };
  previousButton.addEventListener("click", () => show(current - 1));
  nextButton.addEventListener("click", () => show(current + 1));
  show(0);
  return { show };
}

let setupPager = null;
let settingsPager = null;

function createWildGrid() {
  const grid = document.createElement("span");
  grid.className = "wild-grid";
  grid.setAttribute("aria-hidden", "true");
  for (let index = 0; index < 4; index += 1) {
    grid.append(document.createElement("span"));
  }
  return grid;
}

function createActionIcon(card) {
  if (card.type === "number") {
    const symbol = document.createElement("span");
    symbol.className = "card__symbol";
    symbol.textContent = cardSymbol(card);
    return symbol;
  }

  const icon = document.createElement("span");
  icon.className = "card-icon";
  if (card.type === "skip") {
    icon.classList.add("card-icon--skip");
    return icon;
  }
  if (card.type === "reverse") {
    icon.classList.add("card-icon--reverse");
    return icon;
  }
  if (card.type === "draw_two") {
    icon.classList.add("card-icon--draw");
    for (let index = 0; index < 2; index += 1) {
      const miniCard = document.createElement("span");
      miniCard.className = "card-icon__mini-card";
      icon.append(miniCard);
    }
    const count = document.createElement("span");
    count.className = "card-icon__count";
    count.textContent = "+2";
    icon.append(count);
    return icon;
  }

  icon.classList.add("card-icon--wild");
  icon.append(createWildGrid());
  if (card.type === "wild_draw_four") {
    const count = document.createElement("span");
    count.className = "card-icon__count";
    count.textContent = "+4";
    icon.append(count);
  }
  return icon;
}

function createCard(
  card,
  { actions = [], interactive = false, handId = null } = {},
) {
  const element = document.createElement(interactive ? "button" : "div");
  element.className = `card ${card.color ? `card--${card.color}` : "card--wild"}`;
  element.dataset.legal = String(actions.length > 0);
  element.setAttribute("aria-label", cardLabel(card));
  if (interactive) {
    element.type = "button";
    element.disabled = actions.length === 0 || isActionLocked();
    if (actions.length > 0) {
      element.setAttribute("aria-label", `Play ${cardLabel(card)}`);
      element.addEventListener("click", () => {
        if (state.suppressCardClick) {
          state.suppressCardClick = false;
          return;
        }
        chooseCardAction(actions, element, handId);
      });
    }
  } else {
    element.setAttribute("role", "img");
  }

  const topCorner = document.createElement("span");
  topCorner.className = "card__corner";
  topCorner.textContent = cardSymbol(card);
  topCorner.setAttribute("aria-hidden", "true");

  const bottomCorner = topCorner.cloneNode(true);
  bottomCorner.classList.add("card__corner--bottom");

  const center = document.createElement("span");
  center.className = "card__center";
  center.setAttribute("aria-hidden", "true");
  center.append(createActionIcon(card));

  element.append(topCorner, center, bottomCorner);
  return element;
}

function createColorOption(action, onChoose) {
  const button = document.createElement("button");
  button.className = "color-option";
  button.type = "button";
  button.dataset.color = action.declared_color;
  button.setAttribute("aria-label", `Choose ${COLOR_NAMES[action.declared_color]}`);

  const swatch = document.createElement("span");
  swatch.className = "color-option__swatch";
  swatch.setAttribute("aria-hidden", "true");
  const label = document.createElement("span");
  label.textContent = COLOR_NAMES[action.declared_color];
  button.append(swatch, label);
  button.addEventListener("click", onChoose);
  return button;
}

function chooseCardAction(actions, trigger, handId = null) {
  if (isActionLocked()) {
    return;
  }
  if (actions.length === 1 && !actions[0].declared_color) {
    submitAction(actions[0].id, { playedHandId: handId });
    return;
  }

  state.wildTrigger = trigger;
  state.colorChoiceOpen = true;
  elements.app.dataset.colorChoice = "true";
  renderColorChoiceContext();
  elements["color-options"].replaceChildren();
  for (const action of actions) {
    if (!action.declared_color) {
      continue;
    }
    elements["color-options"].append(
      createColorOption(action, () => {
        elements["color-dialog"].close();
        submitAction(action.id, { playedHandId: handId });
      }),
    );
  }
  if (!elements["color-dialog"].open) {
    elements["color-dialog"].show();
  }
  renderHand();
  renderControls();
}

function playerName(seat) {
  if (!state.game || !state.game.players[seat]) {
    return `Player ${seat + 1}`;
  }
  return state.game.players[seat].name;
}

function avatarBadge(entry, extraClass = "") {
  // Online room members carry an emoji avatar for at-a-glance identification
  // (two players may share a name). Local games have none, so the badge is
  // simply omitted there.
  if (!entry || typeof entry.avatar !== "string" || !entry.avatar) {
    return null;
  }
  const span = document.createElement("span");
  span.className = extraClass ? `avatar-badge ${extraClass}` : "avatar-badge";
  span.textContent = entry.avatar;
  span.setAttribute("aria-hidden", "true");
  return span;
}

function avatarPrefix(entry) {
  // Plain-text avatar prefix for labels built as strings (dropdown options,
  // dialog titles). Empty string when the entry has no avatar.
  return entry && typeof entry.avatar === "string" && entry.avatar
    ? `${entry.avatar} `
    : "";
}

function crownVerb(name) {
  // "You" (the local player's default label) needs the second-person verb;
  // every other subject — a bot or a player's chosen name — is third person.
  return name === "You" ? "take" : "takes";
}

function roomRulesEntries(rules) {
  return [
    ["Card supply", RULE_LABELS.deck_rule[rules.deck_rule]],
    ["Physical decks", String(rules.num_decks)],
    ["Draw stacking", RULE_LABELS.stacking_rule[rules.stacking_rule]],
    ["Wild Draw Four", RULE_LABELS.wd4_rule[rules.wd4_rule]],
    ["Drawing", RULE_LABELS.draw_rule[rules.draw_rule]],
    ["Starting hand", String(rules.hand_size ?? 7)],
    ["Deck distribution", rules.card_weights ? "Custom" : "Standard"],
  ];
}

function renderRoomRules(rules) {
  const entries = roomRulesEntries(rules);
  elements["lobby-rules-summary"].replaceChildren();
  for (const [term, description] of entries) {
    const dt = document.createElement("dt");
    dt.textContent = term;
    const dd = document.createElement("dd");
    dd.textContent = description || "Custom";
    elements["lobby-rules-summary"].append(dt, dd);
  }
}

function updateLobbyDeckFields() {
  const finite = elements["lobby-deck-input"].value === "finite";
  elements["lobby-decks-field"].hidden = !finite;
  updateDeckEditorHint(elements["lobby-deck-editor-hint"], finite);
}

function lobbyLayoutFromView(view = state.room) {
  return (view?.players || []).map((player) =>
    player.kind === "bot"
      ? {
          kind: "bot",
          bot: player.bot_name,
          name: player.name,
          avatar: player.avatar || null,
        }
      : { kind: "human", seat: player.seat },
  );
}

function lobbyLayoutFromDom() {
  return Array.from(elements["lobby-players"].children).map((row) => {
    if (row.dataset.kind === "bot") {
      const name = row.querySelector(".lobby-player__name-input")?.value.trim() || null;
      return {
        kind: "bot",
        bot: row.querySelector(".lobby-player__bot-input")?.value || "greedy",
        name,
        avatar: row.dataset.avatar || null,
      };
    }
    return { kind: "human", seat: Number(row.dataset.sourceSeat) };
  });
}

function selectedLobbyRadio(name) {
  return document.querySelector(`input[name="${name}"]:checked`)?.value;
}

function lobbySetupPayload(layout = lobbyLayoutFromDom()) {
  // Throws Error with a player-readable message on invalid inputs; the
  // caller shows it in the lobby error slot instead of calling the server.
  const matchMode = selectedLobbyRadio("lobby-mode") || "casual";
  const payload = {
    revision: state.room.revision,
    seats: layout,
    match_mode: matchMode,
    crown_rule: elements["lobby-crown-input"].value,
    shuffle_seats: elements["lobby-seat-order-input"].value === "random",
    deck: elements["lobby-deck-input"].value,
    decks: Number(elements["lobby-decks-input"].value),
    stacking: elements["lobby-stacking-input"].value,
    wd4: elements["lobby-wd4-input"].value,
    draw_rule: elements["lobby-draw-input"].value,
    hand_size: readWholeNumber(
      elements["lobby-hand-size-input"],
      1,
      50,
      "Starting hand",
    ),
  };
  const { weights, error } = readDeckEditorWeights(
    elements["lobby-deck-editor-grid"],
    { finiteDeck: payload.deck === "finite" },
  );
  if (error) {
    throw new Error(error);
  }
  if (weights) {
    payload.card_weights = weights;
  }
  if (matchMode === "points") {
    payload.point_limit = elements["lobby-endless-input"].checked
      ? 0
      : readWholeNumber(
          elements["lobby-point-limit-input"],
          1,
          1_000_000,
          "Point limit",
        );
  }
  return payload;
}

function setLobbyControlsDisabled(disabled) {
  const selectors = [
    "#lobby-players input",
    "#lobby-players select",
    "#lobby-players button",
    "#lobby-add-bot-button",
    "#lobby-mode-control input",
    "#lobby-crown-input",
    "#lobby-point-limit-input",
    "#lobby-endless-input",
    "#lobby-seat-order-input",
    "#lobby-advanced input",
    "#lobby-advanced select",
    "#lobby-advanced button",
  ];
  document
    .querySelectorAll(selectors.join(","))
    .forEach((control) => {
      control.disabled = disabled;
    });
}

async function configureRoomFromLobby(layout = null) {
  if (!state.online || !state.room || !isRoomHost() || state.roomSetupBusy) {
    return;
  }
  let payload;
  try {
    payload = lobbySetupPayload(layout || lobbyLayoutFromDom());
  } catch (error) {
    // Client-side validation (hand size, point limit, card weights): show
    // the message and leave the lobby editable; nothing was sent.
    elements["lobby-error"].textContent = error.message;
    elements["lobby-error"].hidden = false;
    return;
  }
  state.roomSetupBusy = true;
  setLobbyControlsDisabled(true);
  try {
    const view = await roomApi(
      `/api/rooms/${encodeURIComponent(state.room.code)}/setup`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      },
    );
    await enqueueRoomView(view);
  } catch (error) {
    if (error instanceof ApiError && error.status === 409) {
      showToast("The lobby changed. Refreshing the player list.");
      resyncRoom();
    } else if (error instanceof ApiError && [403, 404].includes(error.status)) {
      handleMissingRoom("You no longer have access to this room.");
    } else {
      elements["lobby-error"].textContent = roomErrorText(
        error,
        "The lobby setup could not be saved.",
      );
      elements["lobby-error"].hidden = false;
    }
  } finally {
    state.roomSetupBusy = false;
    if (state.room && state.room.phase === "lobby") {
      renderRoomLobby(state.room);
    }
  }
}

async function kickRoomSeat(seat) {
  if (!state.room || !isRoomHost() || state.roomSetupBusy) {
    return;
  }
  state.roomSetupBusy = true;
  try {
    const view = await roomApi(
      `/api/rooms/${encodeURIComponent(state.room.code)}/players/${seat}?revision=${state.room.revision}`,
      { method: "DELETE" },
    );
    await enqueueRoomView(view);
  } catch (error) {
    if (error instanceof ApiError && error.status === 409) {
      resyncRoom();
    } else {
      elements["lobby-error"].textContent = roomErrorText(
        error,
        "That player could not be removed.",
      );
      elements["lobby-error"].hidden = false;
    }
  } finally {
    state.roomSetupBusy = false;
    if (state.room && state.room.phase === "lobby") {
      renderRoomLobby(state.room);
    }
  }
}

async function changeRoomRole(role) {
  if (!state.room || state.roomSetupBusy) {
    return;
  }
  state.roomSetupBusy = true;
  try {
    const view = await roomApi(
      `/api/rooms/${encodeURIComponent(state.room.code)}/role`,
      { method: "PATCH", body: JSON.stringify({ role }) },
    );
    await enqueueRoomView(view);
  } catch (error) {
    const message = roomErrorText(error, "Your room role could not be changed.");
    if (state.room?.phase === "lobby") {
      elements["lobby-error"].textContent = message;
      elements["lobby-error"].hidden = false;
    } else {
      showToast(message);
    }
  } finally {
    state.roomSetupBusy = false;
    // Re-render so busy-gated controls (Start, Add a bot) reflect the
    // cleared state; the identical role-change broadcast is deduped and
    // would not otherwise trigger a fresh render.
    if (state.room && state.room.phase === "lobby") {
      renderRoomLobby(state.room);
    }
  }
}

function lobbyPlayerRow(player, index, view, host) {
  const row = document.createElement("li");
  row.className = "lobby-player";
  row.dataset.seat = String(player.seat);
  row.dataset.sourceSeat = String(player.seat);
  row.dataset.kind = player.kind;
  row.dataset.avatar = typeof player.avatar === "string" ? player.avatar : "";

  const status = document.createElement("span");
  status.className = "lobby-player__status";
  status.dataset.connected = String(player.connected !== false);
  status.setAttribute("aria-label", player.connected === false ? "Disconnected" : "Connected");

  const details = document.createElement("div");
  details.className = "lobby-player__details";
  const nameLine = document.createElement("div");
  nameLine.className = "lobby-player__name-line";
  const avatar = avatarBadge(player);
  if (avatar) {
    nameLine.append(avatar);
  }
  const name = document.createElement("strong");
  name.className = "lobby-player__display-name";
  name.textContent = player.name;
  nameLine.append(name);
  if (player.is_host) {
    const badge = document.createElement("span");
    badge.className = "lobby-badge lobby-badge--host";
    badge.textContent = "Host";
    nameLine.append(badge);
  }
  if (player.is_king) {
    const badge = document.createElement("span");
    badge.className = "lobby-badge lobby-badge--king";
    badge.textContent = "♛ King";
    nameLine.append(badge);
  }
  details.append(nameLine);
  const meta = document.createElement("span");
  meta.className = "lobby-player__meta";
  if (player.kind === "bot") {
    meta.textContent = `${botLabel(player.bot_name)} bot`;
  } else if (player.connected === false) {
    meta.textContent = "Disconnected — seat retained";
  } else {
    meta.textContent = "Player";
  }
  if (player.score !== null && player.score !== undefined) {
    meta.textContent += ` · ${player.score} point${player.score === 1 ? "" : "s"}`;
  }
  details.append(meta);

  const controls = document.createElement("div");
  controls.className = "lobby-player__controls";
  if (host && view.phase === "lobby") {
    const up = document.createElement("button");
    up.type = "button";
    up.className = "icon-button lobby-player__move";
    up.textContent = "↑";
    up.disabled = index === 0;
    up.setAttribute("aria-label", `Move ${player.name} up`);
    up.addEventListener("click", () => {
      const layout = lobbyLayoutFromDom();
      [layout[index - 1], layout[index]] = [layout[index], layout[index - 1]];
      configureRoomFromLobby(layout);
    });
    const down = document.createElement("button");
    down.type = "button";
    down.className = "icon-button lobby-player__move";
    down.textContent = "↓";
    down.disabled = index === (view.players || []).length - 1;
    down.setAttribute("aria-label", `Move ${player.name} down`);
    down.addEventListener("click", () => {
      const layout = lobbyLayoutFromDom();
      [layout[index], layout[index + 1]] = [layout[index + 1], layout[index]];
      configureRoomFromLobby(layout);
    });
    controls.append(up, down);
  }
  if (player.kind === "bot" && host && view.phase === "lobby") {
    const nameInput = document.createElement("input");
    nameInput.className = "lobby-player__name-input";
    nameInput.type = "text";
    nameInput.maxLength = 24;
    nameInput.value = player.name;
    nameInput.setAttribute("aria-label", `Bot ${player.name} name`);
    const botInput = document.createElement("select");
    botInput.className = "lobby-player__bot-input";
    for (const botName of state.meta?.bots || []) {
      const option = document.createElement("option");
      option.value = botName;
      option.textContent = botLabel(botName);
      botInput.append(option);
    }
    botInput.value = player.bot_name;
    nameInput.addEventListener("change", () => configureRoomFromLobby());
    botInput.addEventListener("change", () => configureRoomFromLobby());
    controls.append(nameInput, botInput);
  }
  const ownPlayer = view.your_role === "player" && player.seat === view.your_seat;
  if (ownPlayer && view.phase === "lobby") {
    // The host can sit out too — they keep every host power while watching.
    const watch = document.createElement("button");
    watch.type = "button";
    watch.className = "text-button lobby-player__role-button";
    watch.textContent = "Watch instead";
    watch.addEventListener("click", () => changeRoomRole("spectator"));
    controls.append(watch);
  }
  if (host && !player.is_host && view.phase !== "playing") {
    const kick = document.createElement("button");
    kick.type = "button";
    kick.className = "text-button lobby-player__kick";
    kick.textContent = player.kind === "bot" ? "Remove" : "Kick";
    kick.addEventListener("click", () => kickRoomSeat(player.seat));
    controls.append(kick);
  }

  row.append(status, details, controls);
  return row;
}

function renderRoomLobby(view) {
  elements["lobby-code"].textContent = view.code;
  elements["lobby-error"].hidden = true;
  const host = isRoomHost(view);
  const players = view.players || [];
  elements["lobby-players"].replaceChildren();
  players.forEach((player, index) => {
    elements["lobby-players"].append(lobbyPlayerRow(player, index, view, host));
  });
  elements["lobby-add-bot-button"].hidden = !host || view.phase !== "lobby";
  elements["lobby-add-bot-button"].disabled =
    state.roomSetupBusy || players.length >= 10;

  const spectators = view.spectators || [];
  elements["lobby-spectators"].replaceChildren();
  elements["lobby-no-spectators"].hidden = spectators.length > 0;
  spectators.forEach((spectator, index) => {
    const row = document.createElement("li");
    row.className = "lobby-player lobby-player--spectator";
    const status = document.createElement("span");
    status.className = "lobby-player__status";
    status.dataset.connected = String(spectator.connected !== false);
    const details = document.createElement("div");
    details.className = "lobby-player__details";
    const nameLine = document.createElement("div");
    nameLine.className = "lobby-player__name-line";
    const avatar = avatarBadge(spectator);
    if (avatar) {
      nameLine.append(avatar);
    }
    const name = document.createElement("strong");
    name.className = "lobby-player__display-name";
    name.textContent = spectator.name;
    nameLine.append(name);
    if (spectator.is_host) {
      const badge = document.createElement("span");
      badge.className = "lobby-badge lobby-badge--host";
      badge.textContent = "Host";
      nameLine.append(badge);
    }
    const meta = document.createElement("span");
    meta.className = "lobby-player__meta";
    meta.textContent = spectator.connected === false ? "Disconnected" : "Spectating";
    details.append(nameLine, meta);
    const controls = document.createElement("div");
    controls.className = "lobby-player__controls";
    // Identify the caller's own row by the server flag, never by name —
    // duplicate spectator names are allowed now.
    if (
      spectator.is_you &&
      view.phase !== "playing" &&
      players.length < 10
    ) {
      const play = document.createElement("button");
      play.type = "button";
      play.className = "text-button lobby-player__role-button";
      play.textContent = "Take a seat";
      play.addEventListener("click", () => changeRoomRole("player"));
      controls.append(play);
    }
    row.append(status, details, controls);
    elements["lobby-spectators"].append(row);
  });

  const mode = view.match?.mode || "casual";
  const crownRule = view.match?.crown_rule || "rotation";
  const pointLimit = view.match?.point_limit ?? 0;
  document.querySelectorAll('input[name="lobby-mode"]').forEach((input) => {
    input.checked = input.value === mode;
    input.disabled = !host || state.roomSetupBusy;
  });
  elements["lobby-mode-hint"].textContent =
    mode === "points"
      ? "The official game: every round is scored, and the first player to reach the point limit wins the match."
      : mode === "koth"
        ? crownRule === "winner"
          ? "Winner takes the crown: no one starts as King, then each round's winner takes it. Points come only from winning as King."
          : "Rotation: a fixed order passes the crown after a loss; the King keeps it and scores when they win."
        : "Casual plays one round at a time. Official scores rounds to a point limit; King of the Hill tracks a crown.";
  elements["lobby-crown-input"].value = crownRule;
  elements["lobby-crown-field"].hidden = mode !== "koth";
  elements["lobby-crown-hint"].hidden = mode !== "koth";
  elements["lobby-crown-input"].disabled = !host || state.roomSetupBusy;
  elements["lobby-point-limit-field"].hidden = mode !== "points";
  elements["lobby-point-limit-hint"].hidden = mode !== "points";
  if (mode === "points") {
    const endless = !pointLimit;
    elements["lobby-endless-input"].checked = endless;
    if (!endless) {
      elements["lobby-point-limit-input"].value = String(pointLimit);
    }
    elements["lobby-point-limit-input"].disabled =
      !host || state.roomSetupBusy || endless;
    elements["lobby-point-limit-hint"].textContent = pointLimitHint(pointLimit);
  } else {
    // Other modes carry no point limit in their views; leave the hidden
    // controls on the defaults so switching to Official starts at 500,
    // not accidentally on Endless.
    elements["lobby-endless-input"].checked = false;
    elements["lobby-point-limit-input"].disabled = !host || state.roomSetupBusy;
  }
  elements["lobby-endless-input"].disabled = !host || state.roomSetupBusy;
  const shuffleSeats = view.shuffle_seats !== false;
  elements["lobby-seat-order-input"].value = shuffleSeats
    ? "random"
    : "fixed";
  elements["lobby-seat-order-input"].disabled = !host || state.roomSetupBusy;
  elements["lobby-seat-order-hint"].textContent = shuffleSeats
    ? "Random starting seat rotates the lobby order each round."
    : "Fixed lobby order keeps the first lobby seat first each round.";
  elements["lobby-deck-input"].value =
    view.rules.deck_rule === "finite" ? "finite" : "infinite";
  elements["lobby-decks-input"].value = String(view.rules.num_decks);
  elements["lobby-stacking-input"].value =
    { off: "off", same_type: "same", any_draw: "any" }[
      view.rules.stacking_rule
    ];
  elements["lobby-wd4-input"].value =
    { always_playable: "always", no_color_match: "strict" }[
      view.rules.wd4_rule
    ];
  elements["lobby-draw-input"].value =
    {
      draw_one_force_play: "force-play",
      draw_one_may_play: "may-play",
      draw_one_pass: "end-turn",
      draw_to_match: "until-playable",
    }[view.rules.draw_rule];
  elements["lobby-hand-size-input"].value = String(
    view.rules.hand_size ?? 7,
  );
  setDeckEditorWeights(
    elements["lobby-deck-editor-grid"],
    view.rules.card_weights || null,
  );
  document
    .querySelectorAll(
      "#lobby-advanced input, #lobby-advanced select, #lobby-advanced button",
    )
    .forEach((input) => {
      input.disabled = !host || state.roomSetupBusy;
    });
  updateLobbyDeckFields();
  renderRoomRules(view.rules);

  elements["lobby-start-button"].hidden = !host || view.phase !== "lobby";
  elements["lobby-start-button"].disabled =
    state.roomSetupBusy || players.length < 2;
  if (view.phase === "lobby") {
    const botOnly =
      players.length >= 2 && players.every((player) => player.kind === "bot");
    if (!host) {
      elements["lobby-status"].textContent =
        `Waiting for ${roomHostName(view)} to start.`;
    } else if (players.length < 2) {
      elements["lobby-status"].textContent =
        "Invite at least one friend, or add a bot, to start.";
    } else if (botOnly) {
      elements["lobby-status"].textContent =
        `Ready to start with ${players.length} bots. Humans can watch; the host decides when to begin.`;
    } else {
      elements["lobby-status"].textContent =
        `Ready to start with ${players.length} players.`;
    }
  } else {
    elements["lobby-status"].textContent = "The next round will use these seats.";
  }
  elements["lobby-leave-button"].textContent = host ? "Close room" : "Leave room";
}

function cyclicPlayersFromHuman(game) {
  const count = game.players.length;
  const ordered = [];
  for (let offset = 1; offset < count; offset += 1) {
    ordered.push(game.players[(game.human_seat + offset) % count]);
  }
  return ordered;
}

function seatCountText(cardCount, score = null) {
  let text =
    cardCount === null || cardCount === undefined
      ? "Joining next round"
      : `${cardCount} ${cardCount === 1 ? "card" : "cards"}`;
  if (score !== null && score !== undefined) {
    text += ` · ${score} pt${score === 1 ? "" : "s"}`;
  }
  return text;
}

function renderSeats(game = state.game) {
  const players = game.spectator
    ? game.players
    : [game.players[game.human_seat], ...cyclicPlayersFromHuman(game)];
  elements.seats.dataset.count = String(players.length);
  elements.seats.replaceChildren();
  players.forEach((player, index) => {
    // Display index i sits at 90deg + i * (360deg / N) in screen coordinates,
    // walking bottom -> left -> top -> right to match clockwise turn order.
    const theta = Math.PI / 2 + (index * 2 * Math.PI) / players.length;
    const seat = document.createElement("div");
    seat.className = "seat";
    seat.setAttribute("role", "group");
    seat.dataset.seat = String(player.seat);
    seat.dataset.human = String(player.kind === "human");
    seat.dataset.current = String(player.is_current);
    seat.dataset.winner = String(Boolean(player.is_winner));
    seat.dataset.connected = String(player.connected !== false);
    seat.dataset.king = String(Boolean(player.is_king));
    seat.dataset.departed = String(Boolean(player.departed));
    seat.style.setProperty("--seat-cos", Math.cos(theta).toFixed(4));
    seat.style.setProperty("--seat-sin", Math.sin(theta).toFixed(4));
    if (player.kind === "bot") {
      seat.title = `${botLabel(player.bot_name)} strategy`;
    }

    const cards = document.createElement("span");
    cards.className = "seat__cards";
    cards.setAttribute("aria-hidden", "true");
    const name = document.createElement("span");
    name.className = "seat__name";
    name.textContent = player.name;
    if (player.is_king) {
      name.textContent = `♛ ${player.name}`;
      seat.setAttribute("data-king-label", "King");
    }
    const seatAvatar = avatarBadge(player, "seat__avatar");
    if (seatAvatar) {
      name.prepend(seatAvatar, document.createTextNode(" "));
    }
    const count = document.createElement("span");
    count.className = "seat__count";
    count.textContent = seatCountText(player.card_count, player.score);
    const description = [
      player.name,
      player.kind === "bot" ? `${botLabel(player.bot_name)} strategy` : "",
      count.textContent,
      player.is_current ? "current turn" : "",
      player.is_winner ? "winner" : "",
      player.is_king ? "King" : "",
      player.connected === false ? "disconnected" : "",
    ]
      .filter(Boolean)
      .join(", ");
    seat.setAttribute("aria-label", description);
    seat.append(cards, name, count);
    elements.seats.append(seat);
  });
}

function actionPromptText(game) {
  if (game.spectator) {
    return "Spectating this round";
  }
  if (game.status !== "playing") {
    return "Round complete";
  }
  if (game.drawn_card && game.current_player === game.human_seat) {
    return `You drew ${cardLabel(game.drawn_card)}`;
  }
  if (game.pending_draw > 0) {
    return `${game.pending_draw} cards pending`;
  }
  return "Your move";
}

function renderSpectatorPerspective(game) {
  const control = elements["spectator-perspective-control"];
  const select = elements["spectator-perspective-input"];
  const visible = state.online && game.spectator;
  control.hidden = !visible;
  if (!visible) {
    return;
  }

  const selected = Number.isInteger(game.perspective_seat)
    ? String(game.perspective_seat)
    : "";
  select.replaceChildren();
  const neutral = document.createElement("option");
  neutral.value = "";
  neutral.textContent = "Neutral table";
  select.append(neutral);
  for (const player of game.players || []) {
    const option = document.createElement("option");
    option.value = String(player.seat);
    option.textContent = `${avatarPrefix(player)}${player.name}'s hand`;
    select.append(option);
  }
  select.value = selected;
  select.disabled = state.spectatorPerspectiveBusy;
}

async function setSpectatorPerspective(event) {
  if (
    !state.online ||
    !state.room ||
    !state.game?.spectator ||
    state.spectatorPerspectiveBusy
  ) {
    return;
  }
  const value = event.target.value;
  const seat = value === "" ? null : Number(value);
  state.spectatorPerspectiveBusy = true;
  renderSpectatorPerspective(state.game);
  try {
    const view = await roomApi(
      `/api/rooms/${encodeURIComponent(state.room.code)}/spectator-perspective`,
      {
        method: "PATCH",
        body: JSON.stringify({ seat }),
      },
    );
    await enqueueRoomView(view);
  } catch (error) {
    if (error instanceof ApiError && [403, 404].includes(error.status)) {
      handleMissingRoom("You no longer have access to this room.");
    } else {
      showToast(roomErrorText(error, "The spectator perspective could not be changed."));
    }
  } finally {
    state.spectatorPerspectiveBusy = false;
    if (state.game) {
      renderSpectatorPerspective(state.game);
    }
  }
}

function renderTable(game = state.game) {
  const humanTurn =
    !game.spectator &&
    game.current_player === game.human_seat &&
    game.status === "playing";

  elements["board-message"].hidden = true;
  elements["table-content"].hidden = false;
  if (state.online) {
    elements["leave-room-button"].textContent = isRoomHost()
      ? "Close room"
      : "Leave room";
  }
  elements["game-table"].setAttribute("aria-busy", String(state.busy));
  elements.app.dataset.view = game.status;
  renderSpectatorPerspective(game);
  renderSeats(game);

  let turnAnnouncement = "Round complete";
  if (game.status === "playing") {
    turnAnnouncement = humanTurn
      ? "Your turn"
      : `${playerName(game.current_player)}'s turn`;
  }
  elements["turn-indicator"].textContent = turnAnnouncement;
  elements["turn-indicator"].dataset.you = String(humanTurn);
  elements["human-turn-label"].textContent = turnAnnouncement;
  const match = game.match;
  elements["points-guide-button"].hidden = match?.mode !== "points";
  const perspectivePlayer = Number.isInteger(game.perspective_seat)
    ? game.players?.[game.perspective_seat]
    : null;
  elements["hand-title-label"].textContent = game.spectator
    ? perspectivePlayer
      ? `${avatarPrefix(perspectivePlayer)}${perspectivePlayer.name}'s hand`
      : "Spectator view"
    : "Your hand";
  elements.hand.setAttribute(
    "aria-label",
    game.spectator
      ? perspectivePlayer
        ? `${perspectivePlayer.name}'s cards`
        : "Spectator view"
      : "Your cards",
  );

  updateActiveColorDisplay(game.active_color);
  updateDirectionDisplay(game.direction);
  renderColorChoiceContext(game);
  updatePenaltyDisplay(game.pending_draw);
  elements["draw-pile-count"].textContent =
    game.draw_pile_size === null ? "" : `(${game.draw_pile_size})`;
  elements["turn-count"].textContent = String(game.turn_count);
  elements["action-prompt"].textContent = actionPromptText(game);
  elements["waiting-note"].hidden =
    !state.online ||
    game.spectator ||
    game.status !== "playing" ||
    humanTurn ||
    !Number.isInteger(game.current_player);
  if (!elements["waiting-note"].hidden) {
    elements["waiting-note"].textContent = `Waiting for ${playerName(game.current_player)}…`;
  }

  renderDiscardCard(game.top_card, game.active_color);
}

function updateActiveColorDisplay(color) {
  elements["active-color"].dataset.color = color || "any";
  elements["active-color-label"].textContent = color
    ? `${COLOR_NAMES[color]} active`
    : "Any color";
}

function updateDirectionDisplay(direction) {
  // The arrow ring looping around the table is the direction display; it
  // mirrors for direction -1, and its slow rotation is CSS-driven and
  // pauses under prefers-reduced-motion.
  elements["direction-ring"].dataset.direction = String(direction);
}

function renderColorChoiceContext(game = state.game) {
  if (!game) {
    return;
  }
  const topCard = game.top_card;
  elements["color-choice-top-card"].textContent = topCard
    ? cardLabel(topCard)
    : "No card";

  const activeColor = game.active_color || null;
  elements["color-choice-active-color"].dataset.color = activeColor || "any";
  elements["color-choice-active-color-label"].textContent = activeColor
    ? `${COLOR_NAMES[activeColor]} active`
    : "Any color";

  const direction = game.direction === -1 ? -1 : 1;
  elements["color-choice-direction"].dataset.direction = String(direction);
  elements["color-choice-direction-label"].textContent =
    direction === 1 ? "Clockwise" : "Counterclockwise";

  const players = Array.isArray(game.players) ? game.players : [];
  const current = Number.isInteger(game.current_player)
    ? game.current_player
    : null;
  const next =
    current !== null && players.length > 0
      ? (current + direction + players.length) % players.length
      : null;
  elements["color-choice-next-player"].textContent =
    next === null || !players[next]
      ? "—"
      : players[next].name || `Player ${next + 1}`;
}

function updatePenaltyDisplay(pending) {
  elements["penalty-status"].hidden = pending === 0;
  elements["penalty-count"].textContent = String(pending);
}

function updateTurnSignal(isYourTurn) {
  const zone = elements["hand-zone"];
  if (zone) {
    zone.dataset.yourTurn = String(Boolean(isYourTurn));
  }
  const indicator = elements["turn-indicator"];
  if (!isYourTurn) {
    delete indicator.dataset.pulse;
    return;
  }
  // Pulse once per distinct turn (game, deal, and turn number). Local play
  // resolves every bot turn inside one response, so the view is "your turn"
  // both before and after acting — a was-it-my-turn edge never fires again
  // after the deal, which is why the pulse keys on the turn itself.
  const game = state.game;
  const key = game
    ? `${game.game_id}#${game.round ?? 0}#${game.turn_count}`
    : null;
  if (key === null || state.turnPulseKey === key) {
    return;
  }
  state.turnPulseKey = key;
  delete indicator.dataset.pulse;
  // Reflow so removing and re-adding the attribute restarts the CSS
  // animation even when two pulses land back to back.
  void indicator.offsetWidth;
  indicator.dataset.pulse = "true";
}

function roomClosedMessage(reason) {
  if (reason === "host_timeout") {
    return "The room closed because the host did not return within an hour.";
  }
  if (reason === "expired") {
    return "The room expired after inactivity.";
  }
  return "The host closed the room.";
}

function remainingHostGraceSeconds() {
  if (state.hostDeadlineAt === null) {
    return null;
  }
  return Math.max(0, Math.round((state.hostDeadlineAt - Date.now()) / 1000));
}

function renderHostStatus() {
  const banner = elements["host-status-banner"];
  if (!banner) {
    return;
  }
  if (state.hostBannerTimer !== null) {
    window.clearInterval(state.hostBannerTimer);
    state.hostBannerTimer = null;
  }
  const status = state.online && state.room ? state.room.host_status : null;
  const show = Boolean(status && status.connected === false && !isRoomHost());
  if (!show) {
    banner.hidden = true;
    return;
  }
  const hostName = roomHostName(state.room);
  const update = () => {
    const seconds = remainingHostGraceSeconds();
    if (seconds === null) {
      banner.textContent = `${hostName} disconnected — the room stays open for their return.`;
      return;
    }
    const minutes = Math.max(1, Math.round(seconds / 60));
    banner.textContent =
      `${hostName} disconnected — the room stays open about ` +
      `${minutes} more minute${minutes === 1 ? "" : "s"} for them to return.`;
  };
  update();
  banner.hidden = false;
  state.hostBannerTimer = window.setInterval(update, 30_000);
}

function updateCurrentActor(seat) {
  if (state.playback && state.game) {
    state.game.current_player = seat;
  }
  elements.seats.querySelectorAll(".seat").forEach((pod) => {
    pod.dataset.current = String(Number(pod.dataset.seat) === seat);
  });
  const isHuman = !state.game.spectator && seat === state.game.human_seat;
  const label = isHuman ? "Your turn" : `${playerName(seat)}'s turn`;
  elements["turn-indicator"].textContent = label;
  elements["turn-indicator"].dataset.you = String(isHuman);
  elements["human-turn-label"].textContent = label;
  elements["action-prompt"].textContent = label;
}

function updateSeatCount(seat, count) {
  const player = state.game?.players?.find(
    (candidate) => candidate.seat === seat,
  );
  if (state.playback && player) {
    player.card_count = count;
  }
  const pod = elements.seats.querySelector(`.seat[data-seat="${String(seat)}"]`);
  if (pod) {
    pod.querySelector(".seat__count").textContent = seatCountText(
      count,
      player?.score,
    );
  }
  if (seat === state.game.human_seat) {
    elements["hand-count"].textContent = String(count);
  }
}

function updatePlaybackDrawPile(count = 1) {
  if (!state.game || state.game.draw_pile_size === null) {
    return;
  }
  state.game.draw_pile_size = Math.max(
    0,
    state.game.draw_pile_size - Math.max(0, count),
  );
  elements["draw-pile-count"].textContent =
    `(${state.game.draw_pile_size})`;
}

function markWinnerSeat(seat) {
  elements.seats.querySelectorAll(".seat").forEach((pod) => {
    pod.dataset.current = "false";
    pod.dataset.winner = String(Number(pod.dataset.seat) === seat);
  });
  elements["turn-indicator"].textContent = "Round complete";
  elements["turn-indicator"].dataset.you = "false";
  elements["human-turn-label"].textContent = "Round complete";
  elements["action-prompt"].textContent = "Round complete";
}

function renderDiscardCard(card, declaredColor = null) {
  const pile = elements["discard-pile"];
  const wildColor = isWildCard(card) ? declaredColor : null;
  if (wildColor) {
    pile.dataset.declaredColor = wildColor;
  } else {
    delete pile.dataset.declaredColor;
  }
  if (!card) {
    pile.replaceChildren();
    return;
  }
  pile.replaceChildren(createCard(card));
  if (wildColor) {
    // The round status already announces the active color; the badge is a
    // visual duplicate pinned to the wild itself.
    const badge = document.createElement("span");
    badge.className = "pile-declared-color";
    badge.textContent = COLOR_NAMES[wildColor];
    badge.setAttribute("aria-hidden", "true");
    pile.append(badge);
  }
}

function orderedHand(hand) {
  const unmatched = hand.map((card) => ({ card, key: cardKey(card), used: false }));

  // When the play the player just made is already reflected in this hand
  // (one fewer copy of that card), drop exactly the clicked instance before
  // matching. Without this, a broadcast view racing ahead of the action
  // response would keep the earliest duplicate and later renders would send
  // the surviving copy to the end of the hand.
  const pendingId = state.pendingPlayedHandId;
  if (pendingId !== null) {
    const pending = state.handOrder.find((entry) => entry.id === pendingId);
    if (!pending) {
      state.pendingPlayedHandId = null;
    } else {
      const serverCopies = unmatched.filter(
        (candidate) => candidate.key === pending.key,
      ).length;
      const orderedCopies = state.handOrder.filter(
        (entry) => entry.key === pending.key,
      ).length;
      if (serverCopies < orderedCopies) {
        state.handOrder = state.handOrder.filter(
          (entry) => entry.id !== pendingId,
        );
        state.pendingPlayedHandId = null;
      }
    }
  }

  const retained = [];
  for (const entry of state.handOrder) {
    const match = unmatched.find((candidate) => !candidate.used && candidate.key === entry.key);
    if (match) {
      match.used = true;
      retained.push({ ...entry, card: match.card });
    }
  }
  for (const candidate of unmatched) {
    if (!candidate.used) {
      retained.push({
        id: `hand-${state.nextHandId}`,
        key: candidate.key,
        card: candidate.card,
      });
      state.nextHandId += 1;
    }
  }
  state.handOrder = retained.map(({ id, key }) => ({ id, key }));
  persistHandOrder();
  return retained;
}

function handEntriesForCards(hand, entries) {
  const remaining = new Map();
  for (const card of hand || []) {
    const key = cardKey(card);
    remaining.set(key, (remaining.get(key) || 0) + 1);
  }
  return (entries || []).filter((entry) => {
    const count = remaining.get(entry.key) || 0;
    if (count <= 0) {
      return false;
    }
    remaining.set(entry.key, count - 1);
    return true;
  });
}

function playbackEntriesForHand(hand) {
  // Keep the target order stable for the whole transition. Sorting landed
  // entries ahead of the old hand remaps identical cards to different IDs on
  // each redraw, which makes the hand appear to shuffle or blink.
  return handEntriesForCards(
    hand,
    (state.playbackHandEntries || []).filter(
      (entry) => !state.playbackRemovedHandIds.has(entry.id),
    ),
  );
}

function playbackHandEntryIdsMissingFrom(previousEntries, entries) {
  const current = new Set((previousEntries || []).map((entry) => entry.id));
  return new Set(
    (entries || [])
      .filter((entry) => !current.has(entry.id))
      .map((entry) => entry.id),
  );
}

function removeCardFromPlaybackHand(card, handId = null) {
  if (!state.game || !card) {
    return;
  }
  const key = cardKey(card);
  const matchingEntries = playbackEntriesForHand(state.game.hand);
  const requestedEntry =
    handId &&
    (state.playbackHandEntries || []).find(
      (entry) => entry.id === handId && entry.key === key,
    );
  const removedId =
    requestedEntry?.id ||
    matchingEntries.find((entry) => entry.key === key)?.id ||
    null;
  if (removedId) {
    state.playbackRemovedHandIds.add(removedId);
  }
  const index = state.game.hand.findIndex(
    (candidate) => cardKey(candidate) === key,
  );
  if (index >= 0) {
    state.game.hand = [
      ...state.game.hand.slice(0, index),
      ...state.game.hand.slice(index + 1),
    ];
  }
}

function preparePlaybackHand(game, transition) {
  const previousGame = transition.previousGame;
  const savedGame = state.game;
  const outgoingHandId =
    transition.playedHandId ?? state.pendingPlayedHandId ?? null;

  // Reconcile both snapshots through the normal hand-order matcher. The
  // previous entries keep cards that are about to fly out; the target entries
  // provide stable slots for cards that are about to fly in.
  state.game = previousGame;
  restoreHandOrder(previousGame);
  const previousEntries = orderedHand(previousGame.hand);
  state.game = game;
  const targetEntries = orderedHand(game.hand);
  state.game = savedGame;

  const seen = new Set();
  state.playbackHandEntries = [...previousEntries, ...targetEntries].filter(
    (entry) => {
      if (seen.has(entry.id)) {
        return false;
      }
      seen.add(entry.id);
      return true;
    },
  );
  state.playbackFutureHandIds = playbackHandEntryIdsMissingFrom(
    previousEntries,
    targetEntries,
  );
  state.playbackHiddenHandIds = new Set(state.playbackFutureHandIds);
  state.playbackRemovedHandIds = new Set();
  state.playbackOutgoingHandId = outgoingHandId;
  if (transition.keptCard?.handId) {
    state.playbackHiddenHandIds.add(transition.keptCard.handId);
  }
}

function introducedHandIds(hand) {
  const previousHand = state.transition ? state.transition.previousHand : null;
  if (!previousHand || !state.transition.action || state.transition.action.kind !== "draw") {
    return new Set();
  }
  const previousCounts = new Map();
  for (const card of previousHand) {
    const key = cardKey(card);
    previousCounts.set(key, (previousCounts.get(key) || 0) + 1);
  }
  const introduced = new Set();
  for (const entry of hand) {
    const remaining = previousCounts.get(entry.key) || 0;
    if (remaining > 0) {
      previousCounts.set(entry.key, remaining - 1);
    } else {
      introduced.add(entry.id);
    }
  }
  return introduced;
}

function clearDragTargets() {
  elements.hand.querySelectorAll(".is-drop-target").forEach((entry) => {
    entry.classList.remove("is-drop-target");
  });
}

function reorderHandCard(sourceId, targetId, insertBefore) {
  if (!sourceId || sourceId === targetId) {
    return;
  }
  const sourceIndex = state.handOrder.findIndex((entry) => entry.id === sourceId);
  const targetIndex = state.handOrder.findIndex((entry) => entry.id === targetId);
  if (sourceIndex < 0 || targetIndex < 0) {
    return;
  }
  const [source] = state.handOrder.splice(sourceIndex, 1);
  let destination = targetIndex;
  if (sourceIndex < targetIndex) {
    destination -= 1;
  }
  if (!insertBefore) {
    destination += 1;
  }
  state.handOrder.splice(destination, 0, source);
}

function bindHandDrag(wrapper, handId) {
  wrapper.draggable = true;
  wrapper.addEventListener("dragstart", (event) => {
    state.draggedHandId = handId;
    wrapper.classList.add("is-dragging");
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", handId);
  });
  wrapper.addEventListener("dragover", (event) => {
    if (!state.draggedHandId || state.draggedHandId === handId) {
      return;
    }
    event.preventDefault();
    clearDragTargets();
    wrapper.classList.add("is-drop-target");
  });
  wrapper.addEventListener("drop", (event) => {
    event.preventDefault();
    const sourceId = state.draggedHandId || event.dataTransfer.getData("text/plain");
    const bounds = wrapper.getBoundingClientRect();
    reorderHandCard(sourceId, handId, event.clientX < bounds.left + bounds.width / 2);
    state.suppressCardClick = true;
    window.setTimeout(() => {
      state.suppressCardClick = false;
    }, 0);
    state.draggedHandId = null;
    renderHand();
  });
  wrapper.addEventListener("dragend", () => {
    state.draggedHandId = null;
    clearDragTargets();
    wrapper.classList.remove("is-dragging");
  });
}

function renderHand() {
  const game = state.game;
  const inPlayback = Boolean(state.playback && state.playbackHandEntries);
  const outgoingHandId = inPlayback
    ? state.playbackOutgoingHandId
    : state.pendingPlayedHandId;
  const playsByCard = new Map();
  // Nothing in the hand may hint at a turn the table has not reached yet.
  // Playback must have landed, and the server sends legal actions only to the
  // seat whose turn it is, so this is also false while anyone else thinks.
  const live = !state.playback && game.legal_actions.length > 0;
  const available = live ? game.legal_actions : [];
  for (const action of available) {
    if (action.kind !== "play") {
      continue;
    }
    const key = cardKey(action.card);
    if (!playsByCard.has(key)) {
      playsByCard.set(key, []);
    }
    playsByCard.get(key).push(action);
  }

  restoreHandOrder(game);
  let hand;
  let introduced = new Set();
  let concealed;
  let outgoingPresent = false;
  if (inPlayback) {
    const currentEntries = playbackEntriesForHand(game.hand);
    const currentIds = new Set(currentEntries.map((entry) => entry.id));
    hand = state.playbackHandEntries.filter(
      (entry) =>
        currentIds.has(entry.id) ||
        state.playbackFutureHandIds.has(entry.id),
    );
    outgoingPresent = hand.some((entry) => entry.id === outgoingHandId);
    hand = hand.filter((entry) => entry.id !== outgoingHandId);
    concealed = new Set(
      [...state.playbackHiddenHandIds].filter((id) =>
        hand.some((entry) => entry.id === id),
      ),
    );
  } else {
    hand = orderedHand(game.hand);
    introduced = introducedHandIds(hand);
    outgoingPresent = hand.some((entry) => entry.id === outgoingHandId);
    hand = hand.filter((entry) => entry.id !== outgoingHandId);
    concealed = new Set(introduced);
  }
  // While the acknowledge overlay owns the drawn card, or while a kept card
  // is still flying back into the hand, its hand slot stays invisible. The
  // count label only excludes cards whose draw has not landed yet.
  if (!inPlayback && drawnFocusActive()) {
    const focusId = latestHandOrderIdFor(game.drawn_card);
    if (focusId) {
      concealed.add(focusId);
    }
  } else if (
    !inPlayback &&
    state.transition &&
    state.transition.keptCard &&
    state.transition.keptCard.handId
  ) {
    concealed.add(state.transition.keptCard.handId);
  }
  elements.hand.replaceChildren();
  elements["hand-count"].textContent = String(
    game.hand.length - (inPlayback ? 0 : introduced.size) -
      (outgoingPresent ? 1 : 0),
  );
  if (hand.length === 0) {
    const empty = document.createElement("p");
    empty.className = "hand__empty";
    empty.textContent = "No cards";
    elements.hand.append(empty);
    return;
  }

  // The wild-color glow makes the same promise as the playable ring — "this
  // is what you can do now" — so it waits for the same moment. Lighting it as
  // the wild landed announced the color while the bots were still playing.
  const indicatorColor = live ? declaredWildColor(game) : null;
  for (const entry of hand) {
    const wrapper = document.createElement("div");
    wrapper.className = "hand-card";
    if (indicatorColor && entry.card.color === indicatorColor) {
      wrapper.classList.add("hand-card--wild-match");
      wrapper.dataset.matchColor = indicatorColor;
    }
    if (concealed.has(entry.id)) {
      // Drawn cards stay invisible (but keep their layout slot as a flight
      // target) until their deck-to-hand animation lands.
      wrapper.classList.add("hand-card--concealed");
    }
    wrapper.dataset.handId = entry.id;
    wrapper.dataset.cardKey = entry.key;
    wrapper.setAttribute("role", "listitem");
    wrapper.setAttribute(
      "aria-label",
      game.spectator
        ? cardLabel(entry.card)
        : `${cardLabel(entry.card)}. Drag to reorder.`,
    );
    if (!game.spectator) {
      bindHandDrag(wrapper, entry.id);
    }
    wrapper.append(
      createCard(entry.card, {
        actions: playsByCard.get(entry.key) || [],
        interactive: !game.spectator,
        handId: entry.id,
      }),
    );
    elements.hand.append(wrapper);
  }
}

function appendEventText(item, text, strong = false) {
  const span = document.createElement(strong ? "strong" : "span");
  span.textContent = text;
  item.append(span);
}

function startingCardItem(card) {
  const item = document.createElement("li");
  item.className = "event-log__start";
  appendEventText(item, "Starting card", true);
  appendEventText(item, " ");
  const chip = document.createElement("span");
  chip.className = "event-log__card";
  chip.dataset.color = card.color || "wild";
  chip.textContent = cardLabel(card);
  item.append(chip);
  return item;
}

function renderEvent(event) {
  const item = document.createElement("li");
  if (event.kind === "card_played") {
    appendEventText(item, playerName(event.player), true);
    appendEventText(item, " played ");
    const card = document.createElement("span");
    card.className = "event-log__card";
    card.dataset.color = event.card.color || "wild";
    card.textContent = cardLabel(event.card);
    item.append(card);
    if (event.declared_color) {
      appendEventText(item, ` and chose ${COLOR_NAMES[event.declared_color]}`);
    }
    return item;
  }
  if (event.kind === "cards_drawn") {
    appendEventText(item, playerName(event.player), true);
    appendEventText(item, ` drew ${event.count} ${event.count === 1 ? "card" : "cards"}`);
    return item;
  }
  if (event.kind === "turn_skipped") {
    appendEventText(item, `${playerName(event.player)} was skipped`);
    return item;
  }
  if (event.kind === "direction_reversed") {
    appendEventText(item, `Direction changed to ${event.direction === 1 ? "clockwise" : "counterclockwise"}`);
    return item;
  }
  if (event.kind === "deck_reshuffled") {
    appendEventText(item, "The discard pile was reshuffled");
    return item;
  }
  if (event.kind === "game_ended") {
    appendEventText(item, `${playerName(event.winner)} won the round`, true);
    return item;
  }
  appendEventText(item, "The table changed");
  return item;
}

function setEventCount(count) {
  elements["event-count"].textContent = String(count);
  elements["event-count"].setAttribute("aria-label", `${count} events`);
}

function renderEvents(events = state.eventLog) {
  const log = elements["event-log"];
  // The flip that opened the round heads the log. While the opening plays
  // back it waits for its own flight, exactly like every move under it.
  const flipInFlight = Boolean(state.transition && state.transition.openingCard);
  const wantStart = Boolean(state.game.starting_card && !flipInFlight);
  const dom = state.logDom;
  const wasAtBottom =
    log.scrollHeight - log.scrollTop - log.clientHeight < 24;

  // The common case in a long round is a view that only added a few moves;
  // append those instead of rebuilding hundreds of log entries.
  if (
    dom.identity === state.logIdentity &&
    dom.hasStart === wantStart &&
    events.length >= dom.count
  ) {
    if (events.length > dom.count) {
      const empty = log.querySelector(".event-log__empty");
      if (empty) {
        empty.remove();
      }
      for (const event of events.slice(dom.count)) {
        log.append(renderEvent(event));
      }
      dom.count = events.length;
      setEventCount(dom.count);
      if (wasAtBottom) {
        log.scrollTop = log.scrollHeight;
      }
    }
    return;
  }

  log.replaceChildren();
  if (wantStart) {
    log.append(startingCardItem(state.game.starting_card));
  }
  for (const event of events) {
    log.append(renderEvent(event));
  }
  if (log.children.length === 0) {
    const empty = document.createElement("li");
    empty.className = "event-log__empty";
    empty.textContent = "No moves yet";
    log.append(empty);
  }
  dom.identity = state.logIdentity;
  dom.hasStart = wantStart;
  dom.count = events.length;
  setEventCount(events.length);
  if (wasAtBottom) {
    log.scrollTop = log.scrollHeight;
  }
}

function appendLogEvent(event) {
  const log = elements["event-log"];
  const empty = log.querySelector(".event-log__empty");
  if (empty) {
    empty.remove();
  }
  log.append(renderEvent(event));
  state.logDom.count += 1;
  setEventCount(state.logDom.count);
  log.scrollTop = log.scrollHeight;
}

function appendStartingCard(card) {
  const log = elements["event-log"];
  const empty = log.querySelector(".event-log__empty");
  if (empty) {
    empty.remove();
  }
  log.append(startingCardItem(card));
  state.logDom.hasStart = true;
  log.scrollTop = log.scrollHeight;
}

function centerPoint(element) {
  if (!element) {
    return null;
  }
  const rect = element.getBoundingClientRect();
  if (!rect.width || !rect.height) {
    return null;
  }
  return {
    x: rect.left + rect.width / 2,
    y: rect.top + rect.height / 2,
  };
}

function fallbackPoint() {
  return (
    centerPoint(elements["discard-pile"]) ||
    centerPoint(elements["game-table"]) ||
    { x: window.innerWidth / 2, y: window.innerHeight / 2 }
  );
}

function pointForElement(element) {
  return centerPoint(element) || fallbackPoint();
}

function resolveFlightPoint(target) {
  if (target && typeof target.x === "number" && typeof target.y === "number") {
    return target;
  }
  return pointForElement(target);
}

function drawnStagePoint() {
  const stage = elements["drawn-card-stage"];
  if (elements["drawn-dialog"].open) {
    const point = centerPoint(stage);
    if (point) {
      return point;
    }
  }
  // The acknowledge overlay is a viewport-centered fixed dialog; before it
  // opens, its card stage is best approximated by the screen center.
  return { x: window.innerWidth / 2, y: window.innerHeight / 2 };
}

function createFlightCard(card, hidden) {
  const flight = document.createElement("div");
  flight.className = `fx-card${hidden ? " fx-card--hidden" : ""}`;
  flight.setAttribute("aria-hidden", "true");
  if (hidden || !card) {
    const back = document.createElement("span");
    back.className = "card-back fx-card__back";
    const mark = document.createElement("span");
    mark.textContent = "U";
    back.append(mark);
    flight.append(back);
  } else {
    flight.append(createCard(card));
  }
  return flight;
}

function flightTransform(point, scale, rotation) {
  return `translate(${point.x}px, ${point.y}px) translate(-50%, -50%) scale(${scale}) rotate(${rotation}deg)`;
}

function waitMs(ms) {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

function animateFlight(flight, keyframes, duration, easing) {
  let animation;
  try {
    animation = flight.animate(keyframes, { duration, easing, fill: "forwards" });
  } catch (_error) {
    return waitMs(duration);
  }
  return animation.finished.catch(() => undefined);
}

async function runCardFlight(
  card,
  from,
  target,
  { hidden = false, onLand = null, landScale = 1, persist = false } = {},
) {
  const to = resolveFlightPoint(target);
  const flight = createFlightCard(card, hidden);
  elements["fx-layer"].append(flight);
  const duration = animationDuration();
  await animateFlight(
    flight,
    [
      { opacity: 0.9, transform: flightTransform(from, hidden ? 0.68 : 0.8, -8) },
      { opacity: 1, transform: flightTransform(to, landScale, 0) },
    ],
    duration,
    "cubic-bezier(0.18, 0.85, 0.35, 1)",
  );
  // The board under the flight updates at the landing instant, so removing
  // the flight card afterwards is a seamless swap rather than a late reveal.
  if (onLand) {
    onLand();
  }
  if (persist) {
    // The caller replaces this landed card in its own render (for example
    // the drawn-card overlay swapping in at the same spot).
    return;
  }
  if (hidden) {
    await animateFlight(
      flight,
      [
        { opacity: 1, transform: flightTransform(to, landScale, 0) },
        { opacity: 0, transform: flightTransform(to, 0.7, 0) },
      ],
      Math.max(90, Math.round(duration * 0.25)),
      "ease-in",
    );
  }
  flight.remove();
}

function seatCards(seat) {
  return elements.seats.querySelector(
    `.seat[data-seat="${String(seat)}"] .seat__cards`,
  );
}

function handEntriesAddedByDraw(game, transition) {
  if (!transition) {
    return [];
  }
  const previousCounts = new Map();
  for (const card of transition.previousHand || []) {
    const key = cardKey(card);
    previousCounts.set(key, (previousCounts.get(key) || 0) + 1);
  }
  const entries = state.playbackHandEntries || [];
  const added = [];
  for (const entry of entries) {
    const remaining = previousCounts.get(entry.key) || 0;
    if (remaining > 0) {
      previousCounts.set(entry.key, remaining - 1);
    } else {
      added.push(entry);
    }
  }
  return added;
}

function handCardElement(entry) {
  if (!entry) {
    return elements.hand;
  }
  return elements.hand.querySelector(`[data-hand-id="${entry.id}"] .card`);
}

function revealHandCard(handId) {
  const wrapper = elements.hand.querySelector(`[data-hand-id="${handId}"]`);
  if (wrapper) {
    wrapper.classList.remove("hand-card--concealed");
  }
}

async function playRecentEvents(
  events,
  transition,
  token,
  authoritativeGame = state.authoritativeGame || state.game,
) {
  if (
    state.animationInstant ||
    token !== state.animationToken ||
    !events ||
    events.length === 0
  ) {
    return;
  }

  const game = authoritativeGame;
  const humanSeat = game.human_seat;
  const privateSeat = game.spectator ? game.perspective_seat : humanSeat;
  const previous = transition.previousGame;
  // Playback owns a running board model seeded from the pre-action view;
  // every display element advances exactly when its card flight lands.
  const counts = new Map(
    previous.players.map((player) => [player.seat, player.card_count]),
  );
  let pending = previous.pending_draw;
  const addedHandEntries = handEntriesAddedByDraw(game, transition);
  let addedHandIndex = 0;
  let usedHumanPlaySource = false;
  let flightCount = 0;
  const drawPile = elements["draw-pile"];
  const discardPile = elements["discard-pile"];
  const settle = () => waitMs(Math.round(animationDuration() * 0.35));
  // When the response leaves the human holding an acknowledgeable drawn
  // card, its final flight lands center screen where the overlay opens.
  const stageCard =
    Number.isInteger(privateSeat) && game.drawn_card ? game.drawn_card : null;

  if (transition.openingCard) {
    flightCount += 1;
    await runCardFlight(transition.openingCard, pointForElement(drawPile), discardPile, {
      onLand: () => {
        renderDiscardCard(transition.openingCard);
        updateActiveColorDisplay(transition.openingCard.color);
        state.game.top_card = transition.openingCard;
        state.game.active_color = transition.openingCard.color || null;
        updatePlaybackDrawPile();
        appendStartingCard(transition.openingCard);
      },
    });
    if (token !== state.animationToken) {
      return;
    }
    await settle();
  }

  if (transition.keptCard && transition.keptCard.handId) {
    flightCount += 1;
    await runCardFlight(
      transition.keptCard.card,
      transition.sourcePoint || drawnStagePoint(),
        handCardElement({ id: transition.keptCard.handId }),
      {
        onLand: () => {
          state.playbackHiddenHandIds.delete(transition.keptCard.handId);
          revealHandCard(transition.keptCard.handId);
        },
      },
    );
    if (token !== state.animationToken) {
      return;
    }
    await settle();
  }

  for (const event of events) {
    if (token !== state.animationToken || flightCount >= MAX_FLIGHT_CARDS_PER_RESPONSE) {
      return;
    }

    if (event.kind === "card_played") {
      updateCurrentActor(event.player);
      let source;
      if (event.player === humanSeat && !usedHumanPlaySource && transition.sourcePoint) {
        source = transition.sourcePoint;
        usedHumanPlaySource = true;
      } else if (event.player === humanSeat) {
        source = pointForElement(elements.hand);
      } else {
        source = pointForElement(seatCards(event.player));
      }
      const nextCount = Math.max(0, (counts.get(event.player) || 1) - 1);
      counts.set(event.player, nextCount);
      if (event.card.type === "draw_two") {
        pending += 2;
      } else if (event.card.type === "wild_draw_four") {
        pending += 4;
      }
      const landedPending = pending;
      flightCount += 1;
      await runCardFlight(event.card, source, discardPile, {
        onLand: () => {
          // The board advances with each landing, but the hand does not: it
          // stays dark until playback ends on the player's own turn.
          renderDiscardCard(event.card, event.declared_color || null);
          updateSeatCount(event.player, nextCount);
          updateActiveColorDisplay(event.declared_color || event.card.color);
          updatePenaltyDisplay(landedPending);
          state.game.top_card = event.card;
          state.game.active_color =
            event.declared_color || event.card.color || null;
          state.game.pending_draw = landedPending;
          state.game.pending_type =
            event.card.type === "draw_two" ||
            event.card.type === "wild_draw_four"
              ? event.card.type
              : null;
          if (event.player === privateSeat) {
            const outgoingHandId = state.playbackOutgoingHandId;
            removeCardFromPlaybackHand(
              event.card,
              outgoingHandId,
            );
            if (
              outgoingHandId &&
              state.playbackRemovedHandIds.has(outgoingHandId)
            ) {
              state.playbackOutgoingHandId = null;
            }
            renderHand();
          }
          appendLogEvent(event);
        },
      });
      if (token !== state.animationToken) {
        return;
      }
      await settle();
      continue;
    }

    if (event.kind === "cards_drawn") {
      updateCurrentActor(event.player);
      const count = Math.max(0, Number(event.count) || 0);
      let staged = false;
      for (let index = 0; index < count; index += 1) {
        if (token !== state.animationToken) {
          return;
        }
        if (flightCount >= MAX_FLIGHT_CARDS_PER_RESPONSE) {
          break;
        }
        const isHuman = event.player === humanSeat;
        const isPrivate = event.player === privateSeat;
        const entry = isPrivate ? addedHandEntries[addedHandIndex++] : null;
        const nextCount = (counts.get(event.player) || 0) + 1;
        counts.set(event.player, nextCount);
        // The just-drawn playable card flies to the screen center and stays
        // there while the acknowledge overlay opens around it; the hand copy
        // remains concealed until the card is played or kept.
        const stageBound = isPrivate && stageCard && entry && index === count - 1;
        staged = staged || Boolean(stageBound);
        flightCount += 1;
        await runCardFlight(
          isPrivate && entry ? entry.card : null,
          isHuman && transition.sourcePoint
            ? transition.sourcePoint
            : pointForElement(drawPile),
          stageBound
            ? drawnStagePoint()
            : isPrivate
              ? handCardElement(entry)
              : seatCards(event.player),
          {
            hidden: !(isPrivate && entry),
            landScale: stageBound ? 1.5 : 1,
            persist: stageBound,
            onLand: () => {
              if (entry) {
                state.game.hand = [...state.game.hand, entry.card];
                if (!stageBound) {
                  state.playbackHiddenHandIds.delete(entry.id);
                  renderHand();
                }
              }
              updatePlaybackDrawPile();
              updateSeatCount(event.player, nextCount);
              state.game.pending_draw = 0;
              state.game.pending_type = null;
            },
          },
        );
      }
      // A draw while a penalty is pending is that penalty being absorbed.
      if (pending > 0) {
        pending = 0;
        updatePenaltyDisplay(0);
      }
      appendLogEvent(event);
      if (token !== state.animationToken) {
        return;
      }
      if (!staged) {
        // A staged card skips the settle so the overlay opens right away.
        await settle();
      }
      continue;
    }

    if (event.kind === "direction_reversed") {
      updateDirectionDisplay(event.direction);
      state.game.direction = event.direction;
      appendLogEvent(event);
      await settle();
      continue;
    }
    if (event.kind === "turn_skipped") {
      appendLogEvent(event);
      await settle();
      continue;
    }
    if (event.kind === "game_ended") {
      markWinnerSeat(event.winner);
      state.game.winner = event.winner;
      state.game.status =
        event.winner === game.human_seat ? "won" : "lost";
      appendLogEvent(event);
      await settle();
      continue;
    }
    appendLogEvent(event);
  }
}

function renderControls() {
  if (!state.game) {
    elements["draw-button"].disabled = true;
    elements["draw-pile"].disabled = true;
    elements["pass-button"].disabled = true;
    return;
  }
  const draw = state.game.legal_actions.find((action) => action.kind === "draw");
  const pass = state.game.legal_actions.find((action) => action.kind === "pass");
  const disabled =
    isActionLocked() ||
    state.game.status !== "playing" ||
    state.game.spectator;
  elements["draw-button"].disabled = disabled || !draw;
  elements["draw-pile"].disabled = disabled || !draw;
  elements["pass-button"].disabled = disabled || !pass;
  elements["draw-button"].dataset.actionId = draw ? draw.id : "";
  elements["draw-pile"].dataset.actionId = draw ? draw.id : "";
  elements["pass-button"].dataset.actionId = pass ? pass.id : "";
  elements["draw-button-label"].textContent = state.game.pending_draw
    ? `Draw ${state.game.pending_draw}`
    : "Draw";
}

function drawnFocusActive() {
  const game = state.game;
  return Boolean(
    game &&
      game.status === "playing" &&
      game.current_player === game.human_seat &&
      game.drawn_card,
  );
}

function latestHandOrderIdFor(card) {
  const key = cardKey(card);
  let bestId = null;
  let bestNumber = -1;
  for (const entry of state.handOrder) {
    if (entry.key !== key) {
      continue;
    }
    const number = Number(entry.id.slice("hand-".length));
    if (number > bestNumber) {
      bestNumber = number;
      bestId = entry.id;
    }
  }
  return bestId;
}

function drawnHintText(isWild, canKeep) {
  if (isWild && canKeep) {
    return "Choose a color to play it, or keep it in your hand.";
  }
  if (isWild) {
    return "It must be played. Choose the next color.";
  }
  if (canKeep) {
    return "Play it now, or keep it in your hand.";
  }
  return "It matches the pile, so it must be played.";
}

function renderDrawnFocus() {
  const dialog = elements["drawn-dialog"];
  if (!drawnFocusActive()) {
    delete elements.app.dataset.drawnFocus;
    if (dialog.open) {
      dialog.close();
    }
    return;
  }

  const game = state.game;
  const card = game.drawn_card;
  const plays = game.legal_actions.filter((action) => action.kind === "play");
  const pass = game.legal_actions.find((action) => action.kind === "pass");
  const playedHandId = latestHandOrderIdFor(card);
  const isWild = plays.some((action) => action.declared_color);

  elements.app.dataset.drawnFocus = "true";
  elements["drawn-card-name"].textContent = cardLabel(card);
  elements["drawn-hint"].textContent = drawnHintText(isWild, Boolean(pass));

  const scale = document.createElement("span");
  scale.className = "drawn-card-scale";
  const bigCard = createCard(card);
  bigCard.dataset.legal = String(plays.length > 0);
  if (!isWild && plays.length > 0) {
    const cardButton = document.createElement("button");
    cardButton.type = "button";
    cardButton.className = "drawn-card-button";
    cardButton.setAttribute("aria-label", `Play ${cardLabel(card)}`);
    cardButton.addEventListener("click", () => {
      submitAction(plays[0].id, { playedHandId });
    });
    cardButton.append(bigCard);
    scale.append(cardButton);
  } else {
    scale.append(bigCard);
  }
  elements["drawn-card-stage"].replaceChildren(scale);

  elements["drawn-actions"].replaceChildren();
  let primary = null;
  if (isWild) {
    const options = document.createElement("div");
    options.className = "color-options";
    for (const action of plays) {
      if (!action.declared_color) {
        continue;
      }
      const button = createColorOption(action, () => {
        submitAction(action.id, { playedHandId });
      });
      if (!primary) {
        primary = button;
      }
      options.append(button);
    }
    elements["drawn-actions"].append(options);
  } else if (plays.length > 0) {
    const play = document.createElement("button");
    play.className = "primary-button primary-button--large";
    play.type = "button";
    play.textContent = "Play it";
    play.addEventListener("click", () => {
      submitAction(plays[0].id, { playedHandId });
    });
    primary = play;
    elements["drawn-actions"].append(play);
  }
  if (pass) {
    const keep = document.createElement("button");
    keep.className = "secondary-button";
    keep.type = "button";
    keep.textContent = "Keep it";
    keep.addEventListener("click", () => {
      submitAction(pass.id);
    });
    if (!primary) {
      primary = keep;
    }
    elements["drawn-actions"].append(keep);
  }

  if (!dialog.open) {
    dialog.show();
  }
  if (primary) {
    primary.focus();
  }
}

function renderRules() {
  elements["rules-list"].replaceChildren();
  const entries = [
    ["Card supply", RULE_LABELS.deck_rule[state.game.rules.deck_rule]],
    ["Physical decks", String(state.game.rules.num_decks)],
    ["Draw stacking", RULE_LABELS.stacking_rule[state.game.rules.stacking_rule]],
    ["Wild Draw Four", RULE_LABELS.wd4_rule[state.game.rules.wd4_rule]],
    ["Drawing", RULE_LABELS.draw_rule[state.game.rules.draw_rule]],
    ["Starting hand", String(state.game.rules.hand_size)],
    [
      "Deck distribution",
      state.game.rules.card_weights ? "Custom weights" : "Standard",
    ],
  ];
  for (const [term, description] of entries) {
    const dt = document.createElement("dt");
    dt.textContent = term;
    const dd = document.createElement("dd");
    dd.textContent = description;
    elements["rules-list"].append(dt, dd);
  }
}

function renderWinner() {
  if (state.game.status === "playing") {
    elements["round-summary"].hidden = true;
    elements["winner-crown-note"].hidden = true;
    elements["winner-scoreboard"].hidden = true;
    elements["winner-wait-note"].hidden = true;
    elements["winner-leave-button"].hidden = true;
    elements["winner-home-button"].hidden = true;
    elements["winner-claim-seat-button"].hidden = true;
    elements["play-again-button"].hidden = state.online;
    elements["change-setup-button"].hidden = state.online;
    return;
  }
  elements["round-summary"].hidden = true;
  const winner = state.game.players.find((player) => player.seat === state.game.winner);
  const humanWon = state.game.status === "won";
  elements["winner-mark"].textContent = humanWon ? "1" : "U";
  elements["winner-title"].textContent = humanWon
    ? "You won"
    : `${avatarPrefix(winner)}${winner.name} won`;
  elements["winner-detail"].textContent = humanWon
    ? `You finished in ${state.game.turn_count} moves.`
    : "The round is complete.";
  elements["winner-crown-note"].hidden = true;
  elements["winner-scoreboard"].hidden = true;
  elements["winner-wait-note"].hidden = true;
  elements["winner-leave-button"].hidden = true;
  elements["winner-home-button"].hidden = state.online;
  elements["winner-claim-seat-button"].hidden = true;
  elements["winner-claim-seat-button"].disabled = false;
  elements["play-again-button"].hidden = false;
  elements["play-again-button"].textContent = "Play again";
  elements["change-setup-button"].hidden = false;
  const match = state.online ? state.room?.match : state.game.match;
  if (state.online) {
    elements["winner-mark"].textContent = state.game.spectator ? "◉" : "♛";
    elements["play-again-button"].hidden = !isRoomHost();
    elements["change-setup-button"].hidden = true;
    elements["winner-leave-button"].hidden = false;
    elements["winner-leave-button"].textContent = isRoomHost() ? "Close room" : "Leave room";
    // Between rounds anyone can flip roles: a spectator claims an open seat,
    // and a seated player (the host included) can sit out and watch the next
    // round. The seat cap only limits joining, not sitting out.
    const betweenRounds = state.room?.phase === "finished";
    const tableFull =
      (state.room?.players || []).filter((player) => !player.departed).length >= 10;
    const claimButton = elements["winner-claim-seat-button"];
    if (!betweenRounds) {
      claimButton.hidden = true;
    } else if (state.game.spectator) {
      claimButton.hidden = false;
      claimButton.disabled = tableFull;
      claimButton.textContent = "Join next round";
      claimButton.dataset.role = "player";
    } else {
      claimButton.hidden = false;
      claimButton.disabled = false;
      claimButton.textContent = "Sit out & watch";
      claimButton.dataset.role = "spectator";
    }
    elements["winner-wait-note"].hidden = isRoomHost();
    if (isRoomHost()) {
      elements["winner-wait-note"].textContent = "Start a rematch when everyone is ready.";
    }
    if (state.game.spectator) {
      elements["winner-title"].textContent = winner
        ? `${avatarPrefix(winner)}${winner.name} won`
        : "Round complete";
      elements["winner-detail"].textContent = "You are watching this room.";
    }
  }
  if (match?.mode === "koth") {
    const last = match.last_round;
    elements["winner-crown-note"].hidden = false;
    if (last?.defended) {
      // The only way to score: win the round while already wearing the crown.
      elements["winner-crown-note"].textContent =
        `${playerName(last.king_seat)} defended the hill and scored a point.`;
    } else if (match.crown_rule === "winner") {
      const taker = last ? playerName(last.winner_seat) : null;
      elements["winner-crown-note"].textContent = taker
        ? `${taker} ${crownVerb(taker)} the crown, but only a win as King scores a point.`
        : "The round winner takes the crown.";
    } else {
      const nextKing = Number.isInteger(match.king_seat)
        ? playerName(match.king_seat)
        : "the next player";
      elements["winner-crown-note"].textContent =
        `${nextKing} ${crownVerb(nextKing)} the crown next.`;
    }
    const scoreboard = (state.game.players || [])
      .filter((player) => player.score !== null && player.score !== undefined)
      .sort((left, right) => right.score - left.score || left.seat - right.seat);
    elements["winner-scoreboard"].replaceChildren();
    for (const player of scoreboard) {
      const item = document.createElement("li");
      item.dataset.king = String(Boolean(player.is_king));
      const label = document.createElement("span");
      label.textContent = `${player.is_king ? "♛ " : ""}${player.name}`;
      const badge = avatarBadge(player);
      if (badge) {
        label.prepend(badge, document.createTextNode(" "));
      }
      const score = document.createElement("strong");
      score.textContent = `${player.score}`;
      item.append(label, score);
      elements["winner-scoreboard"].append(item);
    }
    elements["winner-scoreboard"].hidden = scoreboard.length === 0;
  }
  if (match?.mode === "points") {
    const last = match.last_round;
    const limit = match.point_limit || 0;
    const matchOver = Boolean(last && last.match_over);
    const scoreboard = (state.game.players || [])
      .filter((player) => player.score !== null && player.score !== undefined)
      .sort((left, right) => right.score - left.score || left.seat - right.seat);
    elements["winner-scoreboard"].replaceChildren();
    for (const player of scoreboard) {
      const item = document.createElement("li");
      item.dataset.king = String(
        matchOver && player.seat === last.winner_seat,
      );
      const label = document.createElement("span");
      label.textContent = player.name;
      const badge = avatarBadge(player);
      if (badge) {
        label.prepend(badge, document.createTextNode(" "));
      }
      const score = document.createElement("strong");
      score.textContent = `${player.score} pts`;
      item.append(label, score);
      elements["winner-scoreboard"].append(item);
    }
    elements["winner-scoreboard"].hidden = scoreboard.length === 0;
    elements["winner-crown-note"].hidden = false;
    if (last && Number.isInteger(last.winner_seat)) {
      const name = playerName(last.winner_seat);
      const gained = Number(last.points) || 0;
      let note =
        `${name} scored ${gained} point${gained === 1 ? "" : "s"} from ` +
        "the cards left in the other hands.";
      if (matchOver) {
        note += ` ${name} reached ${limit} points and wins the match.`;
      } else if (limit) {
        note += ` First to ${limit} points wins the match.`;
      } else {
        note += " Endless match — play as long as you like.";
      }
      elements["winner-crown-note"].textContent = note;
    } else {
      elements["winner-crown-note"].textContent = limit
        ? `First to ${limit} points wins the match.`
        : "Endless match — play as long as you like.";
    }
    if (matchOver && Number.isInteger(last.winner_seat)) {
      elements["winner-title"].textContent =
        state.game.status === "won"
          ? "You win the match"
          : `${avatarPrefix(state.game.players[last.winner_seat])}` +
            `${playerName(last.winner_seat)} wins the match`;
      elements["play-again-button"].textContent = "Start a new match";
    }
  }
  // Reset to the leftover-hands page only when a different round finishes;
  // revision-only changes (someone joins or leaves the room) must not
  // bounce a player who already continued to the totals.
  const summaryKey = `${state.game.game_id}#${state.game.round ?? 0}`;
  if (state.winnerSummaryKey !== summaryKey) {
    state.winnerSummaryKey = summaryKey;
    state.winnerStep = "summary";
  }
  const winnerKey = `${state.game.game_id}:${state.game.revision}`;
  const summaryHands =
    match?.mode === "points" ? match.last_round?.hands : null;
  if (
    Array.isArray(summaryHands) &&
    summaryHands.length > 0 &&
    state.winnerStep === "summary"
  ) {
    // Page one of the points-mode round end: what everyone was holding and
    // what it was worth. The totals and actions wait behind Continue.
    renderRoundSummary(summaryHands, match);
    elements["round-summary"].hidden = false;
    elements["winner-crown-note"].hidden = true;
    elements["winner-scoreboard"].hidden = true;
    elements["play-again-button"].hidden = true;
    elements["change-setup-button"].hidden = true;
    elements["winner-home-button"].hidden = true;
    elements["winner-leave-button"].hidden = true;
    elements["winner-claim-seat-button"].hidden = true;
    elements["winner-wait-note"].hidden = true;
  }
  if (state.winnerKey !== winnerKey && !elements["winner-dialog"].open) {
    state.winnerKey = winnerKey;
    elements["winner-dialog"].showModal();
  }
}

function renderRoundSummary(hands, match) {
  const list = elements["round-summary-list"];
  list.replaceChildren();
  const winnerSeat = match.last_round?.winner_seat;
  const gained = Number(match.last_round?.points) || 0;
  for (const entry of hands) {
    const item = document.createElement("li");
    item.className = "round-summary__player";
    const isWinner = entry.seat === winnerSeat;
    item.dataset.winner = String(isWinner);
    const name = document.createElement("span");
    name.className = "round-summary__name";
    name.textContent = playerName(entry.seat);
    const cards = document.createElement("span");
    cards.className = "round-summary__cards";
    if (isWinner) {
      const badge = document.createElement("em");
      badge.className = "round-summary__badge";
      badge.textContent = `Winner — collects ${gained} pts`;
      cards.append(badge);
    } else if (!entry.cards.length) {
      const none = document.createElement("em");
      none.className = "round-summary__badge";
      none.textContent = "No cards left";
      cards.append(none);
    } else {
      for (const card of entry.cards) {
        const chip = document.createElement("span");
        chip.className = "mini-card";
        chip.dataset.color = card.color || "W";
        chip.textContent = cardSymbol(card);
        chip.title = cardLabel(card);
        cards.append(chip);
      }
    }
    const points = document.createElement("strong");
    points.className = "round-summary__points";
    points.textContent = `${isWinner ? 0 : entry.points} pts`;
    item.append(name, cards, points);
    list.append(item);
  }
}

function sourcePointForAction(action, handId) {
  if (!action) {
    return null;
  }
  if (action.kind === "draw") {
    return pointForElement(elements["draw-pile"]);
  }
  if (state.drawnFocusOpen && (action.kind === "play" || action.kind === "pass")) {
    // Playing or keeping the acknowledged drawn card starts from the
    // center-screen overlay stage where the card is displayed.
    return drawnStagePoint();
  }
  if (action.kind !== "play") {
    return null;
  }
  if (handId) {
    const handCard = elements.hand.querySelector(`[data-hand-id="${handId}"]`);
    if (handCard) {
      return pointForElement(handCard);
    }
  }
  return pointForElement(elements.hand);
}

function openingTransition(game) {
  if (
    !game.recent_events ||
    game.recent_events.length === 0 ||
    !game.starting_card
  ) {
    return null;
  }
  const drawnDuringOpening = game.recent_events
    .filter((event) => event.kind === "cards_drawn")
    .reduce((total, event) => total + (Number(event.count) || 0), 0);
  const first = game.recent_events[0];
  const starter = typeof first.player === "number" ? first.player : 0;
  return {
    action: null,
    openingCard: game.starting_card,
    previousGame: {
      ...game,
      status: "playing",
      players: game.players.map((player) => ({
        ...player,
        card_count: game.rules.hand_size,
        is_current: player.seat === starter,
      })),
      top_card: null,
      active_color: null,
      direction: 1,
      pending_draw: 0,
      current_player: starter,
      turn_count: 0,
      draw_pile_size:
        game.draw_pile_size === null
          ? null
          : game.draw_pile_size + drawnDuringOpening,
      drawn_card: null,
    },
    previousHand: game.hand,
    keptCard: null,
    sourcePoint: null,
  };
}

function playbackStartView(game, transition) {
  const previous = transition.previousGame;
  return {
    ...game,
    status: "playing",
    hand: previous.hand,
    legal_actions: [],
    winner: null,
    events: previous.events,
    recent_events: [],
    match: previous.match,
    players: previous.players.map((player) => ({ ...player })),
    top_card: previous.top_card,
    active_color: previous.active_color,
    direction: previous.direction,
    pending_draw: previous.pending_draw,
    pending_type: previous.pending_type,
    current_player: previous.current_player,
    turn_count: previous.turn_count,
    draw_pile_size: previous.draw_pile_size,
    drawn_card: null,
  };
}

async function renderGame(game, transition = null) {
  state.animationToken += 1;
  const animationToken = state.animationToken;
  elements["fx-layer"].replaceChildren();
  state.authoritativeGame = game;
  const recentEvents = transition ? game.recent_events : [];
  const animate = Boolean(
    transition && recentEvents.length > 0 && !state.animationInstant,
  );
  state.transition = animate ? transition : null;
  state.playback = animate;
  if (animate) {
    preparePlaybackHand(game, transition);
    state.game = playbackStartView(game, transition);
  } else {
    state.playbackHandEntries = null;
    state.playbackFutureHandIds = new Set();
    state.playbackHiddenHandIds = new Set();
    state.playbackRemovedHandIds = new Set();
    state.playbackOutgoingHandId = null;
    state.game = game;
  }
  syncEventLog(game);
  if (game.status === "playing" && elements["winner-dialog"].open) {
    // A rematch arrives as a room update; guests do not run rematchRoom(),
    // so close the previous round's modal when the new deal is received.
    elements["winner-dialog"].close();
  }
  if (animate && elements["drawn-dialog"].open) {
    elements["drawn-dialog"].close();
  }
  state.drawnFocusOpen = animate ? false : drawnFocusActive();
  showPlayLayout();
  if (!state.online) {
    storeGameId(game.game_id);
  }
  elements["close-setup-button"].hidden = false;
  applyLogVisibility();
  if (animate) {
    // The table first shows the board as it was before the action; playback
    // then advances counts, statuses, and the log as each flight lands.
    renderTable(state.game);
    renderHand();
    renderEvents(
      state.eventLog.slice(
        0,
        Math.max(0, state.eventLog.length - recentEvents.length),
      ),
    );
  } else {
    renderTable();
    renderHand();
    renderEvents();
  }
  renderControls();
  renderRules();

  if (animate) {
    try {
      await playRecentEvents(
        recentEvents,
        transition,
        animationToken,
        game,
      );
    } finally {
      // The table has caught up with the view, so this turn is now the one
      // on screen and the hand can finally show what it can play. Releasing
      // in `finally` keeps a failed flight from leaving the hand inert; a
      // newer view that superseded this one owns the flag instead.
      if (animationToken === state.animationToken) {
        state.playback = false;
        state.game = game;
        state.playbackHandEntries = null;
        state.playbackFutureHandIds = new Set();
        state.playbackHiddenHandIds = new Set();
        state.playbackRemovedHandIds = new Set();
        state.playbackOutgoingHandId = null;
        state.transition = null;
      }
    }
    if (animationToken !== state.animationToken) {
      return;
    }
    renderTable();
    renderHand();
    renderEvents();
  }
  state.drawnFocusOpen = drawnFocusActive();
  renderDrawnFocus();
  // Any staged flight card persisting at the overlay position is replaced
  // by the overlay itself in this same frame.
  elements["fx-layer"].replaceChildren();
  updateTurnSignal(
    Boolean(
      state.game &&
        state.game.status === "playing" &&
        !state.game.spectator &&
        state.game.current_player === state.game.human_seat,
    ),
  );
  renderWinner();
  renderControls();
}

async function submitAction(actionId, { playedHandId = null } = {}) {
  if (state.busy || !state.game || !actionId) {
    return;
  }
  if (state.online) {
    await submitRoomAction(actionId, playedHandId);
    return;
  }
  const action = state.game.legal_actions.find((candidate) => candidate.id === actionId);
  const keptCard =
    action && action.kind === "pass" && state.game.drawn_card
      ? {
          card: state.game.drawn_card,
          handId: latestHandOrderIdFor(state.game.drawn_card),
        }
      : null;
  const transition = {
    action,
    previousGame: state.game,
    previousHand: state.game.hand,
    keptCard,
    playedHandId,
    sourcePoint: sourcePointForAction(action, playedHandId),
  };
  // Registered before the request: whichever view first reflects the play
  // (response or a racing broadcast) removes this exact hand instance.
  state.pendingPlayedHandId = playedHandId;
  setBusy(true);
  let rendered = false;
  try {
    const game = await api(`/api/games/${encodeURIComponent(state.game.game_id)}/actions`, {
      method: "POST",
      body: JSON.stringify({
        revision: state.game.revision,
        action_id: actionId,
      }),
    });
    await renderGame(game, transition);
    rendered = true;
  } catch (error) {
    if (error instanceof ApiError && error.status === 409) {
      showToast("The table changed. Refreshing the current turn.");
      await loadGame(state.game.game_id);
    } else if (error instanceof ApiError && error.status === 404) {
      handleMissingGame();
    } else {
      showToast(error.message || "The move could not be submitted.");
    }
  } finally {
    state.pendingPlayedHandId = null;
    setBusy(false, { rerenderHand: true });
  }
}

async function submitRoomAction(actionId, playedHandId = null) {
  if (!state.room || !state.game || state.game.spectator) {
    return;
  }
  const action = state.game.legal_actions.find((candidate) => candidate.id === actionId);
  const keptCard =
    action && action.kind === "pass" && state.game.drawn_card
      ? {
          card: state.game.drawn_card,
          handId: latestHandOrderIdFor(state.game.drawn_card),
        }
      : null;
  const transition = {
    action,
    previousGame: state.game,
    previousHand: state.game.hand,
    keptCard,
    playedHandId,
    sourcePoint: sourcePointForAction(action, playedHandId),
  };
  const expectedRevision = Number(state.room.revision) + 1;
  // The WebSocket broadcast can arrive before the HTTP action response over
  // a tunnel. Register the transition first so the acting browser still has
  // the card/hand metadata needed for a precise draw flight.
  state.roomTransitionHints.set(expectedRevision, transition);
  // Registered before the request: whichever view first reflects the play
  // (response or a racing broadcast) removes this exact hand instance.
  state.pendingPlayedHandId = playedHandId;
  setBusy(true);
  let rendered = false;
  try {
    const view = await roomApi(
      `/api/rooms/${encodeURIComponent(state.room.code)}/actions`,
      {
        method: "POST",
        body: JSON.stringify({
          revision: state.room.revision,
          action_id: actionId,
        }),
      },
    );
    await enqueueRoomView(view, transition);
    rendered = true;
  } catch (error) {
    if (state.roomTransitionHints.get(expectedRevision) === transition) {
      state.roomTransitionHints.delete(expectedRevision);
    }
    if (error instanceof ApiError && error.status === 409) {
      showToast("The table changed. Refreshing the current turn.");
      resyncRoom();
    } else if (error instanceof ApiError && error.status === 404) {
      handleMissingRoom();
    } else if (error instanceof ApiError && error.status === 403) {
      showToast(error.message || "It is not your turn.");
      resyncRoom();
    } else {
      showToast(error.message || "The move could not be submitted.");
    }
  } finally {
    state.pendingPlayedHandId = null;
    setBusy(false, { rerenderHand: true });
  }
}

async function startRoomRound() {
  if (!state.room || !isRoomHost() || state.room.phase !== "lobby" || state.busy) {
    return;
  }
  setBusy(true);
  elements["lobby-error"].hidden = true;
  try {
    const view = await roomApi(
      `/api/rooms/${encodeURIComponent(state.room.code)}/start`,
      { method: "POST" },
    );
    await enqueueRoomView(view);
  } catch (error) {
    if (error instanceof ApiError && [403, 404].includes(error.status)) {
      handleMissingRoom("You no longer have access to this room.");
    } else {
      elements["lobby-error"].textContent = roomErrorText(
        error,
        "The round could not be started.",
      );
      elements["lobby-error"].hidden = false;
    }
  } finally {
    setBusy(false);
  }
}

async function rematchRoom() {
  if (!state.room || !isRoomHost() || state.room.phase !== "finished" || state.busy) {
    return;
  }
  setBusy(true);
  try {
    const view = await roomApi(
      `/api/rooms/${encodeURIComponent(state.room.code)}/rematch`,
      { method: "POST" },
    );
    if (elements["winner-dialog"].open) {
      elements["winner-dialog"].close();
    }
    await enqueueRoomView(view);
  } catch (error) {
    if (error instanceof ApiError && [403, 404].includes(error.status)) {
      handleMissingRoom("You no longer have access to this room.");
    } else {
      showToast(roomErrorText(error, "The rematch could not be started."));
    }
  } finally {
    setBusy(false);
  }
}

async function rematchLocalGame() {
  if (!state.game || state.online || state.game.status === "playing" || state.busy) {
    return;
  }
  setBusy(true);
  try {
    const game = await api(
      `/api/games/${encodeURIComponent(state.game.game_id)}/rematch`,
      { method: "POST" },
    );
    state.winnerKey = null;
    state.handOrder = [];
    state.nextHandId = 0;
    if (elements["winner-dialog"].open) {
      elements["winner-dialog"].close();
    }
    await renderGame(game, openingTransition(game));
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) {
      handleMissingGame();
    } else {
      showToast(error.message || "The rematch could not be started.");
    }
  } finally {
    setBusy(false);
  }
}

async function leaveOnlineRoom({ returnHome = false } = {}) {
  if (!state.room || state.busy) {
    return;
  }
  const code = state.room.code;
  try {
    await roomApi(`/api/rooms/${encodeURIComponent(code)}/leave`, { method: "POST" });
    handleMissingRoom(isRoomHost() ? "The room was closed." : "You left the room.");
    if (returnHome) {
      clearRoomFromLocation();
      showHome();
    }
  } catch (error) {
    if (error instanceof ApiError && [403, 404].includes(error.status)) {
      handleMissingRoom("The room is no longer available.");
      if (returnHome) {
        clearRoomFromLocation();
        showHome();
      }
    } else {
      showToast(roomErrorText(error, "You could not leave the room."));
    }
  }
}

async function copyInviteLink() {
  const origin = publicInviteOrigin();
  if (!origin) {
    showToast("There is no public link yet. Start the server with ./scripts/uno-online.");
    return;
  }
  try {
    await navigator.clipboard.writeText(origin);
    showToast("Invite link copied.");
  } catch (_error) {
    showToast(`Share this link: ${origin}`);
  }
}

function openOnlineFlow() {
  showOnlineScreen();
  const code = roomCodeFromLocation();
  if (code) {
    elements["join-code-input"].value = code;
  }
  elements["join-code-input"].focus();
}

async function joinRoomFromForm(event) {
  event.preventDefault();
  const code = elements["join-code-input"].value
    .toUpperCase()
    .replace(/[^A-Z]/g, "");
  const name = elements["join-name-input"].value.trim();
  const spectator = elements["join-spectator-input"].checked;
  if (code.length !== ROOM_CODE_LENGTH) {
    elements["online-error"].textContent = "Enter the six-letter room code.";
    elements["online-error"].hidden = false;
    return;
  }
  if (!name) {
    elements["online-error"].textContent = "Enter a display name.";
    elements["online-error"].hidden = false;
    return;
  }
  elements["online-error"].hidden = true;
  elements["join-room-button"].disabled = true;
  try {
    const response = await api(`/api/rooms/${code}/join`, {
      method: "POST",
      body: JSON.stringify({ name, spectator }),
      connectionLabel: "Joining room",
    });
    beginRoomSession(response, name);
  } catch (error) {
    elements["online-error"].textContent = roomErrorText(
      error,
      "The room could not be joined.",
    );
    elements["online-error"].hidden = false;
  } finally {
    elements["join-room-button"].disabled = false;
  }
}

async function hostRoomFromForm(event) {
  event.preventDefault();
  const name = elements["host-name-input"].value.trim();
  if (!name) {
    elements["online-error"].textContent = "Enter a display name.";
    elements["online-error"].hidden = false;
    return;
  }
  elements["online-error"].hidden = true;
  elements["host-room-button"].disabled = true;
  try {
    const response = await api("/api/rooms", {
      method: "POST",
      body: JSON.stringify({ name }),
      connectionLabel: "Creating room",
    });
    beginRoomSession(response, name);
  } catch (error) {
    elements["online-error"].textContent = roomErrorText(
      error,
      "The room could not be created.",
    );
    elements["online-error"].hidden = false;
  } finally {
    elements["host-room-button"].disabled = false;
  }
}

async function resumeStoredRoom(stored) {
  state.online = true;
  state.roomToken = stored.player_token;
  state.roomName = stored.name;
  state.roomEpoch += 1;
  state.roomLastFingerprint = null;
  state.roomViewQueue = Promise.resolve();
  state.roomReconnectAttempt = 0;
  try {
    const view = await roomApi(
      `/api/rooms/${encodeURIComponent(stored.room_code)}`,
    );
    beginRoomSession(
      { ...view, player_token: stored.player_token },
      stored.name,
    );
  } catch (error) {
    if (error instanceof ApiError && [403, 404].includes(error.status)) {
      handleMissingRoom("Your saved room is no longer available.");
    } else {
      state.online = false;
      showOnlineScreen("The room could not be restored. Try again when the server is reachable.");
    }
  }
}

async function loadGame(gameId) {
  showBoardMessage("Restoring the table", "Loading the current round.", {
    loading: true,
  });
  try {
    const game = await api(`/api/games/${encodeURIComponent(gameId)}`);
    await renderGame(game);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) {
      handleMissingGame();
      return;
    }
    showBoardMessage("The local server did not respond", "The current round is still saved in this browser.", {
      actions: true,
    });
  }
}

function handleMissingGame() {
  state.animationToken += 1;
  elements["fx-layer"].replaceChildren();
  storeGameId(null);
  state.game = null;
  state.authoritativeGame = null;
  state.playback = false;
        state.playbackHandEntries = null;
        state.playbackFutureHandIds = new Set();
        state.playbackHiddenHandIds = new Set();
        state.playbackRemovedHandIds = new Set();
        state.playbackOutgoingHandId = null;
  state.handOrder = [];
  state.nextHandId = 0;
  state.pendingPlayedHandId = null;
  state.eventLog = [];
  state.logIdentity = null;
  state.logStamp = null;
  state.logDom = { identity: null, count: 0, hasStart: false };
  if (elements["drawn-dialog"].open) {
    elements["drawn-dialog"].close();
  }
  elements["open-rules-button"].disabled = true;
  showHome();
}

function selectedRadio(name) {
  return document.querySelector(`input[name="${name}"]:checked`).value;
}

function setRadio(name, value) {
  const input = document.querySelector(`input[name="${name}"][value="${value}"]`);
  if (input) {
    input.checked = true;
  }
}

function pointLimitHint(limit) {
  if (!limit) {
    return (
      "Endless: no target score — totals build round after round until " +
      "you decide to stop."
    );
  }
  return (
    `First to ${limit} points wins the match. Each round's winner collects ` +
    "the card points left in every other hand: number cards face value, " +
    "Skip, Reverse and Draw Two 20, Wilds 50."
  );
}

function updateLocalMatchFields() {
  const mode = selectedRadio("match-mode") || "casual";
  const koth = mode === "koth";
  const points = mode === "points";
  elements["local-crown-field"].hidden = !koth;
  elements["local-crown-hint"].hidden = !koth;
  elements["local-point-limit-field"].hidden = !points;
  elements["local-point-limit-hint"].hidden = !points;
  if (points) {
    const endless = elements["local-endless-input"].checked;
    elements["local-point-limit-input"].disabled = endless;
    elements["local-point-limit-hint"].textContent = pointLimitHint(
      endless ? 0 : Number(elements["local-point-limit-input"].value) || 0,
    );
  }
  elements["local-match-mode-hint"].textContent = points
    ? "The official game: rounds are scored, and the first player to reach the point limit wins the match."
    : koth
      ? "Bots off the throne team up against the King. Points come only from winning as King."
      : "Play individual rounds with the normal win condition.";
}

function opponentSpecsFromForm() {
  return Array.from(
    elements["opponent-fields"].querySelectorAll(".opponent-row"),
  ).map((row) => ({
    name: row.querySelector("input").value,
    bot: row.querySelector("select").value,
  }));
}

function moveOpponentRow(index, delta) {
  const specs = opponentSpecsFromForm();
  const target = index + delta;
  if (target < 0 || target >= specs.length) {
    return;
  }
  const [moved] = specs.splice(index, 1);
  specs.splice(target, 0, moved);
  renderOpponentFields(specs);
  const rows = elements["opponent-fields"].querySelectorAll(".opponent-row");
  const movedButton = rows[target].querySelector(`[data-move="${delta}"]`);
  if (movedButton && !movedButton.disabled) {
    movedButton.focus();
  } else {
    rows[target].querySelector("input").focus();
  }
}

function removeOpponentRow(index) {
  const specs = opponentSpecsFromForm();
  if (specs.length <= 1) {
    return;
  }
  specs.splice(index, 1);
  renderOpponentFields(specs);
  const rows = elements["opponent-fields"].querySelectorAll(".opponent-row");
  const focusRow = rows[Math.min(index, rows.length - 1)];
  const removeButton = focusRow.querySelector(".opponent-row__remove");
  if (removeButton && !removeButton.disabled) {
    removeButton.focus();
  } else {
    elements["add-opponent-button"].focus();
  }
}

function addOpponentRow() {
  const specs = opponentSpecsFromForm();
  if (specs.length >= 9) {
    return;
  }
  specs.push({});
  renderOpponentFields(specs);
  const rows = elements["opponent-fields"].querySelectorAll(".opponent-row");
  rows[rows.length - 1].querySelector("input").focus();
}

function createSeatMoveButton(index, delta) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "icon-button opponent-row__move";
  button.dataset.move = String(delta);
  button.textContent = delta < 0 ? "↑" : "↓";
  button.setAttribute(
    "aria-label",
    `Move the seat ${index + 1} opponent ${delta < 0 ? "up" : "down"}`,
  );
  button.addEventListener("click", () => moveOpponentRow(index, delta));
  return button;
}

function updateSeatControls() {
  const shuffled = elements["shuffle-seats-input"].checked;
  elements["opponent-fields"].classList.toggle(
    "opponent-fields--shuffled",
    shuffled,
  );
  const rows = Array.from(
    elements["opponent-fields"].querySelectorAll(".opponent-row"),
  );
  rows.forEach((row, index) => {
    row.querySelectorAll(".opponent-row__move").forEach((button) => {
      const delta = Number(button.dataset.move);
      const edge = delta < 0 ? index === 0 : index === rows.length - 1;
      button.disabled = shuffled || edge;
    });
  });
}

function createSeatRemoveButton(index, removable) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "icon-button opponent-row__remove";
  button.textContent = "✕";
  button.setAttribute("aria-label", `Remove the seat ${index + 1} opponent`);
  button.disabled = !removable;
  button.addEventListener("click", () => removeOpponentRow(index));
  return button;
}

function renderOpponentFields(specs) {
  elements["opponent-fields"].replaceChildren();
  const defaults = ["greedy", "aggressive", "defensive", "color", "random"];
  specs.forEach((spec, index) => {
    const row = document.createElement("div");
    row.className = "opponent-row";
    row.setAttribute("role", "group");
    row.setAttribute("aria-label", `Seat ${index + 1} opponent`);

    const seat = document.createElement("span");
    seat.className = "opponent-row__seat";
    seat.textContent = String(index + 1);
    seat.setAttribute("aria-hidden", "true");

    const nameField = document.createElement("label");
    nameField.className = "field opponent-row__name";
    const nameTitle = document.createElement("span");
    nameTitle.textContent = "Name";
    const nameInput = document.createElement("input");
    nameInput.type = "text";
    nameInput.name = `bot-name-${index + 1}`;
    nameInput.maxLength = 24;
    nameInput.autocomplete = "off";
    nameInput.value =
      typeof spec.name === "string" && spec.name !== ""
        ? spec.name
        : `Bot ${index + 1}`;
    nameInput.setAttribute("aria-label", `Seat ${index + 1} opponent name`);
    nameField.append(nameTitle, nameInput);

    const botField = document.createElement("label");
    botField.className = "field opponent-row__bot";
    const botTitle = document.createElement("span");
    botTitle.textContent = "Strategy";
    const select = document.createElement("select");
    select.name = `bot-${index + 1}`;
    select.setAttribute("aria-label", `Seat ${index + 1} opponent strategy`);
    for (const botName of state.meta.bots) {
      const option = document.createElement("option");
      option.value = botName;
      option.textContent = botLabel(botName);
      select.append(option);
    }
    select.value = spec.bot || defaults[index % defaults.length] || state.meta.bots[0];
    botField.append(botTitle, select);

    const reorder = document.createElement("div");
    reorder.className = "opponent-row__reorder";
    reorder.append(
      createSeatMoveButton(index, -1),
      createSeatMoveButton(index, 1),
      createSeatRemoveButton(index, specs.length > 1),
    );

    row.append(seat, nameField, botField, reorder);
    elements["opponent-fields"].append(row);
  });
  elements["add-opponent-button"].disabled = specs.length >= 9;
  updateSeatControls();
}

function applyHouseRules() {
  // The house rules are the defaults; there is no preset picker anymore.
  elements["deck-rule-input"].value = "infinite";
  elements["num-decks-input"].value = "1";
  elements["stacking-rule-input"].value = "same";
  elements["wd4-rule-input"].value = "always";
  elements["draw-rule-input"].value = "force-play";
  elements["hand-size-input"].value = "7";
  setDeckEditorWeights(elements["deck-editor-grid"], null);
  updateDeckFields();
}

function updateDeckFields() {
  const finite = elements["deck-rule-input"].value === "finite";
  elements["num-decks-field"].hidden = !finite;
  updateDeckEditorHint(elements["deck-editor-hint"], finite);
}

function payloadFromForm() {
  const humanName = elements["human-name-input"].value.trim();
  const matchMode = selectedRadio("match-mode") || "casual";
  const payload = {
    bots: opponentSpecsFromForm().map((spec) => {
      const trimmed = spec.name.trim();
      return { name: trimmed === "" ? null : trimmed, bot: spec.bot };
    }),
    human_name: humanName === "" ? null : humanName,
    shuffle_seats: elements["shuffle-seats-input"].checked,
    match_mode: matchMode,
    crown_rule: elements["local-crown-input"].value,
    deck: elements["deck-rule-input"].value,
    decks: Number(elements["num-decks-input"].value),
    stacking: elements["stacking-rule-input"].value,
    wd4: elements["wd4-rule-input"].value,
    draw_rule: elements["draw-rule-input"].value,
    hand_size: readWholeNumber(
      elements["hand-size-input"],
      1,
      50,
      "Starting hand",
    ),
  };
  const { weights, error } = readDeckEditorWeights(
    elements["deck-editor-grid"],
    { finiteDeck: payload.deck === "finite" },
  );
  if (error) {
    throw new Error(error);
  }
  if (weights) {
    payload.card_weights = weights;
  }
  if (matchMode === "points") {
    payload.point_limit = elements["local-endless-input"].checked
      ? 0
      : readWholeNumber(
          elements["local-point-limit-input"],
          1,
          1_000_000,
          "Point limit",
        );
  }
  return payload;
}

function payloadFromGame() {
  const game = state.game;
  return {
    bots: cyclicPlayersFromHuman(game)
      .filter((player) => player.kind === "bot")
      .map((player) => ({ name: player.name, bot: player.bot_name })),
    human_name: game.players[game.human_seat]?.name || null,
    shuffle_seats: Boolean(state.lastPayload && state.lastPayload.shuffle_seats),
    match_mode: game.match?.mode || "casual",
    crown_rule: game.match?.crown_rule || "rotation",
    point_limit: game.match?.point_limit ?? null,
    deck: game.rules.deck_rule,
    decks: game.rules.num_decks,
    stacking: {
      off: "off",
      same_type: "same",
      any_draw: "any",
    }[game.rules.stacking_rule],
    wd4: {
      always_playable: "always",
      no_color_match: "strict",
    }[game.rules.wd4_rule],
    draw_rule: {
      draw_one_force_play: "force-play",
      draw_one_may_play: "may-play",
      draw_one_pass: "end-turn",
      draw_to_match: "until-playable",
    }[game.rules.draw_rule],
    hand_size: game.rules.hand_size ?? 7,
    card_weights: game.rules.card_weights || null,
  };
}

function prefillSetupFromGame() {
  if (!state.game) {
    return;
  }
  const payload = payloadFromGame();
  elements["human-name-input"].value = payload.human_name || "You";
  renderOpponentFields(payload.bots);
  elements["shuffle-seats-input"].checked = Boolean(payload.shuffle_seats);
  updateSeatControls();
  setRadio("match-mode", payload.match_mode);
  elements["local-crown-input"].value = payload.crown_rule;
  elements["local-endless-input"].checked =
    payload.match_mode === "points" && !payload.point_limit;
  elements["local-point-limit-input"].value = String(
    payload.point_limit || 500,
  );
  updateLocalMatchFields();
  elements["deck-rule-input"].value = payload.deck;
  elements["num-decks-input"].value = String(payload.decks);
  elements["stacking-rule-input"].value = payload.stacking;
  elements["wd4-rule-input"].value = payload.wd4;
  elements["draw-rule-input"].value = payload.draw_rule;
  elements["hand-size-input"].value = String(payload.hand_size ?? 7);
  setDeckEditorWeights(
    elements["deck-editor-grid"],
    payload.card_weights || null,
  );
  elements["show-log-input"].checked = !state.logHidden;
  updateDeckFields();
}

function openSetup(prefill = true) {
  elements["setup-error"].hidden = true;
  elements["close-setup-button"].hidden = !state.game;
  if (prefill && state.game) {
    prefillSetupFromGame();
  } else {
    elements["show-log-input"].checked = !state.logHidden;
    updateLocalMatchFields();
  }
  if (setupPager) {
    setupPager.show(0);
  }
  if (!elements["setup-dialog"].open) {
    elements["setup-dialog"].showModal();
  }
}

async function startGame(payload) {
  setBusy(true);
  elements["setup-error"].hidden = true;
  const previousGameId = state.game ? state.game.game_id : null;
  try {
    const game = await api("/api/games", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    state.lastPayload = { ...payload };
    state.winnerKey = null;
    state.handOrder = [];
    state.nextHandId = 0;
    // The overlays must close on the create response itself; renderGame can
    // spend seconds replaying the opening playback behind a modal otherwise.
    if (elements["setup-dialog"].open) {
      elements["setup-dialog"].close();
    }
    if (elements["winner-dialog"].open) {
      elements["winner-dialog"].close();
    }
    if (previousGameId && previousGameId !== game.game_id) {
      api(`/api/games/${encodeURIComponent(previousGameId)}`, { method: "DELETE" }).catch(
        () => undefined,
      );
    }
    await renderGame(game, openingTransition(game));
  } catch (error) {
    elements["setup-error"].textContent = error.message || "The game could not be created.";
    elements["setup-error"].hidden = false;
  } finally {
    setBusy(false);
  }
}

function openSettings() {
  elements["settings-show-log-input"].checked = !state.logHidden;
  applyTheme();
  applyAnimationSettings();
  if (settingsPager) {
    settingsPager.show(0);
  }
  if (!elements["settings-dialog"].open) {
    elements["settings-dialog"].showModal();
  }
}

function exitFromHome() {
  elements["home-exit-note"].hidden = false;
  window.close();
}

function bindEvents() {
  buildDeckEditor(elements["deck-editor-grid"]);
  buildDeckEditor(elements["lobby-deck-editor-grid"]);
  updateDeckEditorHint(elements["deck-editor-hint"], false);
  updateDeckEditorHint(elements["lobby-deck-editor-hint"], false);
  setupPager = createPager("setup", elements["setup-dialog"], [
    "Players",
    "Match",
    "Advanced",
  ]);
  settingsPager = createPager("settings", elements["settings-dialog"], [
    "Appearance",
    "Animations",
  ]);

  elements["setup-form"].addEventListener("submit", (event) => {
    event.preventDefault();
    try {
      setLogHidden(!elements["show-log-input"].checked);
      startGame(payloadFromForm());
    } catch (error) {
      elements["setup-error"].textContent = error.message;
      elements["setup-error"].hidden = false;
    }
  });

  elements["add-opponent-button"].addEventListener("click", addOpponentRow);
  elements["shuffle-seats-input"].addEventListener("change", updateSeatControls);
  document.querySelectorAll('input[name="match-mode"]').forEach((input) => {
    input.addEventListener("change", updateLocalMatchFields);
  });
  elements["local-point-limit-input"].addEventListener(
    "change",
    updateLocalMatchFields,
  );
  elements["local-endless-input"].addEventListener(
    "change",
    updateLocalMatchFields,
  );
  elements["deck-rule-input"].addEventListener("change", updateDeckFields);
  elements["deck-editor-reset"].addEventListener("click", () =>
    setDeckEditorWeights(elements["deck-editor-grid"], null),
  );
  elements["reset-rules-button"].addEventListener("click", applyHouseRules);

  elements["draw-button"].addEventListener("click", () => submitAction(elements["draw-button"].dataset.actionId));
  elements["draw-pile"].addEventListener("click", () => submitAction(elements["draw-pile"].dataset.actionId));
  elements["pass-button"].addEventListener("click", () => submitAction(elements["pass-button"].dataset.actionId));

  elements["home-new-game-button"].addEventListener("click", () => openSetup(false));
  elements["home-online-button"].addEventListener("click", openOnlineFlow);
  elements["home-settings-button"].addEventListener("click", openSettings);
  elements["open-settings-button"].addEventListener("click", openSettings);
  elements["identity-chip"].addEventListener("click", openRenameDialog);
  elements["rename-form"].addEventListener("submit", submitRename);
  elements["rename-cancel-button"].addEventListener("click", () => {
    elements["rename-dialog"].close();
  });
  elements["home-button"].addEventListener("click", returnToHome);
  elements["home-link"].addEventListener("click", goToMainMenu);
  elements["home-exit-button"].addEventListener("click", exitFromHome);
  elements["home-return-button"].addEventListener("click", () => {
    elements["home-exit-note"].hidden = true;
  });
  elements["online-back-button"].addEventListener("click", showHome);
  elements["join-room-form"].addEventListener("submit", joinRoomFromForm);
  elements["host-room-form"].addEventListener("submit", hostRoomFromForm);
  elements["join-code-input"].addEventListener("input", (event) => {
    event.target.value = event.target.value
      .toUpperCase()
      .replace(/[^A-Z]/g, "")
      .slice(0, ROOM_CODE_LENGTH);
  });
  elements["copy-link-button"].addEventListener("click", copyInviteLink);
  elements["copy-invite-button"].addEventListener("click", copyInviteLink);
  elements["lobby-leave-button"].addEventListener("click", leaveOnlineRoom);
  elements["lobby-start-button"].addEventListener("click", startRoomRound);
  elements["lobby-add-bot-button"].addEventListener("click", () => {
    if (!state.room || state.room.players.length >= 10) {
      return;
    }
    const layout = lobbyLayoutFromDom();
    layout.push({ kind: "bot", bot: "greedy", name: null });
    configureRoomFromLobby(layout);
  });
  document.querySelectorAll('input[name="lobby-mode"]').forEach((input) => {
    input.addEventListener("change", () => configureRoomFromLobby());
  });
  [
    "lobby-crown-input",
    "lobby-point-limit-input",
    "lobby-endless-input",
    "lobby-seat-order-input",
    "lobby-deck-input",
    "lobby-decks-input",
    "lobby-stacking-input",
    "lobby-wd4-input",
    "lobby-draw-input",
    "lobby-hand-size-input",
  ].forEach((id) => {
    elements[id].addEventListener("change", () => {
      updateLobbyDeckFields();
      configureRoomFromLobby();
    });
  });
  elements["lobby-deck-editor-grid"].addEventListener("change", () =>
    configureRoomFromLobby(),
  );
  elements["lobby-deck-editor-reset"].addEventListener("click", () => {
    if (!isRoomHost() || state.roomSetupBusy) {
      return;
    }
    setDeckEditorWeights(elements["lobby-deck-editor-grid"], null);
    configureRoomFromLobby();
  });
  elements["leave-room-button"].addEventListener("click", leaveOnlineRoom);
  elements["close-setup-button"].addEventListener("click", () => elements["setup-dialog"].close());
  elements["retry-button"].addEventListener("click", () => {
    const gameId = readStoredGameId();
    if (gameId) {
      loadGame(gameId);
    } else {
      initialize();
    }
  });
  elements["recover-button"].addEventListener("click", () => openSetup(false));

  elements["open-rules-button"].addEventListener("click", () => {
    if (state.game && !elements["rules-dialog"].open) {
      elements["rules-dialog"].showModal();
    }
  });
  const openPointsDialog = () => {
    if (!elements["points-dialog"].open) {
      elements["points-dialog"].showModal();
    }
  };
  elements["points-guide-button"].addEventListener("click", openPointsDialog);
  elements["round-summary-values-button"].addEventListener(
    "click",
    openPointsDialog,
  );
  elements["close-points-button"].addEventListener("click", () =>
    elements["points-dialog"].close(),
  );
  elements["winner-continue-button"].addEventListener("click", () => {
    state.winnerStep = "totals";
    renderWinner();
  });
  elements["toggle-log-button"].addEventListener("click", () => setLogHidden(!state.logHidden));
  elements["close-rules-button"].addEventListener("click", () => elements["rules-dialog"].close());
  elements["drawn-dialog"].addEventListener("cancel", (event) => {
    event.preventDefault();
  });
  elements["drawn-dialog"].addEventListener("close", () => {
    state.drawnFocusOpen = false;
    delete elements.app.dataset.drawnFocus;
    if (state.game) {
      renderHand();
      renderControls();
    }
    if (!elements["draw-pile"].disabled) {
      elements["draw-pile"].focus();
    } else if (state.game) {
      elements["game-table"].focus();
    }
  });
  elements["close-color-button"].addEventListener("click", () => elements["color-dialog"].close());
  elements["color-dialog"].addEventListener("close", () => {
    state.colorChoiceOpen = false;
    delete elements.app.dataset.colorChoice;
    if (state.game) {
      renderHand();
      renderControls();
    }
    if (state.wildTrigger) {
      state.wildTrigger.focus();
      state.wildTrigger = null;
    }
  });

  elements["settings-form"].addEventListener("submit", (event) => {
    event.preventDefault();
    setLogHidden(!elements["settings-show-log-input"].checked);
    setAnimationSettings(
      elements["settings-anim-instant-input"].checked,
      elements["settings-anim-speed-input"].value,
    );
    elements["settings-dialog"].close();
  });
  elements["settings-anim-speed-input"].addEventListener("input", (event) => {
    elements["settings-anim-speed-label"].textContent = animationSpeedLabel(
      Number(event.target.value),
    );
  });
  elements["settings-theme-control"].addEventListener("change", (event) => {
    if (event.target.name === "theme") {
      setTheme(event.target.value);
    }
  });
  elements["close-settings-button"].addEventListener("click", () => {
    elements["settings-dialog"].close();
  });

  elements["play-again-button"].addEventListener("click", () => {
    if (state.online) {
      rematchRoom();
      return;
    }
    if (["koth", "points"].includes(state.game?.match?.mode)) {
      // Match modes carry scores across deals; the server's rematch keeps
      // (or, once a match is won, resets) the running scoreboard.
      rematchLocalGame();
      return;
    }
    const payload = state.lastPayload || payloadFromGame();
    startGame({ ...payload });
  });
  elements["change-setup-button"].addEventListener("click", () => {
    elements["winner-dialog"].close();
    openSetup(true);
  });
  elements["winner-leave-button"].addEventListener("click", leaveOnlineRoom);
  elements["winner-home-button"].addEventListener("click", returnToHome);
  elements["winner-claim-seat-button"].addEventListener("click", () => {
    // The button flips between claiming a seat and sitting out; its current
    // target role is stamped on the element as it renders.
    changeRoomRole(
      elements["winner-claim-seat-button"].dataset.role || "player",
    );
  });
  elements["spectator-perspective-input"].addEventListener(
    "change",
    setSpectatorPerspective,
  );
  window.addEventListener("online", () => {
    if (state.online) {
      resyncRoom();
      if (!state.roomSocket) {
        connectRoomSocket();
      }
      return;
    }
    const gameId = readStoredGameId();
    if (gameId) {
      loadGame(gameId);
    }
  });
  window.addEventListener("offline", () => setConnection("offline", "Server unavailable"));
}

async function initialize() {
  setConnection("connecting", "Connecting");
  showBoardMessage("Setting the table", "Connecting to the local game service.", {
    loading: true,
  });
  try {
    state.meta = await api("/api/meta");
    renderOpponentFields([{}]);
    applyHouseRules();
    applyLogVisibility();
    const storedRoom = readStoredRoom();
    if (storedRoom) {
      await resumeStoredRoom(storedRoom);
      return;
    }
    if (roomCodeFromLocation()) {
      openOnlineFlow();
      return;
    }
    const gameId = readStoredGameId();
    if (gameId) {
      await loadGame(gameId);
    } else {
      showHome();
    }
  } catch (error) {
    showBoardMessage("The local server did not respond", "Check the server and try again.", {
      actions: true,
    });
  }
}

applyTheme();
applyAnimationSettings();
bindEvents();
initialize();
