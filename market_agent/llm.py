"""LLM wrappers. make_llm(cfg) picks the backend from config (openai | anthropic).

Claude backend below; OpenAI backend in llm_openai.py. Both:

两步调用：
1. research(): 开启 web_search，让 Claude 搜索并写带引用的研究笔记；收集实际搜到的 URL 作为白名单。
2. structure(): 不开工具，用 output_config.format (JSON schema) 把数据层 + 研究笔记整理成固定结构。
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

import anthropic

log = logging.getLogger(__name__)

RULES = (Path(__file__).parent / "prompts" / "rules.md").read_text(encoding="utf-8")
BETAS = ["server-side-fallback-2026-07-01"]


class LLMError(RuntimeError):
    pass


@dataclass
class Research:
    notes: str
    sources: dict[str, dict] = field(default_factory=dict)  # url -> {title, page_age}


class Claude:
    def __init__(self, model: str, effort: str):
        self.client = anthropic.Anthropic()
        self.model = model
        self.effort = effort

    def _call(self, messages: list, *, tools: list | None = None, output_format: dict | None = None,
              max_tokens: int = 32000):
        """One streamed request; resumes pause_turn; raises on refusal / truncation."""
        output_config: dict = {"effort": self.effort}
        if output_format:
            output_config["format"] = output_format
        kwargs = dict(
            model=self.model,
            max_tokens=max_tokens,
            system=RULES,
            thinking={"type": "adaptive"},
            output_config=output_config,
            betas=BETAS,
            fallbacks="default",
        )
        if tools:
            kwargs["tools"] = tools
        msgs = list(messages)
        all_content = []
        for _ in range(6):  # pause_turn resumes
            try:
                with self.client.beta.messages.stream(messages=msgs, **kwargs) as stream:
                    resp = stream.get_final_message()
            except anthropic.RateLimitError as e:
                raise LLMError(f"Claude API 限流: {e}") from e
            except anthropic.APIStatusError as e:
                raise LLMError(f"Claude API 错误 {e.status_code}: {e.message}") from e
            except anthropic.APIConnectionError as e:
                raise LLMError(f"无法连接 Claude API: {e}") from e

            all_content.extend(resp.content)
            if resp.stop_reason == "pause_turn":
                msgs.append({"role": "assistant", "content": resp.content})
                continue
            if resp.stop_reason == "refusal":
                details = getattr(resp, "stop_details", None)
                raise LLMError(f"Claude 拒绝了请求: {getattr(details, 'explanation', '')}")
            if resp.stop_reason == "max_tokens":
                raise LLMError("输出被 max_tokens 截断")
            return resp, all_content
        raise LLMError("pause_turn 次数过多")

    def research(self, prompt: str, max_searches: int = 8) -> Research:
        tools = [{"type": "web_search_20260209", "name": "web_search", "max_uses": max_searches}]
        _, content = self._call([{"role": "user", "content": prompt}], tools=tools)
        sources: dict[str, dict] = {}
        parts: list[str] = []
        for block in content:
            btype = getattr(block, "type", None)
            if btype == "web_search_tool_result":
                results = block.content
                if isinstance(results, list):  # error results are a single object
                    for r in results:
                        if getattr(r, "url", None):
                            sources[r.url] = {"title": getattr(r, "title", ""), "page_age": getattr(r, "page_age", None)}
                else:
                    log.warning("web_search 出错: %s", getattr(results, "error_code", results))
            elif btype == "text":
                text = block.text
                for c in getattr(block, "citations", None) or []:
                    url = getattr(c, "url", None)
                    if url:
                        sources.setdefault(url, {"title": getattr(c, "title", ""), "page_age": None})
                        text += f" [来源: {getattr(c, 'title', '')} {url}]"
                parts.append(text)
        notes = "".join(parts).strip()
        log.info("research: %d 字, %d 个来源", len(notes), len(sources))
        return Research(notes=notes, sources=sources)

    def structure(self, prompt: str, schema: dict) -> dict:
        resp, _ = self._call(
            [{"role": "user", "content": prompt}],
            output_format={"type": "json_schema", "schema": schema},
            max_tokens=32000,
        )
        text = next((b.text for b in resp.content if getattr(b, "type", None) == "text"), None)
        if text is None:
            raise LLMError("结构化输出为空")
        return json.loads(text)


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=1, default=str)


def make_llm(cfg):
    """Return an object with research(prompt, max_searches) -> Research and structure(prompt, schema) -> dict."""
    if cfg.provider == "openai":
        from .llm_openai import OpenAILLM
        return OpenAILLM(cfg.model, cfg.effort)
    if cfg.provider == "anthropic":
        return Claude(cfg.model, cfg.effort)
    raise LLMError(f"未知 provider: {cfg.provider}（应为 openai 或 anthropic）")
