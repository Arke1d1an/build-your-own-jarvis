"""
title: Assistant Brain
description: Makes your assistant in the chat a real agent - every message goes to Claude (through the assistant's bridge), which can act, research and use helper agents. Streams its reply and its progress. Installed automatically by the setup panel.
version: 1.0.0
"""
import json
import os
import re
import aiohttp
from pydantic import BaseModel, Field


class Pipe:
    class Valves(BaseModel):
        bridge_url: str = Field(default=os.environ.get("JARVIS_BRIDGE_URL", "http://core:8765/chat"))
        task_model_url: str = Field(default=(os.environ.get("OLLAMA_BASE_URL", "") + "/api/chat") if os.environ.get("OLLAMA_BASE_URL") else "",
                                    description="Local Ollama for chat titles/tags (optional)")
        task_model: str = Field(default=os.environ.get("JARVIS_TASK_MODEL", "qwen3:4b"))
        assistant_name: str = Field(default=os.environ.get("JARVIS_NAME", "Jarvis"), description="Shown in the model list")

    def __init__(self):
        self.valves = self.Valves()

    def pipes(self):
        return [{"id": "assistant", "name": self.valves.assistant_name or "Jarvis"}]

    @staticmethod
    def _text(content):
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "\n".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")
        return ""

    @staticmethod
    def _images(content):
        if not isinstance(content, list):
            return []
        out = []
        for p in content:
            if isinstance(p, dict) and p.get("type") == "image_url":
                url = (p.get("image_url") or {}).get("url", "")
                if url.startswith("data:image/"):
                    out.append(url)
        return out

    async def _local_task(self, body):
        """Titles, tags and follow-up suggestions: the free local model if there is one, otherwise a simple title."""
        msgs = [{"role": m.get("role"), "content": self._text(m.get("content"))} for m in body.get("messages", [])]
        if self.valves.task_model_url:
            try:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=120)) as s:
                    async with s.post(self.valves.task_model_url, json={"model": self.valves.task_model, "messages": msgs,
                                                                         "stream": False, "think": False}) as r:
                        j = await r.json()
                        return (j.get("message") or {}).get("content", "")
            except Exception:
                pass
        first = next((m["content"] for m in msgs if m["role"] == "user" and "### Task" not in m["content"]), "")
        words = re.sub(r"\s+", " ", first).strip().split(" ")[:6]
        return json.dumps({"title": " ".join(words)[:60] or "New chat", "tags": [], "follow_ups": []})

    async def pipe(self, body, __user__=None, __metadata__=None, __event_emitter__=None, __task__=None):
        if __task__:
            yield await self._local_task(body)
            return
        msgs = body.get("messages") or []
        last = next((m for m in reversed(msgs) if m.get("role") == "user"), None)
        if not last:
            yield "(nothing to answer)"
            return
        meta = __metadata__ or {}
        payload = {
            "chat_id": meta.get("chat_id") or meta.get("session_id") or "default",
            "message": self._text(last.get("content")),
            "images": self._images(last.get("content")),
            "user": (__user__ or {}).get("name") or "the owner",
            "history": [{"role": m.get("role"), "content": self._text(m.get("content"))}
                        for m in msgs[:-1] if m.get("role") in ("user", "assistant")][-12:],
        }

        async def status(desc, done=False):
            if __event_emitter__:
                await __event_emitter__({"type": "status", "data": {"description": desc, "done": done}})

        await status("Thinking...")
        timeout = aiohttp.ClientTimeout(total=None, sock_connect=10, sock_read=50 * 60)
        token = os.environ.get("JARVIS_BRIDGE_TOKEN", "")
        try:
            async with aiohttp.ClientSession(timeout=timeout) as s:
                async with s.post(self.valves.bridge_url, json=payload, headers={"Authorization": "Bearer " + token}) as r:
                    if r.status != 200:
                        try:
                            j = await r.json(content_type=None)
                            msg = j.get("v") or j.get("result") or str(j)
                        except Exception:
                            msg = "HTTP %s" % r.status
                        await status(msg, True)
                        yield msg
                        return
                    async for raw in r.content:
                        line = raw.decode("utf-8", "replace").strip()
                        if not line:
                            continue
                        try:
                            ev = json.loads(line)
                        except ValueError:
                            continue
                        t = ev.get("t")
                        if t == "text":
                            yield ev.get("v", "")
                        elif t == "status":
                            await status(ev.get("v", "Working..."))
                        elif t == "done":
                            cost = ev.get("cost_usd")
                            secs = ev.get("seconds")
                            await status("Done" + (" in %ss" % secs if secs is not None else "") +
                                         (" (Claude $%s)" % cost if cost else ""), True)
        except Exception as e:
            await status("Couldn't reach the brain", True)
            yield "\n\nI couldn't reach my brain (the core container): %s" % e
