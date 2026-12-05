from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from wattmeter.config import WattMeterConfig
from wattmeter.database import EnergySummary


@dataclass(frozen=True)
class BillBreakdown:
    summary: EnergySummary
    rate_per_kwh: float
    currency_code: str
    currency_symbol: str
    billed_wall_cost: float
    battery_discharge_equivalent_cost: float
    adapter_loss_cost: float
    projected_monthly_cost: float | None
    projected_monthly_kwh: float | None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["summary"] = self.summary.to_dict()
        return data


class BillingCalculator:
    def __init__(self, config: WattMeterConfig) -> None:
        self.config = config

    def cost_for_wh(self, wh: float) -> float:
        return (wh / 1000.0) * self.config.rate_per_kwh

    def cost_for_kwh(self, kwh: float) -> float:
        return kwh * self.config.rate_per_kwh

    def hourly_cost(self, watts: float) -> float:
        return (watts / 1000.0) * self.config.rate_per_kwh

    def calculate(self, summary: EnergySummary, active_day_count: int = 0) -> BillBreakdown:
        billed_wall_cost = self.cost_for_kwh(summary.wall_ac_kwh)
        battery_wall_equiv_wh = summary.battery_discharge_wh / self.config.charger_efficiency
        battery_discharge_equiv_cost = self.cost_for_wh(battery_wall_equiv_wh)
        adapter_loss_cost = self.cost_for_wh(summary.adapter_loss_wh)

        projected_monthly_kwh: float | None = None
        projected_monthly_cost: float | None = None

        if active_day_count > 0 and summary.wall_ac_wh > 0:
            daily_avg_kwh = summary.wall_ac_kwh / float(active_day_count)
            projected_monthly_kwh = daily_avg_kwh * 30.0
            projected_monthly_cost = self.cost_for_kwh(projected_monthly_kwh)
        elif summary.tracked_seconds >= 300 and summary.wall_ac_wh > 0:
            avg_watts = summary.wall_ac_wh / (summary.tracked_seconds / 3600.0)
            projected_monthly_kwh = (avg_watts * 8.0 * 30.0) / 1000.0
            projected_monthly_cost = self.cost_for_kwh(projected_monthly_kwh)

        return BillBreakdown(
            summary=summary,
            rate_per_kwh=self.config.rate_per_kwh,
            currency_code=self.config.currency_code,
            currency_symbol=self.config.currency_symbol,
            billed_wall_cost=billed_wall_cost,
            battery_discharge_equivalent_cost=battery_discharge_equiv_cost,
            adapter_loss_cost=adapter_loss_cost,
            projected_monthly_cost=projected_monthly_cost,
            projected_monthly_kwh=projected_monthly_kwh,
        )

    def format_currency(self, amount: float) -> str:
        if 0 < amount < 0.01:
            return f"{self.config.currency_symbol}{amount:.4f}"
        return f"{self.config.currency_symbol}{amount:.2f}"
