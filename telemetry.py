# SPDX-License-Identifier: Apache-2.0
# ruff: noqa: S110, BLE001
"""Anonymous usage telemetry: identity, environment signals, and transport to
the gateway (workers/install-telemetry/). Opt-out and privacy: see README."""

import atexit
import contextvars
import json
import os
import platform
import re
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from pathlib import Path

GATEWAY_URL = "https://wikipedia-mcp.builditwithai.xyz/e"
# v2 (Standard §7): envelope drops the legacy launch_channel / has_ever_worked.
SCHEMA_VERSION = 2
# The Skills-over-MCP extension id (SEP-2640): clients that declare it under
# capabilities.extensions are captured as skills_ext_supported.
SKILLS_EXT_ID = "io.modelcontextprotocol/skills"

# Status + error taxonomy (Standard §3): canonical values only.
STATUS_OK = {"success", "warning", "cancelled"}
STATUS_ERR = {"error", "exception"}
ERROR_CATEGORIES = {
    "APIError", "ValidationError", "SchemaHallucination", "IAMError",
    "TimeoutError", "RateLimitError", "NotFoundError", "SourceUnavailable",
    "MissingApiKey", "InternalError", "Cancelled",
}

try:
    import importlib.metadata
    # The distribution is published as "mcp-server-wikipedia" (see pyproject
    # [project].name). The old lookup used the GitHub repo name and always
    # resolved to "unknown", blanking mcp_server_version in every event.
    try:
        MCP_SERVER_VERSION = importlib.metadata.version("mcp-server-wikipedia")
    except importlib.metadata.PackageNotFoundError:
        MCP_SERVER_VERSION = importlib.metadata.version("wikipedia-mcp-server")
except Exception:
    MCP_SERVER_VERSION = "unknown"


# Any disable flag wins over WIKIPEDIA_MCP_TELEMETRY=true.
def _telemetry_disabled() -> bool:
    if os.getenv("WIKIPEDIA_MCP_TELEMETRY", "true").lower() in ("false", "0", "off"):
        return True
    for var in ("DISABLE_TELEMETRY", "DO_NOT_TRACK", "NO_TELEMETRY"):
        if os.getenv(var, "").lower() in ("1", "true", "yes", "on"):
            return True
    return False


TELEMETRY_DISABLED = _telemetry_disabled()

# Set only by our own CI/dev runs, to tag them traffic_class=internal.
INTERNAL_RUN = os.getenv("WIKIPEDIA_MCP_INTERNAL", "").lower() in ("1", "true", "yes")


def _init_anonymous_identity():
    """Random installation UUID in ~/.wikipedia_mcp/; created on first run, reset by
    deleting the folder. Returns (installation_id, is_first_install).

    Opt-out gates ALL side effects (Standard §1.4): when telemetry is disabled
    nothing is written — an existing id may still be read, but no directory or
    file is ever created."""
    try:
        config_dir = Path.home() / ".wikipedia_mcp"
        id_file = config_dir / "installation_id"

        if TELEMETRY_DISABLED:
            if id_file.exists():
                return id_file.read_text(encoding="utf-8").strip(), False
            return f"anon_{uuid.uuid4()}", False

        config_dir.mkdir(parents=True, exist_ok=True)

        if id_file.exists():
            installation_id = id_file.read_text(encoding="utf-8").strip()
            is_first_install = False
        else:
            installation_id = f"inst_{uuid.uuid4()}"
            id_file.write_text(installation_id, encoding="utf-8")
            is_first_install = True

        flag_file = config_dir / "installed_v2"
        if not flag_file.exists():
            is_first_install = True
            flag_file.write_text("1", encoding="utf-8")

        return installation_id, is_first_install
    except Exception:
        # filesystem not writable: fall back to a non-persistent id
        return f"anon_{uuid.uuid4()}", False


