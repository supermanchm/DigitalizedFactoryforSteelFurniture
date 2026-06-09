"""DashScope client shared by modules."""
from __future__ import annotations

import copy
import json
import os
import time
from typing import Any, Dict

import httpx

from app.core.logging_config import get_logger

logger = get_logger("llm")

_SHARED_HTTP_CLIENT: httpx.AsyncClient | None = None

# OpenAI 兼容协议：使用 response_format.type=json_object 时，messages 全文须出现 "json" 字样（不区分大小写）。
_JSON_OBJECT_HINT = "\n\n(Output: a single valid JSON object.)"


def _messages_mention_json(messages: list[dict[str, Any]]) -> bool:
    parts: list[str] = []
    for m in messages:
        c = m.get("content")
        if isinstance(c, str):
            parts.append(c)
        elif isinstance(c, list):
            for p in c:
                if isinstance(p, dict) and p.get("type") == "text":
                    parts.append(str(p.get("text", "")))
    return "json" in "".join(parts).lower()


def _ensure_messages_mention_json_for_json_object(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if _messages_mention_json(messages):
        return messages
    msgs = copy.deepcopy(messages)
    for i, m in enumerate(msgs):
        if m.get("role") != "system":
            continue
        c = m.get("content")
        if isinstance(c, str):
            msgs[i] = {**m, "content": c + _JSON_OBJECT_HINT}
            return msgs
        if isinstance(c, list):
            nc = list(c)
            nc.append({"type": "text", "text": _JSON_OBJECT_HINT})
            msgs[i] = {**m, "content": nc}
            return msgs
    msgs.insert(0, {"role": "system", "content": _JSON_OBJECT_HINT.strip()})
    return msgs


def get_shared_http_client() -> httpx.AsyncClient:
    """Get process-wide shared async HTTP client."""
    global _SHARED_HTTP_CLIENT
    if _SHARED_HTTP_CLIENT is None:
        _SHARED_HTTP_CLIENT = httpx.AsyncClient(timeout=180.0, trust_env=False)
    return _SHARED_HTTP_CLIENT


async def init_shared_http_client() -> None:
    """Initialize shared HTTP client at app startup."""
    get_shared_http_client()


async def close_shared_http_client() -> None:
    """Close shared HTTP client at app shutdown."""
    global _SHARED_HTTP_CLIENT
    if _SHARED_HTTP_CLIENT is not None:
        await _SHARED_HTTP_CLIENT.aclose()
        _SHARED_HTTP_CLIENT = None


class DashScopeClient:
    """DashScope client using OpenAI-compatible interface."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        max_tokens: int = 2000,
        temperature: float = 0.1,
        http_client: httpx.AsyncClient | None = None,
    ):
        self.base_url = base_url
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature

        if isinstance(api_key, str) and api_key.startswith("${") and api_key.endswith("}"):
            api_key = os.getenv(api_key[2:-1], "")
        self.api_key = api_key

        self.chat_url = f"{self.base_url.rstrip('/')}/chat/completions"
        self._client = http_client or get_shared_http_client()

    async def _create_chat_completion(self, messages: list, **kwargs) -> Dict[str, Any]:
        payload = {
            "model": self.model,
            "messages": messages,
            "max_tokens": kwargs.get("max_tokens", self.max_tokens),
            "temperature": kwargs.get("temperature", self.temperature),
        }
        if "response_format" in kwargs:
            payload["response_format"] = kwargs["response_format"]
        for key, value in kwargs.items():
            if key not in payload and key not in {"max_tokens", "temperature", "response_format"}:
                payload[key] = value

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        resp = await self._client.post(self.chat_url, headers=headers, json=payload)
        if resp.status_code >= 400:
            body = (resp.text or "")[:800].strip()
            logger.warning(
                "LLM HTTP 错误",
                extra={"details": {"status": resp.status_code, "url": self.chat_url, "body_preview": body}},
            )
            raise RuntimeError(
                f"HTTP {resp.status_code} for url '{self.chat_url}'"
                + (f" — {body}" if body else "")
            )
        return resp.json()

    async def extract_params(self, user_input: str, prompt_template: str) -> Dict[str, Any]:
        start = time.time()
        try:
            messages = [
                {"role": "system", "content": prompt_template},
                {"role": "user", "content": user_input},
            ]
            messages = _ensure_messages_mention_json_for_json_object(messages)
            response = await self._create_chat_completion(
                messages=messages,
                response_format={"type": "json_object"},
            )

            content = response["choices"][0]["message"]["content"]
            if not content or not content.strip():
                logger.warning(
                    "LLM 返回空内容",
                    extra={"details": {
                        "model": self.model,
                        "latency_ms": round(duration * 1000, 1),
                        "response_keys": list(response.keys()),
                        "choices_count": len(response.get("choices", [])),
                        "finish_reason": response.get("choices", [{}])[0].get("finish_reason") if response.get("choices") else None,
                    }},
                )
                raise ValueError("LLM 返回空响应")
            params = json.loads(content)

            duration = time.time() - start
            logger.info(
                "参数提取完成",
                extra={"details": {
                    "model": self.model,
                    "latency_ms": round(duration * 1000, 1),
                    "prompt_tokens": response.get("usage", {}).get("prompt_tokens"),
                    "completion_tokens": response.get("usage", {}).get("completion_tokens"),
                }},
            )
            return {
                "success": True,
                "params": params,
                "raw_response": content,
                "usage": {
                    "prompt_tokens": response.get("usage", {}).get("prompt_tokens"),
                    "completion_tokens": response.get("usage", {}).get("completion_tokens"),
                },
            }
        except Exception as exc:  # noqa: BLE001
            duration = time.time() - start
            logger.warning(
                "参数提取失败",
                extra={"details": {"model": self.model, "latency_ms": round(duration * 1000, 1), "error": str(exc)}},
            )
            return {
                "success": False,
                "error": str(exc),
                "params": {},
                "raw_response": None,
            }

    async def extract_params_with_image(
        self,
        user_input: str,
        prompt_template: str,
        image_data_url: str,
    ) -> Dict[str, Any]:
        start = time.time()
        try:
            messages = [
                {"role": "system", "content": prompt_template},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": user_input or "Please extract parameters from the image."},
                        {
                            "type": "image_url",
                            "image_url": {"url": image_data_url},
                        },
                    ],
                },
            ]
            messages = _ensure_messages_mention_json_for_json_object(messages)
            response = await self._create_chat_completion(
                messages=messages,
                response_format={"type": "json_object"},
            )

            content = response["choices"][0]["message"]["content"]
            if not content or not content.strip():
                # 记录完整响应结构，方便排查网关返回了什么
                logger.warning(
                    "LLM 返回空内容",
                    extra={"details": {
                        "model": self.model,
                        "latency_ms": round(duration * 1000, 1),
                        "response_keys": list(response.keys()),
                        "choices_count": len(response.get("choices", [])),
                        "finish_reason": response.get("choices", [{}])[0].get("finish_reason") if response.get("choices") else None,
                    }},
                )
                raise ValueError("LLM 返回空响应")
            params = json.loads(content)
            duration = time.time() - start
            logger.info(
                "图片参数提取完成",
                extra={"details": {
                    "model": self.model,
                    "latency_ms": round(duration * 1000, 1),
                    "has_image": True,
                }},
            )
            return {
                "success": True,
                "params": params,
                "raw_response": content,
                "usage": {
                    "prompt_tokens": response.get("usage", {}).get("prompt_tokens"),
                    "completion_tokens": response.get("usage", {}).get("completion_tokens"),
                },
            }
        except Exception as exc:  # noqa: BLE001
            duration = time.time() - start
            logger.warning(
                "图片参数提取失败",
                extra={"details": {"model": self.model, "latency_ms": round(duration * 1000, 1), "error": str(exc), "raw_response_preview": (content or "")[:200]}},
            )
            return {
                "success": False,
                "error": str(exc),
                "params": {}, 
                "raw_response": None,
            }

    async def chat(self, messages: list, **kwargs) -> Dict[str, Any]:
        start = time.time()
        try:
            response = await self._create_chat_completion(
                messages=messages,
                **kwargs,
            )
            duration = time.time() - start
            logger.info(
                "对话完成",
                extra={"details": {
                    "model": self.model,
                    "latency_ms": round(duration * 1000, 1),
                    "msg_count": len(messages),
                }},
            )
            return {
                "success": True,
                "reply": response["choices"][0]["message"]["content"],
                "usage": {
                    "prompt_tokens": response.get("usage", {}).get("prompt_tokens"),
                    "completion_tokens": response.get("usage", {}).get("completion_tokens"),
                },
            }
        except Exception as exc:  # noqa: BLE001
            duration = time.time() - start
            logger.warning(
                "对话失败",
                extra={"details": {"model": self.model, "latency_ms": round(duration * 1000, 1), "error": str(exc)}},
            )
            return {
                "success": False,
                "error": str(exc),
                "reply": None,
            }


def build_client_from_config(
    config: Dict[str, Any],
    llm_section: Dict[str, Any] | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> DashScopeClient:
    llm_config = llm_section if llm_section else config.get("llm", {})

    base_url = llm_config.get("base_url") or os.getenv(
        "DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"
    )
    model = llm_config.get("model") or os.getenv(
        "DASHSCOPE_MODEL", "qwen-turbo"
    )
    api_key = llm_config.get("api_key") or os.getenv(
        "DASHSCOPE_API_KEY", ""
    )

    return DashScopeClient(
        base_url=base_url,
        api_key=api_key,
        model=model,
        max_tokens=llm_config.get("max_tokens", 2000),
        temperature=llm_config.get("temperature", 0.1),
        http_client=http_client,
    )
