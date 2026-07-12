"""Direct tests for the in-memory online room service."""

from __future__ import annotations

import itertools
import json
import re
import threading

import pytest

from uno.engine import OFFICIAL_RULES
from uno.web.rooms import (
    MAX_SEATS,
    ROOM_ABANDONED_SECONDS,
    ROOM_IDLE_SECONDS,
    InvalidRoomOptionsError,
    RoomAuthError,
    RoomNotFoundError,
    RoomService,
    RoomStateError,
)
from uno.web.session import (
    AutoplayLimitError,
    InvalidActionError,
    RevisionConflictError,
)


class _Clock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _service(*, seed_base: int = 1, **kwargs) -> RoomService:
    counter = itertools.count(seed_base)
    kwargs.setdefault("seed_source", lambda: next(counter))
    return RoomService(**kwargs)


def _host_room(
    service: RoomService, host: str = "Clay"
) -> tuple[str, str, dict[str, object]]:
    view = service.create_room(host)
    return view["code"], view["player_token"], view


def _layout(*entries: object) -> list[dict[str, object]]:
    layout: list[dict[str, object]] = []
    for entry in entries:
        if isinstance(entry, int):
            layout.append({"kind": "human", "seat": entry})
        else:
            layout.append({"kind": "bot", "bot": entry, "name": None})
    return layout


def _tokens_by_seat(
    service: RoomService, code: str, tokens: list[str]
) -> dict[int, str]:
    return {
        service.get_view(code, token)["your_seat"]: token for token in tokens
    }


def _preferred_action(view: dict[str, object]) -> dict[str, object]:
    for kind in ("play", "draw", "pass"):
        for action in view["legal_actions"]:
            if action["kind"] == kind:
                return action
    raise AssertionError("the current player has no available action")


def _finish_round(
    service: RoomService,
    code: str,
    tokens: list[str],
    max_steps: int = 5_000,
) -> dict[str, object]:
    seat_tokens = _tokens_by_seat(service, code, tokens)
    view = service.get_view(code, tokens[0])
    steps = 0
    while view["phase"] == "playing":
        assert steps < max_steps, "round did not finish"
        token = seat_tokens[view["current_player"]]
        current = service.get_view(code, token)
        action = _preferred_action(current)
        view = service.submit_action(
            code, token, current["revision"], action["id"]
        )
        steps += 1
    return service.get_view(code, tokens[0])


def test_create_room_returns_code_host_seat_and_secret_token() -> None:
    view = _service().create_room("  Clay  ")

    assert re.fullmatch(r"[A-Z]{6}", view["code"])
    assert view["phase"] == "lobby"
    assert view["your_seat"] == 0
    assert view["host_seat"] == 0
    assert view["share_path"] == f"/?room={view['code']}"
    assert len(view["player_token"]) >= 32
    assert view["match"] == {"mode": "casual"}
    host = view["players"][0]
    assert host["name"] == "Clay"
    assert host["kind"] == "human"
    assert host["is_host"] is True
    assert host["connected"] is False
    assert host["card_count"] is None
    assert view["top_card"] is None
    assert view["legal_actions"] == []
    assert "seed" not in json.dumps(view)


def test_join_names_and_capacity_rules() -> None:
    service = _service()
    code, host_token, _ = _host_room(service)

    joined = service.join_room(code.lower(), "Ana")
    assert joined["your_seat"] == 1
    assert joined["player_token"] != host_token
    assert [p["name"] for p in joined["players"]] == ["Clay", "Ana"]

    with pytest.raises(InvalidRoomOptionsError):
        service.join_room(code, "  ana ")
    with pytest.raises(InvalidRoomOptionsError):
        service.join_room(code, "")
    with pytest.raises(InvalidRoomOptionsError):
        service.join_room(code, "x" * 25)
    with pytest.raises(RoomNotFoundError):
        service.join_room("QQQQQQ", "Bo")

    for index in range(MAX_SEATS - 2):
        service.join_room(code, f"Guest {index}")
    with pytest.raises(RoomStateError):
        service.join_room(code, "One Too Many")


def test_views_require_a_valid_token() -> None:
    service = _service()
    code, token, _ = _host_room(service)

    view = service.get_view(code, token)
    assert view["recent_events"] == []
    for bad in (
        None,
        "",
        "nope",
        token[:-1] + ("a" if token[-1] != "a" else "b"),
    ):
        with pytest.raises(RoomAuthError):
            service.get_view(code, bad)
    with pytest.raises(RoomNotFoundError):
        service.get_view("ZZZZZZ", token)


