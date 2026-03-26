"""LLM 驱动的三国杀玩家。"""

from __future__ import annotations

import logging
import random as _random
from typing import Any, Dict, List, Optional

from engine.player import Player
from llm.adapter import OpenRouterClient, OpenRouterError
from llm.prompt import PromptBuilder
from llm.parser import ResponseParser

logger = logging.getLogger(__name__)


class LLMPlayer(Player):
    """通过 LLM API 进行决策的玩家。

    对简单/确定性决策做短路处理，不调 LLM，大幅减少 API 调用次数。
    """

    def __init__(
        self,
        seat: int,
        name: str,
        client: OpenRouterClient,
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ):
        super().__init__(seat, name)
        self.client = client
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.prompt_builder = PromptBuilder()
        self.parser = ResponseParser()
        self.stats = {"api_calls": 0, "failures": 0, "total_latency_ms": 0}

    def decide(self, game_state: Dict[str, Any]) -> Dict[str, Any]:
        """调用 LLM 获取决策。"""
        return self._call_llm(game_state)

    def _call_llm(self, game_state: Dict[str, Any]) -> Dict[str, Any]:
        """调用 LLM 获取决策。"""
        messages = self.prompt_builder.build_messages(
            game_state=game_state,
            identity=self.identity,
            hero_name=self.hero_name,
        )

        phase = game_state.get("phase", "play")
        default_action = "pass" if phase == "respond" else "end_turn"

        try:
            self.stats["api_calls"] += 1
            resp = self.client.chat(
                messages=messages,
                model=self.model,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
            )
            self.stats["total_latency_ms"] += resp.latency_ms

            result = self.parser.parse(resp.content, default_action=default_action)
            logger.info(f"P{self.seat}[{self.hero_name}] LLM决策({resp.latency_ms}ms): {result.get('action')} {result.get('reasoning','')[:60]}")
            return result

        except OpenRouterError as e:
            self.stats["failures"] += 1
            logger.warning(f"P{self.seat}[{self.hero_name}] API错误: {e}")
            return {"action": default_action, "reasoning": f"API错误: {e}"}

        except Exception as e:
            self.stats["failures"] += 1
            logger.error(f"P{self.seat}[{self.hero_name}] 意外错误: {e}")
            return {"action": default_action, "reasoning": f"错误: {e}"}


class RandomPlayer(Player):
    """随机决策的玩家（用于测试）。"""

    def __init__(self, seat: int, name: str):
        super().__init__(seat, name)
        import random
        self._rng = random

    def decide(self, game_state: Dict[str, Any]) -> Dict[str, Any]:
        """随机选择一个可用操作。"""
        actions = game_state.get("available_actions", [])
        phase = game_state.get("phase", "play")

        if not actions:
            return {"action": "end_turn" if phase == "play" else "pass"}

        # 弃牌阶段
        if phase == "discard":
            info = actions[0]
            count = info.get("discard_count", 0)
            hand = info.get("hand", [])
            ids = [c["id"] for c in hand]
            self._rng.shuffle(ids)
            return {"action": "discard", "card_ids": ids[:count], "reasoning": "随机弃牌"}

        # 响应阶段：50% 概率响应
        if phase == "respond":
            respond_actions = [a for a in actions if a.get("action") == "respond"]
            if respond_actions and self._rng.random() < 0.5:
                chosen = self._rng.choice(respond_actions)
                return {
                    "action": "respond",
                    "card_id": chosen.get("card_id"),
                    "reasoning": "随机响应",
                }
            return {"action": "pass", "reasoning": "随机不响应"}

        # 出牌阶段：60% 概率出牌（非结束）
        play_actions = [a for a in actions if a.get("action") != "end_turn"]
        if play_actions and self._rng.random() < 0.6:
            chosen = self._rng.choice(play_actions)
            targets = chosen.get("targets", [])
            target = self._rng.choice(targets) if targets else None
            result: Dict[str, Any] = {
                "action": chosen.get("action", "play_card"),
                "card_id": chosen.get("card_id"),
                "reasoning": "随机出牌",
            }
            if target:
                result["target"] = target
            if chosen.get("skill"):
                result["skill"] = chosen["skill"]
            # 制衡/仁德需要 card_ids
            if chosen.get("skill") in ("制衡", "仁德"):
                hand_ids = [c.id for c in self.hand]
                self._rng.shuffle(hand_ids)
                result["card_ids"] = hand_ids[:max(1, len(hand_ids) // 2)]
            return result

        return {"action": "end_turn", "reasoning": "随机结束出牌"}
