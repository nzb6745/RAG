from __future__ import annotations

import httpx

from app.core.settings import get_settings


class LlmClient:
    """最小 OpenAI 兼容 LLM client。"""

    def __init__(self) -> None:
        settings = get_settings()
        self.api_key = settings.openai_api_key
        self.base_url = settings.openai_api_base.rstrip("/")
        self.model = settings.llm_default_model
        self.timeout_seconds = settings.llm_timeout_seconds

        if not self.api_key:
            raise RuntimeError("未配置 OPENAI_API_KEY，无法调用 LLM。")
        if not self.base_url:
            raise RuntimeError("未配置 OPENAI_API_BASE，无法调用 LLM。")
        if not self.model:
            raise RuntimeError("未配置 LLM_DEFAULT_MODEL，无法调用 LLM。")

    def generate(self, prompt: str) -> str:
        response = httpx.post(
            f"{self.base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.model,
                "messages": [
                    {
                        "role": "system",
                        "content": "你是一个严格依据文档证据回答问题的企业文档问答助手。",
                    },
                    {
                        "role": "user",
                        "content": prompt,
                    },
                ],
                "temperature": 0.1,
            },
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()
        payload = response.json()
        choices = payload.get("choices", [])
        if not choices:
            raise RuntimeError("LLM 返回为空，无法生成答案。")

        message = choices[0].get("message", {})
        content = message.get("content", "")
        if isinstance(content, list):
            content = "".join(item.get("text", "") for item in content if isinstance(item, dict))
        answer = str(content).strip()
        if not answer:
            raise RuntimeError("LLM 返回了空答案。")
        return answer
