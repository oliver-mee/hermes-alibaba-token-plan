"""Alibaba Token Plan providers for Global and China.

Both regions expose measured chat catalogues through separate credentials and
OpenAI-compatible Chat Completions endpoints. Live ``/models`` responses are
entitlement-aware but may also contain image, video, unknown, or temporarily
advertised IDs, so discovery intersects them with each provider's tier catalogue.
Known callable-but-unlisted IDs are retained separately when exact-ID inference
has been measured.
"""

from __future__ import annotations

import hmac
import inspect
import os
from typing import Any

from providers import register_provider
from providers.base import ProviderProfile

# Cache identities are private to this loaded plugin and never persist keys.
_AUX_CACHE_KEY = os.urandom(32)

# Native and legacy shell installation use different discovery locations.
# Refuse an ambiguous duplicate instead of silently overriding another copy.
def _check_install_location():
    from pathlib import Path
    here = Path(__file__).resolve().parent
    if here.name == "alibaba-token-plan-provider":
        root = here.parent
    elif here.name == "alibaba-token-plan" and here.parent.name == "model-providers":
        root = here.parent.parent
    elif here.name == "alibaba-token-plan" and here.parent.name == "plugins":
        root = here.parent
    else:
        return  # source checkout or an explicitly named custom package
    locations = (root / "model-providers/alibaba-token-plan",
                 root / "alibaba-token-plan-provider", root / "alibaba-token-plan")
    if any(other != here and (other.exists() or other.is_symlink()) for other in locations):
        raise RuntimeError("Duplicate Token Plan chat installation; follow the documented shell/native migration before loading")


_check_install_location()

# `supports_prompt_cache_key` was added to ProviderProfile in a later Hermes than
# the versions some users run (the compat matrix tests v0.18.2 and v0.19.0,
# whose ProviderProfile.__init__ predates it). Passing the kwarg unconditionally
# makes the plugin fail to load on those builds, so only pass it when the host
# Hermes actually accepts it. The value is always True here; the decision is
# whether the parameter exists at all.
_SUPPORTS_PROMPT_CACHE_KEY_KWARG = "supports_prompt_cache_key" in inspect.signature(
    ProviderProfile.__init__).parameters
# Spread into each profile's constructor: exact params on new Hermes, nothing on old.
_PROMPT_CACHE_KEY_ARGS = (
    {"supports_prompt_cache_key": True} if _SUPPORTS_PROMPT_CACHE_KEY_KWARG else {})


# The catalogue ships as fallback_models.py, GENERATED from the Token Plan
# reference dataset (tools/generate.py in the knowledge-base project; public
# mirror: https://github.com/oliver-mee/alibaba-token-plan-wiki data/models.json).
# To update: regenerate upstream, then `cp build/hermes/fallback_models.py` over
# the sibling file. Never hand-edit the tuples. Tuple order is the canonical
# catalogue order used by the picker.
#
# The relative import is how Hermes' plugin loader executes this package; the
# path fallback keeps the module importable when a test or tool loads
# __init__.py directly as a lone file.
try:
    from .fallback_models import DEFAULT_AUX_MODEL, PERSONAL_MODELS, TEAM_MODELS, UNLISTED_MODELS
except ImportError:  # loaded without package context
    import importlib.util as _ilu
    from pathlib import Path as _Path

    _spec = _ilu.spec_from_file_location(
        "_token_plan_fallback_models", _Path(__file__).with_name("fallback_models.py"))
    _fm = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_fm)
    # UNLISTED_MODELS is newer than PERSONAL/TEAM; default to empty for any
    # fallback file that predates it so an old copy stays loadable.
    PERSONAL_MODELS, TEAM_MODELS = _fm.PERSONAL_MODELS, _fm.TEAM_MODELS
    UNLISTED_MODELS = getattr(_fm, "UNLISTED_MODELS", ())
    DEFAULT_AUX_MODEL = getattr(_fm, "DEFAULT_AUX_MODEL", "qwen3.8-flash")

