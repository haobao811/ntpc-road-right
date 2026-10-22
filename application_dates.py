"""Application date bounds supplied by the official NTPC service."""
from datetime import date, datetime, timedelta, timezone
from threading import Lock
from time import monotonic

import requests

BASE_URL = "https://service.ntpc.gov.tw/eservice/"
_cache = None
_cache_lock = Lock()


class ApplicationDatesError(RuntimeError):
    pass


def application_date_range() -> tuple[date, date]:
    """Fetch official bounds; cache for five minutes within the same Taipei day."""
    global _cache
    today = datetime.now(timezone(timedelta(hours=8))).date()
    with _cache_lock:
        if _cache and _cache[0] == today and monotonic() - _cache[1] < 300:
            return _cache[2]
        try:
            with requests.Session() as session:
                page = session.get(BASE_URL + "Ac125024.action", timeout=(5, 15))
                page.raise_for_status()
                response = session.post(
                    BASE_URL + "addAc125024.action",
                    headers={"Referer": BASE_URL + "Ac125024.action",
                             "X-Requested-With": "XMLHttpRequest",
                             "Accept": "application/json, text/plain, */*"},
                    timeout=(5, 15),
                )
                response.raise_for_status()
                data = response.json()["ac125024"]
                bounds = tuple(datetime.strptime(data[key], "%Y/%m/%d").date()
                               for key in ("wdRangeA", "wdRangeB"))
                if not today <= bounds[0] <= bounds[1]:
                    raise ValueError("Invalid official date range")
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            raise ApplicationDatesError("無法取得官方可申請日期區間，請稍後重試。") from exc
        _cache = (today, monotonic(), bounds)
        return bounds