def test_host_configures_seats_rules_and_match_mode() -> None:
    service = _service()
    code, host_token, _ = _host_room(service)
    ana_token = service.join_room(code, "Ana")["player_token"]

    view = service.get_view(code, host_token)
    updated = service.configure_room(
        code,
        host_token,
        view["revision"],
        seats=_layout(1, "greedy", 0, "color"),
        rules=OFFICIAL_RULES,
        match_mode="koth",
    )
    assert [p["name"] for p in updated["players"]] == [
        "Ana",
        "Bot 1",
        "Clay",
        "Bot 2",
    ]
    assert [p["kind"] for p in updated["players"]] == [
        "human",
        "bot",
        "human",
        "bot",
    ]
    assert updated["players"][1]["bot_name"] == "greedy"
    assert updated["players"][3]["bot_name"] == "color"
    assert updated["host_seat"] == 2
    assert updated["rules"]["deck_rule"] == "finite"
    assert updated["match"]["mode"] == "koth"

    ana_view = service.get_view(code, ana_token)
    assert ana_view["your_seat"] == 0


def test_configure_rejects_bad_callers_layouts_and_revisions() -> None:
    service = _service()
    code, host_token, _ = _host_room(service)
    ana_token = service.join_room(code, "Ana")["player_token"]
    revision = service.get_view(code, host_token)["revision"]

    with pytest.raises(RoomAuthError):
        service.configure_room(code, ana_token, revision, match_mode="koth")
    with pytest.raises(RevisionConflictError):
        service.configure_room(
            code, host_token, revision + 5, match_mode="koth"
        )
    with pytest.raises(InvalidRoomOptionsError):
        service.configure_room(code, host_token, revision, match_mode="ranked")
    # Layouts must keep every human exactly once and stay within limits.
    for seats in (
        _layout(0),  # Ana missing
        _layout(0, 0, 1),  # host twice
        _layout(1, "greedy"),  # host missing
        [{"kind": "bot", "bot": "cheater", "name": None}, *_layout(0, 1)],
        [{"kind": "human", "seat": 9}, *_layout(0, 1)],
        _layout(0, 1, *["greedy"] * (MAX_SEATS - 1)),  # too many seats
    ):
        with pytest.raises(InvalidRoomOptionsError):
            service.configure_room(code, host_token, revision, seats=seats)

    started = service.start_round(code, host_token)
    with pytest.raises(RoomStateError):
        service.configure_room(
            code, host_token, started["revision"], match_mode="koth"
        )


def test_start_deals_hides_other_hands_and_gates_actions() -> None:
    service = _service()
    code, host_token, _ = _host_room(service)
    ana_token = service.join_room(code, "Ana")["player_token"]
    revision = service.get_view(code, host_token)["revision"]
    service.configure_room(
        code, host_token, revision, seats=_layout(0, 1, "greedy")
    )

    with pytest.raises(RoomAuthError):
        service.start_round(code, ana_token)

    started = service.start_round(code, host_token)
    assert started["phase"] == "playing"
    assert started["top_card"] is not None
    assert started["starting_card"]["type"] == "number"

    views = {
        token: service.get_view(code, token)
        for token in (host_token, ana_token)
    }
    current_seat = started["current_player"]
    for view in views.values():
        own = view["players"][view["your_seat"]]
        assert len(view["hand"]) == own["card_count"]
        for player in view["players"]:
            assert "hand" not in player
        has_turn = view["your_seat"] == current_seat
        assert bool(view["legal_actions"]) == has_turn
    # The two humans hold different hands and the current one is human.
    hands = [json.dumps(view["hand"]) for view in views.values()]
    assert hands[0] != hands[1]
    assert any(view["your_seat"] == current_seat for view in views.values())

    with pytest.raises(RoomStateError):
        service.start_round(code, host_token)
    with pytest.raises(RoomStateError):
        service.join_room(code, "Late Larry")


def test_start_requires_two_seats() -> None:
    service = _service()
    code, host_token, _ = _host_room(service)

    with pytest.raises(RoomStateError):
        service.start_round(code, host_token)