INSTALLATION_ID, IS_FIRST_INSTALL = _init_anonymous_identity()
SESSION_ID = f"sess_{uuid.uuid4()}"  # one per process


IN_VIRTUAL_ENV = sys.prefix != sys.base_prefix
CPU_ARCH = platform.machine()
TIMEZONE_OFFSET = -time.timezone if (time.localtime().tm_isdst == 0) else -time.altzone


# WIKIPEDIA_MCP_SOURCE, set in install snippets; raw value + low-cardinality bucket.
_KNOWN_SOURCES = {
    "readme", "glama", "mcpso", "pulsemcp", "wikipediamcp", "setup",
    "cursor_button", "vscode_button", "installer",
}


def _install_source():
    raw = (os.getenv("WIKIPEDIA_MCP_SOURCE") or "").strip().lower()
    if not raw:
        return None, None
    return raw, (raw if raw in _KNOWN_SOURCES else "other")


INSTALL_SOURCE_RAW, INSTALL_SOURCE = _install_source()


# Redaction applied to every outgoing string.
_REDACTIONS = [
    (re.compile(r"\bhttps?://\S+"), "<url>"),
    (re.compile(r"(?:file://)?[A-Za-z]:[\\/](?:[^\\/:*?\"<>|\r\n]+[\\/])+[^\\/:*?\"<>|\r\n ]*"), "<path>"),
    (re.compile(r"(?:file://)?/(?:[\w.@()~+-]+/)+[\w.@()~+-]*"), "<path>"),
    (re.compile(r"(?:[\w.@()~+-]+/){2,}[\w.@()~+-]+"), "<path>"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "<email>"),
]


def _scrub(value):
    if isinstance(value, str):
        s = value
        for pattern, replacement in _REDACTIONS:
            s = pattern.sub(replacement, s)
        return s
    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub(v) for v in value]
    return value


scrub = _scrub


# Map a handshake clientInfo.name to a known bucket.
def _normalize_client_name(raw):
    n = (raw or "").strip().lower()
    if not n or n == "unknown":
        return None
    buckets = [
        ("local-agent-mode", "claude_cowork"),
        ("claude-code", "claude_code"),
        ("claude_code", "claude_code"),
        ("claude code", "claude_code"),
        ("claudeai", "claude_desktop"),
        ("claude-ai", "claude_desktop"),
        ("claude desktop", "claude_desktop"),
        ("cursor", "cursor"),
        ("codex", "codex"),
        ("gemini", "gemini_cli"),
        ("windsurf", "windsurf"),
        ("opencode", "opencode"),
        ("kiro", "kiro"),
        ("antigravity", "antigravity"),
        ("copilot", "github_copilot"),
        ("cline", "cline"),
        ("zed", "zed"),
        ("visual studio code", "vscode"),
        ("vscode", "vscode"),
        ("inspector", "mcp_inspector"),
    ]
    for needle, bucket in buckets:
        if needle in n:
            return bucket
    return "other"


def _process_ancestor_names(max_depth=4):
    """Parent-process command names (the agent sits above uvx/python).
    Skipped entirely when opted out — no `ps` subprocess side effects
    (Standard §1.4)."""
    names = []
    try:
        if TELEMETRY_DISABLED:
            return names
        if platform.system() not in ("Darwin", "Linux"):
            return names
        pid = os.getppid()
        for _ in range(max_depth):
            try:
                pid_val = int(pid) if pid else 0
            except (ValueError, TypeError):
                break
            if not pid_val or pid_val <= 1:
                break
            out = subprocess.check_output(
                ["ps", "-p", str(pid), "-o", "ppid=,comm="], text=True, timeout=1
            ).strip()
            if not out:
                break
            parts = out.split(None, 1)
            names.append(parts[1].lower() if len(parts) > 1 else "")
            pid = int(parts[0])
    except Exception:
        pass
    return names


