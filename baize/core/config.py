"""Unified configuration, schema validation, secret redaction, and logging."""
from __future__ import annotations

import json, logging, os, re, sys, threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENV_FILE, ENV_EXAMPLE, LOGGER_NAME = ROOT / ".env", ROOT / ".env.example", "baize"

# Compact declarative config spec: key -> (default, kind, rule)
_P, _S = str(ROOT / "persistence"), str(ROOT)
_SPEC: dict[str, tuple[str, str, object]] = {
    "BAIZE_PERSISTENCE_DIR": (_P, "path", None), "BAIZE_PROJECTS_DIR": (str(ROOT / "projects"), "path", None),
    "BAIZE_ASSETS_DIR": (str(ROOT / "assets"), "path", None), "BAIZE_INDEX_FILE": (f"{_P}/skill_index.json", "path", None),
    "BAIZE_USER_SKILLS_DIR": (str(ROOT / "user_skills"), "path", None), "SKILL_LIBRARY_PATHS": ("", "any", None),
    "TEST_COVERAGE_THRESHOLD": ("85", "int_range", (0, 100)), "BAIZE_MODEL_BASE_URL": ("", "any", None),
    "BAIZE_MODEL_API_KEY": ("", "any", None), "BAIZE_MODEL_NAME": ("", "any", None),
    "BAIZE_LLM_MAX_RETRIES": ("3", "int_range", (0, 10)), "BAIZE_AGENT_MAX_STEPS": ("24", "int_range", (1, 200)),
    "BAIZE_WORKSPACE_DIR": (_S, "path", None), "BAIZE_ALLOW_OUTSIDE_WORKSPACE": ("0", "bool", None),
    "BAIZE_SANDBOX_ENABLED": ("1", "bool", None), "BAIZE_SANDBOX_MODE": ("", "enum", ["", "local-hardened", "docker", "auto"]),
    "BAIZE_SANDBOX_DOCKER_IMAGE": ("python:3.11-slim", "any", None), "BAIZE_SANDBOX_CPU_LIMIT_S": ("60", "int_range", (1, 86400)),
    "BAIZE_SANDBOX_MEM_LIMIT_MB": ("1024", "int_range", (64, 65536)), "BAIZE_CHECKPOINT": ("0", "bool", None),
    "BAIZE_AUTO_ROLLBACK": ("0", "bool", None), "BAIZE_AUTO_DIAGNOSTICS": ("1", "bool", None),
    "BAIZE_LSP_CMD": ("", "any", None), "BAIZE_HTTP_RPM": ("0", "int_range", (0, 100000)),
    "BAIZE_JOB_WORKERS": ("2", "int_range", (1, 64)), "BAIZE_SESSIONS_DIR": (f"{_P}/sessions", "path", None),
    "BAIZE_PLUGINS_ENABLED": ("1", "bool", None), "BAIZE_PLUGINS_DIR": ("", "any", None),
    "BAIZE_OBSERVABILITY": ("1", "bool", None), "BAIZE_METRICS_PORT": ("9090", "int_range", (0, 65535)),
    "BAIZE_MODEL_ROUTER": ("", "json_or_empty", None), "BAIZE_MODEL_PROFILES": ("", "json_or_empty", None), "BAIZE_RATE_LIMIT_RPM": ("60", "int_range", (0, 100000)),
    "BAIZE_RATE_LIMIT_TPM": ("60000", "int_range", (0, 100000000)), "BAIZE_SERVE_HOST": ("127.0.0.1", "any", None),
    "BAIZE_SERVE_PORT": ("8787", "int_range", (0, 65535)), "BAIZE_VECTOR_BACKEND": ("tfidf", "enum", ["tfidf", "embedding"]),
    "BAIZE_EMBEDDING_URL": ("", "any", None), "BAIZE_DASHBOARD_HOST": ("127.0.0.1", "any", None),
    "BAIZE_DASHBOARD_PORT": ("8788", "int_range", (0, 65535)), "BAIZE_TEAM_MEMORY_BACKEND": ("local", "enum", ["local", "shared", "sqlite"]),
    "BAIZE_VAULT_URL": ("", "any", None), "BAIZE_HOOKS_FILE": ("", "any", None),
    "BAIZE_MCP_ENABLED": ("0", "bool", None), "BAIZE_MCP_SERVERS": ("", "json_or_empty", None),
    "BAIZE_PLAN_MODE": ("0", "bool", None), "BAIZE_AUTONOMY": ("balanced", "enum", ["supervised", "balanced", "autonomous"]),
    "BAIZE_AUTONOMY_COST_CAP": ("200000", "int_range", (0, 100000000)), "BAIZE_PROMPT_CACHE": ("0", "bool", None),
    "BAIZE_AUTOMATIONS_FILE": (f"{_P}/automations.json", "path", None), "BAIZE_AUTOMATIONS_POLL_SECONDS": ("60", "int_range", (1, 3600)),
    "BAIZE_COMPONENTS": ("", "components", None), "BAIZE_MODE": ("", "mode", ["coding", "eval", "autonomous", "safe-review"]),
    "BAIZE_REFLECT_EVERY": ("6", "int_range", (0, 100)), "BAIZE_LOOP_DETECT_WINDOW": ("3", "int_range", (2, 20)),
    "BAIZE_CONTEXT_COMPRESS_CHARS": ("60000", "int_range", (1000, 10000000)), "BAIZE_MEMORY_COMPRESS_DAYS": ("30", "int_range", (1, 3650)),
    "BAIZE_LOG_LEVEL": ("INFO", "enum", ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]),
    "BAIZE_LOG_FORMAT": ("text", "enum", ["text", "json"]), "BAIZE_CHAOS_ENABLED": ("0", "bool", None),
    "BAIZE_CHAOS_FAILURE_RATE": ("0.0", "float_range", (0.0, 1.0)), "BAIZE_CHAOS_SEED": ("", "any", None),
    "BAIZE_RECON_WEB": ("0", "bool", None), "BAIZE_CLARIFY": ("0", "bool", None),
    "BAIZE_QUALITY_THRESHOLD": ("0.8", "float_range", (0.0, 1.0)), "BAIZE_AUTH_TOKEN": ("", "any", None),
    "BAIZE_ALLOW_NO_AUTH": ("0", "bool", None), "BAIZE_CORS_ORIGINS": ("", "any", None),
    "BAIZE_ENABLE_SYNTHESIS_API": ("0", "bool", None), "BAIZE_GIT_EXE": ("", "any", None),
    "BAIZE_SWARM_VERIFY_CMD": ("", "any", None), "BAIZE_SWARM_ARTIFACT": ("baize_swarm_candidate.py", "any", None),
    "BAIZE_SWARM_GIT_REF": ("HEAD", "any", None), "BAIZE_ALLOW_FETCH_URL": ("0", "bool", None),
    "BAIZE_AUTONOMY_LEVEL": ("2", "int_range", (1, 3)), "BAIZE_AUTO_HARVEST_SKILLS": ("1", "bool", None),
    "BAIZE_COVERAGE_DATA": (".coverage", "any", None), "BAIZE_FORCE_COLOR": ("0", "bool", None),
    "BAIZE_MANIFEST": ("baize.manifest.json", "any", None), "BAIZE_MAX_TOKENS": ("", "any", None),
    "BAIZE_MCP_SPEC": ("", "any", None), "BAIZE_MODEL_PROVIDER": ("", "any", None),
    "BAIZE_ORCHESTRATOR_WORKERS": ("4", "int_range", (1, 64)), "BAIZE_TOOL_RETRY_MAX": ("2", "int_range", (0, 10)),
    "BAIZE_YOLO_MODE": ("0", "bool", None), "BAIZE_TOOL_PROFILE": ("tiered", "enum", ["minimal", "tiered", "full"]),
    "BAIZE_APPROVAL_MODE": ("tiered", "enum", ["tiered", "auto", "strict"]), "BAIZE_SPILLOVER_BYTES": ("8192", "int_range", (512, 10485760)),
    "BAIZE_COMPACT_RATIO": ("0.75", "float_range", (0.1, 0.99)), "BAIZE_CONTEXT_BUDGET_TOKENS": ("64000", "int_range", (1024, 2000000)),
    "BAIZE_MEMORY_MAX_CHARS": ("2400", "int_range", (100, 100000)), "BAIZE_USER_PROFILE_MAX_CHARS": ("1400", "int_range", (100, 100000)),
    "BAIZE_CHANNEL_ALLOWLIST": ("", "any", None), "BAIZE_WORKTREE_PARALLEL": ("0", "bool", None),
    "BAIZE_MAX_SESSION_USD": ("0", "float_range", (0.0, 100000.0)), "BAIZE_MAX_SESSION_TOKENS": ("0", "int_range", (0, 100000000)),
    "BAIZE_BUDGET_WARN_RATIO": ("0.8", "float_range", (0.0, 1.0)), "BAIZE_HYBRID_INDEX_PATH": ("", "any", None),
    "BAIZE_CDP_BINARY": ("", "any", None), "BAIZE_CDP_TIMEOUT": ("15", "int_range", (1, 300)),
    "BAIZE_MULTIMODAL_MAX_BYTES": ("4194304", "int_range", (1024, 52428800)), "BAIZE_APPROVAL_BRIDGE": ("", "any", None),
    "BAIZE_APPROVAL_TIMEOUT": ("300", "int_range", (1, 86400)), "BAIZE_PROMPT_INJECTION_GUARD": ("1", "bool", None),
    "BAIZE_EGRESS_ALLOWLIST": ("", "any", None), "BAIZE_TENANT_TOKENS": ("", "any", None),
    "BAIZE_CB_FAILURE_THRESHOLD": ("3", "int_range", (1, 100)), "BAIZE_CB_COOLDOWN_S": ("30", "int_range", (1, 3600)),
    "BAIZE_SHUTDOWN_GRACE_S": ("10", "int_range", (1, 300)), "BAIZE_HYBRID_MAX_FILES": ("5000", "int_range", (10, 100000)),
    "BAIZE_AUTO_DIAGNOSE_ON_EDIT": ("1", "bool", None), "BAIZE_OTLP_ENDPOINT": ("", "any", None),
    "BAIZE_OTLP_HEADERS": ("", "any", None), "BAIZE_SANDBOX_NET": ("allow", "enum", ["allow", "none"]),
    "BAIZE_LSP_IDLE_TIMEOUT": ("300", "int_range", (5, 86400)), "BAIZE_LSP_AUTO_DIAGNOSE": ("0", "bool", None),
    "BAIZE_SPEC_MODE": ("0", "bool", None), "BAIZE_DOCKER_SESSION_POOL": ("1", "bool", None),
    "BAIZE_VISUAL_VERIFY_VIEWPORTS": ("desktop,mobile", "any", None), "BAIZE_BROWSER_IDLE_TIMEOUT": ("300", "int_range", (5, 86400)),
    "BAIZE_MOBILE_FALLBACK_WEB_URL": ("", "any", None), "BAIZE_COMPOSE_FILE": ("", "any", None),
    "BAIZE_COMPOSE_TIMEOUT": ("60", "int_range", (1, 600)), "BAIZE_WIN_SANDBOX_RESTRICTED_TOKEN": ("0", "bool", None),
    "BAIZE_REQUIRE_READ_BEFORE_EDIT": ("0", "bool", None), "BAIZE_PERMISSIONS_FILE": ("", "any", None),
    "BAIZE_LLM_RETRY_MAX": ("3", "int_range", (0, 10)), "BAIZE_LLM_RETRY_BASE_S": ("1.0", "float_range", (0.01, 60.0)),
    "BAIZE_STREAM_TOOL_OUTPUT": ("1", "bool", None),
}
_DEFAULTS = {k: v[0] for k, v in _SPEC.items()}
SCHEMA = {k: (v[1], v[2]) for k, v in _SPEC.items()}
_COMPONENT_TOKEN = re.compile(r"^[\w.]+:[\w]+$|^[\w]+$")
_ENV_LOCK, _ENV_CACHE = threading.Lock(), {}
SECRET_PATTERNS = [
    re.compile(r"(sk-[A-Za-z0-9_\-]{8,})"), re.compile(r"(gh[pousr]_[A-Za-z0-9]{16,})"),
    re.compile(r"((?i:bearer)\s+)([A-Za-z0-9._\-]{12,})"),
    re.compile(r"((?i:api[_-]?key|token|secret|password)[\"']?\s*[:=]\s*[\"']?)([^\s\"',}]{6,})"),
]

