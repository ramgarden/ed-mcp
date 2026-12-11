"""Tests for colony scoreboard, module acquisition flags, station slimming."""
from ed_mcp.logic.colonisation import (
    summarise_depot,
    summarise_progress,
    summarise_orbital_depot,
    summarise_orbital_progress,
    get_orbital_tier_by_cp,
    get_next_orbital_tier,
    ORBITAL_STATION_TIERS,
)
from ed_mcp.logic.trade import (
    label_stored_symbol,
    match_module,
    match_multi_supply,
    match_stored,
    slim_station,
)
from ed_mcp.providers import journal as journal_p


def _depot():
    return {
        "timestamp": "2026-10-06T19:36:56Z",
        "event": "ColonisationConstructionDepot",
        "ConstructionProgress": 0.033707,
        "ConstructionComplete": False,
        "ConstructionFailed": False,
        "ResourcesRequired": [
            {"Name": "$steel_name;", "Name_Localised": "Steel",
             "RequiredAmount": 6660, "ProvidedAmount": 368, "Payment": 5057},
            {"Name": "$semiconductors_name;", "Name_Localised": "Semiconductors",
             "RequiredAmount": 68, "ProvidedAmount": 68, "Payment": 1526},
            {"Name": "$cmmcomposite_name;", "Name_Localised": "CMM Composite",
             "RequiredAmount": 4508, "ProvidedAmount": 0, "Payment": 6788},
        ],
    }


def test_summarise_depot_totals_and_order():
    board = summarise_depot(_depot())
    assert board["total_required"] == 6660 + 68 + 4508
    assert board["total_provided"] == 368 + 68
    assert board["lines_complete"] == 1
    assert board["complete"] is False
    # least-complete first: CMM (0%) before Steel (5.5%) before Semis (100%)
    names = [r["commodity"] for r in board["resources"]]
    assert names == ["CMM Composite", "Steel", "Semiconductors"]
    steel = next(r for r in board["resources"] if r["commodity"] == "Steel")
    assert steel["remaining"] == 6660 - 368


def test_summarise_progress_pace_and_eta():
    depots = [_depot()]
    contribs = [
        {"timestamp": "2026-10-06T20:00:00Z", "event": "ColonisationContribution",
         "Contributions": [{"Name_Localised": "Steel", "Amount": 368}]},
        {"timestamp": "2026-10-07T20:00:00Z", "event": "ColonisationContribution",
         "Contributions": [{"Name_Localised": "Steel", "Amount": 368}]},
    ]
    claims = [{"timestamp": "2026-10-06T19:00:00Z",
               "event": "ColonisationSystemClaim", "StarSystem": "Col 359 Sector IZ-T a20-2"}]
    out = summarise_progress(depots, contribs, claims, now_iso="2026-10-08T20:00:00Z")
    assert out["found"] is True
    assert out["claimed_system"] == "Col 359 Sector IZ-T a20-2"
    assert out["your_contributed_t"] == 736
    # fixture depot shows less provided than these contributions (open-play
    # depot vs local contributions); others floor at zero, never negative
    assert out["others_contributed_t"] == 0
    assert out["total_remaining"] == (6660 + 68 + 4508) - (368 + 68)
    assert out["eta_days"] > 0 and out["needed_pace_t_per_day"] > 0
    empty = summarise_progress([], [], [])
    assert empty["found"] is False


def test_match_module_acquisition_flags():
    results = [{
        "name": "Oshii Town", "system_name": "R CrA Sector UE-Y b1-2",
        "distance": 19.0, "large_pads": 4, "outfitting_updated_at": "x",
        "modules": [
            {"category": "standard", "class": 6,
             "ed_symbol": "Int_PowerDistributor_Size6_Class5",
             "name": "Power Distributor", "price": 3475690, "rating": "A"},
            {"category": "mercgear", "class": 6,
             "ed_symbol": "Int_PowerDistributor_Size6_Class5",
             "name": "Support Focused Power Distributor",
             "price": 3475690, "rating": "A"},
        ],
    }]
    hits = match_module(results, "power distributor")
    assert len(hits) == 1
    assert hits[0]["match_count"] == 2
    assert hits[0]["has_special_acquisition"] is True
    acqs = {h["acquisition"] for h in hits[0]["matches"]}
    assert acqs == {"credits", "special"}
    # standard_only drops the mercgear entry
    hits_std = match_module(results, "power distributor", standard_only=True)
    assert hits_std[0]["match_count"] == 1
    assert hits_std[0]["has_special_acquisition"] is False