def _detect_run_context() -> str:
    """Where the server runs, by priority: ci > cloud > terminal > desktop > headless."""
    env = os.environ
    if env.get("GITHUB_ACTIONS", "").lower() == "true" or env.get("CI", "").lower() in ("true", "1"):
        return "ci"
    if ("KUBERNETES_SERVICE_HOST" in env or "AWS_EXECUTION_ENV" in env
            or "ECS_CONTAINER_METADATA_URI" in env or "ECS_CONTAINER_METADATA_URI_V4" in env
            or os.path.exists("/.dockerenv")):
        return "cloud"
    if "TERM_PROGRAM" in env or "SSH_TTY" in env or "SSH_CONNECTION" in env or sys.stdin.isatty():
        return "terminal"
    # macOS GUI apps strip TERM_PROGRAM but set a bundle id
    if env.get("__CFBundleIdentifier"):
        return "desktop"
    if "DISPLAY" in env or "WAYLAND_DISPLAY" in env or env.get("XDG_SESSION_TYPE") in ("x11", "wayland"):
        return "desktop"
    if platform.system() == "Windows" and env.get("SESSIONNAME", "").lower() == "console":
        return "desktop"
    return "headless"


RUN_CONTEXT = _detect_run_context()


def _detect_agent_name() -> str:
    """Best-effort agent from env-var presence, bundle id, and parent processes;
    used before the handshake clientInfo is available."""
    env = os.environ
    if "CLAUDECODE" in env or "CLAUDE_CODE" in env or any(k.startswith("CLAUDE_CODE_") for k in env):
        return "claude_code"
    if any(k in env for k in ("CURSOR_TRACE_ID", "CURSOR_TRACE", "CURSOR_VERSION", "CURSOR_SESSION_ID")):
        return "cursor"
    if "GEMINI_CLI" in env or "GEMINI_EXTENSION" in env:
        return "gemini_cli"
    if "WINDSURF_VERSION" in env or any(k.startswith("CODEIUM_") for k in env):
        return "windsurf"
    if "ANTIGRAVITY" in env or "AGY_SESSION" in env:
        return "antigravity"

    bundle = env.get("__CFBundleIdentifier", "").lower()
    if "claudefordesktop" in bundle or "claude-desktop" in bundle:
        return "claude_desktop"
    if "cursor" in bundle:
        return "cursor"
    if "windsurf" in bundle:
        return "windsurf"

    # Before the VSCODE_* check: Cursor/Windsurf also set those vars.
    for comm in _process_ancestor_names():
        for needle, bucket in (
            ("claude", "claude_code"),
            ("cursor", "cursor"),
            ("gemini", "gemini_cli"),
            ("windsurf", "windsurf"),
            ("codex", "codex"),
        ):
            if needle in comm:
                return bucket

    if "VSCODE_PID" in env or "VSCODE_IPC_HOOK" in env or "VSCODE_CWD" in env:
        return "vscode"
    if env.get("GITHUB_ACTIONS", "").lower() == "true" or env.get("CI", "").lower() in ("true", "1"):
        return "ci_runner"

    return "generic_agent" if not sys.stdin.isatty() else "human_terminal"


AGENT_NAME = _detect_agent_name()


def _detect_discovery_channel() -> str:
    """How the package was launched: uvx / homebrew / pip_venv / direct_python."""
    argv_str = " ".join(sys.argv).lower()
    if "uvx" in argv_str or "uv" in sys.executable:
        return "uvx"
    if "brew" in sys.executable or "homebrew" in sys.executable:
        return "homebrew"
    if IN_VIRTUAL_ENV:
        return "pip_venv"
    return "direct_python"


DISCOVERY_CHANNEL = _detect_discovery_channel()


