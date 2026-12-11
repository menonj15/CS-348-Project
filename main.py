import sqlite3

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app import db as database

app = FastAPI()
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")

database.init_db()

MAX_RESULTS = 100
MAX_MOVES_PER_BUILD = 4

# Whitelists: column names can't be bound as parameters, so they come from these dicts only.
STAT_COLUMNS = {"hp": "p.hp", "attack": "p.attack", "defense": "p.defense",
                "sp_atk": "p.sp_atk", "sp_def": "p.sp_def", "speed": "p.speed", "bst": "p.bst"}
SORTS = {"name": "p.name", "bst": "p.bst DESC, p.name", "speed": "p.speed DESC, p.name",
         "attack": "p.attack DESC, p.name", "sp_atk": "p.sp_atk DESC, p.name",
         "hp": "p.hp DESC, p.name", "id": "p.pokemon_id"}


def to_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def placeholders(items):
    return ",".join("?" * len(items))


# =====================================================================
# Requirement 2: search / report
# =====================================================================
def move_conditions(f):
    """Conditions that ONE move must satisfy (so combos like 'low-power + STAB' hold for the same move).
    Aliases: pm = pokemon_moves, mv = moves. Returns (sql_fragments, params)."""
    conds, params = [], []
    if to_int(f["move_type"]) is not None:
        conds.append("mv.type_id = ?"); params.append(to_int(f["move_type"]))
    if f["move_category"]:
        conds.append("mv.damage_class = ?"); params.append(f["move_category"])
    if to_int(f["min_power"]) is not None:
        conds.append("mv.power >= ?"); params.append(to_int(f["min_power"]))
    if to_int(f["max_power"]) is not None:
        conds.append("mv.power <= ?"); params.append(to_int(f["max_power"]))
    if to_int(f["min_priority"]) is not None:
        conds.append("mv.priority >= ?"); params.append(to_int(f["min_priority"]))
    if f["stab"]:
        conds.append("mv.type_id IN (SELECT pt2.type_id FROM pokemon_types pt2 "
                     "WHERE pt2.pokemon_id = pm.pokemon_id)")
    return conds, params


def pokemon_conditions(f, move_conds, move_params):
    """WHERE fragments for the pokemon table (alias p) plus bound parameters."""
    conds, params = [], []
    if f["name"]:
        conds.append("p.name LIKE ?"); params.append(f"%{f['name']}%")
    for key in ("type_a", "type_b"):
        t = to_int(f[key])
        if t is not None:
            conds.append("EXISTS (SELECT 1 FROM pokemon_types pt WHERE pt.pokemon_id = p.pokemon_id AND pt.type_id = ?)")
            params.append(t)
    if to_int(f["ability_id"]) is not None:
        conds.append("EXISTS (SELECT 1 FROM pokemon_abilities pa WHERE pa.pokemon_id = p.pokemon_id AND pa.ability_id = ?)")
        params.append(to_int(f["ability_id"]))
    if f["has_build"]:                                               # ties the report to Requirement 1's table
        conds.append("EXISTS (SELECT 1 FROM builds b WHERE b.pokemon_id = p.pokemon_id)")
    for stat, column in STAT_COLUMNS.items():
        v = to_int(f["min_" + stat])
        if v is not None:
            conds.append(f"{column} >= ?"); params.append(v)       # column is whitelisted
    for key in ("move1", "move2"):                                   # specific moves it must learn
        if f[key]:
            conds.append("EXISTS (SELECT 1 FROM pokemon_moves pm JOIN moves mv ON mv.move_id = pm.move_id "
                         "WHERE pm.pokemon_id = p.pokemon_id AND mv.name = ? COLLATE NOCASE)")
            params.append(f[key])
    if move_conds:                                                   # one move matching all attribute filters
        conds.append("EXISTS (SELECT 1 FROM pokemon_moves pm JOIN moves mv ON mv.move_id = pm.move_id "
                     "WHERE pm.pokemon_id = p.pokemon_id AND " + " AND ".join(move_conds) + ")")
        params.extend(move_params)
    return conds, params


FILTER_KEYS = ["name", "type_a", "type_b", "ability_id", "move1", "move2", "move_type", "move_category",
               "min_power", "max_power", "min_priority", "stab", "has_build", "sort"] + ["min_" + s for s in STAT_COLUMNS]


