"""Card 数据结构与 Deck 牌堆管理。"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional


# 花色常量
SUIT_SPADE = "spade"
SUIT_HEART = "heart"
SUIT_CLUB = "club"
SUIT_DIAMOND = "diamond"

RED_SUITS = {SUIT_HEART, SUIT_DIAMOND}
BLACK_SUITS = {SUIT_SPADE, SUIT_CLUB}

# 牌类型常量
TYPE_BASIC = "basic"
TYPE_TRICK = "trick"
TYPE_EQUIPMENT = "equipment"

# 装备子类型
SUBTYPE_WEAPON = "weapon"
SUBTYPE_ARMOR = "armor"
SUBTYPE_HORSE_PLUS = "horse_plus"
SUBTYPE_HORSE_MINUS = "horse_minus"


@dataclass
class Card:
    """一张卡牌。"""
    id: int
    name: str
    type: str           # basic / trick / equipment
    subtype: str        # weapon / armor / horse_plus / horse_minus / single / aoe / instant / single_self / ""
    suit: str           # spade / heart / club / diamond
    number: int         # 1-13
    attack_range: int = 0  # 仅武器有效

    @property
    def is_red(self) -> bool:
        return self.suit in RED_SUITS

    @property
    def is_black(self) -> bool:
        return self.suit in BLACK_SUITS

    @property
    def suit_symbol(self) -> str:
        symbols = {"spade": "♠", "heart": "♥", "club": "♣", "diamond": "♦"}
        return symbols.get(self.suit, "?")

    @property
    def number_str(self) -> str:
        special = {1: "A", 11: "J", 12: "Q", 13: "K"}
        return special.get(self.number, str(self.number))

    def __str__(self) -> str:
        return f"[{self.name} {self.suit_symbol}{self.number_str}]"

    def __repr__(self) -> str:
        return f"Card(id={self.id}, {self.name} {self.suit_symbol}{self.number_str})"


class Deck:
    """牌堆管理：洗牌、摸牌、弃牌、重洗。"""

    def __init__(self, cards: Optional[List[Card]] = None, seed: Optional[int] = None):
        self._draw_pile: List[Card] = list(cards) if cards else []
        self._discard_pile: List[Card] = []
        self._rng = random.Random(seed)
        self._next_id = max((c.id for c in self._draw_pile), default=0) + 1

    @classmethod
    def from_config(cls, config_path: str | Path, seed: Optional[int] = None) -> "Deck":
        """从 cards.json 加载牌堆。"""
        path = Path(config_path)
        with open(path, encoding="utf-8") as f:
            data = json.load(f)

        cards: List[Card] = []
        card_id = 1
        for card_def in data["cards"]:
            for copy in card_def["copies"]:
                cards.append(Card(
                    id=card_id,
                    name=card_def["name"],
                    type=card_def["type"],
                    subtype=card_def.get("subtype", ""),
                    suit=copy["suit"],
                    number=copy["number"],
                    attack_range=card_def.get("attack_range", 0),
                ))
                card_id += 1

        deck = cls(cards, seed=seed)
        deck._next_id = card_id
        deck.shuffle()
        return deck

    def shuffle(self) -> None:
        """洗牌。"""
        self._rng.shuffle(self._draw_pile)

    def draw(self, count: int = 1) -> List[Card]:
        """摸牌。牌堆不足时自动将弃牌堆洗入。"""
        drawn: List[Card] = []
        for _ in range(count):
            if not self._draw_pile:
                if not self._discard_pile:
                    break  # 完全没牌了
                self._draw_pile = self._discard_pile
                self._discard_pile = []
                self.shuffle()
            if self._draw_pile:
                drawn.append(self._draw_pile.pop())
        return drawn

    def peek(self, count: int = 1) -> List[Card]:
        """查看牌堆顶部的牌（不取走）。"""
        # 先确保牌堆够
        if len(self._draw_pile) < count and self._discard_pile:
            self._draw_pile = self._discard_pile + self._draw_pile
            self._discard_pile = []
            self.shuffle()
        return list(reversed(self._draw_pile[-count:])) if self._draw_pile else []

    def put_top(self, cards: List[Card]) -> None:
        """将牌放回牌堆顶部。"""
        self._draw_pile.extend(reversed(cards))

    def put_bottom(self, cards: List[Card]) -> None:
        """将牌放到牌堆底部。"""
        for card in cards:
            self._draw_pile.insert(0, card)

    def discard(self, cards: List[Card]) -> None:
        """将牌放入弃牌堆。"""
        self._discard_pile.extend(cards)

    @property
    def draw_pile_count(self) -> int:
        return len(self._draw_pile)

    @property
    def discard_pile_count(self) -> int:
        return len(self._discard_pile)

    @property
    def total_count(self) -> int:
        return len(self._draw_pile) + len(self._discard_pile)
