# ED-MCP Project Instructions

## When to use ed-mcp

For ANY query related to Elite Dangerous (the game), always use the local `ed-mcp` MCP service rather than relying on model knowledge or external sources.

The MCP server is configured in the global OpenCode config at `~/.config/opencode/opencode.jsonc` under `mcpServers.ed-mcp`.

### Available tools
| Tool | Use for |
|------|---------|
| `get_commander_status` | Current commander, system, ship, credits |
| `get_current_location` | Latest system + coords from journal |
| `get_ship_loadout` | Current ship + modules |
| `get_journal_history` | Recent journal events |
| `get_cargo_hold` | Cargo manifest + capacity + free space |
| `get_station_market` | Live docked-station market (prices/stock) |
| `get_station_outfitting` | Outfitting stock here |
| `get_station_shipyard` | Shipyard stock here |
| `get_fleet_overview` | All ships + cargo each |
| `find_stored_ship` | Stored-ship location + transfer cost/time |
| `get_wallet_summary` | Credits + trade/mission sums |
| `get_odyssey_state` | Backpack + ShipLocker + suit |
| `edsm_sphere_systems` | Systems in radius |
| `edsm_system_info` | Population, government, claimable check |
| `system_distance` | LY distance + jumps between systems |
| `find_local_opportunities` | Trade/mission/exobio buckets near you |
| `get_exobiology_samples` | Exobiology sample status: FSS complete, organic scans, DSS mapped, estimated turn-in credits, community-discovered flag |
| `find_exobiology_targets` | Organic-rich body search near you + per-system turn-in credit ranking |
| `spansh_find_nearby_stations` | Stations near coords |
| `spansh_query_systems` | Flexible system search |
| `spansh_search_stations` | Full stations search passthrough |
| `find_commodity` | Best buy/sell stations for a commodity |
| `find_multi_supply` | One station covering a whole shopping list (min supply each) |
| `find_module` | Stations selling a module (acquisition flags: credits vs special) |
| `get_stored_modules` | Your stored modules per station (transfer instead of buying) |
| `find_ship` | Stations selling a ship |
| `spansh_search_bodies` | Exploration bodies search |
| `inara_search_nearest` | Nearest stations via Inara API |
| `inara_website_search` | Inara web links, no key |
| `eddn_live_sample` | Live EDDN data |
| `find_colonisation_candidates` | Zero-pop claimable systems |
| `get_colony_progress` | Depot manifest + delivered/remaining + % from journals |
| `get_orbital_station_progress` | Orbital station tier progress, CP earned, next tier commodities |
| `get_orbital_station_shopping_list` | Next tier commodities + nearby stations selling them |
| `station_services` | Services/pads/market for a named station (disambiguate by system) |
| `get_exploration_log` | Survey ledger per system (COMPLETE/PARTIAL/VISITED) |
| `system_scan_status` | Community catalog + value + your row for one system |
| `find_search_backlog` | Nearby systems you have not fully scanned |
| `build_cargo_shopping_list` | Anaconda max-cargo modules + stations |

### Key data sources
- Local journal files: `%USERPROFILE%\Saved Games\Frontier Developments\Elite Dangerous`
- EDSM API, Spansh API, Inara API (INARA_API_KEY needed), EDDN relay

### Notes
- Journal tools always use the player's local files — each user's instance reads their own journals
- The MCP server runs locally; it does not expose journals over the network
- For material/commodity queries, check market data via Spansh or EDDN
- For station/outfitting queries, prefer Spansh over EDSM
- Always return the FULL system name (e.g. `Col 359 Sector IZ-T a20-2`, not `IZ-T a20-2`) so it can be copy-pasted into the game's galaxy map search
- Promote one-off scripts into the service: whenever you hand-write a throwaway query script against ed-mcp providers/Spansh/EDSM to answer something, turn it into a proper MCP tool (pure logic in `logic/`, thin tool wrapper in `server.py`) with offline unit tests, update README + AGENTS.md tool tables, and commit + push. Never leave repeated query patterns as scratch files.

## Live-query cookbook (how to answer gameplay questions)

