#!/usr/bin/env python3
"""
claude_terminal_chat_main.py

Terminal chat client for Anthropic Claude (Messages API).

Requires:
  pip install -U anthropic

Files:
  - claude_config.py: text-only configuration (API key + persona prompt fields)

Run:
  python claude_terminal_chat_main.py
  python claude_terminal_chat_main.py --api-key "..." --model ... --max-tokens 512
  python claude_terminal_chat_main.py --extra-system "Temporary instruction"
  python claude_terminal_chat_main.py --display-mode color|remove|plain

Commands:
  /reset      Clear conversation history
  /exit       Quit
  /persona    Print the current system prompt
"""

from __future__ import annotations

import argparse
import getpass
import re
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

import anthropic
from anthropic import Anthropic

import claude_config as cfg


# =============================================================================
# Defaults (non-text)
# =============================================================================
DEFAULT_MAX_TOKENS = 512
DEFAULT_TEMPERATURE = 0.7

# ANSI styling for hidden sections (xterm-compatible):
# - \x1b[90m : bright black / gray foreground
# - \x1b[2m  : dim
ANSI_HIDDEN_PREFIX = "\x1b[2m\x1b[90m"
ANSI_RESET = "\x1b[0m"


# =============================================================================
# Helpers: system prompt construction
# =============================================================================
def _clean(s: Optional[str]) -> str:
    return (s or "").strip()


def build_system_blocks(extra_system: Optional[str] = None) -> Optional[List[Dict[str, str]]]:
    """
    Build the Messages API top-level `system` parameter as an array of text blocks:
      [{"type": "text", "text": "..."}]

    This avoids accidentally sending `system: null` and keeps formatting consistent.
    """
    sections: List[str] = []

    def add(title: str, body: str) -> None:
        body = _clean(body)
        if body:
            sections.append(f"## {title}\n{body}")

    add("SYSTEM INSTRUCTIONS", getattr(cfg, "PERSONA_SYSTEM_INSTRUCTIONS", ""))
    add("CHARACTER", getattr(cfg, "PERSONA_CHARACTER_DESCRIPTION", ""))
    add("USER PROFILE", getattr(cfg, "PERSONA_USER_PROFILE", ""))
    add("SCENARIO", getattr(cfg, "PERSONA_SCENARIO", ""))
    add("STYLE GUIDE", getattr(cfg, "PERSONA_STYLE_GUIDE", ""))
    add("SAFETY", getattr(cfg, "PERSONA_SAFETY_BOUNDARIES", ""))
    add("OUTPUT FORMAT", getattr(cfg, "PERSONA_OUTPUT_FORMAT", ""))

    extra = _clean(extra_system)
    if extra:
        add("EXTRA SYSTEM", extra)

    system_text = "\n\n".join(sections).strip()
    if not system_text:
        return None

    return [{"type": "text", "text": system_text}]


# =============================================================================
# Helpers: terminal display rendering (colorize or remove hidden-tag sections)
# =============================================================================
def _get_tag_pairs() -> Sequence[Tuple[str, str]]:
    pairs = getattr(cfg, "HIDDEN_TAG_PAIRS", [("<Meta>", "</Meta>")])
    out: List[Tuple[str, str]] = []
    try:
        for a, b in pairs:
            out.append((str(a), str(b)))
    except Exception:
        out = [("<Meta>", "</Meta>")]
    return out


def filter_for_display(text: str, tag_pairs: Sequence[Tuple[str, str]]) -> str:
    """Remove occurrences between tag pairs (inclusive). Display-only."""
    if not text:
        return text

    out = text
    for start_tag, end_tag in tag_pairs:
        if not start_tag or not end_tag:
            continue

        pattern = re.compile(re.escape(start_tag) + r".*?" + re.escape(end_tag), flags=re.DOTALL)
        out = pattern.sub("", out)

        # If a start tag exists without an end tag, hide to end-of-string.
        if start_tag in out and end_tag not in out:
            out = out.split(start_tag, 1)[0]

    # Normalize excessive blank lines
    out = re.sub(r"\n{3,}", "\n\n", out).strip()
    return out


def colorize_hidden(text: str, tag_pairs: Sequence[Tuple[str, str]]) -> str:
    """Colorize occurrences between tag pairs (inclusive). Display-only."""
    if not text:
        return text

    out = text
    for start_tag, end_tag in tag_pairs:
        if not start_tag or not end_tag:
            continue

        pattern = re.compile(re.escape(start_tag) + r".*?" + re.escape(end_tag), flags=re.DOTALL)

        def _repl(m: re.Match) -> str:
            return f"{ANSI_HIDDEN_PREFIX}{m.group(0)}{ANSI_RESET}"

        out = pattern.sub(_repl, out)

        # Best-effort: if unclosed tag, colorize to end of string.
        if start_tag in out and end_tag not in out:
            idx = out.find(start_tag)
            if idx != -1:
                out = out[:idx] + ANSI_HIDDEN_PREFIX + out[idx:] + ANSI_RESET

    out = re.sub(r"\n{3,}", "\n\n", out).strip()
    return out


