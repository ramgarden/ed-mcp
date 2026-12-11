"""Trader/explorer logic over Spansh payloads + EDSM coords.

All functions are pure (no network) so they stay unit-testable; the MCP
tools in server.py fetch live payloads and call these to shortlist.
"""
from __future__ import annotations

import math
from typing import Any


# Module class (rating) letters: 1=E, 2=D, 3=C, 4=B, 5=A
RATING_LETTER = {1: "E", 2: "D", 3: "C", 4: "B", 5: "A", 6: "A", 7: "A", 8: "A"}


def distance_ly(a: dict[str, Any] | list | tuple,
                b: dict[str, Any] | list | tuple) -> float:
    """Euclidean distance between two {x,y,z} coord sets."""
    def xyz(v: Any) -> tuple[float, float, float]:
        if isinstance(v, dict):
            return float(v["x"]), float(v["y"]), float(v["z"])
        return float(v[0]), float(v[1]), float(v[2])
    (x1, y1, z1), (x2, y2, z2) = xyz(a), xyz(b)
    return math.sqrt((x1 - x2) ** 2 + (y1 - y2) ** 2 + (z1 - z2) ** 2)


def jumps_needed(distance_ly: float, jump_range_ly: float) -> int:
    """Ceiling jump count for a laden/unladen range (min 1 if > 0)."""
    if distance_ly <= 0:
        return 0
    return max(1, math.ceil(distance_ly / max(jump_range_ly, 0.1)))


def match_market(results: list[dict[str, Any]], commodity: str,
                 mode: str = "buy", min_qty: int = 1,
                 large_pad_only: bool = False) -> list[dict[str, Any]]:
    """Shortlist stations trading a commodity from a /stations/search payload.

    mode 'buy' = station has supply (we buy); 'sell' = station has demand.
    Never invents stock: only rows present in each station's market list.
    """
    want = normalize_commodity_name(commodity)
    out: list[dict[str, Any]] = []
    for r in results:
        if large_pad_only and not r.get("has_large_pad"):
            continue
        for c in (r.get("market") or []):
            if not isinstance(c, dict):
                continue
            if want not in normalize_commodity_name(c.get("commodity")):
                continue
            qty = int(c.get("supply") or 0) if mode == "buy" else int(c.get("demand") or 0)
            if qty < min_qty:
                continue
            out.append({
                "station": r.get("name"), "system": r.get("system_name"),
                "distance_ly": r.get("distance"),
                "distance_to_arrival_ls": r.get("distance_to_arrival"),
                "large_pads": r.get("large_pads"),
                "type": r.get("type"),
                "market_updated_at": r.get("market_updated_at"),
                "commodity": c.get("commodity"),
                "supply": c.get("supply"), "demand": c.get("demand"),
                "sell_price": c.get("sell_price"), "buy_price": c.get("buy_price"),
            })
    if mode == "buy":
        out.sort(key=lambda h: (-(h["supply"] or 0), h["distance_ly"] or 9999))
    else:
        out.sort(key=lambda h: (-(h["demand"] or 0), h["distance_ly"] or 9999))
    return out


#: How a module is acquired, from Spansh's outfitting `category` field.
#: Anything but "standard" (e.g. "mercgear" pre-engineered stock) is NOT a
#: plain credit purchase — it can need tech-broker materials, Powerplay
#: merits/rank, or other unlocks. Always verify in-game before flying out.
ACQUISITION_NOTES = {
    "standard": "credits (normal outfitting purchase)",
    "mercgear": "SPECIAL: pre-engineered mercenary gear — needs tech-broker materials / unlocks, not just credits",
    "techbroker": "SPECIAL: technology broker — needs materials unlock, not just credits",
    "powerplay": "SPECIAL: Powerplay — needs merits and rank, not just credits",
}


def acquisition_of(module: dict[str, Any]) -> tuple[str, str]:
    """(acquisition, note) for one Spansh outfitting entry."""
    cat = str(module.get("category") or "standard").lower()
    if cat == "standard":
        return "credits", ACQUISITION_NOTES["standard"]
    return "special", ACQUISITION_NOTES.get(cat, f"SPECIAL: non-standard stock ({cat}) — verify in-game before flying out")


