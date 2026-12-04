"""Keeps @mention answers player-facing: no file names, no secret talk.

Bruce (2026-12-04): the ask-the-bot answers must never give file names or say
how API keys / security keys are stored. A prompt rule alone can be talked
around, so this module is the hard stop on both sides of the model:

* ``is_secrets_question`` turns away questions about keys, tokens, passwords,
  env files and server details before any AI call.
* ``scrub_answer`` runs on every answer before it is posted: file names, repo
  paths, server paths, IP addresses and environment variable names are
  removed, and any answer that talks about where or how secrets are kept is
  replaced with a short decline.

ask_knowledge also keeps secrets-handling files and lines out of what the
model can read, so there's little for it to leak in the first place.
"""

from __future__ import annotations

import re

SECRETS_REPLY = (
    "I can explain how Summit works for players, but I don't get into how the "
    "site and bot are secured: keys, logins behind the scenes, passwords or "
    "server setup. If something looks wrong security-wise, message a mod."
)

# Things that count as a secret when someone asks about them.
_SECRET_THING = (
    r"(?:api[\s_-]?keys?|secret[\s_-]?keys?|security[\s_-]?keys?|private[\s_-]?keys?|"
    r"signing[\s_-]?secrets?|webhook[\s_-]?secrets?|client[\s_-]?secrets?|app[\s_-]?secrets?|"
    r"(?:bot|access|auth|api|discord|login|stripe|anthropic|openai|github|refresh|session|jwt|bearer)"
    r"[\s_-]?tokens?|passwords?|passwds?|credentials?|ssh|\.env\b|dotenv|"
    r"env(?:ironment)?[\s_-]?(?:var(?:iable)?s?|files?)|config\.py|"
    r"encryption|hash(?:ed|ing)? (?:keys?|passwords?))"
)

# Questions about keys/secrets/server internals: declined without the AI.
_SECRETS_QUESTION = re.compile(
    _SECRET_THING
    + r"|\b(?:server|host|vps|linode|database|db)\s+(?:ip|address|password|login|path|location|credentials?)\b"
    + r"|\bip address\b|\bwhere (?:is|are) (?:the )?(?:server|database|db)\b",
    re.IGNORECASE,
)

# An answer that says where/how a secret is kept, in one sentence.
_STORAGE_WORDS = (
    r"(?:stor(?:e|ed|es|ing|age)|kept|keeps?|sav(?:e|ed|es)|lives?|located|loads?|loaded|"
    r"reads?|read from|pulls?|environment|env\b|config|file|folder|director(?:y|ies)|"
    r"hash(?:ed|es)?|encrypt(?:ed|s|ion)?|vault|github secrets|database|server|"
    r"gitignored?|not in git|committed)"
)
_STORAGE_TALK = re.compile(
    rf"(?:{_SECRET_THING}[^.!?\n]{{0,80}}\b{_STORAGE_WORDS}|"
    rf"\b{_STORAGE_WORDS}\b[^.!?\n]{{0,80}}{_SECRET_THING})",
    re.IGNORECASE,
)

# Credential-shaped strings, in case one ever reaches an answer.
_CREDENTIAL = re.compile(
    r"(sk-ant-[\w-]+|sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|gh[ousr]_[A-Za-z0-9]{20,}|"
    r"xox[bp]-[\w-]+|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"[MN][A-Za-z\d]{23,25}\.[\w-]{6}\.[\w-]{27,})"
)

_FILE_EXT = (
    r"py|pyc|js|jsx|mjs|cjs|ts|tsx|md|txt|json|ya?ml|env|db|sqlite3?|sql|cfg|ini|"
    r"toml|sh|ps1|bat|log|html?|css|lock|conf|service|pem|key|crt|csv|zip|bak|kra"
)
# A file name, with or without a folder in front: elo_service.py, web-app/app.py
_FILE_NAME = re.compile(
    rf"(?<![\w@#:/.-])(?:[\w.-]+[/\\])*[\w-][\w.-]*\.(?:{_FILE_EXT})\b(?![\w(])",
    re.IGNORECASE,
)
# Dotfiles: .env, .env.local, .gitignore
_DOTFILE = re.compile(r"(?<![\w/.])\.(?:env(?:\.[\w-]+)?|gitignore|htaccess|npmrc|pypirc)\b",
                      re.IGNORECASE)
