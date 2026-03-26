"""规则判定模块：距离计算、伤害结算、死亡奖惩。"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, List, Optional

if TYPE_CHECKING:
    from engine.player import Player

logger = logging.getLogger(__name__)


def seat_distance(seat_a: int, seat_b: int, total_players: int) -> int:
    """计算两个座位之间的原始距离（环形最短路径）。"""
    if seat_a == seat_b:
        return 0
    d = abs(seat_a - seat_b)
    return min(d, total_players - d)


def calc_distance(source: "Player", target: "Player", alive_players: List["Player"]) -> int:
    """计算两个玩家之间的实际距离（考虑马和死亡玩家）。

    距离计算规则：
    1. 基础距离 = 环形座位距离（只计算存活玩家）
    2. 目标有 +1马 → 距离+1
    3. 来源有 -1马 → 距离-1（最小为1）
    """
    if source.seat == target.seat:
        return 0

    # 只考虑存活玩家的座位环
    alive_seats = sorted(p.seat for p in alive_players if p.alive)
    if source.seat not in alive_seats or target.seat not in alive_seats:
        return 999

    n = len(alive_seats)
    idx_s = alive_seats.index(source.seat)
    idx_t = alive_seats.index(target.seat)

    d = abs(idx_s - idx_t)
    base_dist = min(d, n - d)

    # +1马（防御马）使目标距离+1
    if target.horse_plus:
        base_dist += 1

    # -1马（进攻马）使来源距离-1
    if source.horse_minus:
        base_dist -= 1

    return max(base_dist, 1)


def in_attack_range(source: "Player", target: "Player", alive_players: List["Player"]) -> bool:
    """判断目标是否在来源的攻击范围内。"""
    if not source.alive or not target.alive:
        return False
    if source.seat == target.seat:
        return False
    dist = calc_distance(source, target, alive_players)
    return dist <= source.attack_range


def get_targets_in_range(source: "Player", alive_players: List["Player"]) -> List["Player"]:
    """获取攻击范围内的所有目标。"""
    return [p for p in alive_players
            if p.alive and p.seat != source.seat
            and in_attack_range(source, p, alive_players)]


def cards_to_discard(player: "Player") -> int:
    """计算需要弃置的牌数。"""
    if not player.alive:
        return 0
    excess = player.hand_count - max(player.hp, 0)
    return max(excess, 0)


def check_game_over(players: List["Player"]) -> Optional[str]:
    """检查游戏是否结束，返回胜利阵营或 None。

    Returns:
        "lord"   - 主公方胜利（反贼和内奸全灭）
        "rebel"  - 反贼胜利
        "spy"    - 内奸胜利
        None     - 游戏继续
    """
    from engine.player import IDENTITY_LORD, IDENTITY_REBEL, IDENTITY_SPY

    lord_alive = any(p.alive and p.identity == IDENTITY_LORD for p in players)

    if not lord_alive:
        # 主公死了 —— 检查是否只剩内奸
        alive_identities = {p.identity for p in players if p.alive}
        if alive_identities == {IDENTITY_SPY}:
            return "spy"
        return "rebel"

    # 主公活着 —— 检查反贼和内奸是否全灭
    rebels_alive = any(p.alive and p.identity == IDENTITY_REBEL for p in players)
    spy_alive = any(p.alive and p.identity == IDENTITY_SPY for p in players)

    if not rebels_alive and not spy_alive:
        return "lord"

    return None