class ConfigError(Exception): pass

def _parse_env_file(path: Path) -> dict[str, str]:
    try: st = path.stat()
    except OSError: return {}
    with _ENV_LOCK:
        if (c := _ENV_CACHE.get(path)) and c[0] == st.st_mtime_ns and c[1] == st.st_size: return dict(c[2])
    data = {k.strip(): v.strip().strip('"').strip("'") for raw in path.read_text(encoding="utf-8").splitlines()
            if (l := raw.strip()) and not l.startswith("#") and "=" in l for k, _, v in [l.partition("=")]}
    with _ENV_LOCK: _ENV_CACHE[path] = (st.st_mtime_ns, st.st_size, dict(data))
    return data

def load_config(env_file: Path | None = None) -> dict[str, str]:
    cfg = dict(_DEFAULTS)
    cfg.update(_parse_env_file(env_file or ENV_FILE))
    for k in cfg:
        if k in os.environ: cfg[k] = os.environ[k]
    return cfg

def skill_library_paths(cfg: dict | None = None) -> list[Path]:
    return [Path(p.strip()) for p in (cfg or load_config()).get("SKILL_LIBRARY_PATHS", "").split(",") if p.strip()]

def validate(cfg: dict | None = None) -> dict:
    cfg = cfg if cfg is not None else load_config()
    errs = []
    for k, (kind, spec) in SCHEMA.items():
        val = cfg.get(k, _DEFAULTS.get(k, ""))
        try:
            if kind == "int_range" and not (spec[0] <= int(val) <= spec[1]): errs.append(f"{k}={val}")  # type: ignore[index]
            elif kind == "float_range" and not (spec[0] <= float(val) <= spec[1]): errs.append(f"{k}={val}")  # type: ignore[index]
            elif kind == "bool" and str(val).lower() not in ("0", "1", "true", "false"): errs.append(f"{k}={val}")
            elif kind == "enum" and val not in spec: errs.append(f"{k}={val}")  # type: ignore[operator]
            elif kind == "mode" and val and val not in spec: errs.append(f"{k}={val}")  # type: ignore[operator]
            elif kind == "json_or_empty" and str(val).strip(): json.loads(str(val))
            elif kind == "components" and any(not _COMPONENT_TOKEN.match(t.strip()) for t in str(val).split(",") if t.strip()): errs.append(f"{k}")
            elif kind == "path" and (not str(val).strip() or "\x00" in str(val)): errs.append(f"{k}")
        except (ValueError, json.JSONDecodeError) as e: errs.append(f"{k} ({e})")
    if errs: raise ConfigError("; ".join(errs))
    return cfg

