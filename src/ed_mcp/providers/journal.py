"""Local Elite Dangerous journal parsing.

Journals are JSON-lines files named ``Journal.<timestamp>.log`` plus helper
files (``Status.json``, ``NavRoute.json``, ``Outfitting.json``, ``Shipyard.json``,
``Market.json``). See https://elite-journal.readthedocs.io/

All helpers degrade gracefully to ``{"found": False, ...}`` when the folder or
files are missing, so the LLM asks the user for a path instead of guessing.
"""
from __future__ import annotations

import glob
import json
import os
from pathlib import Path
from typing import Any


def resolve_journal_dir(explicit: str | None = None) -> Path:
    if explicit:
        return Path(explicit).expanduser()
    override = os.environ.get("ED_JOURNAL_DIR")
    if override:
        return Path(override).expanduser()
    userprofile = os.environ.get("USERPROFILE", "")
    candidates = []
    if userprofile:
        candidates.append(
            Path(userprofile) / "Saved Games" / "Frontier Developments" / "Elite Dangerous"
        )
    candidates.append(Path.home() / "Saved Games" / "Frontier Developments" / "Elite Dangerous")
    for c in candidates:
        if c.exists():
            return c
    return candidates[0] if candidates else Path(".")


def journal_files(journal_dir: Path) -> list[Path]:
    return sorted(Path(journal_dir).glob("Journal.*.log"))


