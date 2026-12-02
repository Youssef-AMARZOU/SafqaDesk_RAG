"""AI model chosen by the user inside the app.

The user picks a provider (local Ollama by default, or any OpenAI-compatible
service: Hugging Face Inference Providers, OpenCode, ...) and a model.

- Stored in <SAFQA_HOME>/llm_settings.json.
- The API key is encrypted with Windows DPAPI (current Windows user only) and is
  never returned by the API or written in clear.
- An external (non-local) service is only used after the user has explicitly
  accepted that the question and the retrieved RC/CPS passages leave the PC.
  BPDE passages are never sent to an external service (see server.ask).
- Environment variables SAFQA_LLM_BASE_URL / SAFQA_LLM_MODEL / SAFQA_LLM_API_KEY
  still take precedence (scripts, tests).

Provider facts below were checked on [2026-11-30] in the providers' own docs:
- Hugging Face Inference Providers: OpenAI-compatible router at
  https://router.huggingface.co/v1, HF token required, free accounts get no
  monthly credits. Free route: run a GGUF model from the Hub in Ollama with
  "hf.co/{user}/{repo}[:quant]".
- OpenCode Console: OpenAI-compatible chat at https://opencode.ai/inference/openai/v1;
  "free-tier chat models require OpenCode", so only paid models answer other apps.

Checked on [2026-12-01]:
- OpenRouter: OpenAI-compatible at https://openrouter.ai/api/v1, free key.
  Free models (":free" suffix or zero price, plus the "openrouter/free"
  router) allow 20 requests/minute and 50/day across all free models (1,000/day
  after buying 10 credits). Free and stealth providers may log prompts for
  training. Its public catalogue listed 11 free text-only models that day
  (plus 2 free Lyria music models, filtered out) and no stealth model.
"""

from __future__ import annotations

import base64
import ctypes
import json
import os
import re
from urllib.parse import urlparse

from .store import home

PRESETS = {
    "ollama": {
        "label": "Ollama — local, gratuit",
        "base_url": "http://localhost:11434/v1",
        "needs_key": False,
        "note": ("Le modèle tourne sur ce PC : rien ne sort. Pour un modèle de Hugging Face, "
                 "installez-le ici avec son nom « hf.co/utilisateur/dépôt » (format GGUF)."),
    },
    "huggingface": {
        "label": "Hugging Face — Inference Providers",
        "base_url": "https://router.huggingface.co/v1",
        "needs_key": True,
        "note": ("Jeton Hugging Face requis. Les comptes gratuits n'ont pas de crédits mensuels : "
                 "il faut acheter des crédits ou un compte PRO. Pour rester gratuit, utilisez Ollama "
                 "avec un modèle GGUF de Hugging Face."),
    },
    "opencode": {
        "label": "OpenCode — Console",
        "base_url": "https://opencode.ai/inference/openai/v1",
        "needs_key": True,
        "note": ("Clé OpenCode requise. Les modèles gratuits d'OpenCode sont réservés à son propre "
                 "client : depuis SafqaDesk, seuls les modèles payants répondent."),
    },
    "openrouter": {  # [2026-12-01]
        "label": "OpenRouter — modèles gratuits",
        "base_url": "https://openrouter.ai/api/v1",
        "needs_key": True,
        "free_only": True,
        "note": ("Clé OpenRouter gratuite (openrouter.ai/keys). Seuls les modèles gratuits sont listés, "
                 "y compris les modèles « stealth » (anonymes, en test). Limite : 50 requêtes par jour "
                 "au total. Les fournisseurs gratuits et stealth peuvent conserver les messages pour "
                 "entraîner leurs modèles : à éviter pour un dossier confidentiel."),
    },
    "custom": {
        "label": "Autre service compatible OpenAI",
        "base_url": "",
        "needs_key": True,
        "note": "Toute adresse qui accepte /chat/completions au format OpenAI.",
    },
}

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
MODEL_RE = re.compile(r"^[\w.\-/:@]{1,200}$")


def _path():
    return home() / "llm_settings.json"


def is_local(base_url: str) -> bool:
    return (urlparse(base_url).hostname or "") in LOCAL_HOSTS


def host_of(base_url: str) -> str:
    return urlparse(base_url).hostname or base_url


# ---------- Windows DPAPI (no extra dependency) ----------