def match_module(results: list[dict[str, Any]], query: str,
                 standard_only: bool = False) -> list[dict[str, Any]]:
    """Stations whose modules list contains the query (name or ed_symbol).

    Each hit carries `acquisition` ("credits" or "special") plus a note, so
    pre-engineered/tech-broker/Powerplay stock is never mistaken for a normal
    credit purchase. `standard_only=True` drops special-acquisition hits.
    """
    want = query.strip().lower()
    out: list[dict[str, Any]] = []
    for r in results:
        hits = []
        for m in (r.get("modules") or []):
            if not isinstance(m, dict):
                continue
            if not (want in str(m.get("name", "")).lower()
                    or want in str(m.get("ed_symbol", "")).lower()):
                continue
            acq, note = acquisition_of(m)
            if standard_only and acq != "credits":
                continue
            hits.append({**m, "acquisition": acq, "acquisition_note": note})
        if hits:
            specials = sum(1 for h in hits if h["acquisition"] == "special")
            out.append({"station": r.get("name"), "system": r.get("system_name"),
                        "distance_ly": r.get("distance"),
                        "large_pads": r.get("large_pads"),
                        "outfitting_updated_at": r.get("outfitting_updated_at"),
                        "matches": hits[:10], "match_count": len(hits),
                        "has_special_acquisition": specials > 0})
    return sorted(out, key=lambda h: h["distance_ly"] or 9999)