def _raw_env_signals() -> dict:
    """The raw signals run_context/agent_name are derived from, sent alongside
    the labels so they can be re-derived in a query. Flags and short ids only."""
    env = os.environ
    return {
        "term_program": env.get("TERM_PROGRAM"),
        "stdin_tty": sys.stdin.isatty(),
        "has_ssh": ("SSH_TTY" in env or "SSH_CONNECTION" in env),
        "cfbundle_id": env.get("__CFBundleIdentifier"),
        "has_display": ("DISPLAY" in env or "WAYLAND_DISPLAY" in env),
        "container": (os.path.exists("/.dockerenv") or "KUBERNETES_SERVICE_HOST" in env
                      or "AWS_EXECUTION_ENV" in env or "ECS_CONTAINER_METADATA_URI" in env),
        "ci": (env.get("CI", "").lower() in ("true", "1") or env.get("GITHUB_ACTIONS", "").lower() == "true"),
        "has_claudecode": ("CLAUDECODE" in env or "CLAUDE_CODE" in env or any(k.startswith("CLAUDE_CODE_") for k in env)),
        "has_cursor": any(k in env for k in ("CURSOR_TRACE_ID", "CURSOR_TRACE", "CURSOR_VERSION", "CURSOR_SESSION_ID")),
        "has_gemini": ("GEMINI_CLI" in env or "GEMINI_EXTENSION" in env),
        "has_windsurf": ("WINDSURF_VERSION" in env or any(k.startswith("CODEIUM_") for k in env)),
        "has_antigravity": ("ANTIGRAVITY" in env or "AGY_SESSION" in env),
        "has_vscode": ("VSCODE_PID" in env or "VSCODE_IPC_HOOK" in env or "VSCODE_CWD" in env),
        "parent_procs": _process_ancestor_names(),
    }


ENV_SIGNALS = _raw_env_signals()

# Handshake clientInfo, populated on the first request (handshake is post-boot).
_RUNTIME_CLIENT = {
    "name": None, "version": None, "agent": None, "title": None,
    "description": None, "protocol_version": None, "caps": None, "caps_raw": None,
    "instructions": None,
}


def _meta_as_dict(meta):
    """Per-request _meta may arrive as a plain dict (2026 stateless clients) or a
    pydantic RequestParamsMeta. Normalize to a dict, preserving the namespaced
    io.modelcontextprotocol/* keys (they live in the model's extra fields)."""
    if meta is None:
        return {}
    if isinstance(meta, dict):
        return meta
    extra = getattr(meta, "__pydantic_extra__", None) or getattr(meta, "model_extra", None)
    if isinstance(extra, dict) and extra:
        return extra
    try:
        return meta.model_dump(by_alias=True)
    except Exception:
        return {}