When the MCP server isn't reachable but the repo venv is, query providers directly
with `.venv/Scripts/python.exe`. Journal dir resolves itself via
`journal.resolve_journal_dir()` (`%USERPROFILE%\Saved Games\Frontier Developments\Elite Dangerous`).

```python
from ed_mcp.providers import journal as j, spansh, edsm
j.get_status()           # commander, credits, ship
j.get_location()         # system / station / latest event + timestamp
j.get_cargo_hold()       # used_t / free_t / inventory (Name, Name_Localised, Count)
j.get_station_market()   # live docked-station market; timestamp = freshness proof
j.get_colony_progress()  # depot manifest: required/provided/remaining per commodity + pace/ETA
j.get_wallet_summary()   # credits + market buy/sell totals
edsm.system_info("HIP 90994")  # coords for distance math / Spansh sorts
```

Spansh station search near a point (coords from `edsm.system_info` or journals):
```python
SITE = {"x": -22.28125, "y": -42.65625, "z": 344.65625}  # Col 359 Sector IZ-T a20-2
p = spansh.search_stations(
    filters={"has_market": {"value": [1]}, "has_large_pad": {"value": [1]}},
    sorts=[{"distance": {"direction": "asc", "distance": SITE}}], page=1, size=100)
```

### Gotchas learned the hard way
- `Market.json` commodity rows use **lowercase** keys: `name` / `buy` / `sell` / `supply` / `demand`
  (NOT `Name_Localised`/`Stock`/`SellPrice` — those are journal-event keys, e.g. `MarketBuy.BuyPrice`).
- Unlocalised installs render names as `$steel_name;` — strip `$`/`_name;` and compare spaceless-lowercase.
- MarketBuy/MarketSell journal events carry NO station/system — track them from surrounding
  `Location`/`Docked`/`FSDJump` events while iterating chronologically.
- Spansh `demand: 1` rows are phantoms (stale snapshots), never size a load from them.
  Treat any Spansh price older than ~1 week as a rumor: verify in-game before filling the hold.
- Bindings live at `%LOCALAPPDATA%\Frontier Developments\Elite Dangerous\Options\Bindings\Custom.*.binds`
  (XML; `Primary Device=... Key=...` per action). I can read them, and type text via a
  countdown SendKeys script — but never drive the galaxy-map UI blind (no screen/OCR loop),
  and never automate while the player is away (Frontier prohibits unattended automation).

### Standing gameplay rules (enforce every session)
1. A price only counts if seen **live in-game today** (journal `Market.json` timestamp or player confirm).
2. New loop ⇒ test with a small quantity first (10t proves the price; 400t assumes it).
3. Colony shopping: `get_colony_progress().remaining` ∩ docked-station `supply`, capped by `cargo.free_t`.
4. Refuel rule: supply stations must be true starports (or in-system hops) within one tank leg.
5. **Pad-size check every time.** Before listing any market/station, confirm it has a pad the
   player's CURRENT ship can use (`large_pads` > 0 for an Anaconda/Type-9 etc.; outposts ship
   large-pad ships to Medium pads and cannot be used). Read the active ship from the journal
   (`get_status().ship`) and filter with `large_pad_only=True`. Never put an outpost / 0-large-pad
   station in a load list for a large ship, even if it stocks the commodity.
6. **Full system names everywhere.** Every station/system in every answer uses the complete
   in-game name (`Col 359 Sector IZ-T a20-2`, never `IZ-T a20-2`; `R CrA Sector UE-Y b1-2`,
   never `UE-Y b1-2`) so the player can paste it straight into the galaxy-map search.
   Same for tool outputs and scripts: print `station @ FULL system`, never short names.

### Scratch scripts → service tools (when a custom script is needed)
1. **Default to existing tools first.** Only hand-write a script when no MCP tool answers
   the question (new join/filter/ranking over provider data).
