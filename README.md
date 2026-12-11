# CS348 Project: Pokédex Combo Finder (Stage 2)

Search Pokémon (Scarlet/Violet data from PokeAPI) by name, type, stats, ability and moves to find
move + ability combos, and save favourites as builds.

## Run
    pip install -r requirements.txt
    uvicorn main:app --reload
First run downloads the PokeAPI CSVs into ./data and builds `pokedex.db` (about 20 s). To rebuild
(this also wipes saved builds): `python import_data.py`

## Files
    main.py            routes + all SQL
    import_data.py     CSV -> SQLite loader (Scarlet/Violet learnsets, default + regional forms)
    app/schema.sql     database design (tables, PK/FK, indexes)
    app/db.py          connection helper (foreign keys ON)
    app/templates      Jinja2 pages        app/static/style.css

## Database design
Reference data: types, pokemon (base stats as columns), pokemon_types (slot 1/2), abilities,
pokemon_abilities (is_hidden), moves (type, class, power, accuracy, pp, priority),
pokemon_moves (which Pokémon can learn which move; PK (pokemon_id, move_id)).
User data (Requirement 1): builds (MAIN TABLE: nickname, pokemon_id, ability_id, notes) and
build_moves (build_id, move_id; max 4 per build enforced in app).
builds has a COMPOSITE FOREIGN KEY (pokemon_id, ability_id) -> pokemon_abilities, so the database
itself refuses an ability the Pokémon can't have. Deleting a build cascades to build_moves.
Indexes: pokemon_moves(move_id, pokemon_id), moves(type_id, power), moves(priority),
pokemon_types(type_id, pokemon_id), pokemon_abilities(ability_id, pokemon_id), pokemon(bst).

## Demo script (5-15 min)
1. Show schema.sql: tables, PKs, composite FK, indexes.
2. /search with no filters (note stats), then: Fire + Flying types; then ability Technician +
   max power 60 + STAB (home page link). Point out the "Matching moves" column: it shows the exact
   moves that satisfied the move filters.
3. Show the code for dropdowns: the queries at the top of search() that fill types, abilities, the
   move type-ahead and categories. Nothing is hard-coded.
4. Report before/after: run /search?has_build=1 (or note "Saved builds among matches" and the Builds
   column), then go to /builds and add, edit or delete a build, and re-run the same search. The
   counts change because the report reads the builds table.
5. /builds: "Save build" from a search result. The ability dropdown and move checkboxes load from the
   database for that Pokémon. Save, edit (change moves / switch Pokémon), delete.
6. Show create_build(): validate_build() checks + `with conn:` transaction over builds and build_moves.
7. Show pokemon_conditions(): dynamic WHERE built from filters, with bound parameters, plus the
   whitelisted column names for stats and sorting.