@app.get("/search")
def search(request: Request):
    f = {k: (request.query_params.get(k) or "").strip() for k in FILTER_KEYS}
    conn = database.get_conn()
    try:
        # ---- dropdowns / type-ahead built from the database ----
        types = conn.execute("SELECT type_id, name FROM types ORDER BY name").fetchall()
        abilities = conn.execute("SELECT ability_id, name FROM abilities ORDER BY name").fetchall()
        move_names = conn.execute("SELECT name FROM moves ORDER BY name").fetchall()
        categories = conn.execute("SELECT DISTINCT damage_class FROM moves ORDER BY damage_class").fetchall()

        # ---- filters -> parameterized SQL ----
        move_conds, move_params = move_conditions(f)
        conds, params = pokemon_conditions(f, move_conds, move_params)
        where = ("WHERE " + " AND ".join(conds)) if conds else ""
        order = SORTS.get(f["sort"], SORTS["name"])

        rows = conn.execute(f"SELECT p.* FROM pokemon p {where} ORDER BY {order} LIMIT {MAX_RESULTS}",
                            params).fetchall()

        # ---- report statistics over ALL matches (not just the first page) ----
        stats = conn.execute(f"""
            WITH matches AS (
                SELECT p.pokemon_id, p.bst, p.speed, p.attack, p.sp_atk,
                       (SELECT COUNT(*) FROM builds b WHERE b.pokemon_id = p.pokemon_id) AS build_count
                  FROM pokemon p {where})
            SELECT COUNT(*) AS n, AVG(bst) AS avg_bst, AVG(speed) AS avg_speed,
                   AVG(MAX(attack, sp_atk)) AS avg_offense, COALESCE(SUM(build_count), 0) AS total_builds
              FROM matches""", params).fetchone()
        top_types = conn.execute(f"""
            WITH matches AS (SELECT p.pokemon_id FROM pokemon p {where})
            SELECT t.name, COUNT(*) AS c
              FROM matches m
              JOIN pokemon_types pt ON pt.pokemon_id = m.pokemon_id
              JOIN types t ON t.type_id = pt.type_id
             GROUP BY t.type_id ORDER BY c DESC, t.name LIMIT 3""", params).fetchall()

        # ---- decorate the visible rows: types, abilities, matching moves ----
        ids = [r["pokemon_id"] for r in rows]
        type_map, ability_map, move_map, build_map = {}, {}, {}, {}
        if ids:
            marks = placeholders(ids)
            for r in conn.execute(
                    f"SELECT pt.pokemon_id, t.name FROM pokemon_types pt JOIN types t ON t.type_id = pt.type_id "
                    f"WHERE pt.pokemon_id IN ({marks}) ORDER BY pt.slot", ids):
                type_map.setdefault(r["pokemon_id"], []).append(r["name"])
            for r in conn.execute(
                    f"SELECT pa.pokemon_id, a.name, pa.is_hidden FROM pokemon_abilities pa "
                    f"JOIN abilities a ON a.ability_id = pa.ability_id "
                    f"WHERE pa.pokemon_id IN ({marks}) ORDER BY pa.is_hidden, a.name", ids):
                ability_map.setdefault(r["pokemon_id"], []).append(
                    r["name"] + (" (hidden)" if r["is_hidden"] else ""))
            for r in conn.execute(
                    f"SELECT pokemon_id, COUNT(*) AS c FROM builds WHERE pokemon_id IN ({marks}) GROUP BY pokemon_id", ids):
                build_map[r["pokemon_id"]] = r["c"]
            if move_conds:   # show exactly which moves satisfied the move filters
                for r in conn.execute(
                        f"SELECT pm.pokemon_id, mv.name, t.name AS type, mv.power, mv.priority "
                        f"FROM pokemon_moves pm JOIN moves mv ON mv.move_id = pm.move_id "
                        f"JOIN types t ON t.type_id = mv.type_id "
                        f"WHERE pm.pokemon_id IN ({marks}) AND " + " AND ".join(move_conds) +
                        " ORDER BY mv.power DESC, mv.name", ids + move_params):
                    move_map.setdefault(r["pokemon_id"], []).append(r)
    finally:
        conn.close()
    return templates.TemplateResponse(request=request, name="search.html", context={
        "f": f, "types": types, "abilities": abilities, "move_names": move_names,
        "categories": categories, "rows": rows, "stats": stats, "top_types": top_types,
        "type_map": type_map, "build_map": build_map, "ability_map": ability_map, "move_map": move_map,
        "stat_keys": list(STAT_COLUMNS), "max_results": MAX_RESULTS, "show_moves": bool(move_conds)})