# Auxiliary-task candidates in preference order, cheapest usable first. These
# are intersected with the caller's live entitlement, so a tier that cannot
# reach one falls through to the next. The vision list exists because an aux
# model is also used for image work: qwen3.6-flash, qwen3.6-plus and
# qwen3.7-plus are on the measured multimodal set, and qwen3.7-max is NOT,
# despite the family name.
_AUX_PREFERENCE = (DEFAULT_AUX_MODEL, "qwen3.6-flash", "deepseek-v4-flash-0731", "deepseek-v4-flash")
_VISION_AUX_PREFERENCE = (DEFAULT_AUX_MODEL, "qwen3.6-flash", "qwen3.6-plus", "qwen3.7-plus")

_PICKER_PARAMETERS = inspect.signature(ProviderProfile).parameters
_LEGACY_PICKER_GROUP = (
    "alibaba-token-plan",
    "Alibaba Token Plan",
    "Personal & Team tiers, Global & China",
)
# Current Hermes already groups its built-in Personal slugs under Qwen.
# Its picker only applies plugin metadata to new rows, so join that group
# when adding the Team rows. Older Hermes used a different constructor field.
_GROUP_KWARGS: dict[str, Any] = {}
if "picker_group" in _PICKER_PARAMETERS:
    _GROUP_KWARGS["picker_group"] = (
        "qwen",
        "Qwen",
        "Qwen Cloud / DashScope, Coding Plan, Token Plan & Qwen CLI OAuth",
    )
elif "group" in _PICKER_PARAMETERS:
    _GROUP_KWARGS["group"] = _LEGACY_PICKER_GROUP

# Always-thinking rows: enable_thinking:false returns 400 on the gateway
# (probed 2026-09-18 for glm-5.3 and 2026-12-19 for glm-5.4 on the plan
# gateway; MiniMax guard is older). kimi-k3.1-pro is documented always-on
# (vendor references conflict on the toggle and its 2026-12-19 Team probe
# seat was denied), so false is never sent to it either. Sending the toggle
# only when the user explicitly enables reasoning is safe.
_ALWAYS_THINKING_MODELS = {"minimax-m2.5", "glm-5.3", "glm-5.4", "kimi-k3.1-pro"}
_HYBRID_THINKING_MODELS = {model.lower() for model in TEAM_MODELS} - _ALWAYS_THINKING_MODELS


