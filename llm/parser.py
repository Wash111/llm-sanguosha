"""LLM 响应解析器 —— 多策略容错提取 JSON。"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


class ResponseParser:
    """从 LLM 响应中提取 JSON 决策。

    解析策略（按优先级）：
    1. 直接 JSON 解析
    2. Markdown 代码块提取
    3. 花括号正则提取
    4. Fallback：返回默认操作
    """

    @staticmethod
    def parse(text: str, default_action: str = "end_turn") -> Dict[str, Any]:
        """解析 LLM 响应文本，返回决策 dict。"""
        if not text:
            return {"action": default_action, "reasoning": "空响应"}

        text = text.strip()

        # 策略1：直接 JSON
        try:
            result = json.loads(text)
            if isinstance(result, dict) and "action" in result:
                return result
        except json.JSONDecodeError:
            pass

        # 策略2：Markdown 代码块
        code_block = re.search(r"```(?:json)?\s*\n?(.*?)\n?\s*```", text, re.DOTALL)
        if code_block:
            try:
                result = json.loads(code_block.group(1).strip())
                if isinstance(result, dict) and "action" in result:
                    return result
            except json.JSONDecodeError:
                pass

        # 策略3：花括号提取（找最后一个完整 JSON 对象）
        brace_matches = re.findall(r"\{[^{}]*\}", text)
        for match in reversed(brace_matches):
            try:
                result = json.loads(match)
                if isinstance(result, dict) and "action" in result:
                    return result
            except json.JSONDecodeError:
                continue

        # 策略3.5：嵌套花括号
        nested = re.search(r"\{(?:[^{}]|\{[^{}]*\})*\}", text)
        if nested:
            try:
                result = json.loads(nested.group())
                if isinstance(result, dict) and "action" in result:
                    return result
            except json.JSONDecodeError:
                pass

        # 策略4：尝试从文本中推断
        text_lower = text.lower()
        if any(kw in text_lower for kw in ["不出", "pass", "不响应", "不使用", "放弃"]):
            return {"action": "pass", "reasoning": f"从文本推断: {text[:100]}"}
        if "结束" in text or "end" in text_lower:
            return {"action": "end_turn", "reasoning": f"从文本推断: {text[:100]}"}

        # Fallback
        logger.warning(f"响应解析失败，使用默认操作: {text[:200]}")
        return {"action": default_action, "reasoning": f"解析失败，自动{default_action}"}