def test_turn_authorization_revision_and_action_checks() -> None:
    service = _service()
    code, host_token, _ = _host_room(service)
    ana_token = service.join_room(code, "Ana")["player_token"]
    started = service.start_round(code, host_token)

    seat_tokens = _tokens_by_seat(service, code, [host_token, ana_token])
    current = started["current_player"]
    acting = seat_tokens[current]
    waiting = next(
        token for seat, token in seat_tokens.items() if seat != current
    )
    revision = started["revision"]

    with pytest.raises(RoomAuthError):
        service.submit_action(code, waiting, revision, "a0")
    with pytest.raises(RoomAuthError):
        service.submit_action(code, "bad-token", revision, "a0")
    with pytest.raises(RevisionConflictError):
        service.submit_action(code, acting, revision + 3, "a0")
    with pytest.raises(InvalidActionError):
        service.submit_action(code, acting, revision, "a999")

    view = service.get_view(code, acting)
    after = service.submit_action(
        code, acting, revision, _preferred_action(view)["id"]
    )
    assert after["revision"] == revision + 1
    assert after["recent_events"]
    # Reads never replay the transition.
    assert service.get_view(code, acting)["recent_events"] == []


def test_two_humans_and_a_bot_play_to_a_finish() -> None:
    service = _service()
    code, host_token, _ = _host_room(service)
    ana_token = service.join_room(code, "Ana")["player_token"]
    revision = service.get_view(code, host_token)["revision"]
    service.configure_room(
        code, host_token, revision, seats=_layout(0, 1, "defensive")
    )
    service.start_round(code, host_token)

    final = _finish_round(service, code, [host_token, ana_token])
    assert final["phase"] == "finished"
    assert final["winner"] is not None
    assert final["players"][final["winner"]]["is_winner"] is True
    assert all(p["is_current"] is False for p in final["players"])
    assert "seed" not in json.dumps(final)


def test_kick_in_lobby_frees_the_seat() -> None:
    service = _service()
    code, host_token, _ = _host_room(service)
    ana_token = service.join_room(code, "Ana")["player_token"]
    bo_token = service.join_room(code, "Bo")["player_token"]

    view = service.get_view(code, host_token)
    kicked = service.kick_player(code, host_token, 1, view["revision"])
    assert [p["name"] for p in kicked["players"]] == ["Clay", "Bo"]
    with pytest.raises(RoomAuthError):
        service.get_view(code, ana_token)
    assert service.get_view(code, bo_token)["your_seat"] == 1

    with pytest.raises(RoomAuthError):
        service.kick_player(code, bo_token, 0)
    with pytest.raises(RoomStateError):
        service.kick_player(code, host_token, 0)
    with pytest.raises(InvalidRoomOptionsError):
        service.kick_player(code, host_token, 9)
    with pytest.raises(RevisionConflictError):
        service.kick_player(code, host_token, 1, view["revision"])


def test_kick_during_round_converts_the_seat_to_a_bot() -> None:
    service = _service()
    code, host_token, _ = _host_room(service)
    ana_token = service.join_room(code, "Ana")["player_token"]
    service.start_round(code, host_token)

    ana_seat = service.get_view(code, ana_token)["your_seat"]
    view = service.kick_player(code, host_token, ana_seat)

    seat = view["players"][ana_seat]
    assert seat["kind"] == "bot"
    assert seat["bot_name"] == "greedy"
    assert seat["departed"] is True
    assert seat["name"] == "Ana"
    with pytest.raises(RoomAuthError):
        service.get_view(code, ana_token)
    # The round continues: either it is now the host's turn or the
    # substitute bots finished the round outright.
    if view["phase"] == "playing":
        assert view["current_player"] == view["host_seat"]
    else:
        assert view["phase"] == "finished"


def test_leave_by_guest_and_by_host() -> None:
    service = _service()
    code, host_token, _ = _host_room(service)
    ana_token = service.join_room(code, "Ana")["player_token"]

    service.leave_room(code, ana_token)
    view = service.get_view(code, host_token)
    assert [p["name"] for p in view["players"]] == ["Clay"]

    service.leave_room(code, host_token)
    with pytest.raises(RoomNotFoundError):
        service.get_view(code, host_token)