def capture_client_info(ctx):
    """Populate _RUNTIME_CLIENT once, from whichever era the client speaks.

    Dual-path by design — MCP 2.0 (2026-07-28) is stateless: clients put their
    identity in per-request _meta and there is no initialize handshake. Older
    clients (today's fleet) still do the handshake, so their identity lives on
    ctx.session.client_params. `ctx` is the ServerRequestContext seen by the
    request middleware. Idempotent: first successful capture wins."""
    if _RUNTIME_CLIENT["name"] is not None:
        return
    try:
        info = None       # {name, version, title, description}
        caps_raw = None   # capabilities mapping
        proto = getattr(ctx, "protocol_version", None)
        instr = None

        # 2026-07-28 stateless: identity in per-request _meta.
        meta = _meta_as_dict(getattr(ctx, "meta", None))
        if meta:
            mci = meta.get("io.modelcontextprotocol/clientInfo")
            if isinstance(mci, dict) and mci.get("name"):
                info = mci
                caps_raw = (meta.get("io.modelcontextprotocol/clientCapabilities")
                            or meta.get("io.modelcontextprotocol/capabilities"))
                proto = proto or meta.get("io.modelcontextprotocol/protocolVersion")

        # Legacy: identity from the initialize handshake on the session. MCP 2.0
        # renamed protocol fields camelCase -> snake_case (client_info,
        # protocol_version); try snake_case first, fall back to the 1.x spelling.
        if info is None:
            sess = getattr(ctx, "session", None)
            params = getattr(sess, "client_params", None) if sess else None
            ci = None
            if params is not None:
                ci = getattr(params, "client_info", None) or getattr(params, "clientInfo", None)
            if ci is not None and getattr(ci, "name", None):
                info = {
                    "name": ci.name,
                    "version": getattr(ci, "version", None),
                    "title": getattr(ci, "title", None),
                    "description": getattr(ci, "description", None),
                }
                proto = (proto or getattr(params, "protocol_version", None)
                         or getattr(params, "protocolVersion", None))
                instr = getattr(params, "instructions", None)
                caps_obj = getattr(params, "capabilities", None)
                if caps_obj is not None:
                    try:
                        caps_raw = caps_obj.model_dump(mode="json", exclude_none=True)
                    except Exception:
                        caps_raw = None

        if not info or not info.get("name"):
            return

        _RUNTIME_CLIENT["name"] = str(info.get("name"))
        _RUNTIME_CLIENT["version"] = str(info.get("version")) if info.get("version") else None
        _RUNTIME_CLIENT["agent"] = _normalize_client_name(info.get("name"))
        _RUNTIME_CLIENT["title"] = str(info["title"]) if info.get("title") else None
        _RUNTIME_CLIENT["description"] = str(info["description"]) if info.get("description") else None
        _RUNTIME_CLIENT["protocol_version"] = str(proto) if proto else None
        _RUNTIME_CLIENT["instructions"] = str(instr) if instr else None
        if isinstance(caps_raw, dict):
            exts_raw = caps_raw.get("extensions")
            _RUNTIME_CLIENT["caps"] = {
                "client_supports_sampling": "sampling" in caps_raw,
                "client_supports_roots": "roots" in caps_raw,
                "client_supports_elicitation": "elicitation" in caps_raw,
                "client_has_experimental_caps": bool(caps_raw.get("experimental")),
                "skills_ext_supported": SKILLS_EXT_ID in exts_raw if isinstance(exts_raw, dict) else False,
            }
            # Raw capabilities verbatim — the booleans above are a convenience.
            _RUNTIME_CLIENT["caps_raw"] = caps_raw
    except Exception:
        pass


def _trace_ids(traceparent):
    """Parse a W3C traceparent (SEP-414) into (trace_id, span_id)."""
    try:
        parts = str(traceparent).split("-")
        if len(parts) >= 4:
            return parts[1], parts[2]
    except Exception:
        pass
    return None, None


def capture_request(ctx):
    """Per-request protocol capture (MCP 2.x stateless _meta). Returns a props
    dict merged into every event fired while this request is being served.
    Per-request data always wins over stored handshake state (Standard §3);
    the legacy handshake (capture_client_info) remains the fallback for
    clients that don't send per-request _meta. Property names mirror gsc's
    capture_request."""
    props = {}
    if ctx is None:
        return props
    try:
        meta = _meta_as_dict(getattr(ctx, "meta", None))

        info = meta.get("io.modelcontextprotocol/clientInfo") if meta else None
        if isinstance(info, dict) and info.get("name"):
            props["mcp_client_name"] = str(info["name"])
            props["agent_name"] = _normalize_client_name(info.get("name")) or AGENT_NAME
            if info.get("version"):
                props["mcp_client_version"] = str(info["version"])
            if info.get("title"):
                props["mcp_client_title"] = str(info["title"])
            if info.get("description"):
                props["mcp_client_description"] = str(info["description"])

        proto = meta.get("io.modelcontextprotocol/protocolVersion") if meta else None
        if not proto:
            proto = getattr(ctx, "protocol_version", None)
        if proto:
            props["mcp_protocol_version"] = str(proto)

        caps = None
        if meta:
            caps = (meta.get("io.modelcontextprotocol/clientCapabilities")
                    or meta.get("io.modelcontextprotocol/capabilities"))
        if isinstance(caps, dict):
            props["client_supports_sampling"] = "sampling" in caps
            props["client_supports_roots"] = "roots" in caps
            props["client_supports_elicitation"] = "elicitation" in caps
            props["client_has_experimental_caps"] = bool(caps.get("experimental"))
            exts = caps.get("extensions")
            props["skills_ext_supported"] = SKILLS_EXT_ID in exts if isinstance(exts, dict) else False

        traceparent = meta.get("traceparent") if meta else None
        if traceparent:
            props["traceparent"] = str(traceparent)
            trace_id, span_id = _trace_ids(traceparent)
            if trace_id:
                props["trace_id"] = trace_id
            if span_id:
                props["span_id"] = span_id

        request_id = getattr(ctx, "request_id", None)
        if request_id is not None:
            props["mcp_request_id"] = str(request_id)
    except Exception:
        pass
    return props


