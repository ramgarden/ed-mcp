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
- Initial colony completion (Adams Landing) gives 1 CP
- Tier 1 orbitals (Outposts): cost 1 CP, reward 0-1 CP
- Tier 2 orbitals (Coriolis, Asteroid Base): cost 3 CP (1st), reward 1 CP
- Tier 3 orbitals (Ocellus, Orbis, Dodec): cost 6 CP (1st), reward 5-8 CP
- Tier 2 planetary outposts: cost 1 CP, reward 1-2 CP
- Tier 3 planetary (Planetary Port): cost 6 CP, reward 10 CP
- COST ESCALATION: Tier 2/3 orbital share a combined counter
  - 1st major orbital: base cost (3 for T2, 6 for T3)
  - 2nd: +2 for T2, +6 for T3
  - 3rd: +4 for T2, +12 for T3
  - etc. (+2n for T2, +6n for T3 where n = stations already built)
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


# Facility definitions with CP costs and rewards (from Elite Dangerous wiki)
# Tier, Name, Class, CP Cost (first), CP Cost (additional per station), CP Reward, Economy, Pad Size
ORBITAL_FACILITIES: list[dict[str, Any]] = [
    # Tier 1 - Medium pad outposts (no cost escalation)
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

    # Tier 2 - Large pad starports (escalating cost, shared counter with T3)
    {"tier": 2, "name": "Coriolis Starport", "class": "Coriolis", "economy": "Colony",
     "cp_cost_first": 3, "cp_cost_additional": 2, "cp_reward": 1, "pad": "Large"},
    {"tier": 2, "name": "Asteroid Base", "class": "Asteroid Base", "economy": "Extraction",
     "cp_cost_first": 3, "cp_cost_additional": 2, "cp_reward": 1, "pad": "Large"},

    # Tier 3 - Large pad major starports (escalating cost, shared counter with T2)
    {"tier": 3, "name": "Ocellus Starport", "class": "Ocellus", "economy": "Colony",
     "cp_cost_first": 6, "cp_cost_additional": 6, "cp_reward": 5, "pad": "Large"},
    {"tier": 3, "name": "Orbis Starport", "class": "Orbis", "economy": "Colony",
     "cp_cost_first": 6, "cp_cost_additional": 6, "cp_reward": 5, "pad": "Large"},
    {"tier": 3, "name": "Dodec Starport", "class": "Dodec", "economy": "Colony",
     "cp_cost_first": 6, "cp_cost_additional": 6, "cp_reward": 8, "pad": "Large"},
]

PLANETARY_FACILITIES: list[dict[str, Any]] = [
    # Tier 1 - Settlements (no cost escalation, no CP reward)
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

    # Tier 2 - Planetary outposts (Large pad, no cost escalation shown in wiki)
    {"tier": 2, "name": "Civilian Planetary Outpost", "class": "Outpost", "economy": "Colony",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 2, "pad": "Large"},
    {"tier": 2, "name": "Industrial Planetary Outpost", "class": "Outpost", "economy": "Industrial",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 1, "pad": "Large"},
    {"tier": 2, "name": "Scientific Planetary Outpost", "class": "Outpost", "economy": "Hightech",
     "cp_cost_first": 1, "cp_cost_additional": 0, "cp_reward": 1, "pad": "Large"},

    # Tier 3 - Planetary Port (Large pad, escalating cost likely shared with orbital T2/3)
    {"tier": 3, "name": "Planetary Port", "class": "Surface Port", "economy": "Colony",
     "cp_cost_first": 6, "cp_cost_additional": 6, "cp_reward": 10, "pad": "Large"},
]


ALL_FACILITIES = ORBITAL_FACILITIES + PLANETARY_FACILITIES


def get_facility_by_name(name: str, facilities: list[dict[str, Any]] = None) -> dict[str, Any] | None:
    """Find facility by name or class (case-insensitive)."""
    if facilities is None:
        facilities = ALL_FACILITIES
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


def calculate_orbital_cp_cost(facility: dict[str, Any], major_orbital_count: int) -> int:
    """Calculate CP cost for an orbital facility given existing major orbital stations (T2+T3).
    
    Wiki: "Combined counter with Tier 2/3 stations"
    - T2: 1st=3, 2nd=5, 3rd=7, 4th=9, 5th=11, 6th=13... (base + 2*n)
    - T3: 1st=6, 2nd=12, 3rd=18, 4th=24... (base + 6*n)
    where n = number of previous T2+T3 stations built
    """
    if facility["tier"] == 1:
        return facility["cp_cost_first"]  # Tier 1 always costs 1, no escalation
    
    n = major_orbital_count  # Number of T2+T3 stations already built
    if facility["tier"] == 2:
        return facility["cp_cost_first"] + facility["cp_cost_additional"] * n  # 3 + 2*n
    elif facility["tier"] == 3:
        return facility["cp_cost_first"] + facility["cp_cost_additional"] * n  # 6 + 6*n
    return facility["cp_cost_first"]