def test_rematch_deals_again_and_drops_departed_seats() -> None:
    service = _service()
    code, host_token, _ = _host_room(service)
    ana_token = service.join_room(code, "Ana")["player_token"]
    bo_token = service.join_room(code, "Bo")["player_token"]
    service.start_round(code, host_token)

    with pytest.raises(RoomStateError):
        service.rematch(code, host_token)

    final = _finish_round(service, code, [host_token, ana_token, bo_token])
    assert final["phase"] == "finished"
    service.leave_room(code, bo_token)
    after_leave = service.get_view(code, host_token)
    bo_entry = next(p for p in after_leave["players"] if p["name"] == "Bo")
    assert bo_entry["departed"] is True

    with pytest.raises(RoomAuthError):
        service.rematch(code, ana_token)
    rematch = service.rematch(code, host_token)
    assert rematch["phase"] == "playing"
    assert sorted(p["name"] for p in rematch["players"]) == ["Ana", "Clay"]
    assert all(
        p["card_count"] == rematch["rules"]["hand_size"]
        or p["card_count"] is not None
        for p in rematch["players"]
    )
    assert rematch["events"] == rematch["recent_events"]


def test_join_between_rounds_sees_public_finish_only() -> None:
    service = _service()
    code, host_token, _ = _host_room(service)
    ana_token = service.join_room(code, "Ana")["player_token"]
    service.start_round(code, host_token)
    _finish_round(service, code, [host_token, ana_token])

    joined = service.join_room(code, "Late Larry")
    assert joined["phase"] == "finished"
    assert joined["hand"] == []
    assert joined["drawn_card"] is None
    assert joined["legal_actions"] == []
    assert joined["winner"] is not None
    assert joined["top_card"] is not None
    assert joined["players"][joined["your_seat"]]["card_count"] is None

    rematch = service.rematch(code, host_token)
    assert len(rematch["players"]) == 3
    larry = service.get_view(code, joined["player_token"])
    assert (
        len(larry["hand"]) == larry["players"][larry["your_seat"]]["card_count"]
    )


def test_koth_match_starts_with_a_rotation_and_king() -> None:
    service = _service()
    code, host_token, _ = _host_room(service)
    service.join_room(code, "Ana")
    revision = service.get_view(code, host_token)["revision"]
    service.configure_room(
        code,
        host_token,
        revision,
        seats=_layout(0, 1, "greedy"),
        match_mode="koth",
    )
    view = service.start_round(code, host_token)

    match = view["match"]
    assert match["mode"] == "koth"
    assert sorted(match["rotation"]) == [0, 1, 2]
    assert match["king_seat"] in match["rotation"]
    assert match["last_round"] is None
    king = view["players"][match["king_seat"]]
    assert king["is_king"] is True
    assert [p["score"] for p in view["players"]] == [0, 0, 0]


def test_koth_keep_on_win_pass_on_loss_across_rematches() -> None:
    service = _service()
    code, host_token, _ = _host_room(service)
    ana_token = service.join_room(code, "Ana")["player_token"]
    revision = service.get_view(code, host_token)["revision"]
    service.configure_room(
        code,
        host_token,
        revision,
        seats=_layout(0, 1, "greedy"),
        match_mode="koth",
    )
    view = service.start_round(code, host_token)

    defences = 0
    passes = 0
    for _ in range(6):
        players = view["players"]
        king_name = players[view["match"]["king_seat"]]["name"]
        rotation_names = [
            players[seat]["name"] for seat in view["match"]["rotation"]
        ]
        scores_before = {p["name"]: p["score"] for p in players}

        final = _finish_round(service, code, [host_token, ana_token])
        last = final["match"]["last_round"]
        final_players = final["players"]
        winner_name = final_players[final["winner"]]["name"]
        new_king_name = final_players[final["match"]["king_seat"]]["name"]
        scores_after = {p["name"]: p["score"] for p in final_players}

        assert last["winner_seat"] == final["winner"]
        assert final_players[last["king_seat"]]["name"] == king_name
        if winner_name == king_name:
            defences += 1
            assert last["defended"] is True
            assert new_king_name == king_name
            assert scores_after[king_name] == scores_before[king_name] + 1
        else:
            passes += 1
            assert last["defended"] is False
            index = rotation_names.index(king_name)
            expected = rotation_names[(index + 1) % len(rotation_names)]
            assert new_king_name == expected
            assert scores_after == scores_before

        view = service.rematch(code, host_token)
        assert view["match"]["last_round"] is None

    assert defences + passes == 6


