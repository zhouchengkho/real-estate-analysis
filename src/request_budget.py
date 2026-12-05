import datetime
import json
from pathlib import Path


class BudgetExceeded(Exception):
    pass


class RequestBudget:
    """Tracks API calls made this calendar month in a local file and refuses once a limit is hit.

    This exists because RealtyAPI.io (like RentCast) bills per-request overage with no
    vendor-side hard cap, so the cap has to be enforced on our side.
    """

    def __init__(self, path, monthly_limit):
        self.path = Path(path)
        self._state = self._load()
        # The vendor-reported limit (saved by reconcile) outlives the process: without it every run restarts at the configured default.
        self.monthly_limit = self._state.get("limit") or monthly_limit

    @staticmethod
    def _current_period():
        today = datetime.date.today()
        return f"{today.year}-{today.month:02d}"

    def _load(self):
        period = self._current_period()
        if self.path.exists():
            data = json.loads(self.path.read_text())
            if data.get("period") == period:
                return data
            return {"period": period, "count": 0, **({"limit": data["limit"]} if data.get("limit") else {})}
        return {"period": period, "count": 0}

    def _save(self):
        self.path.write_text(json.dumps(self._state))

    def remaining(self):
        return max(self.monthly_limit - self._state["count"], 0)

    def consume(self, n=1):
        if self._state["count"] + n > self.monthly_limit:
            raise BudgetExceeded(
                f"Refusing to make {n} request(s): already used {self._state['count']}/"
                f"{self.monthly_limit} this month ({self._state['period']})."
            )
        self._state["count"] += n
        self._save()

    def reconcile(self, credit_info):
        """Trust the vendor's own x-credits-remaining/x-credits-limit over our local count,
        in case other tools/processes have used the same API key."""
        if not credit_info:
            return
        self.monthly_limit = self._state["limit"] = credit_info["limit"]
        self._state["count"] = credit_info["limit"] - credit_info["remaining"]
        self._save()
