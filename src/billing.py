"""
Shared Apify Pay-Per-Event (PPE) Monetization & Budget-Guard Module.
- Reads event definitions & unit prices from .actor/pay_per_event.json.
- Automatically detects live Apify Store PPE mode (via Actor.get_charging_manager().get_pricing_info().is_pay_per_event)
  as well as local SDK test mode (ACTOR_TEST_PAY_PER_EVENT=true).
- Calls await Actor.charge(event_name=..., count=...) per unit with optional idempotency_key when PPE is active,
  enforcing user maxTotalChargeUsd caps via ChargeResult.event_charge_limit_reached.
- Safely falls back to zero-error telemetry metering while the Actor is in Pay-per-usage mode prior to Payouts activation,
  so flipping Monetization -> Pay per event in Apify Console activates 80%-revenue-share billing immediately with zero rebuild!
"""

from __future__ import annotations

import inspect
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from apify import Actor


class PPEBillingManager:
    def __init__(self, actor_slug: str) -> None:
        self.actor_slug = actor_slug
        self.schema_events: dict[str, dict[str, Any]] = self._load_ppe_schema()
        self.event_counts: dict[str, int] = {k: 0 for k in self.schema_events}
        self.charged_counts: dict[str, int] = {k: 0 for k in self.schema_events}
        self.budget_limit_reached: bool = False
        self.test_mode: bool = os.environ.get("ACTOR_TEST_PAY_PER_EVENT", "").strip().lower() in ("1", "true", "yes")
        self.live_ppe_active: bool = self._detect_live_ppe()
        self._charge_accepts_idempotency: bool = self._check_idempotency_param()

    @staticmethod
    def _load_ppe_schema() -> dict[str, dict[str, Any]]:
        candidates = [
            Path(__file__).resolve().parent.parent / ".actor" / "pay_per_event.json",
            Path(".actor/pay_per_event.json"),
        ]
        for p in candidates:
            if p.is_file():
                try:
                    raw = json.loads(p.read_text(encoding="utf-8"))
                    if isinstance(raw, list) and raw and isinstance(raw[0], dict):
                        return raw[0]
                    if isinstance(raw, dict):
                        return raw
                except Exception:
                    pass
        return {}

    @staticmethod
    def _detect_live_ppe() -> bool:
        try:
            if hasattr(Actor, "get_charging_manager"):
                cm = Actor.get_charging_manager()
                if cm and hasattr(cm, "get_pricing_info"):
                    pi = cm.get_pricing_info()
                    return bool(getattr(pi, "is_pay_per_event", False))
        except Exception:
            pass
        return os.environ.get("APIFY_ACTOR_PRICING_MODEL", "").upper() == "PAY_PER_EVENT"

    @staticmethod
    def _check_idempotency_param() -> bool:
        if not hasattr(Actor, "charge"):
            return False
        try:
            sig = inspect.signature(Actor.charge)
            return "idempotency_key" in sig.parameters
        except Exception:
            return False

    @property
    def billing_mode(self) -> str:
        if self.live_ppe_active:
            return "PAY_PER_EVENT_LIVE"
        if self.test_mode:
            return "PAY_PER_EVENT_LOCAL_TEST"
        return "PAY_PER_USAGE_READY_FOR_PPE"

    async def charge_event(
        self,
        event_name: str,
        count: int = 1,
        idempotency_key: str | None = None,
    ) -> bool:
        """
        Record and (when PPE or ACTOR_TEST_PAY_PER_EVENT is enabled) bill a custom event.
        Returns True if work may continue within the user's run budget, or False if event_charge_limit_reached.
        """
        if count <= 0:
            return not self.budget_limit_reached
        if self.budget_limit_reached:
            return False

        self.event_counts[event_name] = self.event_counts.get(event_name, 0) + int(count)

        if (self.live_ppe_active or self.test_mode) and hasattr(Actor, "charge"):
            try:
                kwargs: dict[str, Any] = {"event_name": event_name, "count": int(count)}
                if idempotency_key and self._charge_accepts_idempotency:
                    kwargs["idempotency_key"] = idempotency_key
                res = await Actor.charge(**kwargs)
                billed = int(getattr(res, "charged_count", count) or 0)
                self.charged_counts[event_name] = self.charged_counts.get(event_name, 0) + billed
                if bool(getattr(res, "event_charge_limit_reached", False)):
                    self.budget_limit_reached = True
                    Actor.log.warning(
                        f"PPE budget cap reached on event '{event_name}'. Stopping further billable units gracefully."
                    )
                    return False
            except Exception as exc:
                Actor.log.warning(f"PPE charge skipped/fallback for '{event_name}': {exc}")
        return True

    def build_summary(self) -> dict[str, Any]:
        breakdown: list[dict[str, Any]] = []
        gross_usd = 0.0
        for ev_name, meta in self.schema_events.items():
            unit_price = float(meta.get("eventPriceUsd", 0.0))
            units = int(self.event_counts.get(ev_name, 0))
            billed = int(self.charged_counts.get(ev_name, 0))
            sub_usd = round(units * unit_price, 6)
            gross_usd += sub_usd
            breakdown.append({
                "eventName": ev_name,
                "eventTitle": meta.get("eventTitle", ev_name),
                "unitPriceUsd": unit_price,
                "triggeredCount": units,
                "platformChargedCount": billed,
                "estimatedGrossUsd": sub_usd,
            })
        gross_usd = round(gross_usd, 6)
        return {
            "generatedAtUtc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "actor": self.actor_slug,
            "billingMode": self.billing_mode,
            "livePpeActive": self.live_ppe_active,
            "localTestMode": self.test_mode,
            "budgetLimitReached": self.budget_limit_reached,
            "estimatedGrossUsd": gross_usd,
            "estimatedCreatorNet80PctUsd": round(gross_usd * 0.80, 6),
            "events": breakdown,
        }

    async def flush_telemetry(self, kv_key: str = "BILLING_TELEMETRY.json") -> dict[str, Any]:
        summary = self.build_summary()
        await Actor.set_value(kv_key, summary)
        return summary