def _iter_events(journal_dir: Path):
    for jf in journal_files(journal_dir):
        try:
            with open(jf, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        yield json.loads(line)
                    except json.JSONDecodeError:
                        continue
        except OSError:
            continue


RELEVANT_EVENTS = {
    "LoadGame", "Location", "FSDJump", "Docked", "Undocked", "SupercruiseEntry",
    "SupercruiseExit", "Touchdown", "Liftoff", "Rank", "Progress", "Loadout",
    "Outfitting", "ShipyardBuy", "ShipyardSwap", "ShipyardSell",
    "ModuleBuy", "ModuleSell", "ModuleRetrieve", "ModuleStore",
    "MarketBuy", "MarketSell", "MissionCompleted", "RankUp", "Promotion",
}


def get_status(journal_dir: Path | str | None = None) -> dict[str, Any]:
    """Commander name, current system/station, ship, credits summary."""
    jdir = Path(journal_dir) if journal_dir else resolve_journal_dir()
    if not jdir.exists():
        return {"found": False, "journal_dir": str(jdir),
                "hint": "Journal folder not found. Set ED_JOURNAL_DIR or copy journals."}
    commander = location = ship = None
    credits = None
    ranks: dict[str, Any] = {}
    for ev in _iter_events(jdir):
        name = ev.get("event")
        if name == "LoadGame":
            commander = ev.get("Commander")
            ship = ev.get("Ship") or ship
            credits = ev.get("Credits", credits)
        elif name in ("Location", "FSDJump", "Docked"):
            location = ev
            if ev.get("Ship"):
                ship = ev.get("Ship")
        elif name in ("Rank", "Progress"):
            ranks.update({k: v for k, v in ev.items() if k != "event" and k != "timestamp"})
        elif name == "Loadout":
            ship = ev.get("Ship") or ship
    if commander is None and location is None:
        files = journal_files(jdir)
        return {"found": False, "journal_dir": str(jdir),
                "files_seen": len(files),
                "hint": "No journal events parsed. Is this the right folder?"}
    system = location.get("StarSystem") if location else None
    station = location.get("StationName") if location else None
    coords = location.get("StarPos") if location else None
    return {
        "found": True,
        "journal_dir": str(jdir),
        "commander": commander,
        "system": system,
        "station": station,
        "ship": ship,
        "credits": credits,
        "star_pos": coords,
        "ranks": ranks,
        "last_event": location.get("timestamp") if location else None,
    }


def get_location(journal_dir: Path | str | None = None) -> dict[str, Any]:
    """Most recent Location/FSDJump/Docked event with coordinates."""
    jdir = Path(journal_dir) if journal_dir else resolve_journal_dir()
    if not jdir.exists():
        return {"found": False, "journal_dir": str(jdir)}
    latest: dict[str, Any] | None = None
    for ev in _iter_events(jdir):
        if ev.get("event") in ("Location", "FSDJump", "Docked", "SupercruiseExit"):
            latest = ev
    if not latest:
        return {"found": False, "journal_dir": str(jdir),
                "hint": "No Location/FSDJump/Docked event found."}
    return {
        "found": True,
        "system": latest.get("StarSystem"),
        "system_address": latest.get("SystemAddress"),
        "star_pos": latest.get("StarPos"),
        "station": latest.get("StationName"),
        "station_type": latest.get("StationType"),
        "body": latest.get("Body") or latest.get("BodyName"),
        "event": latest.get("event"),
        "timestamp": latest.get("timestamp"),
    }


def get_loadout(journal_dir: Path | str | None = None) -> dict[str, Any]:
    """Latest Loadout event: ship type + modules."""
    jdir = Path(journal_dir) if journal_dir else resolve_journal_dir()
    if not jdir.exists():
        return {"found": False, "journal_dir": str(jdir)}
    latest: dict[str, Any] | None = None
    for ev in _iter_events(jdir):
        if ev.get("event") == "Loadout":
            latest = ev
    if not latest:
        return {"found": False, "journal_dir": str(jdir),
                "hint": "No Loadout event yet. Open outfitting in-game to generate one."}
    modules = [
        {"slot": m.get("Slot"), "item": m.get("Item"), "on": m.get("On"),
         "priority": m.get("Priority"), "health": m.get("Health"),
         "value": m.get("Value")}
        for m in latest.get("Modules", [])
    ]
    return {
        "found": True,
        "ship": latest.get("Ship"),
        "ship_name": latest.get("ShipName"),
        "ship_ident": latest.get("ShipIdent"),
        "hull_value": latest.get("HullValue"),
        "modules_value": latest.get("ModulesValue"),
        "rebuy": latest.get("Rebuy"),
        "modules": modules,
        "timestamp": latest.get("timestamp"),
    }


def get_history(limit: int = 25, journal_dir: Path | str | None = None) -> dict[str, Any]:
    """Most recent relevant events, newest first."""
    jdir = Path(journal_dir) if journal_dir else resolve_journal_dir()
    if not jdir.exists():
        return {"found": False, "journal_dir": str(jdir)}
    kept: list[dict[str, Any]] = []
    for ev in _iter_events(jdir):
        if ev.get("event") in RELEVANT_EVENTS:
            kept.append(ev)
    kept.sort(key=lambda e: e.get("timestamp", ""), reverse=True)
    slim = []
    for ev in kept[: max(1, min(limit, 200))]:
        d = {"event": ev.get("event"), "timestamp": ev.get("timestamp")}
        for k in ("StarSystem", "StationName", "Ship", "Commander", "Credits",
                  "Body", "BodyName", "StationType", "StarPos", "SystemAddress",
                  "Module", "SellItem", "BuyItem", "Count", "Price", "ShipType"):
            if k in ev:
                d[k] = ev[k]
        slim.append(d)
    return {"found": True, "journal_dir": str(jdir), "events": slim, "count": len(slim)}


def get_ship_purchase_history(journal_dir: Path | str | None = None,
                              ship_query: str | None = None) -> dict[str, Any]:
    """Your actual ship purchase history from journal events (ShipyardBuy/ShipyardSwap).

    Returns your real purchase prices, stations, systems, and timestamps.
    Useful for comparing current market prices vs what you actually paid.
    """
    jdir = Path(journal_dir) if journal_dir else resolve_journal_dir()
    if not jdir.exists():
        return {"found": False, "journal_dir": str(jdir)}
    purchases: list[dict[str, Any]] = []
    for ev in _iter_events(jdir):
        name = ev.get("event")
        if name in ("ShipyardBuy", "ShipyardSwap", "ShipyardSell"):
            ship = ev.get("ShipType") or ev.get("Ship") or ev.get("ShipType_Localised")
            if ship_query and ship_query.strip().lower() not in str(ship).lower():
                continue
            purchases.append({
                "event": name,
                "timestamp": ev.get("timestamp"),
                "ship": ship,
                "ship_localised": ev.get("ShipType_Localised"),
                "price": ev.get("Price") or ev.get("SellPrice") or ev.get("Cost"),
                "system": ev.get("StarSystem"),
                "station": ev.get("StationName"),
                "market_id": ev.get("MarketID"),
            })
    return {"found": True, "journal_dir": str(jdir), "count": len(purchases), "purchases": purchases}


def get_module_purchase_history(journal_dir: Path | str | None = None,
                                module_query: str | None = None) -> dict[str, Any]:
    """Your actual module purchase history from journal events (ModuleBuy/ModuleSell/ModuleRetrieve).

    Returns real purchase prices, stations, systems, timestamps — useful for
    comparing current outfitting prices vs what you actually paid.
    """
    jdir = Path(journal_dir) if journal_dir else resolve_journal_dir()
    if not jdir.exists():
        return {"found": False, "journal_dir": str(jdir)}
    purchases: list[dict[str, Any]] = []
    for ev in _iter_events(jdir):
        name = ev.get("event")
        if name in ("ModuleBuy", "ModuleSell", "ModuleRetrieve", "ModuleStore"):
            module = ev.get("Module") or ev.get("Item") or ev.get("Module_Localised")
            if module_query and module_query.strip().lower() not in str(module).lower():
                continue
            purchases.append({
                "event": name,
                "timestamp": ev.get("timestamp"),
                "module": module,
                "module_localised": ev.get("Module_Localised"),
                "price": ev.get("Price") or ev.get("BuyPrice") or ev.get("SellPrice") or ev.get("Cost"),
                "system": ev.get("StarSystem"),
                "station": ev.get("StationName"),
                "market_id": ev.get("MarketID"),
            })
    return {"found": True, "journal_dir": str(jdir), "count": len(purchases), "purchases": purchases}


CARGO_RACK_T_BY_CLASS = {1: 2, 2: 4, 3: 8, 4: 16, 5: 32, 6: 64, 7: 128, 8: 256}


def _read_aux(jdir: Path, name: str) -> dict[str, Any]:
    """Read a journal-folder JSON snapshot (Cargo/Market/Outfitting/...)."""
    path = jdir / name
    if not path.exists():
        return {"found": False, "file": name,
                "hint": f"{name} not present. Dock/open the relevant panel in-game to generate it."}
    try:
        with open(path, encoding="utf-8") as fh:
            return {"found": True, "file": name, "data": json.load(fh)}
    except (OSError, json.JSONDecodeError) as exc:
        return {"found": False, "file": name, "error": str(exc)[:200]}


def cargo_capacity_of_modules(modules: list[dict[str, Any]]) -> int:
    """Sum cargo-rack capacity from a Loadout modules list."""
    import re
    total = 0
    for m in modules or []:
        item = str(m.get("Item") or m.get("item") or "").lower()
        item_nospace = item.replace(" ", "")
        if "cargorack" in item_nospace:
            mm = re.search(r"size(\d)", item)
            if mm:
                size = int(mm.group(1))
                base = CARGO_RACK_T_BY_CLASS.get(size, 0)
                if "largecargorack" in item_nospace:
                    total += int(base * 1.5)
                else:
                    total += base
    return total


def get_cargo_hold(journal_dir: Path | str | None = None) -> dict[str, Any]:
    """Current cargo manifest (Cargo.json) + computed rack capacity."""
    jdir = Path(journal_dir) if journal_dir else resolve_journal_dir()
    if not jdir.exists():
        return {"found": False, "journal_dir": str(jdir)}
    cargo = _read_aux(jdir, "Cargo.json")
    loadout = get_loadout(jdir)
    capacity = cargo_capacity_of_modules(loadout.get("modules", [])) if loadout.get("found") else 0
    manifest = (cargo.get("data") or {}).get("Inventory", []) if cargo.get("found") else []
    used = sum(int(i.get("Count", 0)) for i in manifest if isinstance(i, dict))
    return {"found": True, "capacity_t": capacity, "used_t": used,
            "free_t": max(0, capacity - used), "inventory": manifest,
            "ship": loadout.get("ship"), "timestamp": (cargo.get("data") or {}).get("timestamp")}


def get_station_market(journal_dir: Path | str | None = None) -> dict[str, Any]:
    """Live station market from Market.json (what THIS docked station trades now)."""
    jdir = Path(journal_dir) if journal_dir else resolve_journal_dir()
    if not jdir.exists():
        return {"found": False, "journal_dir": str(jdir)}
    doc = _read_aux(jdir, "Market.json")
    if not doc.get("found"):
        return doc
    data = doc["data"]
    items = data.get("Items", []) if isinstance(data, dict) else []
    slim = [{"name": i.get("Name") or i.get("Name_Localised"), "buy": i.get("BuyPrice"),
             "sell": i.get("SellPrice"), "supply": i.get("Stock"),
             "supply_bracket": i.get("StockBracket"), "demand": i.get("Demand"),
             "demand_bracket": i.get("DemandBracket")}
            for i in items if isinstance(i, dict)]
    return {"found": True, "station": data.get("StationName"), "system": data.get("StarSystem"),
            "timestamp": data.get("timestamp"), "count": len(slim), "items": slim}


def get_station_outfitting(journal_dir: Path | str | None = None) -> dict[str, Any]:
    """Outfitting stock at current station (Outfitting.json + ModulesInfo.json)."""
    jdir = Path(journal_dir) if journal_dir else resolve_journal_dir()
    if not jdir.exists():
        return {"found": False, "journal_dir": str(jdir)}
    return {"found": True,
            "outfitting": _read_aux(jdir, "Outfitting.json"),
            "modules_info": _read_aux(jdir, "ModulesInfo.json")}


def get_station_shipyard(journal_dir: Path | str | None = None) -> dict[str, Any]:
    """Shipyard stock at current station (Shipyard.json)."""
    jdir = Path(journal_dir) if journal_dir else resolve_journal_dir()
    if not jdir.exists():
        return {"found": False, "journal_dir": str(jdir)}
    return {"found": True, "shipyard": _read_aux(jdir, "Shipyard.json")}


def get_odyssey_state(journal_dir: Path | str | None = None) -> dict[str, Any]:
    """On-foot state: Backpack/ShipLocker files + latest suit/loadout events."""
    jdir = Path(journal_dir) if journal_dir else resolve_journal_dir()
    if not jdir.exists():
        return {"found": False, "journal_dir": str(jdir)}
    suit = suit_loadout = None
    for ev in _iter_events(jdir):
        if ev.get("event") in ("SuitLoadout", "SwitchSuitLoadout"):
            suit_loadout = ev
        elif ev.get("event") == "CreateSuitLoadout":
            suit = ev
    return {"found": True,
            "backpack": _read_aux(jdir, "Backpack.json"),
            "ship_locker": _read_aux(jdir, "ShipLocker.json"),
            "last_suit_loadout": suit_loadout, "last_suit_event": suit}


def get_fleet_overview(journal_dir: Path | str | None = None) -> dict[str, Any]:
    """Every ship seen in Loadout events + computed cargo per ship (latest first)."""
    jdir = Path(journal_dir) if journal_dir else resolve_journal_dir()
    if not jdir.exists():
        return {"found": False, "journal_dir": str(jdir)}
    latest: dict[tuple, dict[str, Any]] = {}
    for ev in _iter_events(jdir):
        if ev.get("event") == "Loadout":
            key = (ev.get("Ship"), ev.get("ShipName"), ev.get("ShipIdent"))
            latest[key] = ev
    ships = []
    for (ship, name, ident), ev in sorted(latest.items(),
                                          key=lambda kv: kv[1].get("timestamp", ""),
                                          reverse=True):
        ships.append({"ship": ship, "name": name, "ident": ident,
                      "cargo_t": cargo_capacity_of_modules(
                          [{"Item": m.get("Item")} for m in ev.get("Modules", [])]),
                      "timestamp": ev.get("timestamp")})
    return {"found": True, "count": len(ships), "ships": ships}


def get_stored_ships(journal_dir: Path | str | None = None) -> dict[str, Any]:
    """Where each stored ship is + transfer cost/time (StoredShips events).

    Keyed by ShipID (stable per commander). A ship seen in ShipsHere is at
    that station; in ShipsRemote it sits at the listed system with the given
    transfer price/time. Latest sighting per ship wins.
    """
    jdir = Path(journal_dir) if journal_dir else resolve_journal_dir()
    if not jdir.exists():
        return {"found": False, "journal_dir": str(jdir)}
    seen: dict[Any, dict[str, Any]] = {}
    for ev in _iter_events(jdir):
        if ev.get("event") != "StoredShips":
            continue
        station, system = ev.get("StationName"), ev.get("StarSystem")
        for s in (ev.get("ShipsHere") or []):
            if isinstance(s, dict) and s.get("ShipID") is not None:
                seen[s["ShipID"]] = {"ship_id": s.get("ShipID"),
                                     "ship": s.get("ShipType"), "name": s.get("Name"),
                                     "station": station, "system": system,
                                     "here": True, "value": s.get("Value"),
                                     "timestamp": ev.get("timestamp")}
        for s in (ev.get("ShipsRemote") or []):
            if isinstance(s, dict) and s.get("ShipID") is not None:
                seen[s["ShipID"]] = {"ship_id": s.get("ShipID"),
                                     "ship": s.get("ShipType") or s.get("ShipType_Localised"),
                                     "name": s.get("Name"),
                                     "station": None,
                                     "system": s.get("StarSystem"),
                                     "here": False,
                                     "transfer_price": s.get("TransferPrice"),
                                     "transfer_time_s": s.get("TransferTime"),
                                     "value": s.get("Value"),
                                     "timestamp": ev.get("timestamp")}
    ships = sorted(seen.values(), key=lambda s: s.get("timestamp", ""), reverse=True)
    return {"found": True, "journal_dir": str(jdir),
            "count": len(ships), "ships": ships}


def get_wallet_summary(limit: int = 5000,
                       journal_dir: Path | str | None = None) -> dict[str, Any]:
    """Credits now + sums of recent trade/mission/carrier flows."""
    jdir = Path(journal_dir) if journal_dir else resolve_journal_dir()
    if not jdir.exists():
        return {"found": False, "journal_dir": str(jdir)}
    status = get_status(jdir)
    spent_buy = earned_sell = missions = 0
    n_buy = n_sell = n_missions = 0
    for i, ev in enumerate(_iter_events(jdir)):
        if i > limit * 20:
            break
        name = ev.get("event")
        if name == "MarketBuy":
            spent_buy += int(ev.get("TotalCost", 0) or 0)
            n_buy += 1
        elif name == "MarketSell":
            earned_sell += int(ev.get("TotalSale", 0) or 0)
            n_sell += 1
        elif name == "MissionCompleted":
            for k in ("Reward", "Donation"):
                if isinstance(ev.get(k), int):
                    missions += ev[k]
            n_missions += 1
    return {"found": True, "credits": status.get("credits"),
            "commander": status.get("commander"),
            "market_buy_total": spent_buy, "market_buy_events": n_buy,
            "market_sell_total": earned_sell, "market_sell_events": n_sell,
            "mission_rewards_total": missions, "mission_events": n_missions}


def get_colony_depot(journal_dir: Path | str | None = None) -> dict[str, Any]:
    """Latest ColonisationConstructionDepot event (colony build manifest).

    Returns the raw manifest rows (Name/RequiredAmount/ProvidedAmount/Payment)
    plus progress flags. Use logic.colonisation.summarise_depot for the
    scoreboard; returns found False when no claim/beacon exists yet.
    """
    jdir = Path(journal_dir) if journal_dir else resolve_journal_dir()
    if not jdir.exists():
        return {"found": False, "journal_dir": str(jdir)}
    latest: dict[str, Any] | None = None
    for ev in _iter_events(jdir):
        if ev.get("event") == "ColonisationConstructionDepot":
            latest = ev
    if not latest:
        return {"found": False, "journal_dir": str(jdir),
                "hint": "No ColonisationConstructionDepot event yet. "
                        "Register a claim, deploy the beacon, and dock at the colony ship."}
    return {"found": True, "journal_dir": str(jdir), "depot": latest}


def get_stored_modules(journal_dir: Path | str | None = None) -> dict[str, Any]:
    """Modules in storage across all visited stations (StoredModules events).

    Keeps the latest event per station (MarketID). Identity lives in the
    `Name` $symbol field (Name_Localised is often generic like "FSD"), so
    both are returned. Open outfitting/storage in-game to refresh a station.
    """
    jdir = Path(journal_dir) if journal_dir else resolve_journal_dir()
    if not jdir.exists():
        return {"found": False, "journal_dir": str(jdir)}
    latest: dict[Any, dict[str, Any]] = {}
    for ev in _iter_events(jdir):
        if ev.get("event") == "StoredModules":
            key = ev.get("MarketID") or (ev.get("StationName"), ev.get("StarSystem"))
            latest[key] = ev
    stations: list[dict[str, Any]] = []
    total = 0
    for ev in latest.values():
        items = []
        for it in ev.get("Items", []) or []:
            if not isinstance(it, dict):
                continue
            total += 1
            items.append({
                "symbol": it.get("Name"),
                "name": it.get("Name_Localised") or it.get("Name"),
                "hot": bool(it.get("Hot", False)),
                "transfer_cost": it.get("TransferCost"),
                "transfer_time_s": it.get("TransferTime"),
            })
        if items:
            stations.append({
                "station": ev.get("StationName"),
                "system": ev.get("StarSystem"),
                "timestamp": ev.get("timestamp"),
                "items": items,
            })
    stations.sort(key=lambda s: s["station"] or "")
    return {"found": True, "journal_dir": str(jdir),
            "stations_with_storage": len(stations), "modules_stored": total,
            "stations": stations}


def get_colony_progress(journal_dir: Path | str | None = None) -> dict[str, Any]:
    """Colony build progress: depot manifest + your contributions + pace/ETA.

    Depot ProvidedAmount counts EVERYONE's deliveries (open play); the
    Contributions list counts only yours. Summarised by logic.colonisation.
    """
    from ed_mcp.logic import colonisation as colony_logic
    jdir = Path(journal_dir) if journal_dir else resolve_journal_dir()
    if not jdir.exists():
        return {"found": False, "journal_dir": str(jdir)}
    depots = [ev for ev in _iter_events(jdir)
              if ev.get("event") == "ColonisationConstructionDepot"]
    contribs = [ev for ev in _iter_events(jdir)
                if ev.get("event") == "ColonisationContribution"]
    claims = [ev for ev in _iter_events(jdir)
              if ev.get("event") in ("ColonisationSystemClaim",
                                     "ColonisationBeaconDeployed")]
    latest_ts = ""
    for ev in _iter_events(jdir):
        if ev.get("timestamp", "") > latest_ts:
            latest_ts = ev.get("timestamp", "")
    out = colony_logic.summarise_progress(depots, contribs, claims,
                                          now_iso=latest_ts or None)
    out["journal_dir"] = str(jdir)
    return out


def get_orbital_station_progress(journal_dir: Path | str | None = None) -> dict[str, Any]:
    """Orbital station construction progress from journals.

    Reads OrbitalStationConstructionDepot events (whole-construction-site
    manifest, all haulers) plus OrbitalStationContribution events (yours only).

    CP System (per Elite Dangerous wiki):
    - CP is a currency earned as REWARDS when facilities complete
    - Initial colony (Planetary Port) gives 10 CP reward
    - CP is SPENT to start new facility constructions
    - Dodec costs 6 CP (first Tier 3 orbital)
    """
    from ed_mcp.logic import colonisation as colony_logic
    jdir = Path(journal_dir) if journal_dir else resolve_journal_dir()
    if not jdir.exists():
        return {"found": False, "journal_dir": str(jdir)}

    depots = [ev for ev in _iter_events(jdir)
              if ev.get("event") == "OrbitalStationConstructionDepot"]
    contribs = [ev for ev in _iter_events(jdir)
                if ev.get("event") == "OrbitalStationContribution"]
    claims = [ev for ev in _iter_events(jdir)
              if ev.get("event") in ("ColonisationSystemClaim",
                                     "ColonisationBeaconDeployed")]

    # Check if initial colony (Planetary Port) is complete for starting CP
    colony_depots = [ev for ev in _iter_events(jdir)
                     if ev.get("event") == "ColonisationConstructionDepot"]
    colony_complete = any(d.get("ConstructionComplete", False) for d in colony_depots)

    # Track completed orbital facilities from depot events
    built_facilities = []
    if colony_complete:
        built_facilities.append("Planetary Port")

    # Check for completed orbital constructions
    for d in depots:
        if d.get("ConstructionComplete", False):
            # Would need to parse facility name from depot event
            # For now, we can't determine which facility from depot alone
            pass

    # Starting CP balance: 10 CP from Planetary Port completion
    cp_balance = 10 if colony_complete else 0

    latest_ts = ""
    for ev in _iter_events(jdir):
        if ev.get("timestamp", "") > latest_ts:
            latest_ts = ev.get("timestamp", "")

    out = colony_logic.summarise_orbital_progress(
        depots, contribs, claims,
        built_facilities=built_facilities,
        cp_balance=cp_balance,
        now_iso=latest_ts or None
    )
    out["journal_dir"] = str(jdir)
    return out


def get_exobiology_samples(
    journal_dir: Path | str | None = None,
    system_name: str | None = None,
) -> dict[str, Any]:
    """Exobiology sample status from local journals + EDSM estimated values.

    Returns per-system (or single system) exobiology data:
    - FSS complete (all bodies found = samples discoverable)
    - Organic scans logged (ScanOrganic events)
    - DSS mapped bodies (SAAScanComplete)
    - Estimated turn-in value from EDSM (when FSS complete)
    - Community-discovered flag (FSSAllBodiesFound seen in journals OR EDSM bodyCount > 0)

    If system_name is provided, returns data for that system only.
    Otherwise returns all systems with exobiology activity.
    """
    from ed_mcp.providers import edsm as edsm_p
    jdir = Path(journal_dir) if journal_dir else resolve_journal_dir()
    if not jdir.exists():
        return {"found": False, "journal_dir": str(jdir)}

    # Collect exobiology-related events
    fss_complete: dict[str, dict[str, Any]] = {}
    organic_scans: dict[str, list[dict[str, Any]]] = {}
    dss_mapped: dict[str, int] = {}
    visits: dict[str, int] = {}

    for ev in _iter_events(jdir):
        name = ev.get("event")
        sys = ev.get("StarSystem") or ev.get("SystemName") or ev.get("System")
        if not sys:
            continue

        if name == "FSDJump" or name == "Location" or name == "Docked" or name == "SupercruiseExit":
            visits[sys] = visits.get(sys, 0) + 1

        elif name == "FSSAllBodiesFound":
            # Full system scan complete = all bodies found, exobiology samples available
            fss_complete[sys] = {
                "timestamp": ev.get("timestamp"),
                "body_count": ev.get("BodyCount"),
                "progress": 1.0,
            }

        elif name == "ScanOrganic":
            # Organic life scanned
            if sys not in organic_scans:
                organic_scans[sys] = []
            organic_scans[sys].append({
                "body": ev.get("BodyName"),
                "genus": ev.get("Genus"),
                "species": ev.get("Species"),
                "variant": ev.get("Variant"),
                "was_logged": ev.get("WasLogged", False),
                "timestamp": ev.get("timestamp"),
            })

        elif name == "SAAScanComplete":
            # Detailed Surface Scanner complete
            dss_mapped[sys] = dss_mapped.get(sys, 0) + 1

    # If filtering to one system, only process that one
    systems_to_process = [system_name] if system_name else list(
        set(list(fss_complete.keys()) + list(organic_scans.keys()) + list(dss_mapped.keys()) + list(visits.keys()))
    )

    results = []
    for sys in systems_to_process:
        if not sys:
            continue

        fss = fss_complete.get(sys, {})
        organics = organic_scans.get(sys, [])
        dss = dss_mapped.get(sys, 0)
        visit_count = visits.get(sys, 0)

        # Determine status
        has_fss_complete = sys in fss_complete
        has_organics = len(organics) > 0
        has_dss = dss > 0
        has_visits = visit_count > 0

        if has_fss_complete:
            status = "FSS_COMPLETE"
        elif has_organics:
            status = "ORGANICS_FOUND"
        elif has_dss:
            status = "DSS_MAPPED"
        elif has_visits:
            status = "VISITED"
        else:
            status = "UNKNOWN"

        # Community discovered: FSSAllBodiesFound in journals OR EDSM has body data
        community_discovered = has_fss_complete

        # Get EDSM estimated value if FSS complete
        estimated_value = None
        if has_fss_complete or (not system_name and has_visits):
            try:
                value_data = edsm_p.system_estimated_value(sys)
                if isinstance(value_data, dict) and "estimatedValue" in value_data:
                    estimated_value = value_data["estimatedValue"]
                elif isinstance(value_data, (int, float)):
                    estimated_value = value_data
            except Exception:
                estimated_value = None

        # Also check EDSM for body catalog (community discovery proxy)
        edsm_body_count = None
        if not community_discovered:
            try:
                catalog = edsm_p.system_bodies(sys)
                bodies = catalog.get("bodies", []) if isinstance(catalog, dict) else []
                if bodies:
                    community_discovered = True
                    edsm_body_count = len(bodies)
            except Exception:
                pass

        result = {
            "system": sys,
            "status": status,
            "fss_complete": has_fss_complete,
            "fss_timestamp": fss.get("timestamp"),
            "fss_body_count": fss.get("body_count"),
            "organic_scans": organics,
            "organic_count": len(organics),
            "dss_mapped_count": dss,
            "visit_count": visit_count,
            "community_discovered": community_discovered,
            "edsm_body_count": edsm_body_count,
            "estimated_turn_in_credits": estimated_value,
        }
        results.append(result)

    if system_name:
        return {"found": True, "system": system_name, "data": results[0] if results else None}
    return {"found": True, "journal_dir": str(jdir), "count": len(results), "samples": results}