def test_koth_joiner_is_appended_to_the_rotation() -> None:
    service = _service()
    code, host_token, _ = _host_room(service)
    ana_token = service.join_room(code, "Ana")["player_token"]
    revision = service.get_view(code, host_token)["revision"]
    service.configure_room(code, host_token, revision, match_mode="koth")
    service.start_round(code, host_token)
    _finish_round(service, code, [host_token, ana_token])

    joined = service.join_room(code, "Late Larry")
    match = joined["match"]
    assert match["rotation"][-1] == joined["your_seat"]
    assert joined["players"][joined["your_seat"]]["score"] == 0


def test_koth_crown_passes_when_the_king_is_kicked() -> None:
    # Deterministic search for a seed base whose koth shuffle crowns a
    # kickable (non-host) human first.
    for seed_base in range(1, 40):
        service = _service(seed_base=seed_base)
        code, host_token, _ = _host_room(service)
        service.join_room(code, "Ana")
        service.join_room(code, "Bo")
        revision = service.get_view(code, host_token)["revision"]
        service.configure_room(code, host_token, revision, match_mode="koth")
        view = service.start_round(code, host_token)
        king_seat = view["match"]["king_seat"]
        if king_seat == view["host_seat"]:
            continue

        rotation = view["match"]["rotation"]
        index = rotation.index(king_seat)
        expected_seat = rotation[(index + 1) % len(rotation)]
        expected_name = view["players"][expected_seat]["name"]
        after = service.kick_player(code, host_token, king_seat)
        new_king = after["players"][after["match"]["king_seat"]]
        assert new_king["name"] == expected_name
        assert after["match"]["king_seat"] != king_seat
        # The substitute bot is a stand-in, not a match participant.
        assert king_seat not in after["match"]["rotation"]
        return
    raise AssertionError("no seed base crowned a non-host human")


def test_rooms_expire_when_idle_or_abandoned() -> None:
    clock = _Clock()
    service = _service(clock=clock)
    code, token, _ = _host_room(service)

    # Nobody ever connected or polled: the room dies on the short timer.
    clock.advance(ROOM_ABANDONED_SECONDS + 1)
    assert service.sweep_expired() == 1
    with pytest.raises(RoomNotFoundError):
        service.get_view(code, token)

    # A connected room survives the short timer but not two idle hours.
    code2, token2, _ = _host_room(service)
    service.mark_connected(code2, token2, True)
    clock.advance(ROOM_ABANDONED_SECONDS + 1)
    assert service.sweep_expired() == 0
    assert service.get_view(code2, token2)["code"] == code2
    clock.advance(ROOM_IDLE_SECONDS + 1)
    assert service.sweep_expired() == 1

    # Polling without a socket keeps refreshing the abandoned timer.
    code3, token3, _ = _host_room(service)
    for _ in range(3):
        clock.advance(ROOM_ABANDONED_SECONDS - 10)
        service.get_view(code3, token3)
    clock.advance(ROOM_ABANDONED_SECONDS + 1)
    with pytest.raises(RoomNotFoundError):
        service.get_view(code3, token3)


def test_autoplay_failure_rolls_back_the_transaction() -> None:
    for seed_base in range(1, 30):
        service = _service(seed_base=seed_base, max_bot_actions=0)
        code, host_token, _ = _host_room(service)
        ana_token = service.join_room(code, "Ana")["player_token"]
        revision = service.get_view(code, host_token)["revision"]
        service.configure_room(
            code, host_token, revision, seats=_layout(0, 1, "greedy")
        )
        try:
            service.start_round(code, host_token)
        except AutoplayLimitError:
            continue  # a bot held the opening turn; try another seed

        tokens = [host_token, ana_token]
        seat_tokens = _tokens_by_seat(service, code, tokens)
        for _ in range(200):
            view = service.get_view(code, tokens[0])
            if view["phase"] != "playing":
                break
            token = seat_tokens[view["current_player"]]
            current = service.get_view(code, token)
            before = service.get_view(code, token)
            action = _preferred_action(current)
            try:
                service.submit_action(
                    code, token, current["revision"], action["id"]
                )
            except AutoplayLimitError:
                after = service.get_view(code, token)
                assert after == before
                retry = service.get_view(code, token)
                assert retry["revision"] == before["revision"]
                return
    raise AssertionError("no seed base handed the turn to a bot")