class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data: bytes, protect: bool) -> bytes:
    if os.name != "nt":
        raise RuntimeError("Stockage chiffré de la clé disponible sous Windows uniquement "
                           "(utilisez la variable SAFQA_LLM_API_KEY).")
    buf = ctypes.create_string_buffer(data, len(data))
    src = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    dst = _Blob()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 0x1, ctypes.byref(dst)):  # UI_FORBIDDEN
        raise ctypes.WinError()
    try:
        return ctypes.string_at(dst.pbData, dst.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(dst.pbData)


def encrypt_key(key: str) -> str:
    return base64.b64encode(_dpapi(key.encode("utf-8"), True)).decode("ascii")


def decrypt_key(blob: str) -> str:
    return _dpapi(base64.b64decode(blob), False).decode("utf-8")


# ---------- load / save ----------

def load() -> dict:
    p = _path()
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def public() -> dict:
    """Settings as shown to the UI: never the key itself."""
    s = load()
    base = s.get("base_url", "")
    return {"provider": s.get("provider"), "base_url": base, "model": s.get("model", ""),
            "has_key": bool(s.get("api_key_enc")), "consent_external": bool(s.get("consent_external")),
            "local": is_local(base) if base else None,
            "cag": bool(s.get("cag")), "ctx": s.get("ctx")}


CTX_MIN, CTX_MAX = 2048, 4_000_000  # tokens


def validate(provider: str, base_url: str, model: str, consent: bool,
             cag: bool = False, ctx: int | None = None) -> None:
    if provider not in PRESETS:
        raise ValueError("Fournisseur inconnu")
    u = urlparse(base_url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("Adresse du service invalide (http:// ou https://)")
    if not is_local(base_url) and u.scheme != "https":
        raise ValueError("Un service externe doit utiliser https://")
    if not MODEL_RE.match(model or ""):
        raise ValueError("Nom de modèle invalide")
    if not is_local(base_url) and not consent:
        raise ValueError("Service externe : cochez l'accord d'envoi des extraits RC/CPS avant d'enregistrer")
    if ctx is not None and not (CTX_MIN <= ctx <= CTX_MAX):
        raise ValueError(f"Taille du contexte : entre {CTX_MIN} et {CTX_MAX} tokens")
    if cag and ctx is None:
        raise ValueError("Dossier entier en cache : indiquez la taille du contexte du modèle")


def save(provider: str, base_url: str, model: str, api_key: str | None, consent: bool,
         cag: bool = False, ctx: int | None = None) -> dict:
    """api_key None keeps the stored key, '' removes it.

    cag: put the whole tender in the model's context [2026-12-01]; ctx: the
    model's context size in tokens (needed to know whether the tender fits)."""
    base_url = base_url.strip().rstrip("/")
    model = model.strip()
    validate(provider, base_url, model, consent, cag, ctx)
    cur = load()
    data = {"provider": provider, "base_url": base_url, "model": model,
            "consent_external": bool(consent) and not is_local(base_url),
            "cag": bool(cag), "ctx": ctx}
    if api_key is None:
        if cur.get("api_key_enc") and cur.get("base_url") == base_url:
            data["api_key_enc"] = cur["api_key_enc"]
    elif api_key.strip():
        data["api_key_enc"] = encrypt_key(api_key.strip())
    if PRESETS[provider]["needs_key"] and not data.get("api_key_enc") and not is_local(base_url):
        raise ValueError("Clé d'API requise pour ce service")
    _path().write_text(json.dumps(data, indent=2), encoding="utf-8")
    return public()


def clear() -> None:
    try:
        _path().unlink()
    except FileNotFoundError:
        pass


def llm_config() -> dict | None:
    """Active model configuration, or None for the offline extractive mode."""
    base = os.environ.get("SAFQA_LLM_BASE_URL", "").strip()
    model = os.environ.get("SAFQA_LLM_MODEL", "").strip()
    if base and model:
        return {"base_url": base.rstrip("/"), "model": model, "provider": "env",
                "api_key": os.environ.get("SAFQA_LLM_API_KEY", "local"), "local": is_local(base)}
    s = load()
    if not s.get("base_url") or not s.get("model"):
        return None
    local = is_local(s["base_url"])
    if not local and not s.get("consent_external"):
        return None
    key = "local"
    if s.get("api_key_enc"):
        try:
            key = decrypt_key(s["api_key_enc"])
        except Exception:
            return None
    return {"base_url": s["base_url"], "model": s["model"], "provider": s.get("provider"),
            "api_key": key, "local": local, "cag": bool(s.get("cag")), "ctx": s.get("ctx")}
