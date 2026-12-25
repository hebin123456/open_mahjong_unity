"""萧山开杠从手牌询问到补牌后再次操作的回归测试。"""

import asyncio
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from server.gamestate.game_hangzhou.get_action import handle_action
from server.gamestate.game_xiaoshan.XiaoshanGameState import XiaoshanGameState


class XiaoshanKongTest(IsolatedAsyncioTestCase):
    def start_turn(self, hand, *, joker=23, wall=(21, 39), peng=False):
        state = self.state = XiaoshanGameState()
        state.initialize_round()
        state.step_time = 30
        state.joker_indicator = joker
        state.jokers = (joker,)
        state.joker_natural_map = ((46, joker),) if joker != 46 else ()
        state.joker_physical_limits = ((joker, 3),)
        state.tiles_list = list(wall)
        p = self.player = state.player_list[0]
        p.hand_tiles = hand
        p.pre_draw_tiles = hand[:-1]
        if peng:
            p.combination_tiles = ["k23"]
            p.combination_mask = [[1, 46, 0, 46, 0, 46]]
        state.open_action_window(state.begin_turn(0))
        self.server = SimpleNamespace(
            gamestate_manager=SimpleNamespace(get_game_state_by_gamestate_id=lambda _: state),
            players={"self": SimpleNamespace(user_id=p.user_id)})
        self.socket = AsyncMock()
        return state.outbound_payloads[0]["ask_hand_action_info"]

    async def send(self, action, **fields):
        message = dict(action=action, action_tick=self.state.server_action_tick, **fields)
        await handle_action(self.server, "self", message, self.socket)

    async def advance(self):
        await asyncio.wait_for(self.state.resolve_action_window(), timeout=1)

    async def test_draw_fourth_then_kong_and_discard_replacement(self):
        for tile, joker, target in [(18, 23, 18), (18, 46, 18), (46, 23, 23)]:
            with self.subTest(tile=tile, joker=joker):
                # 四白板和一张财神共存时，只扣四白板。
                held = [11, 12, 13, 21, 22, 23, 31, 32, 33, 41]
                info = self.start_turn(held + [tile] * 4, joker=joker)
                self.assertEqual(info["kong_candidates"]["angang"], [target])
                pending = self.state.build_pending_action_payload(0)["ask_hand_action_info"]
                self.assertEqual(pending["kong_candidates"], info["kong_candidates"])
                await self.send("angang", targetTile=target)
                await self.advance()
                self.assertEqual(self.player.hand_tiles, held + [39])
                self.assertEqual(self.player.combination_tiles, [f"G{target}"])
                self.assertEqual(self.player.combination_mask, [[2, tile] * 4])
                events = [packet["do_action_info"] for packet in self.state.outbound_payloads
                          if packet["player_index"] == 0 and "do_action_info" in packet]
                self.assertEqual([e["action_list"] for e in events], [["angang"], ["deal_gang_tile"]])
                self.assertTrue(events[0]["is_mo_gang"])
                self.assertEqual(events[0]["combination_mask"], [2, tile] * 4)
                self.assertEqual(self.player.kongs_this_round, 1)
                self.assertTrue(self.player.kong_concealed)
                self.assertEqual(self.state.tiles_list, [21])
                ask = self.state.build_pending_action_payload(0)["ask_hand_action_info"]
                self.assertEqual(ask["action_tick"], info["action_tick"] + 1)
                self.assertEqual(ask["deal_tile_type"], "deal_gang_tile")
                self.assertIn("cut", ask["action_list"])
                await self.send("cut", TileId=39, cutClass=True)
                await self.advance()
                self.assertEqual(self.player.discard_tiles, [39])

    async def test_rejected_target_restores_same_ask_without_extra_time(self):
        info = self.start_turn([11, 12, 13, 21, 22, 24] + [18] * 4 + [46] * 4)
        self.assertEqual(info["kong_candidates"]["angang"], [18, 23])
        self.state._start_action_clock(0)
        deadline = self.state._action_clocks[0].deadline
        await self.send("angang", targetTile=0)
        retry = self.socket.send_json.call_args.args[0]["ask_hand_action_info"]
        self.assertEqual(retry["action_tick"], info["action_tick"])
        self.assertEqual(retry["kong_candidates"], info["kong_candidates"])
        self.assertEqual(self.state._action_clocks[0].deadline, deadline)
        await self.send("angang", targetTile=23)
        self.assertIsNone(self.state.build_pending_action_payload(0))
        await self.advance()
        pending = self.state.build_pending_action_payload(0)["ask_hand_action_info"]
        self.assertEqual(pending["kong_candidates"]["angang"], [18])
        await self.send("angang", targetTile=18)
        await self.advance()
        self.assertEqual(self.player.kongs_this_round, 2)
        self.assertEqual(self.state.tiles_list, [])

    async def test_concealed_kong_win_on_last_replacement(self):
        info = self.start_turn([11, 12, 13, 24, 25, 26, 31, 32, 33, 41] + [46] * 4, wall=(41,))
        self.assertEqual(info["kong_candidates"]["angang"], [23])
        await self.send("angang", targetTile=46)  # 旧客户端的实体牌号
        await self.advance()
        self.assertIn("hu_self", self.state.action_dict[0])
        score = self.state.score_win(0, "self_draw", 41)
        self.assertIn("HZ|kong_draw|4|暗杠开", score.fan_ids)

    async def test_white_dragon_added_kong(self):
        info = self.start_turn([11, 12, 13, 24, 25, 26, 31, 32, 33, 41, 46], peng=True)
        self.assertEqual(info["kong_candidates"]["jiagang"], [23])
        await self.send("jiagang", targetTile=23)
        await self.advance()
        self.assertEqual(self.player.combination_tiles, ["g23"])
        self.assertEqual(self.player.kongs_this_round, 1)
        self.assertFalse(self.player.kong_concealed)
        self.assertIn("cut", self.state.action_dict[0])

    async def test_open_kong_after_concealed_kong_resets_draw_type(self):
        self.start_turn([11, 12, 13, 24, 25, 26, 41] + [18] * 3 + [46] * 4, wall=(18, 41, 39))
        await self.send("angang", targetTile=23)
        await self.advance()
        await self.send("cut", TileId=39, cutClass=True)
        await self.advance()
        for seat in self.state.waiting_players_list:
            await self.state.submit_action(seat, "pass")
        await self.advance()
        await self.state.submit_action(1, "cut", TileId=18, cutClass=True)
        await self.advance()
        for seat in self.state.waiting_players_list:
            await self.state.submit_action(seat, "gang" if seat == 0 else "pass")
        await self.advance()
        self.assertEqual(self.player.kongs_this_round, 2)
        self.assertFalse(self.player.kong_concealed)
        self.assertIn("HZ|kong_draw|2|明杠开", self.state.score_win(0, "self_draw", 41).fan_ids)

    def test_no_kong_using_joker_or_without_replacement(self):
        held = [11, 12, 13, 21, 22, 24, 31, 32, 33, 41]
        for info in (self.start_turn(held + [23, 46, 46, 46]),
                     self.start_turn(held + [18] * 4, wall=())):
            self.assertNotIn("angang", info["action_list"])
            self.assertEqual(info["kong_candidates"]["angang"], [])