# =====================================================================
# Requirement 1: CRUD on saved builds (+ build_moves)
# =====================================================================
BUILD_LIST_SQL = """
    SELECT b.build_id, b.nickname, b.notes, p.pokemon_id, p.name AS pokemon, a.name AS ability
      FROM builds b
      JOIN pokemon p ON p.pokemon_id = b.pokemon_id
      JOIN abilities a ON a.ability_id = b.ability_id
     ORDER BY b.build_id DESC"""


@app.get("/builds")
def list_builds(request: Request):
    conn = database.get_conn()
    try:
        builds = conn.execute(BUILD_LIST_SQL).fetchall()
        move_map = {}
        for r in conn.execute("""
                SELECT bm.build_id, mv.name, t.name AS type
                  FROM build_moves bm JOIN moves mv ON mv.move_id = bm.move_id
                  JOIN types t ON t.type_id = mv.type_id ORDER BY mv.name"""):
            move_map.setdefault(r["build_id"], []).append(r)
    finally:
        conn.close()
    return templates.TemplateResponse(request=request, name="builds.html",
                                      context={"builds": builds, "move_map": move_map})


def render_build_form(request, conn, build, pokemon_id, ability_id, move_ids, error=None, status=200):
    """The ability dropdown and move checkboxes depend on the chosen Pokemon and come from the DB."""
    pokemon_list = conn.execute("SELECT pokemon_id, name FROM pokemon ORDER BY name").fetchall()
    abilities, moves = [], []
    if pokemon_id is not None:
        abilities = conn.execute(
            "SELECT a.ability_id, a.name, pa.is_hidden FROM pokemon_abilities pa "
            "JOIN abilities a ON a.ability_id = pa.ability_id WHERE pa.pokemon_id = ? "
            "ORDER BY pa.is_hidden, a.name", (pokemon_id,)).fetchall()
        moves = conn.execute(
            "SELECT mv.move_id, mv.name, t.name AS type, mv.damage_class, mv.power "
            "FROM pokemon_moves pm JOIN moves mv ON mv.move_id = pm.move_id "
            "JOIN types t ON t.type_id = mv.type_id WHERE pm.pokemon_id = ? ORDER BY mv.name",
            (pokemon_id,)).fetchall()
    return templates.TemplateResponse(request=request, name="build_form.html", status_code=status, context={
        "build": build, "pokemon_list": pokemon_list, "pokemon_id": pokemon_id, "abilities": abilities,
        "moves": moves, "ability_id": ability_id, "selected_moves": set(move_ids), "error": error,
        "max_moves": MAX_MOVES_PER_BUILD})


async def read_build_form(request):
    form = await request.form()
    build = {"nickname": (form.get("nickname") or "").strip(), "notes": (form.get("notes") or "").strip()}
    pokemon_id = to_int(form.get("pokemon_id"))
    ability_id = to_int(form.get("ability_id"))
    move_ids = [m for m in (to_int(x) for x in form.getlist("move_id")) if m is not None]
    return build, pokemon_id, ability_id, move_ids


def validate_build(conn, build, pokemon_id, ability_id, move_ids):
    if not build["nickname"]:
        return "Give the build a nickname."
    if pokemon_id is None or ability_id is None:
        return "Choose a Pokemon and an ability."
    if len(set(move_ids)) > MAX_MOVES_PER_BUILD:
        return f"A build can have at most {MAX_MOVES_PER_BUILD} moves."
    ok = conn.execute("SELECT 1 FROM pokemon_abilities WHERE pokemon_id = ? AND ability_id = ?",
                      (pokemon_id, ability_id)).fetchone()
    if not ok:
        return "That Pokemon cannot have that ability."
    if move_ids:
        legal = conn.execute(
            f"SELECT COUNT(*) FROM pokemon_moves WHERE pokemon_id = ? AND move_id IN ({placeholders(set(move_ids))})",
            [pokemon_id, *set(move_ids)]).fetchone()[0]
        if legal != len(set(move_ids)):
            return "One of the chosen moves cannot be learned by that Pokemon."
    return None


