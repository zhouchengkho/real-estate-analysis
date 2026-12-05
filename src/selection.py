def top_with_city_cap(items, size, max_per_city=None, cap_by="city"):
    """The best `size` items by rank_score, taking at most `max_per_city` from any one real city (or zip, with `cap_by="zip"`, where one city
    name covers the whole market), so one cheap town cannot fill the list."""
    taken, per_city = [], {}
    for item in sorted(items, key=lambda c: c["rank_score"], reverse=True):
        group = item.get(cap_by)
        if max_per_city and per_city.get(group, 0) >= max_per_city:
            continue
        per_city[group] = per_city.get(group, 0) + 1
        taken.append(item)
        if len(taken) == size:
            break
    return taken


def check_with_real_data(candidates, *, shortlist_size, min_checked, max_checked, get_facts, rescore, max_per_city=None, cap_by="city"):
    """Fetch real tax/HOA for as few listings as possible while guaranteeing none that could rank is skipped.

    `candidates` carry `best_case_score`: the ranking score (`rank_score` once checked) if the real tax rate came in as low as we would ever
    believe and there were no HOA. Checking in descending order of that bound means that once the next candidate's bound
    is below the Nth-best real score found so far, no unchecked listing can reach the top N, so we stop.

    Returns (checked, stop_reason): "bound" (proven), "cap" (budget hit first, so some skipped listing might have ranked),
    or "exhausted" (everything checked). With `max_per_city`, the Nth-best is taken from the capped list, which only lowers the bar, so the
    bound stays valid.
    """
    ordered = sorted(candidates, key=lambda c: c["best_case_score"], reverse=True)
    checked = []
    for candidate in ordered:
        if len(checked) >= max_checked:
            return checked, "cap"
        if len(checked) >= max(min_checked, shortlist_size):
            picked = top_with_city_cap(checked, shortlist_size, max_per_city, cap_by)
            nth_best = picked[-1]["rank_score"] if len(picked) == shortlist_size else float("-inf")
            if candidate["best_case_score"] < nth_best:
                return checked, "bound"
        checked.append(rescore(candidate, get_facts(candidate)))
    return checked, "exhausted"