def test_slim_station_flags_colonisation_and_pads():
    rec = {
        "name": "Birdseye Horizons", "system_name": "Kaus Media",
        "type": "Outpost", "distance": 4.9, "distance_to_arrival": 100,
        "large_pads": 0, "has_large_pad": False, "is_planetary": False,
        "has_market": True, "has_outfitting": False, "has_shipyard": False,
        "services": [{"name": "Dock"}, {"name": "System Colonisation"}],
        "system_population": 383943, "updated_at": "t", "market_updated_at": "m",
        "outfitting_updated_at": None,
    }
    slim = slim_station(rec)
    assert slim["system"] == "Kaus Media"  # full name preserved for paste
    assert slim["has_colonisation_contact"] is True
    assert slim["has_large_pad"] is False
    assert slim["services"] == ["Dock", "System Colonisation"]


def test_label_stored_symbol():
    assert label_stored_symbol("$int_hyperdrive_size2_class1_name;") == "2E hyperdrive"
    assert label_stored_symbol("$int_powerdistributor_size7_class5_name;") == "7A powerdistributor"
    assert label_stored_symbol(None) == ""
    assert label_stored_symbol("weird") == "weird"


def test_match_stored_flags_owned():
    stations = [{
        "station": "Bushkov City", "system": "HIP 48391", "timestamp": "t",
        "items": [
            {"symbol": "$int_hyperdrive_size2_class1_name;",
             "name": "FSD", "hot": False, "transfer_cost": 0,
             "transfer_time_s": 0},
            {"symbol": "$int_powerdistributor_size7_class5_name;",
             "name": "Power Distributor", "hot": False,
             "transfer_cost": 100, "transfer_time_s": 60},
        ],
    }]
    hits = match_stored(stations, "power distributor")
    assert len(hits) == 1
    assert hits[0]["match_count"] == 1
    assert hits[0]["matches"][0]["acquisition"] == "owned"
    assert match_stored(stations, "shield generator") == []


def test_get_stored_modules_journal(tmp_path):
    import json
    ev1 = {"timestamp": "2026-01-01T00:00:00Z", "event": "StoredModules",
           "MarketID": 1, "StationName": "Mawson Dock", "StarSystem": "Dromi",
           "Items": []}
    ev2 = {"timestamp": "2026-01-02T00:00:00Z", "event": "StoredModules",
           "MarketID": 2, "StationName": "Bushkov City",
           "StarSystem": "HIP 48391",
           "Items": [{"Name": "$int_hyperdrive_size2_class1_name;",
                      "Name_Localised": "FSD", "Hot": False,
                      "TransferCost": 0, "TransferTime": 0}]}
    with open(tmp_path / "Journal.2026-01-01.log", "w", encoding="utf-8") as fh:
        fh.write(json.dumps(ev1) + "\n" + json.dumps(ev2) + "\n")
    got = journal_p.get_stored_modules(tmp_path)
    assert got["found"] is True
    assert got["modules_stored"] == 1
    assert got["stations"][0]["system"] == "HIP 48391"


def _station(name, system, dist, mkt, **kw):
    rec = {"id": name, "name": name, "system_name": system, "distance": dist,
           "type": "Coriolis Starport", "is_planetary": False,
           "has_large_pad": True, "market": mkt,
           "market_updated_at": "t"}
    rec.update(kw)
    return rec


def _mkt(*rows):
    return [{"commodity": c, "supply": s, "buy_price": 1, "sell_price": 1}
            for c, s in rows]


def test_match_multi_supply_full_cover_first():
    results = [
        _station("Near", "Sys A", 10.0, _mkt(("Steel", 5000), ("Titanium", 100))),
        _station("Far", "Sys B", 25.0, _mkt(("Steel", 5000), ("Titanium", 5000))),
        _station("Dirt", "Sys C", 5.0, _mkt(("Steel", 5000), ("Titanium", 5000)),
                 is_planetary=True, type="Planetary Outpost"),
    ]
    hits = match_multi_supply(results, {"Steel": 2000, "Titanium": 2000})
    assert [h["station"] for h in hits] == ["Dirt", "Far", "Near"]
    assert hits[0]["full_cover"] is True
    assert hits[2]["covered"] == 1
    hits_orb = match_multi_supply(results, {"Steel": 2000, "Titanium": 2000},
                                  orbital_only=True)
    assert [h["station"] for h in hits_orb] == ["Far", "Near"]
    # large_pad_only drops pad-less stations
    hits_pad = match_multi_supply(
        [_station("NoPad", "Sys D", 1.0, _mkt(("Steel", 9000), ("Titanium", 9000)),
                  has_large_pad=False)],
        {"Steel": 2000, "Titanium": 2000}, large_pad_only=True)
    assert hits_pad == []