def calculate_planetary_cp_cost(facility: dict[str, Any], major_planetary_count: int) -> int:
    """Calculate CP cost for a planetary facility.
    
    Wiki doesn't show escalation for planetary T1/T2, but T3 likely shares counter with orbital T2/3.
    """
    if facility["tier"] <= 2:
        return facility["cp_cost_first"]  # T1/T2 planetary: fixed cost 1
    elif facility["tier"] == 3:
        # Planetary Port likely shares the major station counter
        n = major_planetary_count
        return facility["cp_cost_first"] + facility["cp_cost_additional"] * n  # 6 + 6*n
    return facility["cp_cost_first"]


def count_major_orbital_stations(built_facilities: list[str]) -> int:
    """Count Tier 2+3 orbital stations already built."""
    count = 0
    for name in built_facilities:
        f = get_facility_by_name(name, ORBITAL_FACILITIES)
        if f and f["tier"] >= 2:
            count += 1
    return count


def count_major_planetary_stations(built_facilities: list[str]) -> int:
    """Count Tier 3 planetary stations already built."""
    count = 0
    for name in built_facilities:
        f = get_facility_by_name(name, PLANETARY_FACILITIES)
        if f and f["tier"] >= 3:
            count += 1
    return count


def get_affordable_facilities(cp_balance: int, built_facilities: list[str],
                               orbital_only: bool = False) -> list[dict[str, Any]]:
    """Get all facilities affordable with current CP balance."""
    major_orbital = count_major_orbital_stations(built_facilities)
    major_planetary = count_major_planetary_stations(built_facilities)
    
    affordable = []
    facilities = ORBITAL_FACILITIES if orbital_only else ALL_FACILITIES
    
    for facility in facilities:
        is_orbital = facility in ORBITAL_FACILITIES
        if facility["tier"] == 1:
            cost = facility["cp_cost_first"]
        elif facility["tier"] >= 2 and is_orbital:
            cost = calculate_orbital_cp_cost(facility, major_orbital)
        elif facility["tier"] == 3 and not is_orbital:
            cost = calculate_planetary_cp_cost(facility, major_planetary)
        else:
            cost = facility["cp_cost_first"]
        
        net_cp = facility["cp_reward"] - cost
        
        # Check if already built (for facilities that can only be built once)
        # Most facilities can be built multiple times, but some unique ones might be limited
        # For now, allow multiple builds of all facilities
        already_built_count = built_facilities.count(facility["name"])
        # Only mark as "already built" if it's a unique facility (Dodec, etc.)
        # For CP farming, we allow multiple builds
        is_unique = facility["name"] in ["Dodec Starport", "Planetary Port"]
        already_built = is_unique and already_built_count > 0
        
        affordable.append({
            **facility,
            "is_orbital": is_orbital,
            "cp_cost": cost,
            "cp_reward": facility["cp_reward"],
            "net_cp": net_cp,
            "can_afford": cp_balance >= cost,
            "already_built": already_built,
            "built_count": already_built_count,
        })
    
    return affordable


