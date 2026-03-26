"""三层 Prompt 构建器。

System: 三国杀规则 + 角色身份设定
Context: 当前游戏状态
User: 可选操作列表 + JSON 格式要求
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

_RULES_DIR = os.path.join(os.path.dirname(__file__), "prompts")
_RULES_PATH = os.path.join(_RULES_DIR, "rules.md")


def _load_rules() -> str:
    try:
        with open(_RULES_PATH, encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        logger.warning(f"规则文件未找到: {_RULES_PATH}")
        return ""


# 缓存规则文本
_RULES_TEXT: Optional[str] = None


def get_rules_text() -> str:
    global _RULES_TEXT
    if _RULES_TEXT is None:
        _RULES_TEXT = _load_rules()
    return _RULES_TEXT


class PromptBuilder:
    """构建发送给 LLM 的三层 Prompt。"""

    IDENTITY_GUIDANCE = {
        "lord": (
            "你是主公，身份公开。你的目标是消灭所有反贼和内奸。"
            "注意保护忠臣，但要警惕内奸的伪装。"
            "你需要分析其他玩家的行为来判断他们的身份。"
        ),
        "loyalist": (
            "你是忠臣，身份隐藏。你的目标是保护主公，帮助消灭反贼和内奸。"
            "适当表明忠诚有利于获得主公信任，但不要暴露太早被反贼集火。"
            "优先攻击你认为是反贼的玩家。"
        ),
        "rebel": (
            "你是反贼，身份隐藏。你的目标是杀死主公。"
            "尝试与另一个反贼配合集火主公，但不要暴露得太早。"
            "在前期可以适当伪装，中后期要果断出手。"
        ),
        "spy": (
            "你是内奸，身份隐藏。这是最难的身份。"
            "你需要在反贼和主公之间维持平衡：前期帮主公杀反贼，后期在所有人都死后单挑主公。"
            "如果反贼太强，帮主公；如果主公太强，暗中削弱。"
            "最重要的是活到最后！"
        ),
    }

    def build_messages(
        self,
        game_state: Dict[str, Any],
        identity: str,
        hero_name: str,
    ) -> List[Dict[str, str]]:
        """构建完整的消息列表。"""
        system = self._build_system(identity, hero_name)
        user = self._build_user(game_state)
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    def _build_system(self, identity: str, hero_name: str) -> str:
        """System Prompt: 规则 + 角色设定。"""
        rules = get_rules_text()
        guidance = self.IDENTITY_GUIDANCE.get(identity, "")

        return (
            f"你正在参加一场三国杀对战游戏。\n\n"
            f"⚠️ 重要声明：这是一个纯策略游戏测试，与真实历史无关。"
            f"请完全基于当前牌面和局势做决策，不要受三国历史影响。\n\n"
            f"你的武将：{hero_name}\n"
            f"你的身份：{identity}\n\n"
            f"【身份策略指导】\n{guidance}\n\n"
            f"【游戏规则】\n{rules}\n\n"
            f"请严格按照可选操作列表中的格式返回 JSON 决策。"
            f"如果需要指定目标，使用操作列表中提供的目标格式（如 P2(赵云)）。"
        )

    def _build_user(self, game_state: Dict[str, Any]) -> str:
        """User Prompt: 当前状态 + 可选操作。"""
        parts: List[str] = []

        # 阶段和上下文
        phase = game_state.get("phase", "play")
        turn = game_state.get("turn_number", "?")
        parts.append(f"## 当前状态（第{turn}回合，{self._phase_name(phase)}）\n")

        # 额外上下文
        ctx = game_state.get("context", "")
        if ctx:
            parts.append(f"**📢 {ctx}**\n")

        # 自身信息
        you = game_state.get("you", {})
        parts.append("### 你的信息")
        parts.append(f"- 武将: {you.get('hero', '?')}（{you.get('skill', '?')}）")
        parts.append(f"- 身份: {you.get('identity', '?')}")
        parts.append(f"- 体力: {you.get('hp', '?')}/{you.get('max_hp', '?')}")

        hand = you.get("hand", [])
        if hand:
            hand_str = ", ".join(f"[{c['id']}]{c['name']}{c.get('suit','')}{c.get('number','')}" for c in hand)
            parts.append(f"- 手牌({len(hand)}): {hand_str}")

        equip = you.get("equipment", {})
        equip_strs = [f"{k}={v}" for k, v in equip.items() if v]
        if equip_strs:
            parts.append(f"- 装备: {', '.join(equip_strs)}")

        # 其他玩家
        parts.append("\n### 其他玩家")
        for p in game_state.get("other_players", []):
            status = "☠已死" if not p.get("alive") else f"HP:{p.get('hp')}/{p.get('max_hp')}"
            equip_info = ""
            p_equip = p.get("equipment", {})
            e_strs = [f"{v}" for v in p_equip.values() if v]
            if e_strs:
                equip_info = f" 装备:{','.join(e_strs)}"
            parts.append(
                f"- P{p.get('seat')}[{p.get('hero')}] {status} "
                f"手牌:{p.get('hand_count', 0)}张 "
                f"身份:{p.get('identity', '?')}{equip_info}"
            )

        # 近期行动
        recent = game_state.get("recent_actions", [])
        if recent:
            parts.append(f"\n### 近期行动（最近{len(recent)}条）")
            for a in recent[-10:]:
                parts.append(f"- {a}")

        # 可选操作
        actions = game_state.get("available_actions", [])
        if actions:
            parts.append("\n### 可选操作")
            for a in actions:
                aid = a.get("id", "?")
                desc = a.get("desc", "")
                targets = a.get("targets", [])
                target_str = f" 目标: {', '.join(targets)}" if targets and targets != ["所有其他角色"] else ""
                parts.append(f"  [{aid}] {desc}{target_str}")

            # 弃牌阶段特殊格式
            if phase == "discard" and actions:
                discard_info = actions[0]
                count = discard_info.get("discard_count", 0)
                hand_info = discard_info.get("hand", [])
                parts.append(f"\n请选择弃置{count}张牌，返回格式：")
                parts.append('```json')
                parts.append('{"action": "discard", "card_ids": [牌ID1, 牌ID2, ...], "reasoning": "弃牌原因"}')
                parts.append('```')
            elif phase == "respond":
                parts.append("\n请选择一个操作，返回JSON：")
                parts.append('```json')
                parts.append('{"action": "respond或pass", "card_id": 牌ID或null, "reasoning": "原因"}')
                parts.append('```')
            else:
                parts.append("\n请选择一个操作编号对应的行动，返回JSON：")
                parts.append('```json')
                parts.append('{"action": "操作类型", "card_id": 牌ID, "target": "目标", "reasoning": "原因"}')
                parts.append('```')

        return "\n".join(parts)

    @staticmethod
    def _phase_name(phase: str) -> str:
        names = {"play": "出牌阶段", "respond": "响应阶段", "discard": "弃牌阶段"}
        return names.get(phase, phase)