# --- Orbital station tests ---

def _orbital_depot():
    return {
        "timestamp": "2026-12-11T10:00:00Z",
        "event": "OrbitalStationConstructionDepot",
        "ConstructionProgress": 0.25,
        "ConstructionComplete": False,
        "ConstructionFailed": False,
        "ResourcesRequired": [
            {"Name": "Steel", "Name_Localised": "Steel", "RequiredAmount": 50000, "ProvidedAmount": 12500, "Payment": 5000},
            {"Name": "Titanium", "Name_Localised": "Titanium", "RequiredAmount": 30000, "ProvidedAmount": 7500, "Payment": 6000},
            {"Name": "Aluminium", "Name_Localised": "Aluminium", "RequiredAmount": 20000, "ProvidedAmount": 5000, "Payment": 3500},
            {"Name": "Polymers", "Name_Localised": "Polymers", "RequiredAmount": 10000, "ProvidedAmount": 2500, "Payment": 800},
            {"Name": "Construction Components", "Name_Localised": "Construction Components", "RequiredAmount": 5000, "ProvidedAmount": 1250, "Payment": 15000},
        ],
    }


def test_orbital_tier_definitions():
    assert len(ORBITAL_STATION_TIERS) == 4
    assert ORBITAL_STATION_TIERS[0]["tier"] == 1
    assert ORBITAL_STATION_TIERS[0]["name"] == "Orbital Port"
    assert ORBITAL_STATION_TIERS[0]["class"] == "Orbis"
    assert ORBITAL_STATION_TIERS[0]["cp_target"] == 50000
    assert ORBITAL_STATION_TIERS[3]["tier"] == 4
    assert ORBITAL_STATION_TIERS[3]["name"] == "Dodec Starport"
    assert ORBITAL_STATION_TIERS[3]["class"] == "Dodec"
    assert ORBITAL_STATION_TIERS[3]["cp_target"] == 600000


def test_get_orbital_tier_by_cp():
    # Before tier 1
    assert get_orbital_tier_by_cp(0) is None
    assert get_orbital_tier_by_cp(25000) is None
    # Tier 1 complete
    tier = get_orbital_tier_by_cp(50000)
    assert tier is not None and tier["tier"] == 1
    # Tier 2 range
    tier = get_orbital_tier_by_cp(100000)
    assert tier is not None and tier["tier"] == 1
    tier = get_orbital_tier_by_cp(150000)
    assert tier is not None and tier["tier"] == 2
    # Tier 3 range
    tier = get_orbital_tier_by_cp(300000)
    assert tier is not None and tier["tier"] == 3
    # Tier 4 (Dodec)
    tier = get_orbital_tier_by_cp(600000)
    assert tier is not None and tier["tier"] == 4
    assert tier["class"] == "Dodec"
    # Beyond Dodec
    tier = get_orbital_tier_by_cp(800000)
    assert tier is not None and tier["tier"] == 4


def test_get_next_orbital_tier():
    # Not started
    next_t = get_next_orbital_tier(None)
    assert next_t is not None and next_t["tier"] == 1
    # After tier 1
    next_t = get_next_orbital_tier(1)
    assert next_t is not None and next_t["tier"] == 2
    # After tier 2
    next_t = get_next_orbital_tier(2)
    assert next_t is not None and next_t["tier"] == 3
    # After tier 3
    next_t = get_next_orbital_tier(3)
    assert next_t is not None and next_t["tier"] == 4
    # After tier 4 (complete)
    next_t = get_next_orbital_tier(4)
    assert next_t is None


def test_summarise_orbital_depot():
    board = summarise_orbital_depot(_orbital_depot())
    assert board["total_required"] == 115000
    assert board["total_provided"] == 28750
    assert board["total_remaining"] == 86250
    assert board["overall_pct"] == 25.0
    assert board["total_cp_earned"] == 28750
    assert board["lines_total"] == 5
    assert board["lines_complete"] == 0
    # Check CP earned per commodity
    steel = next(r for r in board["resources"] if r["commodity"] == "Steel")
    assert steel["cp_earned"] == 12500
    assert steel["remaining"] == 37500


