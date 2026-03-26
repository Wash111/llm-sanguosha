"""三国杀核心游戏引擎。

回合流转、出牌执行、响应链处理、胜负判定。
Engine 不依赖 LLM 层，只通过 player.decide() 获取决策。
"""

from __future__ import annotations

import logging
import random
from typing import Any, Dict, List, Optional

from engine.card import Card, Deck, TYPE_EQUIPMENT
from engine.player import Player, IDENTITY_LORD, IDENTITY_LOYALIST, IDENTITY_REBEL, IDENTITY_SPY, IDENTITY_NAMES
from engine.hero import HeroDef, HeroSkills, load_heroes
from engine.rules import (
    calc_distance, in_attack_range, get_targets_in_range,
    cards_to_discard, check_game_over,
)
from engine.state import (
    serialize_game_state, build_available_actions_play,
    build_available_actions_respond, build_available_actions_discard,
)

logger = logging.getLogger(__name__)


class GameEngine:
    """三国杀核心引擎。"""

    def __init__(
        self,
        players: List[Player],
        deck: Deck,
        heroes: Dict[str, HeroDef],
        seed: Optional[int] = None,
        on_event=None,
    ):
        self.players = players
        self.deck = deck
        self.heroes = heroes
        self.rng = random.Random(seed)

        self.turn_number = 0
        self.current_player_idx = 0
        self.game_over = False
        self.winner: Optional[str] = None
        self.action_log: List[str] = []
        self.events: List[Dict[str, Any]] = []  # 结构化事件，供 GUI 回放
        self._on_event = on_event  # 回调函数 f(event_dict)

    # ================================================================
    # 游戏初始化
    # ================================================================

    def setup_game(self) -> None:
        """初始化游戏：分配身份、选择武将、发初始手牌。"""
        n = len(self.players)
        assert n == 5, "目前仅支持5人局"

        # 分配身份
        identities = [IDENTITY_LORD, IDENTITY_LOYALIST, IDENTITY_REBEL, IDENTITY_REBEL, IDENTITY_SPY]
        self.rng.shuffle(identities)
        # 确保第一个玩家是主公（简化处理）
        lord_idx = identities.index(IDENTITY_LORD)
        identities[0], identities[lord_idx] = identities[lord_idx], identities[0]

        # 选择武将（简化：随机分配，主公从可做主公的武将中选）
        hero_list = list(self.heroes.values())
        lord_heroes = [h for h in hero_list if h.is_lord]
        other_heroes = list(hero_list)

        self.rng.shuffle(lord_heroes)
        self.rng.shuffle(other_heroes)

        # 主公选武将
        lord_hero = lord_heroes[0]
        remaining_heroes = [h for h in other_heroes if h.name != lord_hero.name]
        self.rng.shuffle(remaining_heroes)

        for i, player in enumerate(self.players):
            identity = identities[i]
            if identity == IDENTITY_LORD:
                hero = lord_hero
            else:
                hero = remaining_heroes.pop(0)

            player.setup(
                identity=identity,
                hero_name=hero.name,
                skill_name=hero.skill_name,
                max_hp=hero.max_hp + (1 if identity == IDENTITY_LORD else 0),
            )
            # 主公体力+1
            if identity == IDENTITY_LORD:
                player.hp = player.max_hp

            self._log(f"P{player.seat} 身份={IDENTITY_NAMES[identity]} 武将={hero.name}({hero.skill_name})")

        # 发初始手牌（每人4张）
        for player in self.players:
            cards = self.deck.draw(4)
            player.add_cards(cards)
            self._log(f"P{player.seat}[{player.hero_name}] 初始手牌: {[str(c) for c in cards]}")

        self.current_player_idx = 0  # 主公先手

        # 发射初始化事件
        self._emit("game_setup", players=[
            {"seat": p.seat, "hero": p.hero_name, "identity": IDENTITY_NAMES[p.identity],
             "skill": p.skill_name, "hp": p.hp, "max_hp": p.max_hp}
            for p in self.players
        ])

    # ================================================================
    # 游戏主循环
    # ================================================================

    def run(self) -> str:
        """运行完整游戏，返回胜利阵营。"""
        self.setup_game()

        while not self.game_over:
            player = self.players[self.current_player_idx]
            if player.alive:
                self.turn_number += 1
                self._play_turn(player)

                # 检查胜负
                result = check_game_over(self.players)
                if result:
                    self.game_over = True
                    self.winner = result
                    self._log(f"\n{'='*50}")
                    self._log(f"游戏结束！{self._winner_text(result)}")
                    self._log(f"{'='*50}")
                    self._emit("game_over", winner=result, winner_text=self._winner_text(result),
                               total_turns=self.turn_number)
                    break

            # 下一个玩家
            self.current_player_idx = (self.current_player_idx + 1) % len(self.players)

            # 安全阀：防止无限循环
            if self.turn_number > 200:
                self._log("回合数超过200，强制结束")
                self.game_over = True
                self.winner = "draw"
                break

        return self.winner or "draw"

    def _play_turn(self, player: Player) -> None:
        """执行一个完整回合。"""
        self._log(f"\n{'='*40}")
        self._log(f"第{self.turn_number}回合 - P{player.seat}[{player.hero_name}] 的回合")
        self._log(f"  体力: {player.hp}/{player.max_hp} 手牌: {player.hand_count}张")

        self._emit("turn_start", seat=player.seat, hero=player.hero_name)

        player.reset_turn_state()

        # 1. 回合开始阶段 —— 触发技能
        self._phase_turn_start(player)
        if self.game_over:
            return

        # 2. 摸牌阶段
        self._phase_draw(player)

        # 3. 出牌阶段
        self._phase_play(player)
        if self.game_over:
            return

        # 4. 弃牌阶段
        self._phase_discard(player)

    # ================================================================
    # 各阶段实现
    # ================================================================

    def _phase_turn_start(self, player: Player) -> None:
        """回合开始阶段 —— 武将技能。"""
        # 甄姬 - 洛神
        if player.hero_name == "甄姬":
            self._log(f"  {player.hero_name} 发动洛神")
            HeroSkills.luoshen(player, self.deck)

        # 诸葛亮 - 观星
        elif player.hero_name == "诸葛亮":
            alive_count = sum(1 for p in self.players if p.alive)
            self._log(f"  {player.hero_name} 发动观星")
            HeroSkills.guanxing(player, self.deck, alive_count)

    def _phase_draw(self, player: Player) -> None:
        """摸牌阶段。"""
        cards = self.deck.draw(2)
        player.add_cards(cards)
        self._log(f"  摸牌: {[str(c) for c in cards]}")
        self._emit("draw_cards", seat=player.seat, cards=[{"name": c.name, "suit": c.suit_symbol, "number": c.number_str} for c in cards])

    def _phase_play(self, player: Player) -> None:
        """出牌阶段 —— 循环直到玩家选择结束。"""
        max_actions = 50  # 防止无限出牌
        for _ in range(max_actions):
            if self.game_over or not player.alive:
                return

            actions = build_available_actions_play(
                player, self.players, get_targets_in_range
            )

            # 只剩"结束出牌"一个选项
            if len(actions) <= 1:
                self._log(f"  无可用操作，自动结束出牌")
                return

            state = serialize_game_state(
                current_player=player,
                all_players=self.players,
                turn_number=self.turn_number,
                action_log=self.action_log,
                phase="play",
                available_actions=actions,
            )

            decision = player.decide(state)
            action = decision.get("action", "end_turn")
            reasoning = decision.get("reasoning", "")

            if reasoning:
                self._log(f"  [推理] {reasoning}")
                self._emit("thinking", seat=player.seat, hero=player.hero_name,
                           action=action, reasoning=reasoning)

            if action == "end_turn":
                self._log(f"  结束出牌阶段")
                return

            elif action == "play_card":
                self._execute_play_card(player, decision)

            elif action == "use_skill":
                self._execute_use_skill(player, decision)

            else:
                self._log(f"  未知操作: {action}，结束出牌")
                return

    def _phase_discard(self, player: Player) -> None:
        """弃牌阶段。"""
        count = cards_to_discard(player)
        if count <= 0:
            return

        self._log(f"  需弃置{count}张牌（手牌{player.hand_count}张 > 体力{player.hp}）")

        actions = build_available_actions_discard(player, count)
        state = serialize_game_state(
            current_player=player,
            all_players=self.players,
            turn_number=self.turn_number,
            action_log=self.action_log,
            phase="discard",
            available_actions=actions,
        )

        decision = player.decide(state)
        card_ids = decision.get("card_ids", [])

        # 验证并弃牌
        discarded: List[Card] = []
        for cid in card_ids[:count]:
            card = player.remove_card(cid)
            if card:
                discarded.append(card)

        # 如果 LLM 没弃够，自动弃最后的牌
        while len(discarded) < count and player.hand:
            discarded.append(player.hand.pop())

        if discarded:
            self.deck.discard(discarded)
            self._log(f"  弃牌: {[str(c) for c in discarded]}")

    # ================================================================
    # 出牌执行
    # ================================================================

    def _execute_play_card(self, player: Player, decision: Dict) -> None:
        """执行出牌。"""
        card_id = decision.get("card_id")
        target_str = decision.get("target", "")

        card = player.remove_card(card_id)
        if not card:
            self._log(f"  无效出牌: 找不到牌 id={card_id}")
            return

        target = self._resolve_target(target_str)

        self._log(f"  出牌: {card}" + (f" → P{target.seat}[{target.hero_name}]" if target else ""))
        self._emit("play_card", seat=player.seat, card=card.name,
                   card_suit=card.suit_symbol, card_number=card.number_str,
                   target_seat=target.seat if target else None,
                   target_hero=target.hero_name if target else None)

        # 装备牌
        if card.type == TYPE_EQUIPMENT:
            old = player.equip(card)
            if old:
                self.deck.discard([old])
                self._log(f"    替换装备: {old}")
            self._log_action(f"P{player.seat}[{player.hero_name}] 装备了{card.name}")
            return

        # 基本牌 - 杀
        if card.name == "杀":
            player.slash_used += 1
            self._resolve_slash(player, target, card)

        # 基本牌 - 桃
        elif card.name == "桃":
            player.heal(1)
            self.deck.discard([card])
            self._log(f"    回复1点体力 → {player.hp}/{player.max_hp}")
            self._log_action(f"P{player.seat}[{player.hero_name}] 使用桃回复体力")

        # 锦囊 - 决斗
        elif card.name == "决斗":
            if target and self._ask_nullify(player, card, target):
                self.deck.discard([card])
                return
            self._resolve_duel(player, target, card)

        # 锦囊 - 南蛮入侵
        elif card.name == "南蛮入侵":
            if self._ask_nullify(player, card, None):
                self.deck.discard([card])
                return
            self._resolve_aoe(player, card, response_type="slash")

        # 锦囊 - 万箭齐发
        elif card.name == "万箭齐发":
            if self._ask_nullify(player, card, None):
                self.deck.discard([card])
                return
            self._resolve_aoe(player, card, response_type="dodge")

        # 锦囊 - 无中生有
        elif card.name == "无中生有":
            if self._ask_nullify(player, card, player):
                self.deck.discard([card])
                return
            drawn = self.deck.draw(2)
            player.add_cards(drawn)
            self.deck.discard([card])
            self._log(f"    摸2张牌")
            self._log_action(f"P{player.seat}[{player.hero_name}] 使用无中生有摸2张牌")

        # 锦囊 - 过河拆桥
        elif card.name == "过河拆桥":
            if target and self._ask_nullify(player, card, target):
                self.deck.discard([card])
                return
            self._resolve_guohe(player, target, card)

        else:
            self._log(f"    未处理的牌: {card.name}")
            self.deck.discard([card])

    def _execute_use_skill(self, player: Player, decision: Dict) -> None:
        """执行武将技能。"""
        skill = decision.get("skill", "")
        card_id = decision.get("card_id")
        target_str = decision.get("target", "")
        target = self._resolve_target(target_str)

        if skill == "武圣" and player.hero_name == "关羽":
            card = player.remove_card(card_id)
            if card and target:
                player.slash_used += 1
                self._log(f"  武圣: {card} 当杀 → P{target.seat}[{target.hero_name}]")
                self._resolve_slash(player, target, card)
            elif card:
                player.add_cards([card])  # 放回

        elif skill == "龙胆" and player.hero_name == "赵云":
            card = player.remove_card(card_id)
            if card and target:
                player.slash_used += 1
                self._log(f"  龙胆: {card} 当杀 → P{target.seat}[{target.hero_name}]")
                self._resolve_slash(player, target, card)
            elif card:
                player.add_cards([card])

        elif skill == "仁德" and player.hero_name == "刘备":
            card_ids = decision.get("card_ids", [card_id] if card_id else [])
            if target and card_ids:
                HeroSkills.rende(player, target, card_ids)
                self._log_action(f"P{player.seat}[{player.hero_name}] 仁德给了P{target.seat}[{target.hero_name}]牌")

        elif skill == "制衡" and player.hero_name == "孙权":
            card_ids = decision.get("card_ids", [])
            if card_ids:
                HeroSkills.zhiheng(player, card_ids, self.deck)
                player.skill_used["制衡"] = True
                self._log_action(f"P{player.seat}[{player.hero_name}] 发动制衡")

        else:
            self._log(f"  未知技能: {skill}")

    # ================================================================
    # 响应链处理
    # ================================================================

    def _resolve_slash(self, source: Player, target: Optional[Player], card: Card) -> None:
        """处理杀的响应链。"""
        if not target or not target.alive:
            self.deck.discard([card])
            return

        dodge_needed = HeroSkills.wushuang_dodge_count(source)
        self._log_action(f"P{source.seat}[{source.hero_name}] 对P{target.seat}[{target.hero_name}] 使用了杀")

        # 八卦阵判定
        if target.armor and target.armor.name == "八卦阵":
            if HeroSkills.bagua_judge(target, self.deck):
                self.deck.discard([card])
                self._log(f"    八卦阵判定成功，杀被抵消")
                return

        # 询问出闪
        dodged = self._ask_response_multi(target, "dodge", dodge_needed,
                                          f"P{source.seat}[{source.hero_name}]对你使用了杀，请出闪")
        damage_card = card  # 用于奸雄

        if dodged:
            self._log(f"    P{target.seat}[{target.hero_name}] 出闪抵消")
            self.deck.discard([card])
            # 青龙偃月刀追杀
            if source.weapon and source.weapon.name == "青龙偃月刀" and source.alive:
                self._log(f"    青龙偃月刀：可再出一张杀")
                if source.has_card("杀") or (source.hero_name == "关羽") or (source.hero_name == "赵云"):
                    # 询问是否追杀
                    resp_state = serialize_game_state(
                        current_player=source, all_players=self.players,
                        turn_number=self.turn_number, action_log=self.action_log,
                        phase="play",
                        extra_context=f"青龙偃月刀效果：你的杀被P{target.seat}[{target.hero_name}]闪了，你可以再出一张杀",
                        available_actions=build_available_actions_respond(source, "slash",
                            f"青龙偃月刀追杀P{target.seat}"),
                    )
                    resp = source.decide(resp_state)
                    if resp.get("action") == "respond" and resp.get("card_id"):
                        follow_card = source.remove_card(resp["card_id"])
                        if follow_card:
                            self._log(f"    青龙偃月刀追杀: {follow_card}")
                            self._resolve_slash(source, target, follow_card)
                            return
        else:
            self.deck.discard([card])
            self._log(f"    P{target.seat}[{target.hero_name}] 未出闪")
            self._deal_damage(source, target, 1, damage_card)

    def _resolve_duel(self, source: Player, target: Optional[Player], card: Card) -> None:
        """处理决斗。"""
        if not target or not target.alive:
            self.deck.discard([card])
            return

        self._log_action(f"P{source.seat}[{source.hero_name}] 对P{target.seat}[{target.hero_name}] 使用决斗")

        # 决斗：目标先出杀，然后来源出杀，轮流
        attacker, defender = target, source  # 目标先出
        damage_card = card
        self.deck.discard([card])

        while True:
            # 吕布无双影响
            slash_needed = HeroSkills.wushuang_slash_count(defender)  # 和对面(非当前出杀方)相关
            # 修正：吕布参与决斗时，对手需出2张杀
            if source.hero_name == "吕布" and attacker != source:
                slash_needed = 2
            elif target.hero_name == "吕布" and attacker != target:
                slash_needed = 2
            else:
                slash_needed = 1

            played = self._ask_response_multi(
                attacker, "slash", slash_needed,
                f"决斗中，轮到你出杀（需{slash_needed}张）"
            )

            if not played:
                # 未出杀，受1点伤害
                self._log(f"    P{attacker.seat}[{attacker.hero_name}] 未能出杀")
                self._deal_damage(defender, attacker, 1, damage_card)
                return

            # 交换攻守
            attacker, defender = defender, attacker

    def _resolve_aoe(self, source: Player, card: Card, response_type: str) -> None:
        """处理 AOE 锦囊（南蛮入侵/万箭齐发）。"""
        name = card.name
        self._log_action(f"P{source.seat}[{source.hero_name}] 使用了{name}")
        self.deck.discard([card])

        # 按座次处理
        n = len(self.players)
        for i in range(1, n):
            idx = (source.seat + i) % n
            target = self.players[idx]
            if not target.alive:
                continue
            if self.game_over:
                return

            # 对每个目标单独询问无懈可击
            # （简化：不对AOE的每个目标都询问无懈可击，只在最初整体询问一次）

            played = self._ask_response(
                target, response_type,
                f"P{source.seat}[{source.hero_name}]使用了{name}，请出{'杀' if response_type == 'slash' else '闪'}"
            )

            if not played:
                self._log(f"    P{target.seat}[{target.hero_name}] 未响应")
                self._deal_damage(source, target, 1, None)
            else:
                self._log(f"    P{target.seat}[{target.hero_name}] 成功响应")

    def _resolve_guohe(self, source: Player, target: Optional[Player], card: Card) -> None:
        """处理过河拆桥。"""
        if not target or not target.alive or target.total_card_count == 0:
            self.deck.discard([card])
            return

        self._log_action(f"P{source.seat}[{source.hero_name}] 对P{target.seat}[{target.hero_name}] 使用过河拆桥")
        self.deck.discard([card])

        # 简化：随机弃置目标一张牌（手牌优先）
        if target.hand:
            removed = target.hand.pop(self.rng.randint(0, len(target.hand) - 1))
            self.deck.discard([removed])
            self._log(f"    弃置了手牌（对方不可见）")
        else:
            # 弃装备
            for slot in ["weapon", "armor", "horse_plus", "horse_minus"]:
                equip = target.unequip(slot)
                if equip:
                    self.deck.discard([equip])
                    self._log(f"    弃置了装备: {equip}")
                    break

    # ================================================================
    # 响应询问
    # ================================================================

    def _ask_response(self, player: Player, response_type: str, context: str) -> bool:
        """询问玩家是否响应。返回 True 表示成功响应。"""
        return self._ask_response_multi(player, response_type, 1, context)

    def _ask_response_multi(self, player: Player, response_type: str,
                            count: int, context: str) -> bool:
        """询问玩家响应（可能需要多张，如吕布无双）。返回 True 表示全部满足。"""
        for i in range(count):
            actions = build_available_actions_respond(player, response_type, context)
            if len(actions) <= 1:  # 只有 pass
                return False

            ctx = context if i == 0 else f"{context}（已出{i}张，还需{count - i}张）"
            state = serialize_game_state(
                current_player=player,
                all_players=self.players,
                turn_number=self.turn_number,
                action_log=self.action_log,
                phase="respond",
                available_actions=actions,
                extra_context=ctx,
            )

            resp = player.decide(state)

            resp_reasoning = resp.get("reasoning", "")
            if resp_reasoning:
                self._emit("thinking", seat=player.seat, hero=player.hero_name,
                           action=resp.get("action", "pass"), reasoning=resp_reasoning)

            if resp.get("action") == "respond" and resp.get("card_id"):
                card = player.remove_card(resp["card_id"])
                if card:
                    self.deck.discard([card])
                    self._log(f"    P{player.seat}[{player.hero_name}] 打出 {card}")
                    self._emit("respond", seat=player.seat, card=card.name,
                               response_type=response_type)
                    continue
            return False

        return True

    def _ask_nullify(self, source: Player, trick_card: Card,
                     target: Optional[Player]) -> bool:
        """按座次询问是否有人出无懈可击。支持链式反驳。"""
        n = len(self.players)
        for i in range(n):
            idx = (source.seat + i) % n
            p = self.players[idx]
            if not p.alive or not p.has_card("无懈可击"):
                continue

            context = f"P{source.seat}[{source.hero_name}]对"
            if target:
                context += f"P{target.seat}[{target.hero_name}]"
            else:
                context += "所有人"
            context += f"使用了{trick_card.name}，是否使用无懈可击？"

            actions = build_available_actions_respond(p, "nullify", context)
            state = serialize_game_state(
                current_player=p, all_players=self.players,
                turn_number=self.turn_number, action_log=self.action_log,
                phase="respond", available_actions=actions,
                extra_context=context,
            )

            resp = p.decide(state)
            if resp.get("action") == "respond" and resp.get("card_id"):
                card = p.remove_card(resp["card_id"])
                if card and card.name == "无懈可击":
                    self.deck.discard([card])
                    self._log(f"    P{p.seat}[{p.hero_name}] 使用无懈可击抵消{trick_card.name}")
                    self._log_action(f"P{p.seat}[{p.hero_name}] 使用无懈可击")
                    self._emit("nullify", seat=p.seat, trick_card=trick_card.name)
                    # 递归：别人可以再无懈可击
                    counter = self._ask_nullify(p, card, None)
                    return not counter  # 被反驳则无效

        return False

    # ================================================================
    # 伤害与死亡
    # ================================================================

    def _deal_damage(self, source: Optional[Player], target: Player,
                     amount: int, damage_card: Optional[Card]) -> None:
        """造成伤害并处理后续。"""
        if not target.alive:
            return

        target.take_damage(amount)
        self._log(f"    P{target.seat}[{target.hero_name}] 受到{amount}点伤害 → HP={target.hp}/{target.max_hp}")
        self._emit("damage", source_seat=source.seat if source else None,
                   target_seat=target.seat, amount=amount,
                   target_hp=target.hp, target_max_hp=target.max_hp)

        # 濒死判定
        if target.is_dying:
            saved = self._ask_peach_save(target)
            if not saved:
                self._player_die(target, source)
                return

        # 受伤后技能
        if target.alive and source:
            if target.hero_name == "曹操":
                HeroSkills.jianxiong(target, damage_card)
            elif target.hero_name == "司马懿" and source.alive:
                HeroSkills.fankui(target, source)

    def _ask_peach_save(self, dying: Player) -> bool:
        """濒死求桃：按座次轮询所有玩家。"""
        self._log(f"    ⚠️ P{dying.seat}[{dying.hero_name}] 濒死！需要桃救回")

        while dying.hp <= 0:
            saved_this_round = False
            n = len(self.players)
            for i in range(n):
                idx = (dying.seat + i) % n
                p = self.players[idx]
                if not p.alive or not p.has_card("桃"):
                    continue

                context = f"P{dying.seat}[{dying.hero_name}]濒死（HP={dying.hp}），是否出桃？"
                actions = build_available_actions_respond(p, "peach", context)
                state = serialize_game_state(
                    current_player=p, all_players=self.players,
                    turn_number=self.turn_number, action_log=self.action_log,
                    phase="respond", available_actions=actions,
                    extra_context=context,
                )

                resp = p.decide(state)
                if resp.get("action") == "respond" and resp.get("card_id"):
                    card = p.remove_card(resp["card_id"])
                    if card and card.name == "桃":
                        dying.heal(1)
                        self.deck.discard([card])
                        self._log(f"    P{p.seat}[{p.hero_name}] 出桃救回 → HP={dying.hp}")
                        self._log_action(f"P{p.seat}[{p.hero_name}] 用桃救了P{dying.seat}[{dying.hero_name}]")
                        self._emit("peach_save", saver_seat=p.seat, dying_seat=dying.seat,
                                   hp_after=dying.hp)
                        saved_this_round = True
                        if dying.hp > 0:
                            return True

            if not saved_this_round:
                return False

        return dying.hp > 0

    def _player_die(self, dead: Player, killer: Optional[Player]) -> None:
        """玩家死亡处理。"""
        dead.die()
        all_cards = dead.clear_all_cards()
        self.deck.discard(all_cards)

        self._log(f"    💀 P{dead.seat}[{dead.hero_name}]（{IDENTITY_NAMES[dead.identity]}）阵亡！")
        self._log_action(f"P{dead.seat}[{dead.hero_name}]（{IDENTITY_NAMES[dead.identity]}）阵亡")
        self._emit("player_die", seat=dead.seat, hero=dead.hero_name,
                   identity=IDENTITY_NAMES[dead.identity],
                   killer_seat=killer.seat if killer else None)

        # 奖惩
        if killer and killer.alive:
            if dead.identity == IDENTITY_REBEL:
                # 杀反贼摸3张
                drawn = self.deck.draw(3)
                killer.add_cards(drawn)
                self._log(f"    奖励：P{killer.seat}[{killer.hero_name}] 杀反贼摸3张")
            elif dead.identity == "loyalist" and killer.identity == IDENTITY_LORD:
                # 主公误杀忠臣
                discarded = killer.clear_all_cards()
                self.deck.discard(discarded)
                self._log(f"    惩罚：主公杀忠臣，弃置所有牌")

        # 检查游戏结束
        result = check_game_over(self.players)
        if result:
            self.game_over = True
            self.winner = result

    # ================================================================
    # 辅助方法
    # ================================================================

    def _resolve_target(self, target_str: str) -> Optional[Player]:
        """解析目标字符串（如"P2(赵云)"）为 Player。"""
        if not target_str:
            return None
        # 尝试匹配 P{seat}
        for p in self.players:
            if f"P{p.seat}" in str(target_str):
                return p
        # 尝试匹配武将名
        for p in self.players:
            if p.hero_name in str(target_str):
                return p
        # 尝试数字
        try:
            seat = int(str(target_str).replace("P", "").split("(")[0])
            if 0 <= seat < len(self.players):
                return self.players[seat]
        except (ValueError, IndexError):
            pass
        return None

    def _log(self, msg: str) -> None:
        """记录日志。"""
        logger.info(msg)

    def _log_action(self, msg: str) -> None:
        """记录行动（供状态序列化使用）。"""
        self.action_log.append(f"[回合{self.turn_number}] {msg}")
        logger.info(f"  >> {msg}")

    def _emit(self, event_type: str, **kwargs) -> None:
        """发射结构化事件供 GUI 回放。"""
        evt: Dict[str, Any] = {
            "type": event_type,
            "turn": self.turn_number,
            "seq": len(self.events),
        }
        evt.update(kwargs)
        # 附带当前快照
        evt["snapshot"] = self._snapshot()
        self.events.append(evt)
        # 实时回调
        if self._on_event:
            try:
                self._on_event(evt)
            except Exception:
                pass

    def _snapshot(self) -> List[Dict[str, Any]]:
        """生成所有玩家的当前状态快照。"""
        snap = []
        for p in self.players:
            snap.append({
                "seat": p.seat,
                "hero": p.hero_name,
                "identity": IDENTITY_NAMES.get(p.identity, p.identity),
                "identity_revealed": p.identity_revealed,
                "hp": p.hp,
                "max_hp": p.max_hp,
                "alive": p.alive,
                "hand_count": p.hand_count,
                "hand": [{"id": c.id, "name": c.name, "suit": c.suit_symbol, "number": c.number_str} for c in p.hand],
                "equipment": {k: {"name": v.name, "suit": v.suit_symbol, "number": v.number_str} if v else None for k, v in p.equipment.items()},
            })
        return snap

    def _winner_text(self, result: str) -> str:
        texts = {
            "lord": "主公方胜利！（主公+忠臣）",
            "rebel": "反贼方胜利！",
            "spy": "内奸胜利！",
            "draw": "平局",
        }
        return texts.get(result, result)
