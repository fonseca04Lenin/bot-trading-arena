"""LLM client protocol with live Grok and Anthropic implementations and cassette record/replay for CI."""

import json
from pathlib import Path
from typing import Any, Protocol

import httpx

Message = dict[str, Any]


class LLMResponse:
    def __init__(self, content: list[dict[str, Any]], stop_reason: str, input_tokens: int = 0,
                 output_tokens: int = 0) -> None:
        self.content, self.stop_reason = content, stop_reason
        self.input_tokens, self.output_tokens = input_tokens, output_tokens

    def to_json(self) -> dict[str, Any]:
        return {"content": self.content, "stop_reason": self.stop_reason,
                "input_tokens": self.input_tokens, "output_tokens": self.output_tokens}

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> "LLMResponse":
        return cls(d["content"], d["stop_reason"], d.get("input_tokens", 0), d.get("output_tokens", 0))


class LLMClient(Protocol):
    def create(self, system: str, messages: list[Message], tools: list[dict[str, Any]]) -> LLMResponse: ...


class AnthropicClient:
    def __init__(self, model: str, api_key: str) -> None:
        import anthropic
        self.client: Any = anthropic.Anthropic(api_key=api_key)
        self.model = model

    def create(self, system: str, messages: list[Message], tools: list[dict[str, Any]]) -> LLMResponse:
        resp = self.client.messages.create(
            model=self.model, max_tokens=8000, system=system, tools=tools,
            messages=messages,
            thinking={"type": "adaptive"}, output_config={"effort": "medium"},
        )
        content = [b.model_dump(exclude_none=True) for b in resp.content]
        return LLMResponse(content, resp.stop_reason or "end_turn", resp.usage.input_tokens, resp.usage.output_tokens)


def to_openai_messages(system: str, messages: list[Message]) -> list[dict[str, Any]]:
    """The agent keeps its conversation in Anthropic's block format; Grok's API wants OpenAI chat messages."""
    out: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for m in messages:
        content = m["content"]
        if isinstance(content, str):
            out.append({"role": m["role"], "content": content})
        elif m["role"] == "assistant":
            text = "".join(b.get("text", "") for b in content if b.get("type") == "text")
            calls = [{"id": b["id"], "type": "function",
                      "function": {"name": b["name"], "arguments": json.dumps(b.get("input", {}))}}
                     for b in content if b.get("type") == "tool_use"]
            msg: dict[str, Any] = {"role": "assistant", "content": text or None}
            if calls:
                msg["tool_calls"] = calls
            out.append(msg)
        else:
            for b in content:
                if b.get("type") == "tool_result":
                    out.append({"role": "tool", "tool_call_id": b["tool_use_id"], "content": b["content"]})
                elif b.get("type") == "text":
                    out.append({"role": "user", "content": b["text"]})
    return out


def to_openai_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                              "parameters": t["input_schema"]}} for t in tools]


def from_openai_response(data: dict[str, Any]) -> LLMResponse:
    msg = data["choices"][0]["message"]
    content: list[dict[str, Any]] = []
    if msg.get("content"):
        content.append({"type": "text", "text": msg["content"]})
    for call in msg.get("tool_calls") or []:
        try:
            args = json.loads(call["function"].get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {}  # a mangled call becomes a tool error the model sees, or a failed submission the guardrails hold
        content.append({"type": "tool_use", "id": call["id"], "name": call["function"]["name"],
                        "input": args if isinstance(args, dict) else {}})
    usage = data.get("usage") or {}
    stop = "tool_use" if any(b["type"] == "tool_use" for b in content) else "end_turn"
    return LLMResponse(content, stop, int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0)))


class GrokClient:
    """xAI's Grok over its OpenAI-compatible chat completions API."""

    def __init__(self, model: str, api_key: str, base_url: str = "https://api.grok.com/v1",
                 reasoning_effort: str | None = None, timeout: float = 120.0,
                 transport: httpx.BaseTransport | None = None) -> None:
        self.model, self.reasoning_effort = model, reasoning_effort
        self.http = httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout, transport=transport,
                                 headers={"Authorization": f"Bearer {api_key}"})

    def create(self, system: str, messages: list[Message], tools: list[dict[str, Any]]) -> LLMResponse:
        body: dict[str, Any] = {"model": self.model, "messages": to_openai_messages(system, messages),
                                "tools": to_openai_tools(tools), "tool_choice": "auto", "max_tokens": 8000}
        if self.reasoning_effort:
            body["reasoning_effort"] = self.reasoning_effort
        resp = self.http.post("/chat/completions", json=body)
        if resp.status_code != 200:
            raise RuntimeError(f"grok api {resp.status_code}: {resp.text[:300]}")  # never includes the key
        return from_openai_response(resp.json())


class CassetteClient:
    """Replays recorded responses in order; raises if the agent asks for more than was recorded."""

    def __init__(self, responses: list[LLMResponse]) -> None:
        self.responses, self.i = responses, 0

    @classmethod
    def load(cls, path: Path) -> "CassetteClient":
        data = json.loads(path.read_text())
        return cls([LLMResponse.from_json(r) for r in data["responses"]])

    def create(self, system: str, messages: list[Message], tools: list[dict[str, Any]]) -> LLMResponse:
        if self.i >= len(self.responses):
            raise RuntimeError("cassette exhausted: the agent made more calls than were recorded")
        r = self.responses[self.i]
        self.i += 1
        return r


class RecordingClient:
    def __init__(self, inner: LLMClient) -> None:
        self.inner, self.recorded = inner, []  # type: ignore[var-annotated]

    def create(self, system: str, messages: list[Message], tools: list[dict[str, Any]]) -> LLMResponse:
        r = self.inner.create(system, messages, tools)
        self.recorded.append(r)
        return r

    def save(self, path: Path, source: str, model: str) -> None:
        path.write_text(json.dumps({"source": source, "model": model,
                                    "responses": [r.to_json() for r in self.recorded]}, indent=1) + "\n")
