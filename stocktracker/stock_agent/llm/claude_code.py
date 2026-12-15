"""Claude through the `claude` command (Claude Code) on the user's Claude plan.

No API key: a call counts against the plan's usage limits. Each stock is one
non-interactive request with every tool, hook, skill and MCP server switched off."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile

TIMEOUT_SECONDS = 300
PLAN_SIGN_INS = ("claude.ai", "oauth_token")  # anything else would bill an API account
# Kept from the CLAUDE* / ANTHROPIC* variables; the rest could redirect or re-bill a call.
KEPT_ENV = ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN")


def find_cli() -> str | None:
    return shutil.which("claude")


def _environment() -> dict:
    return {k: v for k, v in os.environ.items()
            if k.upper() in KEPT_ENV or not k.upper().startswith(("CLAUDE", "ANTHROPIC"))}


def run_cli(args: list[str], stdin: str = "") -> subprocess.CompletedProcess:
    # From the temp folder, so no project files are picked up.
    return subprocess.run(args, input=stdin, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=TIMEOUT_SECONDS, env=_environment(),
                          cwd=tempfile.gettempdir())


class ClaudeCodeProvider:
    name = "claude_code"
    agreement = "I understand this uses my Claude plan's usage limits"

    def __init__(self, model: str | None = None):
        self.model = model or ""  # empty: Claude Code's own default

    def missing(self) -> str | None:
        """Why a run is impossible, or None. Costs nothing."""
        cli = find_cli()
        if not cli:
            return "The `claude` command was not found. Install Claude Code, then restart the app."
        try:
            status = json.loads(run_cli([cli, "auth", "status"]).stdout)
        except (OSError, subprocess.TimeoutExpired, ValueError):
            return "Could not check the Claude Code sign-in. Run `claude auth status` in a terminal."
        if not status.get("loggedIn") or status.get("authMethod") not in PLAN_SIGN_INS:
            return ("Claude Code is not signed in with a Claude plan. Run `claude auth login` "
                    "in a terminal.")
        return None

    def notice(self, count: int, unit: str = "stock", tokens: tuple | None = None) -> str:
        model = f"`{self.model}`" if self.model else "Claude Code's default model"
        return (f"This runs {count} {unit}(s) through Claude Code with {model}. It uses your "
                "Claude plan's usage limits; no API credit is charged.")

    def cost(self, usage: dict, model: str | None = None) -> float | None:
        return None  # covered by the plan

    def analyse(self, system: str, data: dict, schema: dict) -> tuple[dict, dict]:
        """(answer matching `schema`, {input_tokens, output_tokens, model})."""
        cli = find_cli()
        if not cli:
            raise RuntimeError("The `claude` command was not found.")
        args = [cli, "-p", "--output-format", "json", "--json-schema", json.dumps(schema),
                "--system-prompt", system, "--tools", "", "--safe-mode", "--strict-mcp-config",
                "--no-session-persistence", "--effort", "medium"]
        if self.model:
            args += ["--model", self.model]
        try:
            done = run_cli(args, json.dumps(data, ensure_ascii=False))
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"Claude Code did not answer in {TIMEOUT_SECONDS} seconds.") from None
        try:
            reply = json.loads(done.stdout)
        except ValueError:
            detail = (done.stderr or done.stdout).strip()[:300]
            raise RuntimeError(detail or f"Claude Code failed (exit {done.returncode}).") from None
        answer = reply.get("structured_output")
        if reply.get("is_error") or not isinstance(answer, dict):
            detail = str(reply.get("result") or reply.get("subtype") or "no answer")[:300]
            raise RuntimeError(detail)
        used = reply.get("usage") or {}
        models = reply.get("modelUsage") or {}
        return answer, {
            "input_tokens": sum(used.get(k) or 0 for k in (
                "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")),
            "output_tokens": used.get("output_tokens") or 0,
            "model": max(models, key=lambda m: models[m].get("outputTokens", 0), default=self.model),
        }
