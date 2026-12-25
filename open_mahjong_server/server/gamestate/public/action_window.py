"""在询问发出前开放收包，等待阶段继续消费同一窗口。"""
import asyncio

from .tactical_claim import init_tactical_round_state


def prepare_action_window(state, *, new_ask=False, is_tactical_recheck=False):
    """同步入口权限和事件；只在新询问发出前清除上一轮积压。

    此函数不 await：登记等待座位、清旧包与发布询问之间不会插入收包任务。
    wait_action 再次进入时必须保留客户端在广播期间提交的本轮响应。
    战术再问沿用本张弃牌的快照及 force_pass 状态。
    """
    tick = getattr(state, "server_action_tick", None)
    window = (state.game_status, tick)
    if new_ask:
        for queue in state.action_queues.values():
            while not queue.empty():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
    if not is_tactical_recheck and (
        new_ask or getattr(state, "_prepared_action_window", None) != window
    ):
        init_tactical_round_state(state)
    state._prepared_action_window = window
    state._waiting_action_tick = tick
    state.waiting_players_list = [
        seat for seat, actions in state.action_dict.items() if actions
    ]
    for seat, event in state.action_events.items():
        if seat in state.waiting_players_list and not state.action_queues[seat].empty():
            event.set()
        else:
            event.clear()


def begin_action_wait(state):
    """复用广播前已开放的询问，其他阶段仍在开始等待时清理旧响应。"""
    window = (state.game_status, getattr(state, "server_action_tick", None))
    if (
        state.game_status in ("waiting_hand_action", "waiting_action_after_cut", "waiting_action_qianggang")
        and getattr(state, "_prepared_action_window", None) == window
    ):
        return
    prepare_action_window(state, new_ask=True)
