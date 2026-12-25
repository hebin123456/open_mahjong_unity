"""杠牌询问通过真实路由接收即时回复，不能等到超时才补牌。"""
import asyncio

import pytest

from ..game_changsha.ChangshaGameState import ChangshaGameState
from ..game_classical.ClassicalGameState import ClassicalGameState
from ..game_guobiao.GuobiaoGameState import GuobiaoGameState
from ..game_mmcr.QingqueGameState import QingqueGameState
from ..game_riichi.RiichiGameState import RiichiGameState
from ..game_sichuan.SichuanGameState import SichuanGameState
from ..gamestate_router import handle_gamestate_message
from ..verifier.host import build_db_manager, build_game_server, build_room_data
from .game_record_manager import init_game_record, init_game_round
from .lifecycle import cancel_auxiliary_tasks


@pytest.fixture(params=[
    ("changsha/classic_double_bird", ChangshaGameState),
    ("classical/standard", ClassicalGameState),
    ("qingque/standard", QingqueGameState),
    ("sichuan/standard", SichuanGameState),
    ("guobiao/standard", GuobiaoGameState),
    ("riichi/standard", RiichiGameState),
], ids=lambda rule: rule[0])
def table(request):
    sub_rule, state_type = request.param
    messages = []
    db = build_db_manager()
    server = build_game_server(db, messages=messages)
    room = build_room_data(seed=17, room_id="kong")
    room.update(room_rule=sub_rule.split("/")[0], sub_rule=sub_rule)
    state = state_type(server, room, server.calculation_service, db, "kong")
    server.gamestate_manager.gamestate_id_to_game_state[state.gamestate_id] = state
    for seat, player in enumerate(state.player_list):
        player.player_index = player.original_player_index = seat
        player.waiting_tiles = set()
    state.current_player_index = 0
    state.tiles_list = [19, 29, 39] * 10
    init_game_record(state)
    init_game_round(state)
    return state, messages


def reply_on_first_ask(state, seat, action):
    server = state.game_server
    uid = state.player_list[seat].user_id
    socket = server.user_id_to_connection[uid].websocket
    send = socket.send_json

    async def reply(payload):
        await send(payload)
        info = payload.get("ask_other_action_info") or payload.get("ask_hand_action_info")
        if info and action in info["action_list"]:
            socket.send_json = send
            await handle_gamestate_message(server, f"conn-{uid}", {
                "type": "gamestate/GB/send_action", "gamestate_id": state.gamestate_id,
                "action": action, "action_tick": info["action_tick"], "targetTile": 18,
            }, socket)

    socket.send_json = reply


@pytest.mark.parametrize("status,river,expected", [
    ("waiting_action_qianggang", [], 23),
    ("waiting_action_qianggang", [18], 23),
    ("waiting_action_after_cut", [18], 18),
])
def test_kong_ask_reconnect_and_immediate_reply(table, status, river, expected):
    async def run():
        state, messages = table
        try:
            state.player_list[0].discard_tiles = list(river)
            state.player_list[1].hand_tiles = [18] * 3 + [11, 12, 13, 21, 22, 23, 24, 25, 26, 27]
            state.game_status = status
            state.jiagang_tile = 23
            hu = "hu" if state.room_rule == "sichuan" else "hu_first"
            robbing = status == "waiting_action_qianggang"
            state.action_dict = {0: [], 1: [hu if robbing else "gang", "pass"], 2: [], 3: []}
            # 旧询问残留的回复必须清除，不能覆盖本轮同步回复。
            state.action_queues[1].put_nowait({"action_type": hu if robbing else "pass", "_action_tick": 0})
            state.action_events[1].set()
            uid = state.player_list[1].user_id
            reply_on_first_ask(state, 1, "pass" if robbing else "gang")
            await state.broadcast_ask_other_action()
            await state.reconnected_send_pending_ask(uid)
            asks = [
                m["message"]["ask_other_action_info"] for m in messages
                if m["user_id"] == uid and "ask_other_action_info" in m["message"]
            ]
            assert [ask["cut_tile"] for ask in asks] == [expected, expected]
            assert all(ask["action_tick"] == state.server_action_tick for ask in asks)
            assert state.action_queues[1].qsize() == 1
            await asyncio.wait_for(state.wait_action(), 1)
            assert state.game_status == "deal_card_after_gang"
            assert state.current_player_index == (0 if robbing else 1)
            if not robbing:
                assert state.player_list[1].combination_tiles == ["g18"]
        finally:
            await cancel_auxiliary_tasks(state)

    asyncio.run(run())


@pytest.mark.parametrize("action", ["angang", "jiagang"])
def test_immediate_hand_kong(table, action):
    async def run():
        state, _ = table
        try:
            player = state.player_list[0]
            player.hand_tiles = [11, 12, 13, 21, 22, 23, 24, 25, 26, 27, 18]
            player.has_draw_slot = True
            if action == "angang":
                player.hand_tiles += [18] * 3
            else:
                player.combination_tiles = ["k18"]
                player.combination_mask = [[1, 18, 0, 18, 0, 18]]
            state.game_status = "waiting_hand_action"
            state.action_dict = {0: [action, "cut"], 1: [], 2: [], 3: []}
            reply_on_first_ask(state, 0, action)
            await state.broadcast_ask_hand_action()
            assert state.action_queues[0].qsize() == 1
            await asyncio.wait_for(state.wait_action(), 1)
            assert state.game_status == "deal_card_after_gang"
            assert player.combination_tiles == ["G18" if action == "angang" else "g18"]
            assert 18 not in player.hand_tiles
        finally:
            await cancel_auxiliary_tasks(state)

    asyncio.run(run())
