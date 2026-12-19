import json
import sys
import urllib.request

CATALOG_URL = "https://inference-api.nousresearch.com/v1/models"


def main() -> int:
    try:
        with urllib.request.urlopen(CATALOG_URL, timeout=30) as response:
            data = json.load(response).get("data", [])
    except Exception as exc:
        print(f"catalog error: {exc}", file=sys.stderr)
        return 1

    free = []
    for item in data:
        model_id = item.get("id", "")
        pricing = item.get("pricing") or {}
        try:
            prompt_price = float(pricing.get("prompt") or 0)
            completion_price = float(pricing.get("completion") or 0)
        except (TypeError, ValueError):
            prompt_price = 0.0
            completion_price = 0.0
        if model_id.endswith(":free") or (prompt_price == 0 and completion_price == 0):
            free.append(model_id)

    free = sorted(set(free))
    preferred = [m for m in free if m == "upstage/solar-mini-4-5:free"]
    if preferred:
        print(preferred[0])
        return 0
    if free:
        print(free[0])
        return 0
    print("no_free_model", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