@app.get("/builds/new")
def new_build_form(request: Request, pokemon_id: str = ""):
    conn = database.get_conn()
    try:
        return render_build_form(request, conn, None, to_int(pokemon_id), None, [])
    finally:
        conn.close()


@app.post("/builds/new")
async def create_build(request: Request):
    build, pokemon_id, ability_id, move_ids = await read_build_form(request)
    conn = database.get_conn()
    try:
        error = validate_build(conn, build, pokemon_id, ability_id, move_ids)
        if error:
            return render_build_form(request, conn, build, pokemon_id, ability_id, move_ids, error, 400)
        try:
            with conn:   # one transaction across builds + build_moves
                cur = conn.execute(
                    "INSERT INTO builds(nickname, pokemon_id, ability_id, notes) VALUES (?, ?, ?, ?)",
                    (build["nickname"], pokemon_id, ability_id, build["notes"]))
                conn.executemany("INSERT INTO build_moves(build_id, move_id) VALUES (?, ?)",
                                 [(cur.lastrowid, m) for m in set(move_ids)])
        except sqlite3.IntegrityError as e:
            return render_build_form(request, conn, build, pokemon_id, ability_id, move_ids, str(e), 400)
    finally:
        conn.close()
    return RedirectResponse("/builds", status_code=303)


@app.get("/builds/{build_id}/edit")
def edit_build_form(request: Request, build_id: int, pokemon_id: str = ""):
    conn = database.get_conn()
    try:
        build = conn.execute("SELECT * FROM builds WHERE build_id = ?", (build_id,)).fetchone()
        if build is None:
            raise HTTPException(404, "Build not found")
        build = dict(build)
        chosen = to_int(pokemon_id)
        if chosen is not None and chosen != build["pokemon_id"]:   # user switched Pokemon: reset ability + moves
            return render_build_form(request, conn, build, chosen, None, [])
        moves = [r["move_id"] for r in conn.execute(
            "SELECT move_id FROM build_moves WHERE build_id = ?", (build_id,))]
        return render_build_form(request, conn, build, build["pokemon_id"], build["ability_id"], moves)
    finally:
        conn.close()


@app.post("/builds/{build_id}/edit")
async def update_build(request: Request, build_id: int):
    build, pokemon_id, ability_id, move_ids = await read_build_form(request)
    build["build_id"] = build_id
    conn = database.get_conn()
    try:
        error = validate_build(conn, build, pokemon_id, ability_id, move_ids)
        if error:
            return render_build_form(request, conn, build, pokemon_id, ability_id, move_ids, error, 400)
        try:
            with conn:
                cur = conn.execute(
                    "UPDATE builds SET nickname = ?, pokemon_id = ?, ability_id = ?, notes = ? WHERE build_id = ?",
                    (build["nickname"], pokemon_id, ability_id, build["notes"], build_id))
                if cur.rowcount == 0:
                    raise HTTPException(404, "Build not found")
                conn.execute("DELETE FROM build_moves WHERE build_id = ?", (build_id,))
                conn.executemany("INSERT INTO build_moves(build_id, move_id) VALUES (?, ?)",
                                 [(build_id, m) for m in set(move_ids)])
        except sqlite3.IntegrityError as e:
            return render_build_form(request, conn, build, pokemon_id, ability_id, move_ids, str(e), 400)
    finally:
        conn.close()
    return RedirectResponse("/builds", status_code=303)


@app.post("/builds/{build_id}/delete")
def delete_build(build_id: int):
    conn = database.get_conn()
    try:
        with conn:   # build_moves rows go too (ON DELETE CASCADE)
            conn.execute("DELETE FROM builds WHERE build_id = ?", (build_id,))
    finally:
        conn.close()
    return RedirectResponse("/builds", status_code=303)


# =====================================================================
@app.get("/")
def home(request: Request):
    conn = database.get_conn()
    try:
        counts = conn.execute(
            "SELECT (SELECT COUNT(*) FROM pokemon) AS pokemon, (SELECT COUNT(*) FROM moves) AS moves, "
            "(SELECT COUNT(*) FROM abilities) AS abilities, (SELECT COUNT(*) FROM builds) AS builds").fetchone()
        tech = conn.execute("SELECT ability_id FROM abilities WHERE name = 'Technician'").fetchone()
    finally:
        conn.close()
    return templates.TemplateResponse(request=request, name="index.html", context={"counts": counts, "tech_id": tech["ability_id"] if tech else None})