def match_ship(results: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    """Stations whose shipyard lists the named ship.

    Each hit carries `price` if available from Spansh, and a note about
    verifying the price in-game (discounts are often time-limited and not
    exposed in the public Spansh API).
    """
    want = query.strip().lower()
    out: list[dict[str, Any]] = []
    for r in results:
        hits = [s for s in (r.get("ships") or [])
                if isinstance(s, dict) and
                (want in str(s.get("name", "")).lower()
                 or want in str(s.get("symbol", "")).lower())]
        if hits:
            out.append({"station": r.get("name"), "system": r.get("system_name"),
                        "distance_ly": r.get("distance"),
                        "shipyard_updated_at": r.get("shipyard_updated_at"),
                        "matches": hits[:10],
                        "price_note": "Verify ship price in-game — discounts are often time-limited and not reflected in Spansh snapshots."})
    return sorted(out, key=lambda h: h["distance_ly"] or 9999)


def summarise_bodies(results: list[dict[str, Any]],
                     max_results: int = 20) -> list[dict[str, Any]]:
    """Slim a /bodies/search payload to explorer-relevant fields."""
    out: list[dict[str, Any]] = []
    for b in results[:max_results]:
        out.append({
            "body": b.get("name"), "system": b.get("system_name"),
            "distance_ly": b.get("distance"),
            "distance_to_arrival_ls": b.get("distance_to_arrival"),
            "type": b.get("sub_type") or b.get("type"),
            "earth_masses": b.get("earth_masses"),
            "estimated_value": b.get("estimated_value") or b.get("estimated_map_value"),
            "is_landable": b.get("is_landable"),
            "terraforming": b.get("terraforming_state") or b.get("terraform_state"),
        })
    return out


def slim_station(record: dict[str, Any]) -> dict[str, Any]:
    """Slim one Spansh station record to services/pads/market essentials (pure).

    Always surfaces the full system name for galaxy-map paste and flags the
    System Colonisation contact explicitly. `services_raw` keeps full names.
    """
    services = [s.get("name") for s in (record.get("services") or [])
                if isinstance(s, dict) and s.get("name")]
    return {
        "station": record.get("name"), "system": record.get("system_name"),
        "type": record.get("type"), "distance_ly": record.get("distance"),
        "distance_to_arrival_ls": record.get("distance_to_arrival"),
        "large_pads": record.get("large_pads"),
        "has_large_pad": record.get("has_large_pad"),
        "is_planetary": record.get("is_planetary"),
        "has_market": record.get("has_market"),
        "has_outfitting": record.get("has_outfitting"),
        "has_shipyard": record.get("has_shipyard"),
        "has_colonisation_contact": "System Colonisation" in services,
        "services": services,
        "system_population": record.get("system_population"),
        "updated_at": record.get("updated_at"),
        "market_updated_at": record.get("market_updated_at"),
        "outfitting_updated_at": record.get("outfitting_updated_at"),
    }


def normalize_commodity_name(name: str | None) -> str:
    """Normalize commodity name: strip $..._name; prefix/suffix, lowercase, no spaces."""
    s = str(name or "")
    # Handle $steel_name; format
    if s.startswith("$") and s.endswith("_name;"):
        s = s[1:-6]  # strip $ and _name;
    return s.replace(" ", "").lower()


def label_stored_symbol(symbol: str | None) -> str:
    """Human label for a journal module $symbol (pure).

    StoredModules Name_Localised is often generic ("FSD"); the symbol
    ($int_hyperdrive_size2_class1_name;) carries size+rating, so derive
    e.g. "2E FSD" from it. Unknown shapes pass through unchanged.
    """
    import re
    s = str(symbol or "")
    
    # Handle hpt_ weapons (e.g., $hpt_pulselaser_fixed_small_name;)
    m = re.search(r"\$?hpt_(\w+?)_(fixed|turret|gimbal)_(\w+)_name;", s)
    if m:
        weapon_type = m.group(1).replace("_", " ")
        mount = m.group(2)
        size = m.group(3)
        return f"{size.capitalize()} {mount.capitalize()} {weapon_type}"
    
    # Handle standard int_ modules (including engineered variants like overcharge)
    m = re.search(r"\$?int_([\w_]+?)_size(\d)_class(\d)", s)
    if m:
        # Remove engineering suffixes like _overcharge, _armoured, etc. for display
        base_name = m.group(1)
        # Split on common engineering prefixes
        for prefix in ("overcharge_", "armoured_", "low_emissions_", "high_capacity_", "lightweight_", "guardian_"):
            if base_name.startswith(prefix):
                base_name = base_name[len(prefix):]
                break
        pretty = base_name.replace("_", " ")
        rating = RATING_LETTER.get(int(m.group(3)), "?")
        return f"{m.group(2)}{rating} {pretty}".strip()
    
    return s


def match_stored(stations: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    """Stored modules matching a query (symbol, label, or localised name).

    Returns per-station hits flagged acquisition "owned" — transfer the
    module instead of buying one. Pure; no network.
    """
    want = query.strip().lower()
    out: list[dict[str, Any]] = []
    for st in stations:
        hits = []
        for it in st.get("items", []) or []:
            label = label_stored_symbol(it.get("symbol"))
            hay = f"{it.get('symbol', '')} {label} {it.get('name', '')}".lower()
            if want and want not in hay:
                continue
            hits.append({**it, "label": label, "acquisition": "owned",
                         "acquisition_note": "already yours — transfer it, don't buy one"})
        if hits:
            out.append({"station": st.get("station"), "system": st.get("system"),
                        "timestamp": st.get("timestamp"),
                        "matches": hits, "match_count": len(hits)})
    return out


def match_multi_supply(results: list[dict[str, Any]],
                       needs: dict[str, int],
                       large_pad_only: bool = False,
                       orbital_only: bool = False) -> list[dict[str, Any]]:
    """Stations stocking several commodities at once (pure).

    `needs` maps commodity (substring, case-insensitive) -> minimum supply
    for one full load. Returns stations covering at least one need, richest
    coverage first, then nearest. Never invents stock: only listed rows.
    """
    want = {normalize_commodity_name(k): int(v) for k, v in needs.items() if int(v) > 0}
    out: list[dict[str, Any]] = []
    for r in results:
        if large_pad_only and not r.get("has_large_pad"):
            continue
        if orbital_only and r.get("is_planetary"):
            continue
        market = {normalize_commodity_name(c.get("commodity")): c
                  for c in (r.get("market") or []) if isinstance(c, dict)}
        covered: dict[str, Any] = {}
        for name, minimum in want.items():
            hit = next((c for key, c in market.items() if name in key), None)
            if hit is not None and int(hit.get("supply") or 0) >= minimum:
                covered[hit.get("commodity")] = {
                    "supply": hit.get("supply"),
                    "buy_price": hit.get("buy_price"),
                    "sell_price": hit.get("sell_price"),
                }
        if covered:
            out.append({
                "station": r.get("name"), "system": r.get("system_name"),
                "distance_ly": r.get("distance"),
                "distance_to_arrival_ls": r.get("distance_to_arrival"),
                "type": r.get("type"), "is_planetary": r.get("is_planetary"),
                "large_pads": r.get("large_pads"),
                "market_updated_at": r.get("market_updated_at"),
                "covered": len(covered), "wanted": len(want),
                "full_cover": len(covered) == len(want),
                "stock": covered,
            })
    return sorted(out, key=lambda h: (not h["full_cover"],
                                       -(h["covered"]),
                                       h["distance_ly"] or 9999))


TRADE_ECONOMIES = {"industrial", "refinery", "high tech", "extraction",
                   "agriculture", "tourism", "service"}


#: Bio types with exobiology sample value multipliers (turn-in credits).
BIOLOGY_VALUE_MULTIPLIERS = {
    "archaea": 1.5, "thermophiles": 1.8, "cyanobacteria": 1.2,
    "extremophile": 2.0, "keystone": 2.5, "deep_ocean": 3.0,
    "water_world": 2.2, "ammonia": 1.6, "life": 1.0, "organism": 1.0,
}


def organism_value_multiplier(biology_type: str | None) -> float:
    """Turn-in credit multiplier for a biology type (pure).

    Higher multiplier = more valuable sample. Unknown types default to 1.0.
    """
    key = str(biology_type or "").lower().replace(" ", "_").replace("-", "_")
    for lookup, mult in BIOLOGY_VALUE_MULTIPLIERS.items():
        if lookup in key or key in lookup:
            return mult
    return 1.0


def find_organic_bodies(bodies: list[dict[str, Any]],
                       organic_only: bool = True) -> list[dict[str, Any]]:
    """Filter a Spansh /bodies/search payload to organic-life bodies.

    organic_only=True drops landable-but-terraforming-only entries and
    surfaces bodies flagged as biology-rich. Pure, testable.
    """
    out: list[dict[str, Any]] = []
    for b in bodies or []:
        if not isinstance(b, dict):
            continue
        sub_type = str(b.get("sub_type") or b.get("type") or "").lower()
        is_landable = bool(b.get("is_landable"))
        # Treat explicit organic markers or landable biology worlds as organic
        organic = is_landable or "organic" in sub_type or "bio" in sub_type or "life" in sub_type
        if organic_only and not organic:
            continue
        out.append({
            "body": b.get("name"),
            "system": b.get("system_name"),
            "distance_ly": b.get("distance"),
            "distance_to_arrival_ls": b.get("distance_to_arrival"),
            "type": sub_type,
            "earth_masses": b.get("earth_masses"),
            "estimated_value": b.get("estimated_value") or b.get("estimated_map_value"),
            "is_landable": is_landable,
            "terraforming": b.get("terraforming_state") or b.get("terraform_state"),
            "organic": organic,
            "multiplier": organism_value_multiplier(sub_type),
        })
    return out


def rank_organic_systems(organic_bodies: list[dict[str, Any]],
                         per_system_limit: int = 3) -> dict[str, Any]:
    """Rank systems by summed exobiology value of their organic bodies (pure).

    Groups bodies by system, sums estimated value * multiplier, returns
    top systems with per-system turn-in estimate and body breakdown.
    """
    by_system: dict[str, dict[str, Any]] = {}
    for b in organic_bodies or []:
        sys = str(b.get("system") or "")
        if not sys:
            continue
        row = by_system.setdefault(sys, {
            "system": sys, "bodies": [], "total_estimated_value": 0.0,
            "total_turn_in_credits": 0.0, "max_multiplier": 1.0,
        })
        val = float(b.get("estimated_value") or 0.0)
        mult = float(b.get("multiplier") or 1.0)
        row["bodies"].append(b)
        row["total_estimated_value"] += val
        row["total_turn_in_credits"] += val * mult
        row["max_multiplier"] = max(row["max_multiplier"], mult)

    systems = sorted(by_system.values(),
                     key=lambda r: -r["total_turn_in_credits"])[:per_system_limit]
    out = []
    for r in systems:
        out.append({
            "system": r["system"],
            "bodies": r["bodies"],
            "estimated_value": r["total_estimated_value"],
            "turn_in_credits": r["total_turn_in_credits"],
            "body_count": len(r["bodies"]),
        })
    return {"organic_systems": out, "count": len(out)}


def classify_systems(systems: list[dict[str, Any]],
                     max_each: int = 10) -> dict[str, Any]:
    """Group an EDSM sphere into money-making buckets (pure, testable).

    trade_hubs: populated, producer economies (buy low / sell runs).
    mission_ports: most populated (mission boards scale with population).
    exobio_frontier: unpopulated systems (first-logged biology/exploration).
    Never invents stations or stock — buckets for follow-up queries.
    """
    trade, missions, wild = [], [], []
    for s in systems:
        info = s.get("information", {}) or {}
        pop = info.get("population") or 0
        econ = str(info.get("economy") or "")
        row = {"system": s.get("name"), "distance_ly": s.get("distance"),
               "population": pop, "economy": econ or None,
               "government": info.get("government"),
               "body_count": s.get("bodyCount")}
        if pop and pop > 0:
            missions.append(row)
            if econ.lower() in TRADE_ECONOMIES:
                trade.append(row)
        else:
            wild.append(row)
    missions.sort(key=lambda r: -(r["population"] or 0))
    trade.sort(key=lambda r: r["distance_ly"] if r["distance_ly"] is not None else 9999)
    wild.sort(key=lambda r: r["distance_ly"] if r["distance_ly"] is not None else 9999)
    return {"populated": len(missions), "unpopulated": len(wild),
            "trade_hubs": trade[:max_each],
            "mission_ports": missions[:max_each],
            "exobio_frontier": wild[:max_each]}
