"""抢杠询问和重连补发都应使用本次加杠牌，牌河可能已经被吃碰清空。"""
import asyncio

import pytest

from ..game_changsha.ChangshaGameState import ChangshaGameState
from ..game_classical.ClassicalGameState import ClassicalGameState
from ..game_mmcr.QingqueGameState import QingqueGameState
from ..game_sichuan.SichuanGameState import SichuanGameState
from ..verifier.host import build_db_manager, build_game_server, build_room_data
from .lifecycle import cancel_auxiliary_tasks


@pytest.mark.parametrize("rule,state_type", [
    ("changsha", ChangshaGameState),
    ("classical", ClassicalGameState),
    ("qingque", QingqueGameState),
    ("sichuan", SichuanGameState),
])
@pytest.mark.parametrize("status,river,expected", [
    ("waiting_action_qianggang", [], 23),
    ("waiting_action_qianggang", [18], 23),
    ("waiting_action_after_cut", [18], 18),
])
def test_claim_tile_on_broadcast_and_reconnect(rule, state_type, status, river, expected):
    async def run():
        messages = []
        db = build_db_manager()
        server = build_game_server(db, messages=messages)
        room = build_room_data(seed=17, room_id="rob-kong")
        room.update(room_rule=rule, sub_rule="changsha/classic_double_bird" if rule == "changsha" else f"{rule}/standard")
        state = state_type(server, room, server.calculation_service, db, "rob-kong")
        try:
            for seat, player in enumerate(state.player_list):
                player.player_index = seat
            state.current_player_index = 0
            state.player_list[0].discard_tiles = list(river)
            state.game_status = status
            state.jiagang_tile = 23
            hu = "hu" if rule == "sichuan" else "hu_first"
            state.action_dict = {0: [], 1: [hu, "pass"], 2: [], 3: []}
            uid = state.player_list[1].user_id

            await state.broadcast_ask_other_action()
            await state.reconnected_send_pending_ask(uid)
            asks = [m["message"]["ask_other_action_info"] for m in messages if m["user_id"] == uid]
            assert [ask["cut_tile"] for ask in asks] == [expected, expected]
            assert all(ask["action_tick"] == state.server_action_tick for ask in asks)
        finally:
            await cancel_auxiliary_tasks(state)

    asyncio.run(run())