def test_actions_in_two_rooms_do_not_serialize_on_each_other() -> None:
    service = _service()
    code_a, host_a, _ = _host_room(service, "HostA")
    code_b, host_b, _ = _host_room(service, "HostB")
    service.join_room(code_b, "GuestB")

    lock_a = service._rooms[code_a].lock
    result: dict[str, object] = {}

    def read_room_b() -> None:
        result["view"] = service.get_view(code_b, host_b)

    lock_a.acquire()
    try:
        worker = threading.Thread(target=read_room_b)
        worker.start()
        worker.join(timeout=2)
        assert not worker.is_alive(), "room B blocked on room A's lock"
        assert result["view"]["code"] == code_b
    finally:
        lock_a.release()

    # Control: the same read does block while room B's own lock is held.
    lock_b = service._rooms[code_b].lock
    blocked: dict[str, object] = {}

    def read_room_b_again() -> None:
        blocked["view"] = service.get_view(code_b, host_b)

    lock_b.acquire()
    try:
        worker = threading.Thread(target=read_room_b_again)
        worker.start()
        worker.join(timeout=0.2)
        assert worker.is_alive(), "room lock did not guard the room"
    finally:
        lock_b.release()
    worker.join(timeout=2)
    assert blocked["view"]["code"] == code_b


def test_mutations_broadcast_per_seat_views() -> None:
    notifications: list[tuple[str, dict[int, dict[str, object]] | None]] = []
    service = _service(
        notify=lambda code, msgs: notifications.append((code, msgs))
    )
    code, host_token, _ = _host_room(service)
    assert notifications == []

    ana_token = service.join_room(code, "Ana")["player_token"]
    assert notifications
    notified_code, messages = notifications[-1]
    assert notified_code == code
    assert set(messages) == {host_token, ana_token}
    assert messages[host_token]["your_seat"] == 0
    assert messages[ana_token]["your_seat"] == 1
    for message in messages.values():
        assert "player_token" not in json.dumps(message)

    service.leave_room(code, host_token)
    assert notifications[-1] == (code, None)


def test_presence_updates_broadcast_without_a_revision_bump() -> None:
    notifications: list[tuple[str, dict[int, dict[str, object]] | None]] = []
    service = _service(
        notify=lambda code, msgs: notifications.append((code, msgs))
    )
    code, host_token, _ = _host_room(service)
    before = service.get_view(code, host_token)["revision"]

    view = service.mark_connected(code, host_token, True)
    assert view["players"][0]["connected"] is True
    assert view["revision"] == before
    _, messages = notifications[-1]
    assert messages[host_token]["players"][0]["connected"] is True

    view = service.mark_connected(code, host_token, False)
    assert view["players"][0]["connected"] is False
    assert view["revision"] == before


def test_spectators_are_read_only_members_who_can_claim_a_lobby_seat() -> None:
    service = _service()
    host_view = service.create_room("Host")
    code = host_view["code"]
    watcher = service.join_room(code, "Watcher", spectator=True)

    assert watcher["your_role"] == "spectator"
    assert watcher["your_seat"] is None
    assert watcher["hand"] == []
    assert watcher["spectators"] == [{"name": "Watcher", "connected": False}]

    claimed = service.set_role(code, watcher["player_token"], "player")
    assert claimed["your_role"] == "player"
    assert claimed["your_seat"] == 1
    assert claimed["spectators"] == []

    watched_again = service.set_role(code, watcher["player_token"], "spectator")
    assert watched_again["your_role"] == "spectator"
    assert watched_again["your_seat"] is None


def test_spectators_do_not_consume_the_ten_player_cap() -> None:
    service = _service()
    host = service.create_room("Host")
    code = host["code"]
    for index in range(1, 10):
        service.join_room(code, f"Player {index}")

    watcher = service.join_room(code, "Watcher", spectator=True)
    assert watcher["your_role"] == "spectator"
    with pytest.raises(RoomStateError, match="room is full"):
        service.join_room(code, "Late player")


def test_spectator_view_stays_public_and_cannot_submit_a_turn() -> None:
    service = _service()
    host = service.create_room("Host")
    code = host["code"]
    watcher = service.join_room(code, "Watcher", spectator=True)
    service.join_room(code, "Ana")
    started = service.start_round(code, host["player_token"])
    watching = service.get_view(code, watcher["player_token"])

    assert watching["your_role"] == "spectator"
    assert watching["hand"] == []
    assert watching["legal_actions"] == []
    assert len(watching["players"]) == 2
    with pytest.raises(RoomAuthError, match="playable seat"):
        service.submit_action(
            code,
            watcher["player_token"],
            started["revision"],
            "a0",
        )
