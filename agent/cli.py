"""TAKWEEN MOC agent - command line chat.

  python -m agent.cli --graph simulation/data/graphs/open100_7.json --offline
  python -m agent.cli --graph simulation/data/graphs/open100_7.json --offline --demo
  python -m agent.cli --graph simulation/data/graphs/open100_7.json            (Claude, needs ANTHROPIC_API_KEY)
  python -m agent.cli --graph ... --offline --voice                            (speech input, see docs/agent_status.md)

Card answers: one 'F01 = value' per line; finish the block with an empty line.
Commands: confirm / approve / reject [CR-xxx], status, card, quit.
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Callable, Iterator, Optional

from .core.orchestrator import REPO, Orchestrator
from .core.parser import detect_lang
from .settings import load_settings

log = logging.getLogger("agent.cli")

DEMO_FILE = Path(__file__).resolve().parent / "examples" / "demo_main.txt"
ANSWER_LINE = r"^\s*(?:CR-?\d+\s*[:,]?\s*)?F?\d{1,3}\s*[=:]"


def _utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass


def demo_messages(path: Path = DEMO_FILE) -> list[str]:
    """Blocks separated by a line '---'; lines starting with '#' are comments."""
    blocks, cur = [], []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            continue
        if line.strip() == "---":
            if cur:
                blocks.append("\n".join(cur).strip())
            cur = []
        else:
            cur.append(line)
    if "".join(cur).strip():
        blocks.append("\n".join(cur).strip())
    return [b for b in blocks if b]


def read_message(input_fn: Callable[[str], str]) -> Optional[str]:
    """One chat message; an answer block continues until an empty line."""
    import re

    try:
        first = input_fn("> ")
    except EOFError:
        return None
    if not re.match(ANSWER_LINE, first, re.IGNORECASE):
        return first
    lines = [first]
    while True:
        try:
            nxt = input_fn("  ")
        except EOFError:
            break
        if not nxt.strip():
            break
        lines.append(nxt)
    return "\n".join(lines)


def build_orchestrator(args: argparse.Namespace) -> Orchestrator:
    settings = load_settings()
    llm = None
    if not args.offline:
        if not settings.has_key:
            print("ANTHROPIC_API_KEY is not set: running in offline (rule-based) mode.")
        else:
            from .llm.anthropic_client import AnthropicClient, LLMUnavailable

            try:
                llm = AnthropicClient(settings)
            except LLMUnavailable as exc:
                print(f"Claude is not available ({exc}): running in offline mode.")
    lang = args.lang or settings.language
    out = Path(args.out) if args.out else REPO / "outputs" / "agent"
    who = args.engineer or ("demo engineer (illustrative values)" if args.demo else "engineer")
    return Orchestrator(args.graph, out, llm=llm, language=lang, engineer=who)


def run(args: argparse.Namespace, input_fn: Callable[[str], str] = input,
        print_fn: Callable[[str], None] = print) -> int:
    o = build_orchestrator(args)
    mode = "Claude (" + load_settings().model + ")" if o.llm else "offline"
    print_fn(f"TAKWEEN MOC agent - sheet {o.base_gi.sheet_id} - {mode}. Outputs: {o.out}")
    print_fn("The agent assists the engineer; it does not certify a design.")

    if args.demo:
        for msg in demo_messages(Path(args.demo_file) if args.demo_file else DEMO_FILE):
            print_fn("\n> " + msg.replace("\n", "\n  "))
            print_fn(o.handle(msg).full)
        return 0

    speech = None
    if args.voice:
        from .speech.base import SpeechUnavailable, make_speech

        try:
            speech = make_speech(load_settings())
            speech.listen  # noqa: B018 - attribute check
        except SpeechUnavailable as exc:
            print_fn(f"Voice input not available: {exc}")
            speech = None
        if speech is not None and speech.name == "none":
            print_fn("Voice input is off (STT_BACKEND=none). Typing only.")
            speech = None

    while True:
        if speech is not None:
            try:
                first = input_fn("[Enter = speak, or type] ")
            except EOFError:
                break
            if not first.strip():
                from .speech.voice import voice_turn

                vr = voice_turn(speech, o.base_gi, input_fn, print_fn, o._lang)
                if vr is None:
                    continue
                print_fn(o.handle_speech(vr.raw, vr.normalized, vr.confirmed, backend=speech.name).full)
                continue
            msg: Optional[str] = first
        else:
            msg = read_message(input_fn)
        if msg is None or msg.strip().lower() in ("quit", "exit", "q", "خروج"):
            break
        if not msg.strip():
            continue
        print_fn(o.handle(msg).full)
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    _utf8_console()
    ap = argparse.ArgumentParser(prog="python -m agent.cli", description="TAKWEEN MOC agent")
    ap.add_argument("--graph", required=True, help="graph.json of the sheet (e.g. simulation/data/graphs/open100_7.json)")
    ap.add_argument("--offline", action="store_true", help="rule-based mode, no API calls")
    ap.add_argument("--voice", action="store_true", help="speech input (STT_BACKEND=whisper)")
    ap.add_argument("--demo", action="store_true", help="run the scripted main scenario (agent/examples/demo_main.txt)")
    ap.add_argument("--demo-file", help="another demo script (blocks separated by ---)")
    ap.add_argument("--out", help="output folder (default outputs/agent)")
    ap.add_argument("--lang", choices=["auto", "en", "ar"], help="reply language (default AGENT_LANGUAGE)")
    ap.add_argument("--engineer", help="name recorded in the logs for confirmations and decisions")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(levelname)s %(name)s: %(message)s")
    if not Path(args.graph).exists():
        ap.error(f"graph not found: {args.graph}")
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
