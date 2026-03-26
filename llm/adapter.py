"""OpenAI 兼容 API 客户端封装（支持 OpenRouter / MiniMax 等）。"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)


@dataclass
class APIResponse:
    """API 调用结果。"""
    content: str
    model: str = ""
    usage: Dict[str, int] = field(default_factory=dict)
    latency_ms: int = 0


class OpenRouterError(Exception):
    """API 调用异常。"""
    pass


class OpenRouterClient:
    """OpenAI 兼容 API 客户端。

    兼容 OpenAI Chat Completions 格式，支持 OpenRouter / MiniMax / 任何兼容接口。
    支持超时重试和指数退避。
    """

    DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"

    def __init__(self, api_key: str, base_url: str = "", timeout: int = 60, max_retries: int = 3, retry_delay: float = 2.0):
        if not api_key:
            raise OpenRouterError("请设置有效的 API Key")

        self.api_key = api_key
        self.base_url = (base_url or self.DEFAULT_BASE_URL).rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.retry_delay = retry_delay

        self._client = httpx.Client(
            timeout=httpx.Timeout(timeout, connect=10.0),
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
        )

    def chat(
        self,
        messages: List[Dict[str, str]],
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> APIResponse:
        """发送 Chat 请求。"""
        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

        last_error: Optional[Exception] = None
        current_timeout = self.timeout

        for attempt in range(self.max_retries + 1):
            try:
                start = time.time()
                resp = self._client.post(
                    f"{self.base_url}/chat/completions",
                    json=payload,
                    timeout=current_timeout,
                )
                latency = int((time.time() - start) * 1000)

                if resp.status_code == 401:
                    raise OpenRouterError("API Key 无效")
                if resp.status_code == 429:
                    retry_after = float(resp.headers.get("Retry-After", self.retry_delay * (2 ** attempt)))
                    if attempt < self.max_retries:
                        logger.warning(f"频率限制，{retry_after:.1f}s 后重试 ({attempt+1}/{self.max_retries})")
                        time.sleep(min(retry_after, 60))
                        continue
                    raise OpenRouterError("频率限制，重试次数已用完")

                resp.raise_for_status()
                data = resp.json()
                content = data["choices"][0]["message"]["content"]
                # 剥离 <think>...</think> 标签（MiniMax M2.5 会返回思维链）
                content = re.sub(r'<think>.*?</think>\s*', '', content, flags=re.DOTALL).strip()
                return APIResponse(
                    content=content,
                    model=data.get("model", model),
                    usage=data.get("usage", {}),
                    latency_ms=latency,
                )

            except httpx.TimeoutException as e:
                last_error = e
                if attempt < self.max_retries:
                    current_timeout = int(current_timeout * 1.5)
                    wait = self.retry_delay * (attempt + 1)
                    logger.warning(f"超时，延长至{current_timeout}s，{wait:.1f}s后重试 ({attempt+1}/{self.max_retries})")
                    time.sleep(wait)
                    continue

            except httpx.HTTPStatusError as e:
                last_error = e
                if attempt < self.max_retries:
                    wait = self.retry_delay * (2 ** attempt)
                    logger.warning(f"HTTP {e.response.status_code}，{wait:.1f}s后重试 ({attempt+1}/{self.max_retries})")
                    time.sleep(wait)
                    continue

            except Exception as e:
                last_error = e
                if attempt < self.max_retries:
                    wait = self.retry_delay * (attempt + 1)
                    logger.warning(f"错误: {e}，{wait:.1f}s后重试 ({attempt+1}/{self.max_retries})")
                    time.sleep(wait)
                    continue

        raise OpenRouterError(f"API 调用失败（已重试{self.max_retries}次）: {last_error}")

    def close(self) -> None:
        self._client.close()
