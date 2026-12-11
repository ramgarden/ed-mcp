"""Colonisation logic: claimable systems + construction scoreboard.

Frontier colonisation rules change; this module encodes the stable,
checkable core: unpopulated, no permit lock, not already settled, main star
scoopable preferred. Everything is returned with provenance so the LLM can
show *why* each candidate qualifies and what to double-check in-game.

The scoreboard reads ColonisationConstructionDepot events (whole-depot
manifest, all haulers) plus ColonisationContribution events (yours only):
the gap between depot ProvidedAmount and your contributions is fellow
haulers in open play.

Orbital station construction: after initial colony completion, players build
orbital stations in tiers (Orbital Port → Ocellus → Coriolis → Dodec).
Each tier has its own construction site and CP (construction points) target.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


# Orbital station tier definitions with CP requirements and typical commodities
ORBITAL_STATION_TIERS: list[dict[str, Any]] = [
    {
        "tier": 1,
        "name": "Orbital Port",
        "class": "Orbis",
        "cp_target": 50000,
        "description": "Small orbital port with medium landing pads",
        "typical_commodities": [
            "Steel", "Titanium", "Aluminium", "Polymers", "Ceramic Composites",
            "Insulating Membrane", "Power Generators", "Computer Components",
            "Robotics", "Resonating Separators", "Muon Imagers",
            "H.E. Suits", "Water Purifiers", "Food Cartridges",
        ],
    },
    {
        "tier": 2,
        "name": "Ocellus Starport",
        "class": "Ocellus",
        "cp_target": 150000,
        "description": "Medium starport with large landing pads",
        "typical_commodities": [
            "Steel", "Titanium", "Aluminium", "Polymers", "Ceramic Composites",
            "Insulating Membrane", "Power Generators", "Computer Components",
            "Robotics", "Resonating Separators", "Muon Imagers",
            "H.E. Suits", "Water Purifiers", "Food Cartridges",
            "Construction Components", "Structural Alloys",
        ],
    },
    {
        "tier": 3,
        "name": "Coriolis Starport",
        "class": "Coriolis",
        "cp_target": 300000,
        "description": "Large Coriolis starport",
        "typical_commodities": [
            "Steel", "Titanium", "Aluminium", "Polymers", "Ceramic Composites",
            "Insulating Membrane", "Power Generators", "Computer Components",
            "Robotics", "Resonating Separators", "Muon Imagers",
            "H.E. Suits", "Water Purifiers", "Food Cartridges",
            "Construction Components", "Structural Alloys",
            "High-Tech Components", "Meta-Alloys",
        ],
    },
    {
        "tier": 4,
        "name": "Dodec Starport",
        "class": "Dodec",
        "cp_target": 600000,
        "description": "Massive Dodec starport (no truss variant available)",
        "typical_commodities": [
            "Steel", "Titanium", "Aluminium", "Polymers", "Ceramic Composites",
            "Insulating Membrane", "Power Generators", "Computer Components",
            "Robotics", "Resonating Separators", "Muon Imagers",
            "H.E. Suits", "Water Purifiers", "Food Cartridges",
            "Construction Components", "Structural Alloys",
            "High-Tech Components", "Meta-Alloys",
            "Advanced Catalysers", "Exquisite Focus Crystals",
        ],
    },
]


def get_orbital_tier_by_name(name: str) -> dict[str, Any] | None:
    """Find orbital station tier by name (case-insensitive)."""
    name_lower = name.lower().strip()
    for tier in ORBITAL_STATION_TIERS:
        if (tier["name"].lower() == name_lower or
            tier["class"].lower() == name_lower or
            f"orbital {tier['class'].lower()}" == name_lower):
            return tier
    return None


def get_orbital_tier_by_cp(cp: int) -> dict[str, Any] | None:
    """Find the current orbital station tier based on CP earned."""
    for tier in reversed(ORBITAL_STATION_TIERS):
        if cp >= tier["cp_target"]:
            return tier
    return None


def get_next_orbital_tier(current_tier: int | None) -> dict[str, Any] | None:
    """Get the next orbital station tier to build."""
    if current_tier is None:
        return ORBITAL_STATION_TIERS[0]
    for tier in ORBITAL_STATION_TIERS:
        if tier["tier"] > current_tier:
            return tier
    return None


def summarise_orbital_depot(depot: dict[str, Any]) -> dict[str, Any]:
    """Scoreboard for an OrbitalStationConstructionDepot journal event (pure).

    Returns per-commodity required/provided/remaining/pct plus totals and
    overall progress, plus CP (construction points) calculation.
    """
    rows: list[dict[str, Any]] = []
    total_req = total_prov = 0
    total_cp = 0
    for r in depot.get("ResourcesRequired", []) or []:
        req = int(r.get("RequiredAmount", 0) or 0)
        prov = int(r.get("ProvidedAmount", 0) or 0)
        total_req += req
        total_prov += prov
        # CP is typically 1 CP per tonne delivered, but some commodities give more
        # We'll use ProvidedAmount as base CP
        cp = prov
        total_cp += cp
        rows.append({
            "commodity": r.get("Name_Localised") or r.get("Name"),
            "required": req, "provided": prov,
            "remaining": max(0, req - prov),
            "pct": round(100.0 * prov / req, 1) if req else 100.0,
            "pay_per_t": r.get("Payment"),
            "cp_earned": cp,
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
        "total_cp_earned": total_cp,
        "resources": rows,
    }


def summarise_orbital_progress(depot_events: list[dict[str, Any]],
                               contrib_events: list[dict[str, Any]],
                               claim_events: list[dict[str, Any]],
                               now_iso: str | None = None) -> dict[str, Any]:
    """Full orbital station construction picture.

    Pure (testable): pass filtered journal events. Depot ProvidedAmount
    counts everyone's deliveries; Contributions count only yours.
    """
    if not depot_events:
        return {"found": False,
                "hint": "No OrbitalStationConstructionDepot events. Dock at the orbital construction site to log one."}

    latest_depot = depot_events[-1]
    board = summarise_orbital_depot(latest_depot)

    # Determine current tier based on CP earned
    cp_earned = board.get("total_cp_earned", 0)
    current_tier_info = get_orbital_tier_by_cp(cp_earned)
    current_tier = current_tier_info["tier"] if current_tier_info else 0
    next_tier_info = get_next_orbital_tier(current_tier)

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

    # Calculate CP needed for current/next tier
    cp_current_target = current_tier_info["cp_target"] if current_tier_info else 0
    cp_next_target = next_tier_info["cp_target"] if next_tier_info else None
    cp_to_current = max(0, cp_current_target - cp_earned)
    cp_to_next = max(0, cp_next_target - cp_earned) if cp_next_target else None

    days_left = max(0.0, 28.0 - days_elapsed)  # 28-day construction window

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
        # Orbital station specific fields
        "orbital_station": {
            "current_tier": current_tier,
            "current_tier_name": current_tier_info["name"] if current_tier_info else "Not Started",
            "current_tier_class": current_tier_info["class"] if current_tier_info else None,
            "current_tier_cp_target": cp_current_target,
            "cp_earned": cp_earned,
            "cp_to_current_tier": cp_to_current,
            "cp_to_next_tier": cp_to_next,
            "next_tier": next_tier_info["tier"] if next_tier_info else None,
            "next_tier_name": next_tier_info["name"] if next_tier_info else None,
            "next_tier_class": next_tier_info["class"] if next_tier_info else None,
            "next_tier_cp_target": cp_next_target,
            "is_dodec": current_tier_info["class"] == "Dodec" if current_tier_info else False,
            "tiers": ORBITAL_STATION_TIERS,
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
    """Scoreboard for a ColonisationConstructionDepot journal event (pure).

    Returns per-commodity required/provided/remaining/pct plus totals and
    overall progress. Sorted least-complete first so the next haul is obvious.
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
    """Full construction picture: depot board + claim + your pace + ETA.

    Pure (testable): pass filtered journal events. Depot ProvidedAmount
    counts everyone's deliveries; Contributions count only yours.
    """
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