class QwenTokenPlanProfile(ProviderProfile):
    """Shared catalogue and request behaviour for both Token Plan regions."""

    def __post_init__(self):
        parent_setup = getattr(super(), "__post_init__", None)
        if parent_setup is not None:
            parent_setup()
        if "picker_catalog" in inspect.signature(ProviderProfile).parameters:
            self.picker_catalog = self._picker_catalog

    def _picker_catalog(self, _force_refresh: bool) -> list[str]:
        # The ordinary profile consumer unions curated rows into a live answer.
        # Hermes' picker hook is terminal for lists, including a successful empty one.
        from hermes_cli.auth import resolve_api_key_provider_credentials

        try:
            credentials = resolve_api_key_provider_credentials(self.name)
            key = credentials.get("api_key")
            if isinstance(key, str) and key.strip():
                live = self.fetch_models(api_key=key, base_url=credentials.get("base_url"))
                if live is not None:
                    return live
        except Exception:
            pass
        # Match the host's short cache lifetime for a provisional catalogue.
        from hermes_cli.models_catalog_static import CuratedFallbackModels
        return CuratedFallbackModels(self.fallback_models)

    def fetch_models(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 8.0,
    ) -> list[str] | None:
        """Return entitled chat models in canonical order.

        ``None`` preserves Hermes' normal fallback behaviour when the request
        fails. A successful response containing no recognised chat IDs returns
        an empty list instead of promoting unknown gateway entries.

        Evidence-backed UNLISTED_MODELS remain selectable when a successful
        discovery response omits them, in canonical per-tier order. The
        current snapshot has no unlisted chat IDs: deepseek-v4-pro-0813 is
        listed again. Future exceptions are still gated by the per-tier
        catalogue, so a team-only unlisted ID cannot appear on Personal.
        """
        live = super().fetch_models(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
        )
        if live is None:
            return None
        live_ids = {str(model).strip().lower() for model in live}
        catalog = self.fallback_models if self.fallback_models else TEAM_MODELS
        unlisted_ids = {str(model).strip().lower() for model in UNLISTED_MODELS}
        return [
            model for model in catalog
            if model.lower() in live_ids or model.lower() in unlisted_ids
        ]

    def _resolve_credentials(self) -> tuple[str | None, str | None]:
        """Resolve this profile through Hermes's active secret scope when available."""
        try:
            from agent.secret_scope import get_secret
        except ModuleNotFoundError as exc:
            if exc.name not in {"agent", "agent.secret_scope"}:
                raise
            # Hosts without scoped secrets use the environment. Never fall back
            # after a scoped lookup fails or an active scope lacks a key.
            get_secret = os.environ.get
        api_key = None
        base_url = None
        for name in self.env_vars:
            value = get_secret(name)
            if not value:
                continue
            if name.endswith("_BASE_URL") or name.endswith("_URL"):
                base_url = base_url or value
            else:
                api_key = api_key or value
        return api_key, base_url or self.base_url

    def resolve_aux_model(self, *, vision: bool = False) -> str:
        """Return a live cheap model id for auxiliary tasks, or "".

        ``default_aux_model`` is a constant in source, so it rots the moment
        the plan retires that id: every auxiliary call then spends a round
        trip 404ing. This catalogue does retire ids (``qwen3.8-max-preview``
        left ``/models`` on 2026-08-06), so the cheap tier is resolved from
        the caller's live entitlement instead.

        Per the base contract this must be cheap, must never raise, and
        returns "" so the caller falls through to ``default_aux_model``. The
        result is cached per credential and endpoint because profiles can share
        one process. Discovery is a ``GET /models``, which costs no tokens.
        """
        cache = getattr(self, "_aux_model_cache", None)
        if cache is None:
            cache = {}
            object.__setattr__(self, "_aux_model_cache", cache)
        resolved = ""
        cache_key = None
        try:
            api_key, base_url = self._resolve_credentials()
            if not api_key:
                return ""
            cache_key = (vision, base_url, hmac.digest(_AUX_CACHE_KEY, api_key.encode(), "sha256"))
            if cache_key in cache:
                return cache[cache_key]
            live = self.fetch_models(api_key=api_key, base_url=base_url, timeout=4.0)
            if live:
                entitled = {model.lower() for model in live}
                preference = _VISION_AUX_PREFERENCE if vision else _AUX_PREFERENCE
                resolved = next(
                    (model for model in preference if model.lower() in entitled),
                    "",
                )
        except Exception:
            # Never raise from a client-resolution path. An empty string is
            # the documented "no answer" value and keeps default_aux_model.
            if cache_key is None:
                return ""
        cache[cache_key] = resolved
        return resolved

    def build_api_kwargs_extras(
        self,
        *,
        reasoning_config: dict[str, Any] | None = None,
        model: str | None = None,
        **context: Any,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Translate explicit Hermes reasoning controls for measured models."""
        model_name = str(model or "").strip().lower()
        config = reasoning_config if isinstance(reasoning_config, dict) else {}
        body: dict[str, Any] = {}

        # qwen3.8-max (GA) accepts reasoning_effort low/medium/high/xhigh
        # (gateway acceptance enumerated 2026-08-05). Its retired preview id
        # carried the same contract while it lived.
        if model_name == "qwen3.8-max":
            effort = str(config.get("effort") or "").strip().lower()
            mapped_effort = {
                "minimal": "low",
                "low": "low",
                "medium": "medium",
                "high": "xhigh",
                "xhigh": "xhigh",
                "max": "xhigh",
            }.get(effort)
            if mapped_effort:
                body["reasoning_effort"] = mapped_effort

        if model_name in _ALWAYS_THINKING_MODELS:
            if config.get("enabled") is True:
                body["enable_thinking"] = True
            return body, {}

        if model_name in _HYBRID_THINKING_MODELS and isinstance(
            config.get("enabled"), bool
        ):
            body["enable_thinking"] = config["enabled"]

        return body, {}


alibaba_token_plan = QwenTokenPlanProfile(
    name="alibaba-token-plan",
    aliases=(
        "alibaba_token_plan",
        "aliyun-token-plan",
        "token-plan",
        "qwen-token-plan",
        "qwencloud-token-plan",
        "bailian-token-plan",
    ),
    display_name="Token Plan Personal",
    description="Alibaba Token Plan Personal (Global)",
    **_GROUP_KWARGS,
    signup_url="https://www.qwencloud.com/pricing/token-plan",
    env_vars=(
        # Credential resolution for a registered provider reads ONLY this tuple
        # (hermes_cli/auth.py::_resolve_api_key_provider_secret). It never falls
        # back to providers.<name>.api_key in config.yaml, so a key named only
        # there goes missing the moment a model is picked by provider id.
        #
        # One canonical name per region/tier across the four providers:
        # ALIBABA_TOKEN_PLAN_{PERSONAL,TEAM,CN_PERSONAL,CN_TEAM}_API_KEY.
        # The legacy tier-agnostic names stay accepted, first, so existing
        # installs resolve exactly the key they resolved before this scheme.
        "QWEN_TOKEN_PLAN_API_KEY",
        "BAILIAN_TOKEN_PLAN_API_KEY",
        "ALIBABA_TOKEN_PLAN_API_KEY",
        "ALIBABA_TOKEN_PLAN_PERSONAL_API_KEY",
        "ALIBABA_TOKEN_PLAN_BASE_URL",
    ),
    base_url="https://token-plan.maas.qwencloudapi.com/compatible-mode/v1",
    auth_type="api_key",
    # /models responds on every Token Plan endpoint, so let `hermes doctor`
    # probe it. Listing establishes reachability and credential discovery,
    # not current inference health or entitlement for every exact model ID.
    supports_health_check=True,
    supports_vision=True,
    # Alibaba's OpenAI-compatible endpoint accepts prompt_cache_key (verified
    # against token-plan.ap-southeast-1: HTTP 200, no unknown-field rejection).
    # Caching itself is implicit prefix matching and works without it, but the
    # key gives the backend a stable per-session routing hint at zero cost.
    # Only passed on Hermes builds that accept the kwarg (see module top).
    **_PROMPT_CACHE_KEY_ARGS,
    default_aux_model=DEFAULT_AUX_MODEL,
    fallback_models=PERSONAL_MODELS,
)

alibaba_token_plan_cn = QwenTokenPlanProfile(
    name="alibaba-token-plan-cn",
    aliases=("alibaba_token_plan_cn", "aliyun-token-plan-cn", "token-plan-cn"),
    display_name="Token Plan Personal (China)",
    description="Alibaba Token Plan Personal (China)",
    **_GROUP_KWARGS,
    signup_url="https://www.aliyun.com/benefit/scene/tokenplan",
    env_vars=(
        "ALIBABA_TOKEN_PLAN_CN_API_KEY",
        "ALIBABA_TOKEN_PLAN_CN_PERSONAL_API_KEY",
        "ALIBABA_TOKEN_PLAN_CN_BASE_URL",
    ),
    base_url="https://token-plan.maas.qianwenaiapi.com/compatible-mode/v1",
    auth_type="api_key",
    # /models responds on every Token Plan endpoint, so let `hermes doctor`
    # probe it. Listing establishes reachability and credential discovery,
    # not current inference health or entitlement for every exact model ID.
    supports_health_check=True,
    supports_vision=True,
    # Alibaba's OpenAI-compatible endpoint accepts prompt_cache_key (verified
    # against token-plan.ap-southeast-1: HTTP 200, no unknown-field rejection).
    # Caching itself is implicit prefix matching and works without it, but the
    # key gives the backend a stable per-session routing hint at zero cost.
    # Only passed on Hermes builds that accept the kwarg (see module top).
    **_PROMPT_CACHE_KEY_ARGS,
    default_aux_model=DEFAULT_AUX_MODEL,
    fallback_models=PERSONAL_MODELS,
)

# Team is a separate registered provider per region rather than a key swap on
# the Personal profile: the two tiers have different catalogues, the sk-sp-
# key prefix is identical so the tier cannot be detected at runtime, and one
# host may serve several Hermes profiles at once. Selecting the provider
# selects the account.
alibaba_token_plan_team = QwenTokenPlanProfile(
    name="alibaba-token-plan-team",
    aliases=(
        "alibaba_token_plan_team",
        "aliyun-token-plan-team",
        "token-plan-team",
        "qwen-token-plan-team",
    ),
    display_name="Token Plan Team",
    description="Alibaba Token Plan Team (Global)",
    **_GROUP_KWARGS,
    signup_url="https://www.qwencloud.com/pricing/token-plan",
    env_vars=(
        "ALIBABA_TOKEN_PLAN_TEAM_API_KEY",
        "ALIBABA_TOKEN_PLAN_BASE_URL",
    ),
    base_url="https://token-plan.maas.qwencloudapi.com/compatible-mode/v1",
    auth_type="api_key",
    # /models responds on every Token Plan endpoint, so let `hermes doctor`
    # probe it. Listing establishes reachability and credential discovery,
    # not current inference health or entitlement for every exact model ID.
    supports_health_check=True,
    supports_vision=True,
    # Alibaba's OpenAI-compatible endpoint accepts prompt_cache_key (verified
    # against token-plan.ap-southeast-1: HTTP 200, no unknown-field rejection).
    # Caching itself is implicit prefix matching and works without it, but the
    # key gives the backend a stable per-session routing hint at zero cost.
    # Only passed on Hermes builds that accept the kwarg (see module top).
    **_PROMPT_CACHE_KEY_ARGS,
    default_aux_model=DEFAULT_AUX_MODEL,
    fallback_models=TEAM_MODELS,
)

alibaba_token_plan_cn_team = QwenTokenPlanProfile(
    name="alibaba-token-plan-cn-team",
    aliases=(
        "alibaba_token_plan_cn_team",
        "aliyun-token-plan-cn-team",
        "token-plan-cn-team",
    ),
    display_name="Token Plan Team (China)",
    description="Alibaba Token Plan Team (China)",
    **_GROUP_KWARGS,
    signup_url="https://www.aliyun.com/benefit/scene/tokenplan",
    env_vars=(
        "ALIBABA_TOKEN_PLAN_CN_TEAM_API_KEY",
        "ALIBABA_TOKEN_PLAN_CN_BASE_URL",
    ),
    base_url="https://token-plan.maas.qianwenaiapi.com/compatible-mode/v1",
    auth_type="api_key",
    # /models responds on every Token Plan endpoint, so let `hermes doctor`
    # probe it. Listing establishes reachability and credential discovery,
    # not current inference health or entitlement for every exact model ID.
    supports_health_check=True,
    supports_vision=True,
    # Alibaba's OpenAI-compatible endpoint accepts prompt_cache_key (verified
    # against token-plan.ap-southeast-1: HTTP 200, no unknown-field rejection).
    # Caching itself is implicit prefix matching and works without it, but the
    # key gives the backend a stable per-session routing hint at zero cost.
    # Only passed on Hermes builds that accept the kwarg (see module top).
    **_PROMPT_CACHE_KEY_ARGS,
    default_aux_model=DEFAULT_AUX_MODEL,
    fallback_models=TEAM_MODELS,
)

register_provider(alibaba_token_plan)
register_provider(alibaba_token_plan_team)
register_provider(alibaba_token_plan_cn)
register_provider(alibaba_token_plan_cn_team)