def render_for_display(text: str, mode: str) -> str:
    """
    mode:
      - "color": show hidden sections tinted
      - "remove": hide hidden sections
      - "plain": show everything without ANSI
    """
    m = (mode or "color").strip().lower()
    tag_pairs = _get_tag_pairs()

    if m == "plain":
        return (text or "").strip()
    if m == "remove":
        return filter_for_display(text or "", tag_pairs)
    return colorize_hidden(text or "", tag_pairs)


# =============================================================================
# Anthropic response handling
# =============================================================================
def _extract_text(message: Any) -> str:
    parts: List[str] = []
    for block in getattr(message, "content", []) or []:
        if getattr(block, "type", None) == "text" and getattr(block, "text", None):
            parts.append(block.text)
    return "".join(parts).strip()


# =============================================================================
# Chat loop
# =============================================================================
def chat_loop(
    client: Anthropic,
    model: str,
    system_blocks: Optional[List[Dict[str, str]]],
    max_tokens: int,
    temperature: float,
    show_usage: bool,
    display_mode: str,
) -> None:
    history: List[Dict[str, Any]] = []

    while True:
        try:
            user_text = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return

        if not user_text:
            continue

        cmd = user_text.lower()
        if cmd in {"/exit", "/quit"}:
            return
        if cmd == "/reset":
            history.clear()
            print("(history cleared)")
            continue
        if cmd == "/persona":
            if system_blocks:
                print(system_blocks[0]["text"])
            else:
                print("(no persona/system prompt configured)")
            continue

        history.append({"role": "user", "content": user_text})

        params: Dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": history,
        }
        if system_blocks:
            params["system"] = system_blocks

        try:
            msg = client.messages.create(**params)
        except anthropic.RateLimitError as e:
            print(f"[rate limit] {e}")
            continue
        except anthropic.APIConnectionError as e:
            print(f"[connection error] {e}")
            continue
        except anthropic.APIError as e:
            print(f"[api error] {e}")
            continue

        # RAW assistant output (kept in history and sent back next turn)
        assistant_text = _extract_text(msg) or ""

        # Display rendering (colorize hidden tags, but do not remove from history)
        display_text = render_for_display(assistant_text, mode=display_mode)
        print(display_text if display_text else "(no display text)")

        history.append({"role": "assistant", "content": assistant_text})

        if show_usage and getattr(msg, "usage", None):
            usage = msg.usage
            print(
                f"[usage] in={getattr(usage, 'input_tokens', '?')} "
                f"out={getattr(usage, 'output_tokens', '?')}"
            )


def main() -> int:
    parser = argparse.ArgumentParser(description="Terminal chat client for Claude (Anthropic Messages API).")
    parser.add_argument("--api-key", default=None, help="Anthropic API key (overrides cfg.ANTHROPIC_API_KEY)")
    parser.add_argument("--model", default=getattr(cfg, "DEFAULT_MODEL", "claude-sonnet-4-5-20250929"), help="Claude model id")
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS, help="Max output tokens per reply")
    parser.add_argument("--temperature", type=float, default=DEFAULT_TEMPERATURE, help="Sampling temperature")
    parser.add_argument("--show-usage", action="store_true", help="Print token usage after each response")
    parser.add_argument("--extra-system", default=None, help="Extra system text appended to the persona")
    parser.add_argument(
        "--display-mode",
        default=getattr(cfg, "DEFAULT_DISPLAY_MODE", "color"),
        choices=["color", "remove", "plain"],
        help="How to show hidden-tag sections (e.g. <Meta>...</Meta>) in the terminal",
    )
    args = parser.parse_args()

    api_key = (args.api_key or getattr(cfg, "ANTHROPIC_API_KEY", "") or "").strip()
    if not api_key:
        api_key = getpass.getpass("Enter your Anthropic API key: ").strip()
    if not api_key:
        print("Missing Anthropic API key.", file=sys.stderr)
        return 2

    client = Anthropic(api_key=api_key)
    system_blocks = build_system_blocks(extra_system=args.extra_system)

    version = getattr(anthropic, "__version__", "unknown")
    print("Claude terminal chat")
    print("Commands: /reset, /exit, /persona")
    print(f"(anthropic sdk={version})")
    print(f"(model={args.model}, max_tokens={args.max_tokens}, temperature={args.temperature})")
    print(f"(display_mode={args.display_mode}, hidden_tags={list(_get_tag_pairs())})")

    chat_loop(
        client=client,
        model=args.model,
        system_blocks=system_blocks,
        max_tokens=args.max_tokens,
        temperature=args.temperature,
        show_usage=args.show_usage,
        display_mode=args.display_mode,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
