"""Tests for colony scoreboard, module acquisition flags, station slimming."""
from ed_mcp.logic.colonisation import (
    summarise_depot,
    summarise_progress,
    summarise_orbital_depot,
    summarise_orbital_progress,
    get_facility_by_name,
    get_facilities_by_tier,
    calculate_cp_cost,
    get_next_orbital_tier,
    ORBITAL_FACILITIES,
    PLANETARY_FACILITIES,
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


# --- Orbital station CP system tests ---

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


def test_orbital_facility_definitions():
    assert len(ORBITAL_FACILITIES) == 14  # 9 Tier 1 + 2 Tier 2 + 3 Tier 3
    assert len(PLANETARY_FACILITIES) == 13  # 9 Tier 1 + 3 Tier 2 + 1 Tier 3

    # Check Tier 1 outposts
    tier1 = get_facilities_by_tier(1, orbital=True)
    assert len(tier1) == 9
    assert tier1[0]["name"] == "Commercial Outpost"
    assert tier1[0]["cp_cost_first"] == 1
    assert tier1[0]["cp_reward"] == 0

    # Check Tier 2
    tier2 = get_facilities_by_tier(2, orbital=True)
    assert len(tier2) == 2
    coriolis = next(f for f in tier2 if f["class"] == "Coriolis")
    assert coriolis["cp_cost_first"] == 3
    assert coriolis["cp_reward"] == 1

    # Check Tier 3
    tier3 = get_facilities_by_tier(3, orbital=True)
    assert len(tier3) == 3
    dodec = next(f for f in tier3 if f["class"] == "Dodec")
    assert dodec["cp_cost_first"] == 6
    assert dodec["cp_reward"] == 8


def test_get_facility_by_name():
    dodec = get_facility_by_name("Dodec", ORBITAL_FACILITIES)
    assert dodec is not None
    assert dodec["class"] == "Dodec"
    assert dodec["cp_cost_first"] == 6

    occulus = get_facility_by_name("Ocellus", ORBITAL_FACILITIES)
    assert occulus is not None
    assert occulus["class"] == "Ocellus"

    planetary_port = get_facility_by_name("Planetary Port", PLANETARY_FACILITIES)
    assert planetary_port is not None
    assert planetary_port["cp_reward"] == 10


def test_calculate_cp_cost():
    dodec = get_facility_by_name("Dodec", ORBITAL_FACILITIES)
    # First Dodec costs 6 CP
    assert calculate_cp_cost(dodec, 0) == 6
    # Second Tier 3 station costs 6 + 6 = 12 CP
    assert calculate_cp_cost(dodec, 1) == 12
    # Third costs 18 CP
    assert calculate_cp_cost(dodec, 2) == 18

    coriolis = get_facility_by_name("Coriolis", ORBITAL_FACILITIES)
    # First Coriolis costs 3 CP
    assert calculate_cp_cost(coriolis, 0) == 3
    # Second Tier 2 costs 3 + 2 = 5
    assert calculate_cp_cost(coriolis, 1) == 5


def test_get_next_orbital_tier():
    # With 10 CP (after Planetary Port), can afford Tier 3
    affordable = get_next_orbital_tier(10, [])
    dodec = next(f for f in affordable if f["class"] == "Dodec")
    assert dodec["can_afford"] is True
    assert dodec["cp_cost"] == 6

    occulus = next(f for f in affordable if f["class"] == "Ocellus")
    assert occulus["can_afford"] is True

    # With 2 CP, can only afford Tier 1
    affordable2 = get_next_orbital_tier(2, [])
    tier1_affordable = [f for f in affordable2 if f["can_afford"] and f["tier"] == 1]
    assert len(tier1_affordable) == 9  # All Tier 1 cost 1 CP

    tier3_affordable = [f for f in affordable2 if f["tier"] == 3]
    assert all(not f["can_afford"] for f in tier3_affordable)


def test_summarise_orbital_depot():
    board = summarise_orbital_depot(_orbital_depot())
    assert board["total_required"] == 115000
    assert board["total_provided"] == 28750
    assert board["total_remaining"] == 86250
    assert board["overall_pct"] == 25.0
    # NOTE: No more total_cp_earned - CP is not per tonne
    assert "total_cp_earned" not in board
    assert board["lines_total"] == 5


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
    # After initial Planetary Port (10 CP reward), no facilities built yet
    out = summarise_orbital_progress(depots, contribs, claims,
                                     built_facilities=["Planetary Port"],
                                     cp_balance=10,
                                     now_iso="2026-12-11T10:00:00Z")
    assert out["found"] is True
    assert out["claimed_system"] == "Col 359 Sector IZ-T a20-2"
    assert out["your_contributed_t"] == 3500

    # Check CP system
    cp_sys = out["cp_system"]
    assert cp_sys["cp_balance"] == 10
    assert "Planetary Port" in cp_sys["built_facilities"]
    # Can afford Tier 3 (6 CP each)
    affordable = cp_sys["affordable_facilities"]
    dodec = next(f for f in affordable if f["class"] == "Dodec")
    assert dodec["can_afford"] is True
    assert dodec["cp_cost"] == 6