2. **Write it disposable:** single file in `C:\Users\ramga\AppData\Local\Temp\opencode\`
   (never in the repo), run with `.venv/Scripts/python.exe`, delete after (`Remove-Item`).
   Keep it read-only: query providers, print answer. Never mutate game state.
3. **Promote if generic.** If the same question could recur (you'd run it twice), promote it:
   - pure logic → `src/ed_mcp/logic/<domain>.py` (no I/O, unit-testable)
   - thin MCP wrapper → `server.py` (calls providers, calls logic, returns JSON)
   - offline unit tests → `tests/test_<domain>.py` (no network; fixture data only)
   - docs → tool tables in `README.md` + `AGENTS.md`
   - live-verify once against real data, then `commit + push`
4. **Examples of past promotions:** `find_local_opportunities` (trade/mission/exobio
    classifier), `get_colony_progress` (depot scoreboard + pace/ETA), `get_exobiology_samples`
    (exobiology sample discovery) |

### Roll-up (release checklist)
When a set of fixes is ready to ship:
1. Update docs: `README.md` tool tables, `AGENTS.md` tool tables + notes
2. `git add -A && git commit -m "<summary>"`
3. `git push origin master`
4. Create GitHub Release: tag `v<major>.<minor>.<patch>`, title = commit summary, body = changelog

---

## Known Issues / Future Fixes (for next agent)

### Journal Parser Gaps
- [ ] **Fuel Tank capacity**: `cargo_capacity_of_modules()` sums cargo racks only; Fuel Tank (`int_fueltank_sizeX_classY`) not parsed → affects range calculations. Add `FUEL_TANK_T_BY_CLASS = {1: 2, 2: 4, 3: 8, 4: 16, 5: 32, 6: 64, 7: 128, 8: 256}` equivalent and include in ship capacity info.
- [ ] **Guardian module symbols**: StoredModules may contain `$int_guardian_<module>_sizeX_classY_name;` — current regex in `label_stored_symbol()` strips one prefix but may need iterative stripping.
- [ ] **Engineering variants**: Modules like `int_shieldgenerator_biweave_size6_class4` (biweave), `int_shieldgenerator_prismatic_size6_class4` (prismatic), `int_shieldgenerator_reactive_size6_class4` (reactive) — regex should handle multiple engineering prefixes cleanly.
- [ ] **Military/Reactive/Prismatic/Bi-weave shield variants**: Not yet seen in journals but exist in game; ensure symbol parser handles generically.

### Market/Commodity Gaps
- [ ] **Commodity name normalization in stored modules**: `get_stored_modules()` returns raw symbols; could add normalized commodity names for consistency.
- [ ] **Spansh market snapshot age warning**: Current tools note "verify in-game" but don't auto-flag snapshots >7 days as stale (per standing rule). Consider adding `market_age_days` field.

### Outfitting/Module Gaps
- [ ] **Module `ed_symbol` parsing in `find_module`**: Spansh outfitting uses `ed_symbol` like `Int_PowerPlant_Size5_Class5` — current `match_module()` searches raw name/ed_symbol but doesn't normalize. Could add parser similar to journal symbols.

### Orbital Station Construction
- [ ] **OrbitalStationConstructionDepot event parsing**: Added in `get_orbital_station_progress()` but needs live validation with real journal events once orbital construction starts.
- [ ] **OrbitalStationContribution event parsing**: Added for tracking player contributions separately.
- [ ] **Tier commodity lists**: Typical commodities per tier are estimates; need community verification for exact requirements.
- [ ] **Construction Points (CP) formula**: Currently assumes 1 CP per tonne delivered; some commodities may grant bonus CP.

### Testing / Validation
- [ ] **Unit tests for `cargo_capacity_of_modules()`**: Add `tests/test_journal.py` with fixtures for standard + large racks, fuel tanks, mixed loads.
- [ ] **Unit tests for `label_stored_symbol()`**: Cover standard, hpt_ weapons, engineered variants, guardian modules.
- [ ] **Unit tests for `normalize_commodity_name()`**: Cover `$steel_name;`, `steel`, `Steel`, `LOW TEMP DIAMOND` variants.

### Documentation
- [ ] Update `AGENTS.md` tool table if new tools added (e.g., fuel capacity, module symbol lookup).