def find_optimal_path_to_dodec(starting_cp: int = 1, built_facilities: list[str] = None) -> dict[str, Any]:
    """Find optimal build sequence to afford and build a Dodec Starport.
    
    Returns step-by-step plan with CP tracking.
    Strategy: Build only facilities with POSITIVE net CP to accumulate CP,
    then build Dodec when affordable.
    """
    if built_facilities is None:
        built_facilities = []
    
    # If Dodec already built, return success
    if "Dodec Starport" in built_facilities or "Dodec" in built_facilities:
        return {"complete": True, "message": "Dodec Starport already built!", "steps": []}
    
    dodec = get_facility_by_name("Dodec", ORBITAL_FACILITIES)
    current_cp = starting_cp
    current_built = list(built_facilities)
    steps = []
    max_steps = 20  # Prevent infinite loops
    
    for step_num in range(max_steps):
        major_orbital = count_major_orbital_stations(current_built)
        dodec_cost = calculate_orbital_cp_cost(dodec, major_orbital)
        
        if current_cp >= dodec_cost:
            # Can build Dodec now!
            steps.append({
                "step": len(steps) + 1,
                "action": "BUILD DODEC STARPORT",
                "facility": "Dodec Starport",
                "cp_cost": dodec_cost,
                "cp_reward": dodec["cp_reward"],
                "cp_before": current_cp,
                "cp_after": current_cp - dodec_cost + dodec["cp_reward"],
                "note": f"Major orbital stations already built: {major_orbital}. Dodec cost: {dodec_cost} CP.",
            })
            return {
                "complete": True,
                "starting_cp": starting_cp,
                "final_cp": current_cp - dodec_cost + dodec["cp_reward"],
                "steps": steps,
                "total_facilities_built": len(steps),
                "major_orbital_built": major_orbital + 1,
            }
        
        # Find affordable facilities with POSITIVE net CP (CP farming)
        affordable = get_affordable_facilities(current_cp, current_built)
        cp_farmers = [f for f in affordable if f["can_afford"] and not f["already_built"] and f["net_cp"] > 0]
        
        if cp_farmers:
            # Build the best CP farmer (highest net CP, then highest reward)
            def farmer_priority(f):
                return (f["net_cp"], f["cp_reward"], -f["cp_cost"])
            best = max(cp_farmers, key=farmer_priority)
            
            # Build it
            current_cp = current_cp - best["cp_cost"] + best["cp_reward"]
            current_built.append(best["name"])
            
            steps.append({
                "step": len(steps) + 1,
                "action": "BUILD (CP FARM)",
                "facility": best["name"],
                "tier": best["tier"],
                "type": "Orbital" if best["is_orbital"] else "Planetary",
                "cp_cost": best["cp_cost"],
                "cp_reward": best["cp_reward"],
                "net_cp": best["net_cp"],
                "cp_before": current_cp - best["net_cp"],
                "cp_after": current_cp,
                "major_orbital_count": count_major_orbital_stations(current_built),
                "note": f"Cost: {best['cp_cost']} CP, Reward: {best['cp_reward']} CP, Net: {best['net_cp']:+d} CP",
            })
            continue
        
        # No positive net CP facilities available - check if we can build zero-net facilities
        # that might unlock something (but for now, we stop and show what's needed)
        zero_net = [f for f in affordable if f["can_afford"] and not f["already_built"] and f["net_cp"] == 0]
        
        if zero_net:
            # Show option to build zero-net facilities but warn
            steps.append({
                "step": len(steps) + 1,
                "action": "OPTIONAL: Build zero-net facility",
                "options": [{"facility": f["name"], "type": "Orbital" if f["is_orbital"] else "Planetary", "cost": f["cp_cost"], "reward": f["cp_reward"]} for f in zero_net],
                "cp_current": current_cp,
                "note": f"These facilities give 0 net CP. Building them doesn't help reach Dodec but may serve other purposes.",
            })
        
        # Can't make progress with CP farming
        next_best = min(
            [f for f in get_affordable_facilities(999, current_built) if not f["already_built"]],
            key=lambda x: x["cp_cost"]
        )
        steps.append({
            "step": len(steps) + 1,
            "action": "BLOCKED - INSUFFICIENT CP FOR FARMING",
            "cp_needed": max(0, dodec_cost - current_cp),
            "cp_current": current_cp,
            "dodec_cost": dodec_cost,
            "major_orbital_built": major_orbital,
            "cheapest_option": next_best["name"],
            "cheapest_cost": next_best["cp_cost"],
            "note": f"Need {dodec_cost - current_cp} more CP for Dodec (costs {dodec_cost} with {major_orbital} major orbitals). No positive net CP facilities affordable.",
        })
        return {
            "complete": False,
            "starting_cp": starting_cp,
            "current_cp": current_cp,
            "steps": steps,
            "blocked": True,
            "message": f"Stuck at {current_cp} CP. Need {dodec_cost - current_cp} more for Dodec. Best CP farmer: Civilian Planetary Outpost (net +1 CP, cost 1).",
        }
    
    return {
        "complete": False,
        "starting_cp": starting_cp,
        "current_cp": current_cp,
        "steps": steps,
        "message": "Max steps reached without completing Dodec",
    }


def summarise_orbital_depot(depot: dict[str, Any]) -> dict[str, Any]:
    """Scoreboard for an OrbitalStationConstructionDepot journal event (pure)."""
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
    """Full orbital station construction picture with CP currency system."""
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
    affordable = get_affordable_facilities(cp_balance, built_facilities or [])
    major_orbital = count_major_orbital_stations(built_facilities or [])
    dodec = get_facility_by_name("Dodec", ORBITAL_FACILITIES)
    dodec_cost = calculate_orbital_cp_cost(dodec, major_orbital) if dodec else 0

    # Find optimal path to Dodec
    path = find_optimal_path_to_dodec(cp_balance, built_facilities or [])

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
            "major_orbital_count": major_orbital,
            "dodec_cost": dodec_cost,
            "cp_to_dodec": max(0, dodec_cost - cp_balance),
            "affordable_facilities": [f for f in affordable if f["can_afford"] and not f["already_built"]],
            "all_facilities": affordable,
            "optimal_path_to_dodec": path,
            "note": "CP earned as rewards from completed facilities. Initial colony (Adams Landing) gives 1 CP.",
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