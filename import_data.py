"""Build pokedex.db from PokeAPI's public CSV files (Scarlet/Violet learnsets).

Usage:  python import_data.py        (downloads CSVs into ./data on first run)
Re-running wipes the database, including saved builds.
"""
import csv
import os
import sqlite3
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE, "data")
DB_PATH = os.path.join(BASE, "pokedex.db")
CSV_URL = "https://raw.githubusercontent.com/PokeAPI/pokeapi/master/data/v2/csv/"
FILES = ["pokemon", "pokemon_species", "pokemon_species_names", "pokemon_types", "pokemon_abilities",
         "pokemon_stats", "pokemon_moves", "moves", "move_names", "abilities", "ability_names",
         "types", "type_names"]

VERSION_GROUP_ID = 25          # scarlet-violet
ENGLISH = "9"
REGIONAL = ("-alola", "-galar", "-hisui", "-paldea")
STAT_COL = {"1": "hp", "2": "attack", "3": "defense", "4": "sp_atk", "5": "sp_def", "6": "speed"}
DAMAGE_CLASS = {"1": "Status", "2": "Physical", "3": "Special"}


def rows(name):
    path = os.path.join(DATA_DIR, name + ".csv")
    if not os.path.exists(path):
        os.makedirs(DATA_DIR, exist_ok=True)
        print("downloading", name)
        urllib.request.urlretrieve(CSV_URL + name + ".csv", path)
    with open(path, newline="", encoding="utf-8") as f:
        yield from csv.DictReader(f)


def pretty(identifier):
    return identifier.replace("-", " ").title()


def num(s):
    return int(s) if s not in ("", None) else None


def build():
    # 1. learnsets for the chosen version group (distinct pokemon/move pairs)
    pairs = {(r["pokemon_id"], r["move_id"]) for r in rows("pokemon_moves")
             if r["version_group_id"] == str(VERSION_GROUP_ID)}
    learners = {p for p, _ in pairs}

    # 2. keep default forms + regional variants
    species_ident = {r["id"]: r["identifier"] for r in rows("pokemon_species")}
    species_name = {r["pokemon_species_id"]: r["name"]
                    for r in rows("pokemon_species_names") if r["local_language_id"] == ENGLISH}
    pokemon = {}
    for r in rows("pokemon"):
        if r["id"] not in learners:
            continue
        if r["is_default"] != "1" and not any(k in r["identifier"] for k in REGIONAL):
            continue
        base = species_name.get(r["species_id"], pretty(species_ident[r["species_id"]]))
        suffix = r["identifier"][len(species_ident[r["species_id"]]) + 1:]
        name = base if r["is_default"] == "1" or not suffix else f"{base} ({pretty(suffix)})"
        pokemon[r["id"]] = {"species_id": int(r["species_id"]), "name": name}
    pairs = {(p, m) for p, m in pairs if p in pokemon}

    stats = {}
    for r in rows("pokemon_stats"):
        if r["pokemon_id"] in pokemon and r["stat_id"] in STAT_COL:
            stats.setdefault(r["pokemon_id"], {})[STAT_COL[r["stat_id"]]] = int(r["base_stat"])

    # 3. moves, abilities, types actually used
    move_ids = {m for _, m in pairs}
    move_en = {r["move_id"]: r["name"] for r in rows("move_names") if r["local_language_id"] == ENGLISH}
    moves = [r for r in rows("moves") if r["id"] in move_ids]

    p_abilities = {}
    for r in rows("pokemon_abilities"):
        if r["pokemon_id"] in pokemon:
            key = (r["pokemon_id"], r["ability_id"])
            hidden = int(r["is_hidden"])
            p_abilities[key] = min(hidden, p_abilities.get(key, 1))   # prefer "not hidden" if duplicated
    ability_ids = {a for _, a in p_abilities}
    ability_en = {r["ability_id"]: r["name"] for r in rows("ability_names") if r["local_language_id"] == ENGLISH}

    p_types = [r for r in rows("pokemon_types") if r["pokemon_id"] in pokemon]
    type_ids = {r["type_id"] for r in p_types} | {m["type_id"] for m in moves}
    type_en = {r["type_id"]: r["name"] for r in rows("type_names") if r["local_language_id"] == ENGLISH}

    # 4. write the database
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    conn = sqlite3.connect(DB_PATH)
    with open(os.path.join(BASE, "app", "schema.sql")) as f:
        conn.executescript(f.read())
    with conn:
        conn.executemany("INSERT INTO types VALUES (?,?)", [(int(t), type_en[t]) for t in sorted(type_ids, key=int)])
        conn.executemany("INSERT INTO pokemon VALUES (?,?,?,?,?,?,?,?,?,?)", [
            (int(pid), p["species_id"], p["name"], s["hp"], s["attack"], s["defense"], s["sp_atk"],
             s["sp_def"], s["speed"], sum(s.values()))
            for pid, p in pokemon.items() for s in [stats[pid]]])
        conn.executemany("INSERT INTO pokemon_types VALUES (?,?,?)",
                         [(int(r["pokemon_id"]), int(r["type_id"]), int(r["slot"])) for r in p_types])
        conn.executemany("INSERT INTO abilities VALUES (?,?)",
                         [(int(a), ability_en[a]) for a in ability_ids])
        conn.executemany("INSERT INTO pokemon_abilities VALUES (?,?,?)",
                         [(int(p), int(a), h) for (p, a), h in p_abilities.items()])
        conn.executemany("INSERT INTO moves VALUES (?,?,?,?,?,?,?,?)", [
            (int(m["id"]), move_en.get(m["id"], pretty(m["identifier"])), int(m["type_id"]),
             DAMAGE_CLASS[m["damage_class_id"]], num(m["power"]), num(m["accuracy"]), num(m["pp"]),
             int(m["priority"])) for m in moves])
        conn.executemany("INSERT INTO pokemon_moves VALUES (?,?)", [(int(p), int(m)) for p, m in pairs])
    for t in ("pokemon", "moves", "abilities", "pokemon_moves"):
        print(t, conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0])
    conn.close()


if __name__ == "__main__":
    build()
