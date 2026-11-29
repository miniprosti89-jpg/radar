"""HTTP-слой с повторами, паузой и счётчиком запросов (для журнала «стоимость запуска»)."""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from .. import config


class SourceUnavailable(RuntimeError):
    """Источник недоступен: фиксируется как gap_type='unavailable', а не молча игнорируется."""


def http_get_json(url, params=None, stats=None, retries=None, timeout=None):
    if params:
        url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params, safe="[]:,()+ ")
    retries = retries or config.HTTP_RETRIES
    last = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": config.USER_AGENT, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout or config.HTTP_TIMEOUT) as r:
                if stats is not None:
                    stats["api_calls"] = stats.get("api_calls", 0) + 1
                data = json.loads(r.read().decode("utf-8"))
            time.sleep(config.HTTP_PAUSE_S)
            return data
        except urllib.error.HTTPError as e:
            if e.code == 404:                      # openFDA возвращает 404 при пустой выборке
                if stats is not None:
                    stats["api_calls"] = stats.get("api_calls", 0) + 1
                return {"results": [], "meta": {"results": {"total": 0}}, "studies": []}
            last = e
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            last = e
        time.sleep(1.5 * attempt)
    raise SourceUnavailable(f"{url}: {last}")
