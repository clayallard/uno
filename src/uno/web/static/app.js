"use strict";

const STORAGE_KEY = "uno.local.game-id.v1";
const LOG_VISIBILITY_KEY = "uno.local.log-hidden.v1";
const ANIMATION_INSTANT_KEY = "uno.local.animation-instant.v1";
const ANIMATION_SPEED_KEY = "uno.local.animation-speed.v1";
const BASE_FLIGHT_DURATION_MS = 500;
const MIN_ANIMATION_SPEED = 0.5;
const MAX_ANIMATION_SPEED = 2;
const MAX_FLIGHT_CARDS_PER_RESPONSE = 24;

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
  game: null,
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
  transition: null,
  animationInstant: readStoredAnimationInstant(),
  animationSpeed: readStoredAnimationSpeed(),
  animationToken: 0,
};

const elements = Object.fromEntries(
  [
    "app",
    "connection-status",
    "connection-label",
    "open-rules-button",
    "toggle-log-button",
    "toggle-log-label",
    "open-settings-button",
    "new-game-button",
    "home-screen",
    "play-layout",
    "home-new-game-button",
    "home-online-button",
    "home-settings-button",
    "home-exit-button",
    "home-exit-note",
    "home-return-button",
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
    "turn-banner",
    "turn-label",
    "active-color",
    "active-color-label",
    "direction-status",
    "direction-label",
    "penalty-status",
    "penalty-count",
    "draw-pile",
    "draw-pile-count",
    "discard-pile",
    "action-prompt",
    "turn-count",
    "human-turn-label",
    "hand-count",
    "pass-button",
    "draw-button",
    "draw-button-label",
    "hand",
    "event-count",
    "event-log",
    "setup-dialog",
    "setup-form",
    "close-setup-button",
    "setup-error",
    "add-opponent-button",
    "opponent-fields",
    "shuffle-seats-input",
    "seed-input",
    "deck-rule-input",
    "num-decks-field",
    "num-decks-input",
    "stacking-rule-input",
    "wd4-rule-input",
    "draw-rule-input",
    "show-log-input",
    "reset-rules-button",
    "start-game-button",
    "color-dialog",
    "close-color-button",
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
    "play-again-button",
    "change-setup-button",
    "rules-dialog",
    "close-rules-button",
    "rules-list",
    "settings-dialog",
    "settings-form",
    "settings-show-log-input",
    "settings-anim-instant-input",
    "settings-anim-speed-input",
    "settings-anim-speed-label",
    "close-settings-button",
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
  const headers = { Accept: "application/json", ...(options.headers || {}) };
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  let response;
  try {
    response = await fetch(path, { ...options, headers });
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
  setConnection("online", "Local server");
  return payload;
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

function readStoredLogHidden() {
  try {
    return window.localStorage.getItem(LOG_VISIBILITY_KEY) === "true";
  } catch (_error) {
    return false;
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
  if (state.game) {
    // Cancelling a mid-flight playback must not strand the intermediate
    // board; rerender the authoritative server view.
    void renderGame(state.game);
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

function showHome() {
  elements["home-screen"].hidden = false;
  elements["play-layout"].hidden = true;
  elements.app.dataset.view = "home";
  elements["open-rules-button"].disabled = true;
  elements["toggle-log-button"].disabled = true;
}

function showPlayLayout() {
  elements["home-screen"].hidden = true;
  elements["play-layout"].hidden = false;
}

function isActionLocked() {
  return state.busy || state.colorChoiceOpen || state.drawnFocusOpen;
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

function cyclicPlayersFromHuman(game) {
  const count = game.players.length;
  const ordered = [];
  for (let offset = 1; offset < count; offset += 1) {
    ordered.push(game.players[(game.human_seat + offset) % count]);
  }
  return ordered;
}

function renderSeats(game = state.game) {
  const players = [game.players[game.human_seat], ...cyclicPlayersFromHuman(game)];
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
    const count = document.createElement("span");
    count.className = "seat__count";
    count.textContent = `${player.card_count} ${player.card_count === 1 ? "card" : "cards"}`;
    const description = [
      player.name,
      player.kind === "bot" ? `${botLabel(player.bot_name)} strategy` : "",
      count.textContent,
      player.is_current ? "current turn" : "",
      player.is_winner ? "winner" : "",
    ]
      .filter(Boolean)
      .join(", ");
    seat.setAttribute("aria-label", description);
    seat.append(cards, name, count);
    elements.seats.append(seat);
  });
}

function actionPromptText(game) {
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

function renderTable(game = state.game) {
  const humanTurn =
    game.current_player === game.human_seat && game.status === "playing";

  elements["board-message"].hidden = true;
  elements["table-content"].hidden = false;
  elements["game-table"].setAttribute("aria-busy", String(state.busy));
  elements.app.dataset.view = game.status;
  renderSeats(game);

  let turnAnnouncement = "Round complete";
  if (game.status === "playing") {
    turnAnnouncement = humanTurn
      ? "Your turn"
      : `${playerName(game.current_player)}'s turn`;
  }
  elements["turn-label"].textContent = turnAnnouncement;
  elements["human-turn-label"].textContent = turnAnnouncement;

  updateActiveColorDisplay(game.active_color);
  updateDirectionDisplay(game.direction);
  updatePenaltyDisplay(game.pending_draw);
  elements["draw-pile-count"].textContent =
    game.draw_pile_size === null ? "" : `(${game.draw_pile_size})`;
  elements["turn-count"].textContent = String(game.turn_count);
  elements["action-prompt"].textContent = actionPromptText(game);

  renderDiscardCard(game.top_card, game.active_color);
}

function updateActiveColorDisplay(color) {
  elements["active-color"].dataset.color = color || "any";
  elements["active-color-label"].textContent = color
    ? `${COLOR_NAMES[color]} active`
    : "Any color";
}

function updateDirectionDisplay(direction) {
  elements["direction-status"].dataset.direction = String(direction);
  elements["direction-label"].textContent =
    direction === 1 ? "Clockwise" : "Counterclockwise";
}

function updatePenaltyDisplay(pending) {
  elements["penalty-status"].hidden = pending === 0;
  elements["penalty-count"].textContent = String(pending);
}

function updateCurrentActor(seat) {
  elements.seats.querySelectorAll(".seat").forEach((pod) => {
    pod.dataset.current = String(Number(pod.dataset.seat) === seat);
  });
  const label =
    seat === state.game.human_seat ? "Your turn" : `${playerName(seat)}'s turn`;
  elements["turn-label"].textContent = label;
  elements["human-turn-label"].textContent = label;
  elements["action-prompt"].textContent = label;
}

function updateSeatCount(seat, count) {
  const pod = elements.seats.querySelector(`.seat[data-seat="${String(seat)}"]`);
  if (pod) {
    const text = `${count} ${count === 1 ? "card" : "cards"}`;
    pod.querySelector(".seat__count").textContent = text;
  }
  if (seat === state.game.human_seat) {
    elements["hand-count"].textContent = String(count);
  }
}

function markWinnerSeat(seat) {
  elements.seats.querySelectorAll(".seat").forEach((pod) => {
    pod.dataset.current = "false";
    pod.dataset.winner = String(Number(pod.dataset.seat) === seat);
  });
  elements["turn-label"].textContent = "Round complete";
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

function applyHandWildHighlight(color) {
  elements.hand.querySelectorAll(".hand-card").forEach((wrapper) => {
    const cardColor = (wrapper.dataset.cardKey || "").split("|")[1];
    const match = Boolean(color) && cardColor === color;
    wrapper.classList.toggle("hand-card--wild-match", match);
    if (match) {
      wrapper.dataset.matchColor = color;
    } else {
      delete wrapper.dataset.matchColor;
    }
  });
}

function orderedHand(hand) {
  const unmatched = hand.map((card) => ({ card, key: cardKey(card), used: false }));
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
  return retained;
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
  const playsByCard = new Map();
  for (const action of game.legal_actions) {
    if (action.kind !== "play") {
      continue;
    }
    const key = cardKey(action.card);
    if (!playsByCard.has(key)) {
      playsByCard.set(key, []);
    }
    playsByCard.get(key).push(action);
  }

  const hand = orderedHand(game.hand);
  const introduced = introducedHandIds(hand);
  const concealed = new Set(introduced);
  // While the acknowledge overlay owns the drawn card, or while a kept card
  // is still flying back into the hand, its hand slot stays invisible. The
  // count label only excludes cards whose draw has not landed yet.
  if (drawnFocusActive()) {
    const focusId = latestHandOrderIdFor(game.drawn_card);
    if (focusId) {
      concealed.add(focusId);
    }
  } else if (state.transition && state.transition.keptCard && state.transition.keptCard.handId) {
    concealed.add(state.transition.keptCard.handId);
  }
  elements.hand.replaceChildren();
  elements["hand-count"].textContent = String(
    game.hand.length - introduced.size,
  );
  if (hand.length === 0) {
    const empty = document.createElement("p");
    empty.className = "hand__empty";
    empty.textContent = "No cards";
    elements.hand.append(empty);
    return;
  }

  // During animated playback the visible board is the pre-action view, so
  // the wild-color highlight starts from it too; onLand advances it later.
  const indicatorColor = declaredWildColor(
    state.transition ? state.transition.previousGame : game,
  );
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
    wrapper.setAttribute("aria-label", `${cardLabel(entry.card)}. Drag to reorder.`);
    bindHandDrag(wrapper, entry.id);
    wrapper.append(
      createCard(entry.card, {
        actions: playsByCard.get(entry.key) || [],
        interactive: true,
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

function renderEvents(events = state.game.events) {
  const wasAtBottom =
    elements["event-log"].scrollHeight -
      elements["event-log"].scrollTop -
      elements["event-log"].clientHeight <
    24;
  elements["event-log"].replaceChildren();
  if (events.length === 0) {
    const empty = document.createElement("li");
    empty.className = "event-log__empty";
    empty.textContent = "No moves yet";
    elements["event-log"].append(empty);
  } else {
    for (const event of events) {
      elements["event-log"].append(renderEvent(event));
    }
  }
  setEventCount(events.length);
  if (wasAtBottom) {
    elements["event-log"].scrollTop = elements["event-log"].scrollHeight;
  }
}

function appendLogEvent(event) {
  const log = elements["event-log"];
  const empty = log.querySelector(".event-log__empty");
  if (empty) {
    empty.remove();
  }
  log.append(renderEvent(event));
  setEventCount(log.children.length);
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
  if (!transition || transition.action?.kind !== "draw") {
    return [];
  }
  const previousCounts = new Map();
  for (const card of transition.previousHand || []) {
    const key = cardKey(card);
    previousCounts.set(key, (previousCounts.get(key) || 0) + 1);
  }
  const unmatched = game.hand.map((card) => ({ card, key: cardKey(card), used: false }));
  const added = [];
  for (const entry of state.handOrder) {
    const match = unmatched.find(
      (candidate) => !candidate.used && candidate.key === entry.key,
    );
    if (!match) {
      continue;
    }
    match.used = true;
    const remaining = previousCounts.get(entry.key) || 0;
    if (remaining > 0) {
      previousCounts.set(entry.key, remaining - 1);
    } else {
      added.push({ ...entry, card: match.card });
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

async function playRecentEvents(events, transition, token) {
  if (
    state.animationInstant ||
    token !== state.animationToken ||
    !events ||
    events.length === 0
  ) {
    return;
  }

  const game = state.game;
  const humanSeat = game.human_seat;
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
  const stageCard = drawnFocusActive() ? game.drawn_card : null;

  if (transition.openingCard) {
    flightCount += 1;
    await runCardFlight(transition.openingCard, pointForElement(drawPile), discardPile, {
      onLand: () => {
        renderDiscardCard(transition.openingCard);
        updateActiveColorDisplay(transition.openingCard.color);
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
          renderDiscardCard(event.card, event.declared_color || null);
          applyHandWildHighlight(isWildCard(event.card) ? event.declared_color : null);
          updateSeatCount(event.player, nextCount);
          updateActiveColorDisplay(event.declared_color || event.card.color);
          updatePenaltyDisplay(landedPending);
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
        const entry = isHuman ? addedHandEntries[addedHandIndex++] : null;
        const nextCount = (counts.get(event.player) || 0) + 1;
        counts.set(event.player, nextCount);
        // The just-drawn playable card flies to the screen center and stays
        // there while the acknowledge overlay opens around it; the hand copy
        // remains concealed until the card is played or kept.
        const stageBound = isHuman && stageCard && entry && index === count - 1;
        staged = staged || Boolean(stageBound);
        flightCount += 1;
        await runCardFlight(
          isHuman && entry ? entry.card : null,
          isHuman && transition.sourcePoint
            ? transition.sourcePoint
            : pointForElement(drawPile),
          stageBound
            ? drawnStagePoint()
            : isHuman
              ? handCardElement(entry)
              : seatCards(event.player),
          {
            hidden: !isHuman,
            landScale: stageBound ? 1.5 : 1,
            persist: stageBound,
            onLand: () => {
              if (entry && !stageBound) {
                revealHandCard(entry.id);
              }
              updateSeatCount(event.player, nextCount);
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
  const disabled = isActionLocked() || state.game.status !== "playing";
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
    return;
  }
  const winner = state.game.players.find((player) => player.seat === state.game.winner);
  const humanWon = state.game.status === "won";
  elements["winner-mark"].textContent = humanWon ? "1" : "U";
  elements["winner-title"].textContent = humanWon ? "You won" : `${winner.name} won`;
  elements["winner-detail"].textContent = humanWon
    ? `You finished in ${state.game.turn_count} moves.`
    : "The round is complete.";
  const winnerKey = `${state.game.game_id}:${state.game.revision}`;
  if (state.winnerKey !== winnerKey && !elements["winner-dialog"].open) {
    state.winnerKey = winnerKey;
    elements["winner-dialog"].showModal();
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
    players: previous.players,
    top_card: previous.top_card,
    active_color: previous.active_color,
    direction: previous.direction,
    pending_draw: previous.pending_draw,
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
  const recentEvents = transition ? game.recent_events : [];
  const animate = Boolean(
    transition && recentEvents.length > 0 && !state.animationInstant,
  );
  state.transition = animate ? transition : null;
  state.game = game;
  if (animate && elements["drawn-dialog"].open) {
    elements["drawn-dialog"].close();
  }
  state.drawnFocusOpen = animate ? false : drawnFocusActive();
  showPlayLayout();
  storeGameId(game.game_id);
  elements["open-rules-button"].disabled = false;
  elements["toggle-log-button"].disabled = false;
  elements["close-setup-button"].hidden = false;
  applyLogVisibility();
  if (animate) {
    // The table first shows the board as it was before the action; playback
    // then advances counts, statuses, and the log as each flight lands.
    renderTable(playbackStartView(game, transition));
    renderHand();
    renderEvents(game.events.slice(0, game.events.length - recentEvents.length));
  } else {
    renderTable();
    renderHand();
    renderEvents();
  }
  renderControls();
  renderRules();
  state.transition = null;

  if (animate) {
    await playRecentEvents(recentEvents, transition, animationToken);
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
  renderWinner();
  renderControls();
}

async function submitAction(actionId, { playedHandId = null } = {}) {
  if (state.busy || !state.game || !actionId) {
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
    sourcePoint: sourcePointForAction(action, playedHandId),
  };
  setBusy(true);
  try {
    const game = await api(`/api/games/${encodeURIComponent(state.game.game_id)}/actions`, {
      method: "POST",
      body: JSON.stringify({
        revision: state.game.revision,
        action_id: actionId,
      }),
    });
    if (playedHandId !== null) {
      state.handOrder = state.handOrder.filter((entry) => entry.id !== playedHandId);
    }
    await renderGame(game, transition);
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
    setBusy(false, { rerenderHand: true });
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
  state.handOrder = [];
  state.nextHandId = 0;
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

function applyPreset(preset) {
  const official = preset === "official";
  elements["deck-rule-input"].value = official ? "finite" : "infinite";
  elements["num-decks-input"].value = "1";
  elements["stacking-rule-input"].value = official ? "off" : "same";
  elements["wd4-rule-input"].value = official ? "strict" : "always";
  elements["draw-rule-input"].value = official ? "may-play" : "force-play";
  updateDeckFields();
}

function updateDeckFields() {
  elements["num-decks-field"].hidden = elements["deck-rule-input"].value !== "finite";
}

function payloadFromForm() {
  const seedText = elements["seed-input"].value.trim();
  const seed = seedText === "" ? null : Number(seedText);
  if (seed !== null && !Number.isSafeInteger(seed)) {
    throw new Error("Seed must be a whole number in the supported range.");
  }
  return {
    bots: opponentSpecsFromForm().map((spec) => {
      const trimmed = spec.name.trim();
      return { name: trimmed === "" ? null : trimmed, bot: spec.bot };
    }),
    shuffle_seats: elements["shuffle-seats-input"].checked,
    seed,
    preset: selectedRadio("preset"),
    deck: elements["deck-rule-input"].value,
    decks: Number(elements["num-decks-input"].value),
    stacking: elements["stacking-rule-input"].value,
    wd4: elements["wd4-rule-input"].value,
    draw_rule: elements["draw-rule-input"].value,
  };
}

function payloadFromGame() {
  const game = state.game;
  return {
    bots: cyclicPlayersFromHuman(game)
      .filter((player) => player.kind === "bot")
      .map((player) => ({ name: player.name, bot: player.bot_name })),
    shuffle_seats: Boolean(state.lastPayload && state.lastPayload.shuffle_seats),
    seed: null,
    preset: "default",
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
  };
}

function prefillSetupFromGame() {
  if (!state.game) {
    return;
  }
  const payload = payloadFromGame();
  renderOpponentFields(payload.bots);
  elements["shuffle-seats-input"].checked = Boolean(payload.shuffle_seats);
  updateSeatControls();
  setRadio("preset", payload.preset);
  elements["seed-input"].value = "";
  elements["deck-rule-input"].value = payload.deck;
  elements["num-decks-input"].value = String(payload.decks);
  elements["stacking-rule-input"].value = payload.stacking;
  elements["wd4-rule-input"].value = payload.wd4;
  elements["draw-rule-input"].value = payload.draw_rule;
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
    state.lastPayload = { ...payload, seed: null };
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
  applyAnimationSettings();
  if (!elements["settings-dialog"].open) {
    elements["settings-dialog"].showModal();
  }
}

function exitFromHome() {
  elements["home-exit-note"].hidden = false;
  window.close();
}

function bindEvents() {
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
  document.querySelectorAll('input[name="preset"]').forEach((input) => {
    input.addEventListener("change", () => applyPreset(input.value));
  });
  elements["deck-rule-input"].addEventListener("change", updateDeckFields);
  elements["reset-rules-button"].addEventListener("click", () => applyPreset(selectedRadio("preset")));

  elements["draw-button"].addEventListener("click", () => submitAction(elements["draw-button"].dataset.actionId));
  elements["draw-pile"].addEventListener("click", () => submitAction(elements["draw-pile"].dataset.actionId));
  elements["pass-button"].addEventListener("click", () => submitAction(elements["pass-button"].dataset.actionId));

  elements["new-game-button"].addEventListener("click", () => openSetup(true));
  elements["home-new-game-button"].addEventListener("click", () => openSetup(false));
  elements["home-settings-button"].addEventListener("click", openSettings);
  elements["open-settings-button"].addEventListener("click", openSettings);
  elements["home-exit-button"].addEventListener("click", exitFromHome);
  elements["home-return-button"].addEventListener("click", () => {
    elements["home-exit-note"].hidden = true;
  });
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
  elements["close-settings-button"].addEventListener("click", () => {
    elements["settings-dialog"].close();
  });

  elements["play-again-button"].addEventListener("click", () => {
    const payload = state.lastPayload || payloadFromGame();
    startGame({ ...payload, seed: null });
  });
  elements["change-setup-button"].addEventListener("click", () => {
    elements["winner-dialog"].close();
    openSetup(true);
  });
  window.addEventListener("online", () => {
    const gameId = readStoredGameId();
    if (gameId) {
      loadGame(gameId);
    }
  });
  window.addEventListener("offline", () => setConnection("offline", "Server unavailable"));
}

async function initialize() {
  elements["new-game-button"].disabled = true;
  setConnection("connecting", "Connecting");
  showBoardMessage("Setting the table", "Connecting to the local game service.", {
    loading: true,
  });
  try {
    state.meta = await api("/api/meta");
    elements["new-game-button"].disabled = false;
    renderOpponentFields([{}]);
    applyPreset("default");
    applyLogVisibility();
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

applyAnimationSettings();
bindEvents();
initialize();