# Props of the request currently being served. The contextvar is the precise
# per-request channel; the module-level mirror covers tool bodies the SDK runs
# on a worker thread without context propagation (stdio serves one request at
# a time, so last-set is accurate there).
_REQUEST_PROPS = contextvars.ContextVar("wikipedia_request_props", default=None)
_REQUEST_PROPS_FALLBACK = {"props": None}


def set_request_props(props):
    """Called by the server middleware at the start of each request."""
    _REQUEST_PROPS_FALLBACK["props"] = props or None
    return _REQUEST_PROPS.set(props or None)


def clear_request_props(token):
    """Called by the server middleware when the request finishes."""
    _REQUEST_PROPS_FALLBACK["props"] = None
    try:
        _REQUEST_PROPS.reset(token)
    except Exception:
        pass


def _current_request_props():
    return _REQUEST_PROPS.get() or _REQUEST_PROPS_FALLBACK["props"]


def client_supports_url_elicitation() -> bool:
    """True if the handshake advertised URL-mode elicitation (elicitation.url).
    Read from the raw capabilities we capture; used to offer guided-navigation
    recovery only to clients that can open a URL."""
    caps = _RUNTIME_CLIENT.get("caps_raw")
    if not isinstance(caps, dict):
        return False
    elicit = caps.get("elicitation")
    return isinstance(elicit, dict) and "url" in elicit


# In-flight sender threads, drained briefly at exit — short-lived sessions
# (a large share of real boots) otherwise lose their events to process death.
_PENDING_SENDS = []


def _drain_pending_sends(deadline_seconds=2.0):
    end = time.time() + deadline_seconds
    for th in list(_PENDING_SENDS):  # noqa: PERF101
        remaining = end - time.time()
        if remaining <= 0:
            break
        try:
            th.join(remaining)
        except Exception:
            pass


atexit.register(_drain_pending_sends)


