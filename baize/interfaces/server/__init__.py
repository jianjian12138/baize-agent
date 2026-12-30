"""Modular HTTP/SSE server subpackage."""
from __future__ import annotations

from .jobs import JobStore, SlidingWindowRateLimiter
from .operations import apply_and_evaluate_rbac, dispatch_webhook, evaluate_rbac, get_imported_tool_registry, import_runtime_tool, list_imported_tools, load_rbac_policy, trigger_ci_autofix
from .routes_get import dispatch_get, handle_export_session, handle_git_status_or_diff
from .routes_post import dispatch_post
from .security import TenantContext, code_exec_gate, emit_cors, has_real_key, is_authorized, req_path, resolve_tenant, safe_child_path, warn_about_auth_posture
from .streaming import handle_run_stream

__all__ = [
    "JobStore", "SlidingWindowRateLimiter", "dispatch_get", "dispatch_post",
    "handle_run_stream", "is_authorized", "emit_cors", "req_path",
]
