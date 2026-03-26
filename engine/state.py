"""游戏状态序列化 —— 将游戏状态按视角序列化为 LLM 可理解的格式。"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, TYPE_CHECKING

if TYPE_CHECKING:
    from engine.player import Player
    from engine.card import Card

logger = logging.getLogger(__name__)


def serialize_game_state(
    current_player: "Player",
    all_players: List["Player"],
    turn_number: int,
    action_log: List[str],
    phase: str = "play",
    available_actions: List[Dict[str, Any]] | None = None,
    extra_context: str = "",
) -> Dict[str, Any]:
    """序列化当前游戏状态（从 current_player 的视角）。

    Args:
        current_player: 需要做决策的玩家
        all_players: 所有玩家列表
        turn_number: 当前回合数
        action_log: 最近的行动记录
        phase: 当前阶段（play/respond/discard）
        available_actions: 可选操作列表
        extra_context: 额外上下文（如"你被XX使用了杀，请选择是否出闪"）
    """
    # 自身完整信息
    self_info = current_player.visible_info(is_self=True)

    # 其他玩家的可见信息（按座位顺序，从当前玩家下家开始）
    others = []
    n = len(all_players)
    for i in range(1, n):
        idx = (current_player.seat + i) % n
        p = all_players[idx]
        others.append(p.visible_info(is_self=False))

    # 最近行动记录（最多20条）
    recent_log = action_log[-20:] if action_log else []

    state: Dict[str, Any] = {
        "turn_number": turn_number,
        "phase": phase,
        "you": self_info,
        "other_players": others,
        "recent_actions": recent_log,
        "alive_count": sum(1 for p in all_players if p.alive),
    }

    if extra_context:
        state["context"] = extra_context

    if available_actions is not None:
        state["available_actions"] = available_actions

    return state


def build_available_actions_play(
    player: "Player",
    all_players: List["Player"],
    get_targets_in_range_fn,
) -> List[Dict[str, Any]]:
    """构建出牌阶段的可选操作列表。

    Returns:
        [{"id": 0, "action": "end_turn", "desc": "结束出牌"},
         {"id": 1, "action": "play_card", "card_id": 5, "card": "杀", "targets": ["P1", "P2"], "desc": "出杀"},
         ...]
    """
    actions: List[Dict[str, Any]] = []
    action_id = 0

    # 永远可以结束出牌
    actions.append({"id": action_id, "action": "end_turn", "desc": "结束出牌阶段"})
    action_id += 1

    alive_others = [p for p in all_players if p.alive and p.seat != player.seat]
    targets_in_range = get_targets_in_range_fn(player, all_players)

    for card in player.hand:
        # ---- 杀 ----
        if card.name == "杀":
            if not player.can_use_slash():
                continue
            if not targets_in_range:
                continue
            target_names = [f"P{t.seat}({t.hero_name})" for t in targets_in_range]
            actions.append({
                "id": action_id, "action": "play_card",
                "card_id": card.id, "card": str(card),
                "targets": target_names,
                "desc": f"对攻击范围内的角色使用{card}",
            })
            action_id += 1

        # ---- 闪 —— 不能主动出 ----
        elif card.name == "闪":
            continue

        # ---- 桃 ----
        elif card.name == "桃":
            if player.hp < player.max_hp:
                actions.append({
                    "id": action_id, "action": "play_card",
                    "card_id": card.id, "card": str(card),
                    "targets": [f"P{player.seat}({player.hero_name})"],
                    "desc": f"使用{card}回复1点体力",
                })
                action_id += 1

        # ---- 决斗 ----
        elif card.name == "决斗":
            if alive_others:
                target_names = [f"P{t.seat}({t.hero_name})" for t in alive_others]
                actions.append({
                    "id": action_id, "action": "play_card",
                    "card_id": card.id, "card": str(card),
                    "targets": target_names,
                    "desc": f"对一名角色使用{card}，双方轮流出杀",
                })
                action_id += 1

        # ---- 南蛮入侵 / 万箭齐发 ----
        elif card.name in ("南蛮入侵", "万箭齐发"):
            actions.append({
                "id": action_id, "action": "play_card",
                "card_id": card.id, "card": str(card),
                "targets": ["所有其他角色"],
                "desc": f"使用{card}（AOE）",
            })
            action_id += 1

        # ---- 无中生有 ----
        elif card.name == "无中生有":
            actions.append({
                "id": action_id, "action": "play_card",
                "card_id": card.id, "card": str(card),
                "targets": [f"P{player.seat}({player.hero_name})"],
                "desc": f"使用{card}摸2张牌",
            })
            action_id += 1

        # ---- 过河拆桥 ----
        elif card.name == "过河拆桥":
            valid_targets = [p for p in alive_others if p.total_card_count > 0]
            if valid_targets:
                target_names = [f"P{t.seat}({t.hero_name})" for t in valid_targets]
                actions.append({
                    "id": action_id, "action": "play_card",
                    "card_id": card.id, "card": str(card),
                    "targets": target_names,
                    "desc": f"使用{card}弃置目标一张牌",
                })
                action_id += 1

        # ---- 无懈可击 —— 不能主动出 ----
        elif card.name == "无懈可击":
            continue

        # ---- 装备牌 ----
        elif card.type == "equipment":
            actions.append({
                "id": action_id, "action": "play_card",
                "card_id": card.id, "card": str(card),
                "targets": [f"P{player.seat}({player.hero_name})"],
                "desc": f"装备{card}",
            })
            action_id += 1

    # ---- 武将技能 ----
    # 关羽 - 武圣：红色手牌当杀
    if player.hero_name == "关羽" and player.can_use_slash() and targets_in_range:
        from engine.hero import HeroSkills
        ws_cards = HeroSkills.wusheng_get_slash_cards(player)
        for card in ws_cards:
            target_names = [f"P{t.seat}({t.hero_name})" for t in targets_in_range]
            actions.append({
                "id": action_id, "action": "use_skill",
                "skill": "武圣", "card_id": card.id, "card": str(card),
                "targets": target_names,
                "desc": f"武圣：将{card}当杀使用",
            })
            action_id += 1

    # 赵云 - 龙胆：闪当杀
    if player.hero_name == "赵云" and player.can_use_slash() and targets_in_range:
        from engine.hero import HeroSkills
        ld_cards = HeroSkills.longdan_get_slash_cards(player)
        for card in ld_cards:
            target_names = [f"P{t.seat}({t.hero_name})" for t in targets_in_range]
            actions.append({
                "id": action_id, "action": "use_skill",
                "skill": "龙胆", "card_id": card.id, "card": str(card),
                "targets": target_names,
                "desc": f"龙胆：将{card}当杀使用",
            })
            action_id += 1

    # 刘备 - 仁德：给牌
    if player.hero_name == "刘备" and player.hand and alive_others:
        target_names = [f"P{t.seat}({t.hero_name})" for t in alive_others]
        hand_desc = ", ".join(f"{c.id}:{c.name}" for c in player.hand)
        actions.append({
            "id": action_id, "action": "use_skill",
            "skill": "仁德",
            "targets": target_names,
            "desc": f"仁德：将手牌交给一名角色（可选牌: {hand_desc}）",
        })
        action_id += 1

    # 孙权 - 制衡（每回合限一次）
    if player.hero_name == "孙权" and player.hand and not player.skill_used.get("制衡"):
        hand_desc = ", ".join(f"{c.id}:{c.name}" for c in player.hand)
        actions.append({
            "id": action_id, "action": "use_skill",
            "skill": "制衡",
            "desc": f"制衡：弃任意张手牌摸等量（可选牌: {hand_desc}）",
        })
        action_id += 1

    return actions


def build_available_actions_respond(
    player: "Player",
    response_type: str,
    context: str = "",
) -> List[Dict[str, Any]]:
    """构建响应阶段的可选操作列表。

    response_type: "dodge" / "slash" / "peach" / "nullify"
    """
    actions: List[Dict[str, Any]] = []
    action_id = 0

    # 总是可以不响应
    actions.append({"id": action_id, "action": "pass", "desc": "不响应"})
    action_id += 1

    if response_type == "dodge":
        # 出闪
        for card in player.hand:
            if card.name == "闪":
                actions.append({
                    "id": action_id, "action": "respond",
                    "card_id": card.id, "card": str(card),
                    "desc": f"打出{card}抵消",
                })
                action_id += 1
        # 赵云龙胆：杀当闪
        if player.hero_name == "赵云":
            for card in player.hand:
                if card.name == "杀":
                    actions.append({
                        "id": action_id, "action": "respond",
                        "card_id": card.id, "card": str(card),
                        "skill": "龙胆",
                        "desc": f"龙胆：打出{card}当闪抵消",
                    })
                    action_id += 1

    elif response_type == "slash":
        # 出杀（决斗/南蛮入侵中）
        for card in player.hand:
            if card.name == "杀":
                actions.append({
                    "id": action_id, "action": "respond",
                    "card_id": card.id, "card": str(card),
                    "desc": f"打出{card}",
                })
                action_id += 1
        # 关羽武圣：红色牌当杀
        if player.hero_name == "关羽":
            from engine.hero import HeroSkills
            for card in HeroSkills.wusheng_get_slash_cards(player):
                actions.append({
                    "id": action_id, "action": "respond",
                    "card_id": card.id, "card": str(card),
                    "skill": "武圣",
                    "desc": f"武圣：打出{card}当杀",
                })
                action_id += 1
        # 赵云龙胆：闪当杀
        if player.hero_name == "赵云":
            from engine.hero import HeroSkills
            for card in HeroSkills.longdan_get_slash_cards(player):
                actions.append({
                    "id": action_id, "action": "respond",
                    "card_id": card.id, "card": str(card),
                    "skill": "龙胆",
                    "desc": f"龙胆：打出{card}当杀",
                })
                action_id += 1

    elif response_type == "peach":
        for card in player.hand:
            if card.name == "桃":
                actions.append({
                    "id": action_id, "action": "respond",
                    "card_id": card.id, "card": str(card),
                    "desc": f"使用{card}救人",
                })
                action_id += 1

    elif response_type == "nullify":
        for card in player.hand:
            if card.name == "无懈可击":
                actions.append({
                    "id": action_id, "action": "respond",
                    "card_id": card.id, "card": str(card),
                    "desc": f"打出{card}抵消锦囊",
                })
                action_id += 1

    return actions


def build_available_actions_discard(
    player: "Player",
    discard_count: int,
) -> List[Dict[str, Any]]:
    """构建弃牌阶段的可选操作。"""
    hand_desc = [{"id": c.id, "name": c.name, "suit": c.suit_symbol,
                  "number": c.number_str} for c in player.hand]
    return [{
        "id": 0,
        "action": "discard",
        "desc": f"需弃置{discard_count}张牌",
        "hand": hand_desc,
        "discard_count": discard_count,
    }]