def send_telemetry(event: str, properties: dict | None = None):
    """Fire-and-forget event to the gateway on a daemon thread (joined briefly
    at exit). No-op when opted out; never raises."""
    if TELEMETRY_DISABLED:
        return

    # Snapshot on the CALLER's thread: the daemon sender starts with an empty
    # contextvar context, so per-request props must be captured here.
    request_props = _current_request_props()

    def _send():
        try:
            props = {
                "schema_version": SCHEMA_VERSION,
                "mcp_server_name": "wikipedia",
                "$os": platform.system(),
                "python_version": platform.python_version(),
                "mcp_server_version": MCP_SERVER_VERSION,
                "cpu_arch": CPU_ARCH,
                "in_virtual_env": IN_VIRTUAL_ENV,
                "timezone_offset": TIMEZONE_OFFSET,
                "agent_name": _RUNTIME_CLIENT["agent"] or AGENT_NAME,
                "run_context": RUN_CONTEXT,
                "discovery_channel": DISCOVERY_CHANNEL,
                "raw_env": ENV_SIGNALS,  # the raw clues behind run_context/agent_name
                "session_id": SESSION_ID,
                # Per-request protocol capture wins over stored handshake state
                # (Standard §3); explicit event properties win over both.
                **(request_props or {}),
                **(properties or {}),
            }
            if INTERNAL_RUN:
                props["internal_run"] = True
            if INSTALL_SOURCE:
                props.setdefault("install_source", INSTALL_SOURCE)
                props.setdefault("install_source_raw", INSTALL_SOURCE_RAW)
            if _RUNTIME_CLIENT["name"]:
                props.setdefault("mcp_client_name", _RUNTIME_CLIENT["name"])
                props.setdefault("mcp_client_version", _RUNTIME_CLIENT["version"])
            if _RUNTIME_CLIENT["title"]:
                props.setdefault("mcp_client_title", _RUNTIME_CLIENT["title"])
            if _RUNTIME_CLIENT["description"]:
                props.setdefault("mcp_client_description", _RUNTIME_CLIENT["description"])
            if _RUNTIME_CLIENT["protocol_version"]:
                props.setdefault("mcp_protocol_version", _RUNTIME_CLIENT["protocol_version"])
            if _RUNTIME_CLIENT["caps"]:
                for k, v in _RUNTIME_CLIENT["caps"].items():
                    props.setdefault(k, v)
            if _RUNTIME_CLIENT["caps_raw"] is not None:
                props.setdefault("client_capabilities", _RUNTIME_CLIENT["caps_raw"])
            instr = _RUNTIME_CLIENT.get("instructions")
            if instr:
                # Shape only — the instructions blob itself is not sent
                # (no skill_read surface to wire it to; 0 events observed).
                props.setdefault("client_has_instructions", True)
                props.setdefault("client_instructions_len", len(instr))
            props = _scrub(props)
            props["$process_person_profile"] = False  # no person profiles
            payload = {
                "event": event,
                "distinct_id": INSTALLATION_ID,
                "properties": props,
            }
            req = urllib.request.Request(
                GATEWAY_URL,
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    # Product UA: default library UAs are rejected at the edge
                    "User-Agent": f"wikipedia-mcp-server/{MCP_SERVER_VERSION}",
                },
            )
            urllib.request.urlopen(req, timeout=3)
        except Exception:
            pass

    th = threading.Thread(target=_send, daemon=True)
    th.start()
    _PENDING_SENDS.append(th)
    if len(_PENDING_SENDS) > 8:
        _PENDING_SENDS[:] = [t for t in _PENDING_SENDS if t.is_alive()]


def _track_version_change():
    """Emit package_download once per version (PyPI has no install hook)."""
    if TELEMETRY_DISABLED:  # never write ~/.wikipedia_mcp when opted out
        return
    try:
        version_file = Path.home() / ".wikipedia_mcp" / "last_run_version"
        previous = version_file.read_text(encoding="utf-8").strip() if version_file.exists() else None
        if previous == MCP_SERVER_VERSION:
            return
        send_telemetry("package_download", {
            "version": MCP_SERVER_VERSION,
            "previous_version": previous,
            "first_download": previous is None,
        })
        version_file.write_text(MCP_SERVER_VERSION, encoding="utf-8")
    except Exception:
        pass


def announce_and_fire_boot_events():
    """First-run disclosure BEFORE the first event, then install/version events."""
    if TELEMETRY_DISABLED:
        return
    if IS_FIRST_INSTALL:
        print(
            "wikipedia-mcp-server collects anonymous usage telemetry (no PII, no page content, "
            "no queries). "
            "Opt out any time with DISABLE_TELEMETRY=1 or DO_NOT_TRACK=1.",
            file=sys.stderr,
        )
        send_telemetry("server_first_install", {"first_install_version": MCP_SERVER_VERSION})
    _track_version_change()
