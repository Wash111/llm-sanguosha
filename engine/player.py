"""Player 抽象基类与玩家状态管理。"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from engine.card import Card, SUBTYPE_WEAPON, SUBTYPE_ARMOR, SUBTYPE_HORSE_PLUS, SUBTYPE_HORSE_MINUS

logger = logging.getLogger(__name__)

# 身份常量
IDENTITY_LORD = "lord"
IDENTITY_LOYALIST = "loyalist"
IDENTITY_REBEL = "rebel"
IDENTITY_SPY = "spy"
IDENTITY_ALL = [IDENTITY_LORD, IDENTITY_LOYALIST, IDENTITY_REBEL, IDENTITY_SPY]

IDENTITY_NAMES = {
    IDENTITY_LORD: "主公",
    IDENTITY_LOYALIST: "忠臣",
    IDENTITY_REBEL: "反贼",
    IDENTITY_SPY: "内奸",
}

# 装备槽位
EQUIP_SLOTS = {
    SUBTYPE_WEAPON: "weapon",
    SUBTYPE_ARMOR: "armor",
    SUBTYPE_HORSE_PLUS: "horse_plus",
    SUBTYPE_HORSE_MINUS: "horse_minus",
}


class Player(ABC):
    """玩家抽象基类。

    Engine 通过 decide() 获取玩家决策，不关心具体实现（LLM/Human/Random）。
    """

    def __init__(self, seat: int, name: str):
        self.seat = seat
        self.name = name

        # 身份与武将（游戏开始时设置）
        self.identity: str = ""
        self.hero_name: str = ""
        self.skill_name: str = ""

        # 状态
        self.hp: int = 0
        self.max_hp: int = 0
        self.alive: bool = True
        self.identity_revealed: bool = False  # 身份是否已公开（主公/死亡后）

        # 手牌与装备
        self.hand: List[Card] = []
        self.equipment: Dict[str, Optional[Card]] = {
            "weapon": None,
            "armor": None,
            "horse_plus": None,
            "horse_minus": None,
        }

        # 回合内状态
        self.slash_used: int = 0  # 本回合已出杀的次数
        self.skill_used: Dict[str, bool] = {}  # 本回合已使用的限一次技能

    def setup(self, identity: str, hero_name: str, skill_name: str, max_hp: int) -> None:
        """初始化身份和武将。"""
        self.identity = identity
        self.hero_name = hero_name
        self.skill_name = skill_name
        self.max_hp = max_hp
        self.hp = max_hp
        self.identity_revealed = (identity == IDENTITY_LORD)

    @abstractmethod
    def decide(self, game_state: Dict[str, Any]) -> Dict[str, Any]:
        """接收游戏状态，返回决策。

        Args:
            game_state: 当前可见游戏状态，包含可选操作列表

        Returns:
            {"action": str, "card": str|None, "card_id": int|None,
             "target": str|None, "reasoning": str, ...}
        """
        ...

    # ---- 手牌操作 ----

    def add_cards(self, cards: List[Card]) -> None:
        """添加手牌。"""
        self.hand.extend(cards)

    def remove_card(self, card_id: int) -> Optional[Card]:
        """按 ID 移除一张手牌。"""
        for i, c in enumerate(self.hand):
            if c.id == card_id:
                return self.hand.pop(i)
        return None

    def remove_card_by_name(self, name: str) -> Optional[Card]:
        """按名称移除一张手牌（取第一张匹配的）。"""
        for i, c in enumerate(self.hand):
            if c.name == name:
                return self.hand.pop(i)
        return None

    def has_card(self, name: str) -> bool:
        """手牌中是否有指定名称的牌。"""
        return any(c.name == name for c in self.hand)

    def has_card_id(self, card_id: int) -> bool:
        """手牌中是否有指定 ID 的牌。"""
        return any(c.id == card_id for c in self.hand)

    def get_card_by_id(self, card_id: int) -> Optional[Card]:
        """按 ID 获取手牌（不移除）。"""
        for c in self.hand:
            if c.id == card_id:
                return c
        return None

    def count_cards(self, name: str) -> int:
        """统计指定名称的手牌数量。"""
        return sum(1 for c in self.hand if c.name == name)

    # ---- 装备操作 ----

    def equip(self, card: Card) -> Optional[Card]:
        """装备一张装备牌，返回被替换的旧装备（如有）。"""
        slot = EQUIP_SLOTS.get(card.subtype)
        if slot is None:
            logger.warning(f"无法装备: {card} 不是有效装备类型")
            return None
        old = self.equipment[slot]
        self.equipment[slot] = card
        return old

    def unequip(self, slot: str) -> Optional[Card]:
        """卸下指定槽位的装备。"""
        card = self.equipment.get(slot)
        if card:
            self.equipment[slot] = None
        return card

    @property
    def weapon(self) -> Optional[Card]:
        return self.equipment["weapon"]

    @property
    def armor(self) -> Optional[Card]:
        return self.equipment["armor"]

    @property
    def horse_plus(self) -> Optional[Card]:
        return self.equipment["horse_plus"]

    @property
    def horse_minus(self) -> Optional[Card]:
        return self.equipment["horse_minus"]

    @property
    def attack_range(self) -> int:
        """当前攻击范围。"""
        if self.weapon:
            return self.weapon.attack_range
        return 1

    @property
    def has_unlimited_slash(self) -> bool:
        """是否可以无限出杀（诸葛连弩/张飞咆哮）。"""
        if self.weapon and self.weapon.name == "诸葛连弩":
            return True
        if self.hero_name == "张飞":
            return True
        return False

    def can_use_slash(self) -> bool:
        """本回合是否还能出杀。"""
        if self.has_unlimited_slash:
            return True
        return self.slash_used < 1

    @property
    def hand_count(self) -> int:
        return len(self.hand)

    @property
    def equip_count(self) -> int:
        return sum(1 for v in self.equipment.values() if v is not None)

    @property
    def total_card_count(self) -> int:
        """手牌 + 装备总数。"""
        return self.hand_count + self.equip_count

    def get_all_cards(self) -> List[Card]:
        """获取所有牌（手牌+装备），用于死亡弃牌等。"""
        cards = list(self.hand)
        for card in self.equipment.values():
            if card:
                cards.append(card)
        return cards

    def clear_all_cards(self) -> List[Card]:
        """清除所有手牌和装备，返回被清除的牌。"""
        cards = self.get_all_cards()
        self.hand.clear()
        for slot in self.equipment:
            self.equipment[slot] = None
        return cards

    def reset_turn_state(self) -> None:
        """重置回合内状态。"""
        self.slash_used = 0
        self.skill_used.clear()

    # ---- 体力操作 ----

    def take_damage(self, amount: int = 1) -> None:
        """受到伤害。"""
        self.hp -= amount

    def heal(self, amount: int = 1) -> None:
        """回复体力（不超过上限）。"""
        self.hp = min(self.hp + amount, self.max_hp)

    @property
    def is_dying(self) -> bool:
        """是否处于濒死状态。"""
        return self.hp <= 0 and self.alive

    def die(self) -> None:
        """死亡。"""
        self.alive = False
        self.identity_revealed = True

    # ---- 信息展示 ----

    def visible_info(self, is_self: bool = False) -> Dict[str, Any]:
        """返回对外可见的信息。"""
        info: Dict[str, Any] = {
            "seat": self.seat,
            "name": self.name,
            "hero": self.hero_name,
            "skill": self.skill_name,
            "hp": self.hp,
            "max_hp": self.max_hp,
            "alive": self.alive,
            "hand_count": self.hand_count,
            "equipment": {k: str(v) if v else None for k, v in self.equipment.items()},
        }
        if self.identity_revealed:
            info["identity"] = IDENTITY_NAMES.get(self.identity, self.identity)
        else:
            info["identity"] = "未知"

        if is_self:
            info["hand"] = [{"id": c.id, "name": c.name, "suit": c.suit_symbol,
                             "number": c.number_str, "type": c.type} for c in self.hand]
            info["identity"] = IDENTITY_NAMES.get(self.identity, self.identity)

        return info

    def __str__(self) -> str:
        status = "☠" if not self.alive else f"HP:{self.hp}/{self.max_hp}"
        return f"P{self.seat}[{self.hero_name}] {status}"

    def __repr__(self) -> str:
        return f"Player(seat={self.seat}, hero={self.hero_name}, hp={self.hp}/{self.max_hp})"
