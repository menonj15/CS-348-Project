PRAGMA foreign_keys = ON;

-- ===================== Reference data (imported from PokeAPI) =====================
CREATE TABLE types (
    type_id INTEGER PRIMARY KEY,
    name    TEXT NOT NULL UNIQUE
);

CREATE TABLE pokemon (
    pokemon_id INTEGER PRIMARY KEY,           -- PokeAPI pokemon id (also used for sprites)
    species_id INTEGER NOT NULL,
    name       TEXT NOT NULL,
    hp         INTEGER NOT NULL,
    attack     INTEGER NOT NULL,
    defense    INTEGER NOT NULL,
    sp_atk     INTEGER NOT NULL,
    sp_def     INTEGER NOT NULL,
    speed      INTEGER NOT NULL,
    bst        INTEGER NOT NULL               -- base stat total
);

CREATE TABLE pokemon_types (
    pokemon_id INTEGER NOT NULL REFERENCES pokemon(pokemon_id) ON DELETE CASCADE,
    type_id    INTEGER NOT NULL REFERENCES types(type_id),
    slot       INTEGER NOT NULL CHECK (slot IN (1, 2)),
    PRIMARY KEY (pokemon_id, type_id)
);

CREATE TABLE abilities (
    ability_id INTEGER PRIMARY KEY,
    name       TEXT NOT NULL UNIQUE
);

CREATE TABLE pokemon_abilities (
    pokemon_id INTEGER NOT NULL REFERENCES pokemon(pokemon_id) ON DELETE CASCADE,
    ability_id INTEGER NOT NULL REFERENCES abilities(ability_id),
    is_hidden  INTEGER NOT NULL CHECK (is_hidden IN (0, 1)),
    PRIMARY KEY (pokemon_id, ability_id)
);

CREATE TABLE moves (
    move_id      INTEGER PRIMARY KEY,
    name         TEXT NOT NULL,
    type_id      INTEGER NOT NULL REFERENCES types(type_id),
    damage_class TEXT NOT NULL CHECK (damage_class IN ('Physical', 'Special', 'Status')),
    power        INTEGER,                      -- NULL for status / variable-power moves
    accuracy     INTEGER,                      -- NULL = never misses
    pp           INTEGER,
    priority     INTEGER NOT NULL DEFAULT 0
);

-- Which Pokemon can learn which move (Scarlet/Violet, any method)
CREATE TABLE pokemon_moves (
    pokemon_id INTEGER NOT NULL REFERENCES pokemon(pokemon_id) ON DELETE CASCADE,
    move_id    INTEGER NOT NULL REFERENCES moves(move_id),
    PRIMARY KEY (pokemon_id, move_id)
);

-- ===================== User data (Requirement 1) =====================
-- MAIN TABLE: a saved build = one Pokemon + one of its abilities + up to 4 moves
CREATE TABLE builds (
    build_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    nickname   TEXT NOT NULL,
    pokemon_id INTEGER NOT NULL REFERENCES pokemon(pokemon_id),
    ability_id INTEGER NOT NULL,
    notes      TEXT NOT NULL DEFAULT '',
    -- composite FK: the ability must be one this Pokemon can actually have
    FOREIGN KEY (pokemon_id, ability_id) REFERENCES pokemon_abilities(pokemon_id, ability_id)
);

-- Supporting table: moves chosen for a build (max 4 enforced in the app)
CREATE TABLE build_moves (
    build_id INTEGER NOT NULL REFERENCES builds(build_id) ON DELETE CASCADE,
    move_id  INTEGER NOT NULL REFERENCES moves(move_id),
    PRIMARY KEY (build_id, move_id)
);

-- ===================== Indexes (for report filters and joins) =====================
CREATE INDEX idx_pokemon_moves_move  ON pokemon_moves(move_id, pokemon_id);
CREATE INDEX idx_moves_type_power    ON moves(type_id, power);
CREATE INDEX idx_moves_priority      ON moves(priority);
CREATE INDEX idx_pokemon_types_type  ON pokemon_types(type_id, pokemon_id);
CREATE INDEX idx_pokemon_abil_abil   ON pokemon_abilities(ability_id, pokemon_id);
CREATE INDEX idx_pokemon_bst         ON pokemon(bst);
CREATE INDEX idx_builds_pokemon      ON builds(pokemon_id);
