"""Interactive helper: puts your AI API key into backend/.env (the key never goes into the code or the frontend).

Run from the backend folder:   python scripts/configure_ai.py
The key is typed hidden (not shown on screen) and is never printed.
"""

import re
import secrets
from getpass import getpass
from pathlib import Path

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"

DEFAULT_ENV = """ENVIRONMENT=development
SECRET_KEY={secret}
CORS_ORIGINS=http://localhost:3000,http://127.0.0.1:3000
ACCESS_TOKEN_EXPIRE_MINUTES=60
"""


def update_env_text(text: str, updates: dict[str, str]) -> str:
    """Set KEY=value lines. An existing (uncommented) KEY line is replaced, otherwise the line is appended."""
    lines = text.splitlines()
    for key, value in updates.items():
        pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
        for i, line in enumerate(lines):
            if pattern.match(line):
                lines[i] = f"{key}={value}"
                break
        else:
            lines.append(f"{key}={value}")
    return "\n".join(lines).rstrip() + "\n"


def ask_key(label: str) -> str:
    while True:
        value = getpass(f"{label} (typing is hidden): ").strip().strip('"').strip("'")
        if len(value) >= 20 and " " not in value:
            return value
        print("That does not look like an API key (too short or has spaces). Try again.")


def main() -> None:
    print("Rewind AI: connect an AI model\n")
    print("  1) Anthropic (Claude)  - writes answers and summaries")
    print("  2) OpenAI              - writes answers and summaries")
    choice = ""
    while choice not in {"1", "2"}:
        choice = input("Choose 1 or 2: ").strip()

    updates: dict[str, str] = {}
    if choice == "1":
        updates["LLM_PROVIDER"] = "anthropic"
        updates["ANTHROPIC_API_KEY"] = ask_key("Anthropic API key")
        openai_key = ""
    else:
        updates["LLM_PROVIDER"] = "openai"
        openai_key = ask_key("OpenAI API key")
        updates["OPENAI_API_KEY"] = openai_key

    print("\nSemantic search (finds the same MEANING, not just the same words) needs OpenAI embeddings.")
    if input("Turn it on? (y/N): ").strip().lower() == "y":
        if not openai_key:
            openai_key = ask_key("OpenAI API key (for embeddings)")
            updates["OPENAI_API_KEY"] = openai_key
        updates["EMBEDDING_PROVIDER"] = "openai"
        print("After restarting, open the Documents page and click Re-index on each document.")
    else:
        updates["EMBEDDING_PROVIDER"] = "local"

    text = ENV_PATH.read_text(encoding="utf-8") if ENV_PATH.exists() else DEFAULT_ENV.format(secret=secrets.token_urlsafe(48))
    ENV_PATH.write_text(update_env_text(text, updates), encoding="utf-8")
    print(f"\nSaved to {ENV_PATH}. Restart the backend (stop it, then run uvicorn again).")
    print("The Assistant page should now say: Connected to <provider> (<model>).")


if __name__ == "__main__":
    main()
