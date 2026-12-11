"""Colonisation logic: claimable systems + construction scoreboard.

Frontier colonisation rules change; this module encodes the stable,
checkable core: unpopulated, no permit lock, not already settled, main star
scoopable preferred. Everything is returned with provenance so the LLM can
show *why* each candidate qualifies and what to double-check in-game.

The scoreboard reads ColonisationConstructionDepot events (whole-depot
manifest, all haulers) plus ColonisationContribution events (yours only):
the gap between depot ProvidedAmount and your contributions is fellow
haulers in open play.

Construction Points (CP) System (per Elite Dangerous wiki):
- CP is a discrete currency earned as REWARDS when completing facilities
- CP is SPENT to start new facility constructions
- Initial colony (Planetary Port) gives 10 CP reward
- Tier 1 orbitals (Outposts): cost 1 CP, reward 0-6 CP
- Tier 2 orbitals (Coriolis, Asteroid Base): cost 3 CP (1st), reward 1 CP
- Tier 3 orbitals (Ocellus, Orbis, Dodec): cost 6 CP (1st), reward 5-8 CP
- Costs escalate for additional stations of same/higher tier
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


# Facility definitions with CP costs and rewards (from Elite Dangerous wiki)
# Tier, Name, Class, CP Cost (first), CP Cost (additional), CP Reward, Economy, Pad Size
ORBITAL_FACILITIES: list[dict[str, Any]] = [
    # Tier 1 - Medium pad outposts
    {"tier": 1, "name": "Commercial Outpost", "class": "Outpost", "economy": "Colony",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 0, "pad": "Medium"},
    {"tier": 1, "name": "Industrial Outpost", "class": "Outpost", "economy": "Industrial",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 1, "pad": "Medium"},
    {"tier": 1, "name": "Criminal Outpost", "class": "Outpost", "economy": "Colony",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 0, "pad": "Medium"},
    {"tier": 1, "name": "Civilian Outpost", "class": "Outpost", "economy": "Colony",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 0, "pad": "Medium"},
    {"tier": 1, "name": "Scientific Outpost", "class": "Outpost", "economy": "Hightech",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 1, "pad": "Medium"},
    {"tier": 1, "name": "Military Outpost", "class": "Outpost", "economy": "Military",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 1, "pad": "Medium"},
    {"tier": 1, "name": "Satellite", "class": "Installation", "economy": "Orbital",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 1, "pad": "Medium"},
    {"tier": 1, "name": "Communication Station", "class": "Installation", "economy": "Orbital",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 1, "pad": "Medium"},
    {"tier": 1, "name": "Space Farm", "class": "Installation", "economy": "Agriculture",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 0, "pad": "Medium"},

    # Tier 2 - Large pad starports
    {"tier": 2, "name": "Coriolis Starport", "class": "Coriolis", "economy": "Colony",
     "cp_cost_first": 3, "cp_cost_additional": 2, "cp_reward": 1, "pad": "Large"},
    {"tier": 2, "name": "Asteroid Base", "class": "Asteroid Base", "economy": "Extraction",
     "cp_cost_first": 3, "cp_cost_additional": 2, "cp_reward": 1, "pad": "Large"},

    # Tier 3 - Large pad major starports
    {"tier": 3, "name": "Ocellus Starport", "class": "Ocellus", "economy": "Colony",
     "cp_cost_first": 6, "cp_cost_additional": 6, "cp_reward": 5, "pad": "Large"},
    {"tier": 3, "name": "Orbis Starport", "class": "Orbis", "economy": "Colony",
     "cp_cost_first": 6, "cp_cost_additional": 6, "cp_reward": 5, "pad": "Large"},
    {"tier": 3, "name": "Dodec Starport", "class": "Dodec", "economy": "Colony",
     "cp_cost_first": 6, "cp_cost_additional": 6, "cp_reward": 8, "pad": "Large"},
]

PLANETARY_FACILITIES: list[dict[str, Any]] = [
    # Tier 1 - Settlements
    {"tier": 1, "name": "Small Agricultural Settlement", "class": "Settlement", "economy": "Agriculture",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 0, "pad": "Medium"},
    {"tier": 1, "name": "Medium Agricultural Settlement", "class": "Settlement", "economy": "Agriculture",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 0, "pad": "Medium"},
    {"tier": 1, "name": "Large Agricultural Settlement", "class": "Settlement", "economy": "Agriculture",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 0, "pad": "Medium"},
    {"tier": 1, "name": "Small Industrial Settlement", "class": "Settlement", "economy": "Industrial",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 0, "pad": "Medium"},
    {"tier": 1, "name": "Medium Industrial Settlement", "class": "Settlement", "economy": "Industrial",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 0, "pad": "Medium"},
    {"tier": 1, "name": "Large Industrial Settlement", "class": "Settlement", "economy": "Industrial",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 0, "pad": "Medium"},
    {"tier": 1, "name": "Small High Tech Settlement", "class": "Settlement", "economy": "Hightech",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 0, "pad": "Medium"},
    {"tier": 1, "name": "Medium High Tech Settlement", "class": "Settlement", "economy": "Hightech",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 0, "pad": "Medium"},
    {"tier": 1, "name": "Large High Tech Settlement", "class": "Settlement", "economy": "Hightech",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 0, "pad": "Medium"},

    # Tier 2 - Planetary outposts (Large pad)
    {"tier": 2, "name": "Civilian Planetary Outpost", "class": "Outpost", "economy": "Colony",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 2, "pad": "Large"},
    {"tier": 2, "name": "Industrial Planetary Outpost", "class": "Outpost", "economy": "Industrial",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 1, "pad": "Large"},
    {"tier": 2, "name": "Scientific Planetary Outpost", "class": "Outpost", "economy": "Hightech",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 1, "pad": "Large"},

    # Tier 3 - Planetary Port (Large pad)
    {"tier": 3, "name": "Planetary Port", "class": "Surface Port", "economy": "Colony",
     "cp_cost_first": 6, "cp_cost_additional": 6, "cp_reward": 10, "pad": "Large"},
]


def get_facility_by_name(name: str, facilities: list[dict[str, Any]] = None) -> dict[str, Any] | None:
    """Find facility by name or class (case-insensitive)."""
    if facilities is None:
        facilities = ORBITAL_FACILITIES + PLANETARY_FACILITIES
    name_lower = name.lower().strip()
    for f in facilities:
        if (f["name"].lower() == name_lower or
            f["class"].lower() == name_lower):
            return f
    return None


def get_facilities_by_tier(tier: int, orbital: bool = True) -> list[dict[str, Any]]:
    """Get all facilities of a specific tier."""
    facilities = ORBITAL_FACILITIES if orbital else PLANETARY_FACILITIES
    return [f for f in facilities if f["tier"] == tier]


def calculate_cp_cost(facility: dict[str, Any], existing_count: int) -> int:
    """Calculate CP cost for building a facility given existing count of same/higher tier."""
    if existing_count == 0:
        return facility["cp_cost_first"]
    # Additional stations of same tier cost more
    # Wiki: "Combined counter with Tier 2/3 stations"
    return facility["cp_cost_first"] + facility["cp_cost_additional"] * existing_count


def get_orbital_tier_by_cp(cp: int) -> dict[str, Any] | None:
    """Find the highest orbital station tier affordable with given CP."""
    # This is now deprecated - CP is a currency, not a progress bar
    # Kept for backward compatibility
    for facility in reversed(ORBITAL_FACILITIES):
        if cp >= facility["cp_cost_first"]:
            return facility
    return None


def get_next_orbital_tier(current_cp: int, built_facilities: list[str] = None) -> list[dict[str, Any]]:
    """Get affordable orbital facilities given current CP and already built facilities."""
    if built_facilities is None:
        built_facilities = []

    affordable = []
    for facility in ORBITAL_FACILITIES:
        # Count existing facilities of same or higher tier
        existing_same_or_higher = sum(
            1 for b in built_facilities
            if get_facility_by_name(b, ORBITAL_FACILITIES) and
            get_facility_by_name(b, ORBITAL_FACILITIES)["tier"] >= facility["tier"]
        )
        cost = calculate_cp_cost(facility, existing_same_or_higher)
        if current_cp >= cost:
            affordable.append({**facility, "cp_cost": cost, "can_afford": True})
        else:
            affordable.append({**facility, "cp_cost": cost, "can_afford": False})

    return affordable


def summarise_orbital_depot(depot: dict[str, Any]) -> dict[str, Any]:
    """Scoreboard for an OrbitalStationConstructionDepot journal event (pure).

    Returns per-commodity required/provided/remaining/pct plus totals.
    NOTE: CP is NOT earned per tonne. CP is earned as rewards when facilities complete.
    This function tracks commodity delivery progress for the CURRENT construction site.
    """
    rows: list[dict[str, Any]] = []
    total_req = total_prov = 0
    for r in depot.get("ResourcesRequired", []) or []:
        req = int(r.get("RequiredAmount", 0) or 0)
        prov = int(r.get("ProvidedAmount", 0) or 0)
        total_req += req
        total_prov += prov
        rows.append({
            "commodity": r.get("Name_Localised") or r.get("Name"),
            "required": req, "provided": prov,
            "remaining": max(0, req - prov),
            "pct": round(100.0 * prov / req, 1) if req else 100.0,
            "pay_per_t": r.get("Payment"),
            "complete": prov >= req,
        })
    rows.sort(key=lambda t: (t["pct"], -t["remaining"]))
    return {
        "timestamp": depot.get("timestamp"),
        "progress": depot.get("ConstructionProgress", 0.0),
        "complete": bool(depot.get("ConstructionComplete", False)),
        "failed": bool(depot.get("ConstructionFailed", False)),
        "total_required": total_req, "total_provided": total_prov,
        "total_remaining": total_req - total_prov,
        "overall_pct": round(100.0 * total_prov / total_req, 2) if total_req else 0.0,
        "lines_complete": sum(1 for t in rows if t["complete"]),
        "lines_total": len(rows),
        "resources": rows,
    }


def summarise_orbital_progress(depot_events: list[dict[str, Any]],
                               contrib_events: list[dict[str, Any]],
                               claim_events: list[dict[str, Any]],
                               built_facilities: list[str] = None,
                               cp_balance: int = 0,
                               now_iso: str | None = None) -> dict[str, Any]:
    """Full orbital station construction picture.

    CP Balance tracking:
    - Start with CP from completed facilities (e.g., Planetary Port = 10 CP)
    - Spend CP to start new constructions
    - Earn CP rewards when facilities complete
    """
    if not depot_events:
        return {"found": False,
                "hint": "No OrbitalStationConstructionDepot events. Dock at the orbital construction site to log one."}

    latest_depot = depot_events[-1]
    board = summarise_orbital_depot(latest_depot)

    claim = next((e for e in claim_events
                  if e.get("event") == "ColonisationSystemClaim"), None)
    beacon = next((e for e in claim_events
                   if e.get("event") == "ColonisationBeaconDeployed"), None)

    mine = 0
    for ev in contrib_events:
        for c in ev.get("Contributions", []) or []:
            mine += int(c.get("Amount", 0) or 0)

    now = _parse_ts(now_iso) or datetime.now(timezone.utc)
    t0 = _parse_ts(depot_events[0].get("timestamp"))
    days_elapsed = max(((now - t0).total_seconds() / 86400) if t0 else 0, 1 / 24)
    rate = mine / days_elapsed if contrib_events else 0.0
    remaining = board["total_remaining"]

    # Get affordable facilities
    affordable = get_next_orbital_tier(cp_balance, built_facilities)

    days_left = max(0.0, 28.0 - days_elapsed)

    board.update({
        "found": True,
        "remaining": remaining,
        "claimed_system": (claim or {}).get("StarSystem"),
        "claimed_at": (claim or {}).get("timestamp"),
        "beacon_at": (beacon or {}).get("timestamp"),
        "your_contributed_t": mine,
        "others_contributed_t": max(0, board["total_provided"] - mine),
        "contribution_events": len(contrib_events),
        "rate_t_per_day": round(rate, 1),
        "days_elapsed": round(days_elapsed, 2),
        "days_left": round(days_left, 2),
        # CP Currency system
        "cp_system": {
            "cp_balance": cp_balance,
            "built_facilities": built_facilities or [],
            "affordable_facilities": [f for f in affordable if f["can_afford"]],
            "all_facilities": affordable,
            "note": "CP earned as rewards from completed facilities. Initial Planetary Port gives 10 CP.",
        },
    })

    if remaining <= 0:
        board["eta"] = "complete"
    elif rate > 0:
        eta_days = remaining / rate
        board["eta_days"] = round(eta_days, 2)
        board["vs_deadline_days"] = round(eta_days - days_left, 2)
        board["needed_pace_t_per_day"] = (
            round(remaining / days_left, 1) if days_left > 0 else None)

    return board


def is_claimable_candidate(info: dict[str, Any]) -> tuple[bool, list[str]]:
    """Decide from an EDSM system-info payload. Returns (ok, reasons)."""
    reasons: list[str] = []
    ok = True

    pop = info.get("information", {}).get("population", 0) if info.get("information") else 0
    if pop not in (0, None):
        ok = False
        reasons.append(f"populated (population={pop})")
    else:
        reasons.append("zero population")

    permit = info.get("permitRequired") or info.get("information", {}).get("permitRequired")
    if permit:
        ok = False
        reasons.append("permit locked")

    faction = (info.get("information", {}) or {}).get("faction") or ""
    if faction:
        ok = False
        reasons.append(f"controlled by {faction}")
    else:
        reasons.append("uncontrolled (no faction)")

    stations = info.get("stations") or []
    if stations:
        ok = False
        reasons.append(f"already has {len(stations)} station(s)")
    else:
        reasons.append("no stations")

    return ok, reasons


def dedupe_by_name(systems: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for s in systems:
        name = (s.get("name") or "").lower()
        if not name or name in seen:
            continue
        seen.add(name)
        out.append(s)
    return out


def summarise_depot(depot: dict[str, Any]) -> dict[str, Any]:
    """Scoreboard for a ColonisationConstructionDepot journal event (pure)."""
    rows: list[dict[str, Any]] = []
    total_req = total_prov = 0
    for r in depot.get("ResourcesRequired", []) or []:
        req = int(r.get("RequiredAmount", 0) or 0)
        prov = int(r.get("ProvidedAmount", 0) or 0)
        total_req += req
        total_prov += prov
        rows.append({
            "commodity": r.get("Name_Localised") or r.get("Name"),
            "required": req, "provided": prov,
            "remaining": max(0, req - prov),
            "pct": round(100.0 * prov / req, 1) if req else 100.0,
            "pay_per_t": r.get("Payment"),
            "complete": prov >= req,
        })
    rows.sort(key=lambda t: (t["pct"], -t["remaining"]))
    return {
        "timestamp": depot.get("timestamp"),
        "progress": depot.get("ConstructionProgress", 0.0),
        "complete": bool(depot.get("ConstructionComplete", False)),
        "failed": bool(depot.get("ConstructionFailed", False)),
        "total_required": total_req, "total_provided": total_prov,
        "total_remaining": total_req - total_prov,
        "overall_pct": round(100.0 * total_prov / total_req, 2) if total_req else 0.0,
        "lines_complete": sum(1 for t in rows if t["complete"]),
        "lines_total": len(rows),
        "resources": rows,
    }


def _parse_ts(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None


def summarise_progress(depot_events: list[dict[str, Any]],
                       contrib_events: list[dict[str, Any]],
                       claim_events: list[dict[str, Any]],
                       now_iso: str | None = None) -> dict[str, Any]:
    """Full construction picture: depot board + claim + your pace + ETA."""
    if not depot_events:
        return {"found": False,
                "hint": "No ColonisationConstructionDepot events. Dock at the colony ship to log one."}
    board = summarise_depot(depot_events[-1])
    claim = next((e for e in claim_events
                  if e.get("event") == "ColonisationSystemClaim"), None)
    beacon = next((e for e in claim_events
                   if e.get("event") == "ColonisationBeaconDeployed"), None)
    mine = 0
    for ev in contrib_events:
        for c in ev.get("Contributions", []) or []:
            mine += int(c.get("Amount", 0) or 0)
    now = _parse_ts(now_iso) or datetime.now(timezone.utc)
    t0 = _parse_ts(depot_events[0].get("timestamp"))
    days_elapsed = max(((now - t0).total_seconds() / 86400) if t0 else 0, 1 / 24)
    rate = mine / days_elapsed if contrib_events else 0.0
    remaining = board["total_remaining"]
    days_left = max(0.0, 28.0 - days_elapsed)
    board.update({
        "found": True,
        "remaining": remaining,
        "claimed_system": (claim or {}).get("StarSystem"),
        "claimed_at": (claim or {}).get("timestamp"),
        "beacon_at": (beacon or {}).get("timestamp"),
        "your_contributed_t": mine,
        "others_contributed_t": max(0, board["total_provided"] - mine),
        "contribution_events": len(contrib_events),
        "rate_t_per_day": round(rate, 1),
        "days_elapsed": round(days_elapsed, 2),
        "days_left": round(days_left, 2),
    })
    if remaining <= 0:
        board["eta"] = "complete"
    elif rate > 0:
        eta_days = remaining / rate
        board["eta_days"] = round(eta_days, 2)
        board["vs_deadline_days"] = round(eta_days - days_left, 2)
        board["needed_pace_t_per_day"] = (
            round(remaining / days_left, 1) if days_left > 0 else None)
    return board