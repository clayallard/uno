"use strict";

const STORAGE_KEY = "uno.local.game-id.v1";
const LOG_VISIBILITY_KEY = "uno.local.log-hidden.v1";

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
  logHidden: readStoredLogHidden(),
  handOrder: [],
  nextHandId: 0,
  draggedHandId: null,
  suppressCardClick: false,
  transition: null,
};

const elements = Object.fromEntries(
  [
    "app",
    "connection-status",
    "connection-label",
    "open-rules-button",
    "toggle-log-button",
    "toggle-log-label",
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
    "opponents",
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
    "player-count-input",
    "opponent-fields",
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
    "close-settings-button",
    "toast-region",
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
  return state.busy || state.colorChoiceOpen;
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
  { actions = [], interactive = false, animation = false } = {},
) {
  const element = document.createElement(interactive ? "button" : "div");
  element.className = `card ${card.color ? `card--${card.color}` : "card--wild"}`;
  if (animation) {
    element.classList.add("card--arriving");
  }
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
        chooseCardAction(actions, element);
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

function chooseCardAction(actions, trigger) {
  if (isActionLocked()) {
    return;
  }
  if (actions.length === 1 && !actions[0].declared_color) {
    submitAction(actions[0].id);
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
    button.addEventListener("click", () => {
      elements["color-dialog"].close();
      submitAction(action.id);
    });
    elements["color-options"].append(button);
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

function renderOpponents() {
  elements.opponents.replaceChildren();
  const bots = state.game.players.filter((entry) => entry.kind === "bot");
  elements.opponents.dataset.count = String(bots.length);
  for (const player of bots) {
    const opponent = document.createElement("div");
    opponent.className = "opponent";
    opponent.setAttribute("role", "group");
    opponent.dataset.current = String(player.is_current);

    const cards = document.createElement("span");
    cards.className = "opponent__cards";
    cards.setAttribute("aria-hidden", "true");
    const name = document.createElement("span");
    name.className = "opponent__name";
    name.textContent = botLabel(player.bot_name);
    const count = document.createElement("span");
    count.className = "opponent__count";
    count.textContent = `${player.card_count} ${player.card_count === 1 ? "card" : "cards"}`;
    opponent.setAttribute(
      "aria-label",
      `${botLabel(player.bot_name)}, ${count.textContent}${player.is_current ? ", current turn" : ""}`,
    );
    opponent.append(cards, name, count);
    elements.opponents.append(opponent);
  }
}

function renderTable() {
  const game = state.game;
  const humanTurn = game.current_player === 0 && game.status === "playing";

  elements["board-message"].hidden = true;
  elements["table-content"].hidden = false;
  elements["game-table"].setAttribute("aria-busy", String(state.busy));
  elements.app.dataset.view = game.status;
  renderOpponents();

  elements["turn-banner"].dataset.human = String(humanTurn);
  elements["turn-label"].textContent = game.status === "playing" ? "Your turn" : "Round complete";
  elements["human-turn-label"].textContent = humanTurn ? "Your turn" : "Round complete";

  elements["active-color"].dataset.color = game.active_color || "any";
  elements["active-color-label"].textContent = game.active_color
    ? `${COLOR_NAMES[game.active_color]} active`
    : "Any color";
  elements["direction-status"].dataset.direction = String(game.direction);
  elements["direction-label"].textContent = game.direction === 1 ? "Clockwise" : "Counterclockwise";
  elements["penalty-status"].hidden = game.pending_draw === 0;
  elements["penalty-count"].textContent = String(game.pending_draw);
  elements["draw-pile-count"].textContent =
    game.draw_pile_size === null ? "" : `(${game.draw_pile_size})`;
  elements["turn-count"].textContent = String(game.turn_count);
  elements["action-prompt"].textContent =
    game.status === "playing"
      ? game.pending_draw > 0
        ? `${game.pending_draw} cards pending`
        : "Your move"
      : "Round complete";

  const action = state.transition ? state.transition.action : null;
  const animateDiscard = action && (action.kind === "play" || action.kind === "draw");
  elements["discard-pile"].replaceChildren(
    createCard(game.top_card, { animation: Boolean(animateDiscard) }),
  );
  if (action && action.kind === "draw") {
    elements["draw-pile"].classList.remove("is-drawing");
    window.requestAnimationFrame(() => {
      elements["draw-pile"].classList.add("is-drawing");
      window.setTimeout(() => elements["draw-pile"].classList.remove("is-drawing"), 240);
    });
  }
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
  elements.hand.replaceChildren();
  elements["hand-count"].textContent = String(game.hand.length);
  if (hand.length === 0) {
    const empty = document.createElement("p");
    empty.className = "hand__empty";
    empty.textContent = "No cards";
    elements.hand.append(empty);
    return;
  }

  for (const entry of hand) {
    const wrapper = document.createElement("div");
    wrapper.className = "hand-card";
    if (introduced.has(entry.id)) {
      wrapper.classList.add("hand-card--dealt");
    }
    wrapper.setAttribute("role", "listitem");
    wrapper.setAttribute("aria-label", `${cardLabel(entry.card)}. Drag to reorder.`);
    bindHandDrag(wrapper, entry.id);
    wrapper.append(
      createCard(entry.card, {
        actions: playsByCard.get(entry.key) || [],
        interactive: true,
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

function renderEvents() {
  const wasAtBottom =
    elements["event-log"].scrollHeight -
      elements["event-log"].scrollTop -
      elements["event-log"].clientHeight <
    24;
  elements["event-log"].replaceChildren();
  if (state.game.events.length === 0) {
    const empty = document.createElement("li");
    empty.className = "event-log__empty";
    empty.textContent = "No moves yet";
    elements["event-log"].append(empty);
  } else {
    for (const event of state.game.events) {
      elements["event-log"].append(renderEvent(event));
    }
  }
  elements["event-count"].textContent = String(state.game.events.length);
  elements["event-count"].setAttribute(
    "aria-label",
    `${state.game.events.length} events`,
  );
  if (wasAtBottom) {
    elements["event-log"].scrollTop = elements["event-log"].scrollHeight;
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

function renderGame(game, transition = null) {
  state.transition = transition;
  state.game = game;
  showPlayLayout();
  storeGameId(game.game_id);
  elements["open-rules-button"].disabled = false;
  elements["toggle-log-button"].disabled = false;
  elements["close-setup-button"].hidden = false;
  applyLogVisibility();
  renderTable();
  renderHand();
  renderEvents();
  renderControls();
  renderRules();
  renderWinner();
  state.transition = null;
}

async function submitAction(actionId) {
  if (state.busy || !state.game || !actionId) {
    return;
  }
  const action = state.game.legal_actions.find((candidate) => candidate.id === actionId);
  const transition = {
    action,
    previousHand: state.game.hand,
  };
  let renderedResponse = false;
  setBusy(true);
  try {
    const game = await api(`/api/games/${encodeURIComponent(state.game.game_id)}/actions`, {
      method: "POST",
      body: JSON.stringify({
        revision: state.game.revision,
        action_id: actionId,
      }),
    });
    state.busy = false;
    renderGame(game, transition);
    renderedResponse = true;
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
    setBusy(false, { rerenderHand: !renderedResponse });
  }
}

async function loadGame(gameId) {
  showBoardMessage("Restoring the table", "Loading the current round.", {
    loading: true,
  });
  try {
    const game = await api(`/api/games/${encodeURIComponent(gameId)}`);
    renderGame(game);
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
  storeGameId(null);
  state.game = null;
  state.handOrder = [];
  state.nextHandId = 0;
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

function selectedBotNames() {
  return Array.from(elements["opponent-fields"].querySelectorAll("select")).map(
    (select) => select.value,
  );
}

function renderOpponentFields(count, selected = []) {
  elements["opponent-fields"].replaceChildren();
  const defaults = ["greedy", "aggressive", "defensive", "color", "random"];
  for (let index = 0; index < count; index += 1) {
    const label = document.createElement("label");
    label.className = "field";
    const title = document.createElement("span");
    title.textContent = `Opponent ${index + 1}`;
    const select = document.createElement("select");
    select.name = `bot-${index + 1}`;
    select.setAttribute("aria-label", `Opponent ${index + 1} strategy`);
    for (const botName of state.meta.bots) {
      const option = document.createElement("option");
      option.value = botName;
      option.textContent = botLabel(botName);
      select.append(option);
    }
    select.value = selected[index] || defaults[index % defaults.length] || state.meta.bots[0];
    label.append(title, select);
    elements["opponent-fields"].append(label);
  }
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
    bots: selectedBotNames(),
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
    bots: game.players.filter((player) => player.kind === "bot").map((player) => player.bot_name),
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
  elements["player-count-input"].value = String(payload.bots.length + 1);
  renderOpponentFields(payload.bots.length, payload.bots);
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
    renderGame(game);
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
  } catch (error) {
    elements["setup-error"].textContent = error.message || "The game could not be created.";
    elements["setup-error"].hidden = false;
  } finally {
    setBusy(false);
  }
}

function openSettings() {
  elements["settings-show-log-input"].checked = !state.logHidden;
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

  elements["player-count-input"].addEventListener("change", () => {
    renderOpponentFields(Number(elements["player-count-input"].value) - 1, selectedBotNames());
  });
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
    elements["settings-dialog"].close();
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
    renderOpponentFields(1);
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

bindEvents();
initialize();