def test_summarise_orbital_progress():
    depots = [_orbital_depot()]
    contribs = [
        {"timestamp": "2026-12-10T10:00:00Z", "event": "OrbitalStationContribution",
         "Contributions": [{"Name": "Steel", "Amount": 1000}, {"Name": "Titanium", "Amount": 500}]},
        {"timestamp": "2026-12-11T08:00:00Z", "event": "OrbitalStationContribution",
         "Contributions": [{"Name": "Steel", "Amount": 2000}]},
    ]
    claims = [
        {"timestamp": "2026-10-06T17:45:47Z", "event": "ColonisationSystemClaim", "StarSystem": "Col 359 Sector IZ-T a20-2"},
        {"timestamp": "2026-10-06T18:11:35Z", "event": "ColonisationBeaconDeployed"},
    ]
    out = summarise_orbital_progress(depots, contribs, claims, now_iso="2026-12-11T10:00:00Z")
    assert out["found"] is True
    assert out["claimed_system"] == "Col 359 Sector IZ-T a20-2"
    assert out["your_contributed_t"] == 3500
    assert out["total_cp_earned"] == 28750
    # Orbital station specific fields
    orbital = out["orbital_station"]
    assert orbital["current_tier"] == 0  # Not yet reached tier 1 (50k CP)
    assert orbital["current_tier_name"] == "Not Started"
    assert orbital["next_tier"] == 1
    assert orbital["next_tier_name"] == "Orbital Port"
    assert orbital["next_tier_class"] == "Orbis"
    assert orbital["cp_to_next_tier"] == 21250  # 50000 - 28750
    assert orbital["is_dodec"] is False
    # Check all tiers present
    assert len(orbital["tiers"]) == 4


def test_summarise_orbital_progress_tier_2():
    """Test orbital progress when tier 1 is complete (50k+ CP)."""
    depot = _orbital_depot()
    # Increase provided amounts to reach tier 2
    for r in depot["ResourcesRequired"]:
        r["ProvidedAmount"] = int(r["RequiredAmount"] * 0.6)  # 60% = 69000 CP
    depots = [depot]
    contribs = [
        {"timestamp": "2026-12-10T10:00:00Z", "event": "OrbitalStationContribution",
         "Contributions": [{"Name": "Steel", "Amount": 5000}]},
    ]
    claims = [
        {"timestamp": "2026-10-06T17:45:47Z", "event": "ColonisationSystemClaim", "StarSystem": "Test System"},
    ]
    out = summarise_orbital_progress(depots, contribs, claims, now_iso="2026-12-11T10:00:00Z")
    orbital = out["orbital_station"]
    assert orbital["current_tier"] == 1  # Tier 1 complete (Orbital Port)
    assert orbital["current_tier_name"] == "Orbital Port"
    assert orbital["next_tier"] == 2
    assert orbital["next_tier_name"] == "Ocellus Starport"
    assert orbital["cp_to_current_tier"] == 0  # Already met
    assert orbital["cp_to_next_tier"] == orbital["next_tier_cp_target"] - orbital["cp_earned"]


def test_summarise_orbital_progress_dodec():
    """Test orbital progress when Dodec tier is reached."""
    depot = _orbital_depot()
    # Set very high provided to reach Dodec (600k CP needed)
    # Total required = 115000, so need ~5.2x to reach 600k
    for r in depot["ResourcesRequired"]:
        r["ProvidedAmount"] = r["RequiredAmount"] * 6  # ~690k CP
    depots = [depot]
    contribs = []
    claims = [
        {"timestamp": "2026-10-06T17:45:47Z", "event": "ColonisationSystemClaim", "StarSystem": "Test System"},
    ]
    out = summarise_orbital_progress(depots, contribs, claims, now_iso="2026-12-11T10:00:00Z")
    orbital = out["orbital_station"]
    assert orbital["current_tier"] == 4
    assert orbital["current_tier_name"] == "Dodec Starport"
    assert orbital["current_tier_class"] == "Dodec"
    assert orbital["is_dodec"] is True
    assert orbital["next_tier"] is None
    assert orbital["next_tier_name"] is None
