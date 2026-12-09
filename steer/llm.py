"""OpenAI-compatible chat clients: the self-hosted model (cluster, via tunnel) and OpenRouter (frontier)."""
import os, pathlib, time
from openai import OpenAI

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _env():
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1); os.environ.setdefault(k.strip(), v.strip())
_env()

LOCAL_URL = os.environ.get("STEER_LOCAL_URL", "http://127.0.0.1:30100/v1")
LOCAL_MODEL = "cs2680-model"


def local():
    return OpenAI(base_url=LOCAL_URL, api_key=(ROOT / ".serve_key").read_text().strip(), timeout=180)


def openrouter():
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise RuntimeError("OPENROUTER_API_KEY not set in .env")
    return OpenAI(base_url="https://openrouter.ai/api/v1", api_key=key, timeout=180)


def client_for(model):
    """'local' -> self-hosted Qwen; anything else -> OpenRouter model id."""
    return (local(), LOCAL_MODEL) if model == "local" else (openrouter(), model)


class _Resp:
    """The few fields of an OpenAI response that callers use."""
    def __init__(self, text, usage, cost):
        from types import SimpleNamespace as NS
        self.choices = [NS(message=NS(content=text, tool_calls=None))]
        self.usage = NS(prompt_tokens=usage.get("input_tokens", 0) + usage.get("cache_read_input_tokens", 0)
                        + usage.get("cache_creation_input_tokens", 0), completion_tokens=usage.get("output_tokens", 0))
        self.cost_usd = cost


def claude_cli(model, messages):
    """A frontier Claude model through the local Claude Code CLI, with no tools and only our prompt (used when no
    OpenRouter key is available). model: 'claude-cli:opus'."""
    import subprocess, json as _j
    prompt = "\n\n".join(m["content"] for m in messages if m["role"] != "system")
    system = "\n".join(m["content"] for m in messages if m["role"] == "system") or "You are a helpful assistant."
    cmd = ["claude", "-p", "--model", model.split(":", 1)[1], "--tools", "", "--strict-mcp-config",
           "--no-session-persistence", "--setting-sources", "", "--system-prompt", system, "--output-format", "json"]
    t = time.time()
    for attempt in range(3):
        p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=300, cwd="/tmp")
        try:
            d = _j.loads(p.stdout)
            if not d.get("is_error"):
                r = _Resp(d.get("result", ""), d.get("usage", {}), d.get("total_cost_usd"))
                r._latency = time.time() - t
                return r
        except Exception:
            pass
        time.sleep(5 * (attempt + 1))
    raise RuntimeError("claude cli failed: " + (p.stderr or p.stdout)[-300:])


def chat(model, messages, tools=None, max_tokens=1500, temperature=0.2, json_mode=False):
    if model.startswith("claude-cli:"):
        return claude_cli(model, messages)
    c, name = client_for(model)
    kw = dict(model=name, messages=messages, max_tokens=max_tokens, temperature=temperature)
    if tools:
        kw["tools"] = tools
    if model == "local":
        kw["extra_body"] = {"chat_template_kwargs": {"enable_thinking": False}}
    if json_mode:
        kw["response_format"] = {"type": "json_object"}
    t = time.time()
    for attempt in range(3):
        try:
            r = c.chat.completions.create(**kw)
            r._latency = time.time() - t
            return r
        except Exception:
            if attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))