# Repo folders even without a file on the end: discord-bot/cogs, web-app/routes/
_REPO_PATH = re.compile(
    r"(?<![\w.:/-])(?:discord-bot|web-app|frontend|cogs|services|routes|utils|scripts|"
    r"server|tests?|src|pages|components|migrations|\.github|\.claude|mcp_server)"
    r"(?:[/\\][\w.-]+)+[/\\]?",
    re.IGNORECASE,
)
# Machine paths: /root/..., /etc/..., ~/..., C:\...
_SYSTEM_PATH = re.compile(
    r"(?<![\w.])(?:~[/\\]|/(?:root|etc|home|var|opt|usr|srv|tmp)/|[A-Za-z]:\\)[^\s`'\")\]]*"
)
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b")
# Env-var style secret names: ANTHROPIC_API_KEY, WEB_APP_API_KEY, STRIPE_SECRET
_ENV_NAME = re.compile(
    r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*_?(?:KEY|KEYS|TOKEN|SECRET|PASSWORD|PASS|PWD|DSN|SALT)"
    r"(?:_[A-Z0-9]+)*\b"
)
_URL = re.compile(r"https?://[^\s<>()`]+|\b[\w-]+(?:\.[\w-]+)*\.(?:com|gg|org|net|io|app)(?:/[^\s<>()`]*)?",
                  re.IGNORECASE)
_CODE_HOST = re.compile(r"github\.com|githubusercontent|gitlab|bitbucket", re.IGNORECASE)

_PLACEHOLDER = "the code"


def is_secrets_question(text: str) -> bool:
    return bool(_SECRETS_QUESTION.search(text or ""))


def _protect_urls(text: str) -> tuple[str, list[str]]:
    """Swap URLs for markers so path rules don't eat sorcererssummit.com/... links."""
    kept: list[str] = []

    def keep(match: re.Match) -> str:
        url = match.group(0)
        if _CODE_HOST.search(url):
            return _PLACEHOLDER  # links into the code are file names too
        kept.append(url)
        return f"\x00{len(kept) - 1}\x00"

    return _URL.sub(keep, text), kept


def _restore_urls(text: str, kept: list[str]) -> str:
    return re.sub(r"\x00(\d+)\x00", lambda m: kept[int(m.group(1))], text)


def _tidy(text: str) -> str:
    text = re.sub(r"`\s*`", "", text)
    text = re.sub(rf"`({_PLACEHOLDER})`", r"\1", text)
    text = re.sub(rf"\b{_PLACEHOLDER}(?:\s*(?:,|and|or|/)\s*{_PLACEHOLDER})+", _PLACEHOLDER, text)
    text = re.sub(r"\b(the|in the|from the) the code\b", r"\1 code", text)
    text = re.sub(r"\(\s*(?:the code)?\s*\)", "", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r" +([,.!?;:])(?=\s|$)", r"\1", text)
    return text.strip()


def scrub_answer(text: str) -> str:
    """Remove file names, paths and secret details from an answer before posting."""
    if not text:
        return text
    if _CREDENTIAL.search(text) or _STORAGE_TALK.search(text):
        return SECRETS_REPLY
    out, kept = _protect_urls(text)
    out = _SYSTEM_PATH.sub(_PLACEHOLDER, out)
    out = _REPO_PATH.sub(_PLACEHOLDER, out)
    out = _FILE_NAME.sub(_PLACEHOLDER, out)
    out = _DOTFILE.sub("a private settings file", out)
    out = _IPV4.sub("[hidden]", out)
    out = _ENV_NAME.sub("a private setting", out)
    out = _restore_urls(out, kept)
    return _tidy(out) or SECRETS_REPLY
