"""OpenAI backend (Responses API), same interface as llm.Claude: research() + structure()."""
from __future__ import annotations

import json
import logging

import openai

from .llm import RULES, LLMError, Research

log = logging.getLogger(__name__)


class OpenAILLM:
    def __init__(self, model: str, effort: str):
        self.client = openai.OpenAI(timeout=900)
        self.model = model
        self.effort = effort

    def _call(self, prompt: str, **kwargs):
        try:
            resp = self.client.responses.create(
                model=self.model,
                instructions=RULES,
                input=prompt,
                reasoning={"effort": self.effort},
                max_output_tokens=32000,
                **kwargs,
            )
        except openai.RateLimitError as e:
            raise LLMError(f"OpenAI API 限流/额度不足: {e}") from e
        except openai.APIStatusError as e:
            raise LLMError(f"OpenAI API 错误 {e.status_code}: {e.message}") from e
        except openai.APIConnectionError as e:
            raise LLMError(f"无法连接 OpenAI API: {e}") from e

        if resp.status == "incomplete":
            reason = getattr(resp.incomplete_details, "reason", None)
            raise LLMError(f"OpenAI 输出不完整: {reason}")
        for item in resp.output:
            if item.type == "message":
                for c in item.content:
                    if c.type == "refusal":
                        raise LLMError(f"OpenAI 拒绝了请求: {c.refusal}")
        return resp

    def research(self, prompt: str, max_searches: int = 8) -> Research:
        prompt += f"\n\n（最多进行约 {max_searches} 次搜索。）"
        resp = self._call(
            prompt,
            tools=[{"type": "web_search"}],
            include=["web_search_call.action.sources"],
        )
        sources: dict[str, dict] = {}
        parts: list[str] = []
        for item in resp.output:
            if item.type == "web_search_call":
                action = getattr(item, "action", None)
                for s in getattr(action, "sources", None) or []:
                    if getattr(s, "url", None):
                        sources.setdefault(s.url, {"title": "", "page_age": None})
                if getattr(action, "type", None) == "open_page" and getattr(action, "url", None):
                    sources.setdefault(action.url, {"title": "", "page_age": None})
            elif item.type == "message":
                for c in item.content:
                    if c.type != "output_text":
                        continue
                    text = c.text
                    cites = [a for a in (c.annotations or []) if a.type == "url_citation"]
                    for a in cites:
                        sources[a.url] = {"title": a.title, "page_age": None}
                    # 在笔记末尾列出引用，方便第二步原样复制链接
                    if cites:
                        text += "\n\n引用来源：\n" + "\n".join(f"- {a.title} {a.url}" for a in cites)
                    parts.append(text)
        notes = "\n".join(parts).strip()
        log.info("research (OpenAI): %d 字, %d 个来源", len(notes), len(sources))
        return Research(notes=notes, sources=sources)

    def structure(self, prompt: str, schema: dict) -> dict:
        resp = self._call(
            prompt,
            text={"format": {"type": "json_schema", "name": "report", "schema": schema, "strict": True}},
        )
        text = resp.output_text
        if not text:
            raise LLMError("结构化输出为空")
        return json.loads(text)
