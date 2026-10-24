def check_with_real_data(candidates, *, shortlist_size, min_checked, max_checked, get_facts, rescore):
    """Fetch real tax/HOA for as few listings as possible while guaranteeing none that could rank is skipped.

    `candidates` carry `best_case_score`: the ranking score (`rank_score` once checked) if the real tax rate came in as low as we would ever
    believe and there were no HOA. Checking in descending order of that bound means that once the next candidate's bound
    is below the Nth-best real score found so far, no unchecked listing can reach the top N, so we stop.

    Returns (checked, stop_reason): "bound" (proven), "cap" (budget hit first, so some skipped listing might have ranked),
    or "exhausted" (everything checked).
    """
    ordered = sorted(candidates, key=lambda c: c["best_case_score"], reverse=True)
    checked = []
    for candidate in ordered:
        if len(checked) >= max_checked:
            return checked, "cap"
        if len(checked) >= max(min_checked, shortlist_size):
            nth_best = sorted((c["rank_score"] for c in checked), reverse=True)[shortlist_size - 1]
            if candidate["best_case_score"] < nth_best:
                return checked, "bound"
        checked.append(rescore(candidate, get_facts(candidate)))
    return checked, "exhausted"