def redact(text: str) -> str:
    if not text: return text
    for pat in SECRET_PATTERNS:
        text = pat.sub((lambda m: m.group(1) + "***REDACTED***") if pat.groups >= 2 else "***REDACTED***", text)
    return text

class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        p = {"ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"), "level": record.levelname, "logger": record.name, "msg": redact(record.getMessage())}
        for k in ("session_id", "role", "tool", "step", "event"):
            if (v := getattr(record, k, None)) is not None: p[k] = v
        if record.exc_info: p["exc"] = redact(self.formatException(record.exc_info))
        return json.dumps(p, ensure_ascii=False)

class TextFormatter(logging.Formatter):
    def __init__(self) -> None: super().__init__("%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S")
    def format(self, record: logging.LogRecord) -> str: return redact(super().format(record))

def setup_logging(cfg: dict | None = None, stream=None) -> logging.Logger:
    cfg = cfg or load_config()
    lg = logging.getLogger(LOGGER_NAME)
    lg.setLevel(getattr(logging, str(cfg.get("BAIZE_LOG_LEVEL", "INFO")).upper(), logging.INFO))
    lg.propagate = False
    for h in list(lg.handlers): lg.removeHandler(h)
    h = logging.StreamHandler(stream or sys.stderr)
    h.setFormatter(JsonFormatter() if str(cfg.get("BAIZE_LOG_FORMAT", "text")).lower() == "json" else TextFormatter())
    lg.addHandler(h)
    return lg

def get_logger(name: str = "") -> logging.Logger: return logging.getLogger(f"{LOGGER_NAME}.{name}" if name else LOGGER_NAME)
