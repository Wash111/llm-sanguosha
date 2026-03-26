"""武将定义与技能实现。

每个技能通过 HeroSkills 类的静态方法实现，由 Game Engine 在对应时机调用。
技能需要 LLM 决策时，通过 player.decide() 获取。
"""

from __future__ import annotations

import json
import logging
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, TYPE_CHECKING

from engine.card import Card, RED_SUITS

if TYPE_CHECKING:
    from engine.player import Player

logger = logging.getLogger(__name__)


@dataclass
class HeroDef:
    """武将定义。"""
    name: str
    max_hp: int
    is_lord: bool
    skill_name: str
    skill_desc: str


def load_heroes(config_path: str | Path) -> Dict[str, HeroDef]:
    """从 heroes.json 加载武将定义。"""
    path = Path(config_path)
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    heroes = {}
    for h in data["heroes"]:
        heroes[h["name"]] = HeroDef(
            name=h["name"],
            max_hp=h["max_hp"],
            is_lord=h["is_lord"],
            skill_name=h["skill_name"],
            skill_desc=h["skill_desc"],
        )
    return heroes


class HeroSkills:
    """武将技能实现。

    每个技能为独立方法，由 GameEngine 在对应时机调用。
    返回值和副作用因技能而异。
    """

    # ============================================================
    # 回合开始阶段触发的技能
    # ============================================================

    @staticmethod
    def luoshen(player: "Player", deck: Any) -> List[Card]:
        """甄姬 - 洛神：回合开始判定，黑色获得判定牌并可继续。

        由 Engine 调用，不需要 LLM 决策（自动判定直到红色）。
        返回获得的牌列表。
        """
        gained: List[Card] = []
        while True:
            drawn = deck.draw(1)
            if not drawn:
                break
            card = drawn[0]
            logger.info(f"  [洛神] {player.hero_name} 判定: {card}")
            if card.is_black:
                gained.append(card)
                logger.info(f"  [洛神] 黑色! 获得 {card}，继续判定")
            else:
                deck.discard([card])
                logger.info(f"  [洛神] 红色，判定结束")
                break
        if gained:
            player.add_cards(gained)
            logger.info(f"  [洛神] 共获得 {len(gained)} 张牌")
        return gained

    @staticmethod
    def guanxing(player: "Player", deck: Any, alive_count: int) -> None:
        """诸葛亮 - 观星：查看牌堆顶X张牌，分配到顶部和底部。

        简化实现：在 LLM 版本中让 LLM 决定分配。
        简易版：自动将好牌（杀闪桃）放顶部，其他放底部。
        """
        x = min(alive_count, 5)
        top_cards = deck.draw(x)
        if not top_cards:
            return

        logger.info(f"  [观星] {player.hero_name} 查看 {len(top_cards)} 张牌")

        # 简易策略：按优先级排序放回顶部
        priority = {"桃": 0, "杀": 1, "闪": 2, "无中生有": 3}
        good_cards = sorted(
            [c for c in top_cards if c.name in priority],
            key=lambda c: priority.get(c.name, 99)
        )
        bad_cards = [c for c in top_cards if c.name not in priority]

        # 好牌放顶部，差牌放底部
        if good_cards:
            deck.put_top(good_cards)
            logger.info(f"  [观星] 放回顶部: {[str(c) for c in good_cards]}")
        if bad_cards:
            deck.put_bottom(bad_cards)
            logger.info(f"  [观星] 放回底部: {[str(c) for c in bad_cards]}")

    # ============================================================
    # 出牌阶段的被动技能（影响可选操作）
    # ============================================================

    @staticmethod
    def wusheng_get_slash_cards(player: "Player") -> List[Card]:
        """关羽 - 武圣：获取可当杀使用的红色手牌。"""
        return [c for c in player.hand if c.suit in RED_SUITS and c.name != "杀"]

    @staticmethod
    def longdan_get_slash_cards(player: "Player") -> List[Card]:
        """赵云 - 龙胆：获取可当杀使用的闪。"""
        return [c for c in player.hand if c.name == "闪"]

    @staticmethod
    def longdan_get_dodge_cards(player: "Player") -> List[Card]:
        """赵云 - 龙胆：获取可当闪打出的杀。"""
        return [c for c in player.hand if c.name == "杀"]

    # ============================================================
    # 主动技能（出牌阶段使用）
    # ============================================================

    @staticmethod
    def rende(player: "Player", target: "Player", card_ids: List[int]) -> List[Card]:
        """刘备 - 仁德：将手牌交给目标角色。

        返回实际转移的牌。
        """
        transferred: List[Card] = []
        for cid in card_ids:
            card = player.remove_card(cid)
            if card:
                target.add_cards([card])
                transferred.append(card)
        if transferred:
            logger.info(f"  [仁德] {player.hero_name} 给了 {target.hero_name} {len(transferred)} 张牌")
        return transferred

    @staticmethod
    def zhiheng(player: "Player", card_ids: List[int], deck: Any) -> List[Card]:
        """孙权 - 制衡：弃任意张手牌，摸等量。

        返回摸到的牌。
        """
        discarded: List[Card] = []
        for cid in card_ids:
            card = player.remove_card(cid)
            if card:
                discarded.append(card)

        if not discarded:
            return []

        deck.discard(discarded)
        drawn = deck.draw(len(discarded))
        player.add_cards(drawn)
        logger.info(f"  [制衡] {player.hero_name} 弃 {len(discarded)} 张，摸 {len(drawn)} 张")
        return drawn

    # ============================================================
    # 受伤后触发的技能
    # ============================================================

    @staticmethod
    def jianxiong(player: "Player", damage_card: Optional[Card]) -> Optional[Card]:
        """曹操 - 奸雄：受到伤害后获得造成伤害的牌。

        返回获得的牌。
        """
        if damage_card:
            player.add_cards([damage_card])
            logger.info(f"  [奸雄] {player.hero_name} 获得了 {damage_card}")
            return damage_card
        return None

    @staticmethod
    def fankui(player: "Player", source: "Player") -> Optional[Card]:
        """司马懿 - 反馈：受到伤害后获得来源一张手牌。

        简化实现：随机抽一张。
        返回获得的牌。
        """
        if not source.hand:
            logger.info(f"  [反馈] {source.hero_name} 没有手牌可抽")
            return None

        # 随机抽一张
        idx = random.randint(0, len(source.hand) - 1)
        card = source.hand.pop(idx)
        player.add_cards([card])
        logger.info(f"  [反馈] {player.hero_name} 从 {source.hero_name} 抽到 {card}")
        return card

    # ============================================================
    # 吕布 - 无双（被动，影响杀和决斗的响应）
    # ============================================================

    @staticmethod
    def wushuang_dodge_count(source: "Player") -> int:
        """吕布使用杀时，目标需要出几张闪。"""
        if source.hero_name == "吕布":
            return 2
        return 1

    @staticmethod
    def wushuang_slash_count(source_or_target: "Player") -> int:
        """决斗中涉及吕布时，对方需要出几张杀。"""
        if source_or_target.hero_name == "吕布":
            return 2
        return 1

    # ============================================================
    # 八卦阵判定
    # ============================================================

    @staticmethod
    def bagua_judge(player: "Player", deck: Any) -> bool:
        """八卦阵判定：翻一张牌，红色视为出闪。

        返回 True 表示判定成功（视为出闪）。
        """
        if not player.armor or player.armor.name != "八卦阵":
            return False

        drawn = deck.draw(1)
        if not drawn:
            return False

        card = drawn[0]
        success = card.is_red
        deck.discard([card])
        logger.info(f"  [八卦阵] {player.hero_name} 判定: {card} → {'成功' if success else '失败'}")
        return success
