from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import HTMLResponse
from pymongo import MongoClient, ASCENDING
from datetime import datetime
from typing import Dict, Any, List
from config import settings
from bson import ObjectId

client = MongoClient(settings.MONGODB_URL)
db = client[settings.DATABASE_NAME]

buildings = db["buildings"]
floors = db["floors"]
rooms = db["rooms"]
devices = db["devices"]

# Watts per device type
DEVICE_WATTS = {"fan": 25, "light": 12, "ac": 1200, "projector": 200}

def ensure_indexes():
    buildings.create_index([("name", ASCENDING)], unique=True)
    floors.create_index([("building_id", ASCENDING), ("name", ASCENDING)], unique=True)
    rooms.create_index([("floor_id", ASCENDING), ("name", ASCENDING)], unique=True)
    devices.create_index([("room_id", ASCENDING), ("type", ASCENDING), ("index", ASCENDING)], unique=True)

def oid(x): return str(x) if isinstance(x, ObjectId) else x

DEFAULTS_BY_KIND = {
    "classroom": {"fan": 4, "light": 8, "ac": 1, "projector": 1},
    "lab": {"fan": 6, "light": 10, "ac": 2, "projector": 1},
    "office": {"fan": 2, "light": 6, "ac": 1, "projector": 0},
    "library": {"fan": 8, "light": 16, "ac": 2, "projector": 0},
    "xerox center": {"fan": 2, "light": 8, "ac": 1, "projector": 0},
    "canteen": {"fan": 6, "light": 12, "ac": 2, "projector": 0},
    "washroom": {"fan": 1, "light": 4, "ac": 0, "projector": 0},
    "gym": {"fan": 6, "light": 12, "ac": 3, "projector": 0},
}

def ensure_devices_for_room(room_id: ObjectId, inventory: Dict[str,int]):
    for dtype, total in inventory.items():
        existing = list(devices.find({"room_id": room_id, "type": dtype}).sort("index", ASCENDING))
        if len(existing) > total:
            extras = existing[total:]
            devices.delete_many({"_id": {"$in": [d["_id"] for d in extras]}})
            existing = existing[:total]
        idx = len(existing)
        while idx < total:
            devices.insert_one({
                "room_id": room_id, "type": dtype, "index": idx + 1,
                "state": "off", "power_w": DEVICE_WATTS.get(dtype, 0), "updated_at": datetime.utcnow()
            })
            idx += 1

def seed_energy_topology():
    ensure_indexes()
    now = datetime.utcnow()
    building_names = ["Building A", "Building B"]
    floor_names = ["Floor 1", "Floor 2"]
    layout = {
        "Building A": {
            "Floor 1": [("Room 101", "lab"), ("Room 102", "classroom"), ("Library", "library"), ("Washroom A1", "washroom")],
            "Floor 2": [("Room 201", "classroom"), ("Gym", "gym"), ("Xerox Center", "xerox center"), ("Washroom A2", "washroom")],
        },
        "Building B": {
            "Floor 1": [("Room 103", "classroom"), ("Canteen", "canteen"), ("Office B1", "office"), ("Washroom B1", "washroom")],
            "Floor 2": [("Room 202", "lab"), ("Library Annex", "library"), ("Office B2", "office"), ("Washroom B2", "washroom")],
        },
    }
    bmap = {}
    for bname in building_names:
        b = buildings.find_one({"name": bname})
        b_id = b["_id"] if b else buildings.insert_one({"name": bname, "created_at": now}).inserted_id
        bmap[bname] = b_id
    fmap = {b: {} for b in building_names}
    for bname in building_names:
        for fname in floor_names:
            f = floors.find_one({"building_id": bmap[bname], "name": fname})
            f_id = f["_id"] if f else floors.insert_one({"building_id": bmap[bname], "name": fname, "created_at": now}).inserted_id
            fmap[bname][fname] = f_id
    for bname, floors_map in layout.items():
        for fname, room_list in floors_map.items():
            fid = fmap[bname][fname]
            for rname, kind in room_list:
                inv = DEFAULTS_BY_KIND.get(kind, DEFAULTS_BY_KIND["classroom"])
                r = rooms.find_one({"floor_id": fid, "name": rname})
                doc = {"floor_id": fid, "name": rname, "kind": kind, "people_count": 0, "inventory": inv, "updated_at": now}
                if not r:
                    rid = rooms.insert_one({**doc, "created_at": now}).inserted_id
                else:
                    rid = r["_id"]
                    rooms.update_one({"_id": rid}, {"$set": doc})
                ensure_devices_for_room(rid, inv)

def compute_stats_for_room(room_id: ObjectId) -> Dict[str, Any]:
    r = rooms.find_one({"_id": room_id})
    if not r: raise HTTPException(status_code=404, detail="Room not found")
    inv = r.get("inventory", {})
    items = list(devices.find({"room_id": room_id}))
    per_type = {}
    capacity_watts = sum(inv.get(t,0)*DEVICE_WATTS.get(t,0) for t in inv)
    for d in items:
        t = d["type"]
        per_type.setdefault(t, {"on": 0, "off": 0, "total": 0, "watts_on": 0, "capacity_w": inv.get(t,0)*DEVICE_WATTS.get(t,0)})
        per_type[t]["total"] += 1
        if d["state"] == "on":
            per_type[t]["on"] += 1
            per_type[t]["watts_on"] += d.get("power_w", DEVICE_WATTS.get(t,0))
        else:
            per_type[t]["off"] += 1
    total_watts = sum(v["watts_on"] for v in per_type.values())
    usage_pct = (total_watts / capacity_watts * 100.0) if capacity_watts > 0 else 0.0
    return {
        "room": {"_id": oid(room_id), "name": r["name"], "kind": r.get("kind"), "people_count": r.get("people_count", 0)},
        "per_type": per_type, "total_watts": total_watts, "capacity_watts": capacity_watts, "usage_pct": usage_pct
    }

def aggregate_scope(room_ids: List[ObjectId]) -> Dict[str, Any]:
    total_per_type = {}; total_watts = 0; capacity_watts = 0; people_total = 0
    for rid in room_ids:
        r = rooms.find_one({"_id": rid})
        if not r: continue
        people_total += r.get("people_count", 0)
        inv = r.get("inventory", {})
        capacity_watts += sum(inv.get(t,0)*DEVICE_WATTS.get(t,0) for t in inv)
        for d in devices.find({"room_id": rid}):
            t = d["type"]
            total_per_type.setdefault(t, {"on": 0, "off": 0, "total": 0, "watts_on": 0})
            total_per_type[t]["total"] += 1
            if d["state"] == "on":
                total_per_type[t]["on"] += 1
                total_per_type[t]["watts_on"] += d.get("power_w", DEVICE_WATTS.get(t,0))
            else:
                total_per_type[t]["off"] += 1
    total_watts = sum(v["watts_on"] for v in total_per_type.values())
    usage_pct = (total_watts / capacity_watts * 100.0) if capacity_watts > 0 else 0.0
    return {"people_total": people_total, "per_type": total_per_type, "total_watts": total_watts, "capacity_watts": capacity_watts, "usage_pct": usage_pct}

router = APIRouter(prefix="/energy", tags=["Energy"])

@router.get("/dashboard", response_class=HTMLResponse)
async def energy_dashboard(request: Request):
    blds = list(buildings.find({}, {"name": 1}))
    from main import templates
    return templates.TemplateResponse("dashboard.html", {"request": request, "buildings": [{"_id": oid(b["_id"]), "name": b["name"]} for b in blds]})

@router.get("/floors/{building_id}")
def api_floors(building_id: str):
    bid = ObjectId(building_id)
    fls = list(floors.find({"building_id": bid}, {"name": 1}))
    return [{"_id": oid(f["_id"]), "name": f["name"]} for f in fls]

@router.get("/rooms/{floor_id}")
def api_rooms(floor_id: str):
    fid = ObjectId(floor_id)
    rms = list(rooms.find({"floor_id": fid}, {"name": 1, "kind": 1, "people_count": 1}))
    return [{"_id": oid(r["_id"]), "name": r["name"], "kind": r.get("kind"), "people_count": r.get("people_count", 0)} for r in rms]

@router.get("/room/{room_id}")
def api_room_detail(room_id: str):
    rid = ObjectId(room_id)
    stats = compute_stats_for_room(rid)
    devs = list(devices.find({"room_id": rid}, {"_id": 1, "type": 1, "index": 1, "state": 1, "power_w": 1}).sort([("type", ASCENDING), ("index", ASCENDING)]))
    stats["_devices"] = [{"_id": oid(d["_id"]), "type": d["type"], "index": d["index"], "state": d["state"], "power_w": d.get("power_w", 0)} for d in devs]
    return stats

@router.get("/floor-aggregate/{floor_id}")
def api_floor_aggregate(floor_id: str):
    fid = ObjectId(floor_id)
    rms = list(rooms.find({"floor_id": fid}, {"_id": 1}))
    return aggregate_scope([r["_id"] for r in rms])

@router.get("/building-aggregate/{building_id}")
def api_building_aggregate(building_id: str):
    bid = ObjectId(building_id)
    fls = list(floors.find({"building_id": bid}, {"_id": 1}))
    room_ids: List[ObjectId] = []
    for f in fls:
        room_ids.extend([r["_id"] for r in rooms.find({"floor_id": f["_id"]}, {"_id": 1})])
    return aggregate_scope(room_ids)

# Mutations and rules

@router.post("/toggle/device/{device_id}")
def toggle_device(device_id: str):
    did = ObjectId(device_id)
    d = devices.find_one({"_id": did})
    if not d: raise HTTPException(status_code=404, detail="Device not found")
    new_state = "off" if d["state"] == "on" else "on"
    devices.update_one({"_id": did}, {"$set": {"state": new_state, "updated_at": datetime.utcnow()}})
    return {"ok": True, "state": new_state}

@router.post("/toggle/room/{room_id}/{dtype}/{state}")
def toggle_room_type(room_id: str, dtype: str, state: str):
    if dtype not in DEVICE_WATTS or state not in ["on","off"]: raise HTTPException(status_code=400, detail="Invalid args")
    rid = ObjectId(room_id)
    devices.update_many({"room_id": rid, "type": dtype}, {"$set": {"state": state, "updated_at": datetime.utcnow()}})
    return {"ok": True}

@router.post("/toggle/floor/{floor_id}/{dtype}/{state}")
def toggle_floor_type(floor_id: str, dtype: str, state: str):
    if dtype not in DEVICE_WATTS or state not in ["on","off"]: raise HTTPException(status_code=400, detail="Invalid args")
    fid = ObjectId(floor_id)
    rid_list = [r["_id"] for r in rooms.find({"floor_id": fid}, {"_id": 1})]
    devices.update_many({"room_id": {"$in": rid_list}, "type": dtype}, {"$set": {"state": state, "updated_at": datetime.utcnow()}})
    return {"ok": True}

@router.post("/toggle/building/{building_id}/{dtype}/{state}")
def toggle_building_type(building_id: str, dtype: str, state: str):
    if dtype not in DEVICE_WATTS or state not in ["on","off"]: raise HTTPException(status_code=400, detail="Invalid args")
    bid = ObjectId(building_id)
    rid_list: List[ObjectId] = []
    for f in floors.find({"building_id": bid}, {"_id": 1}):
        rid_list.extend([r["_id"] for r in rooms.find({"floor_id": f["_id"]}, {"_id": 1})])
    devices.update_many({"room_id": {"$in": rid_list}, "type": dtype}, {"$set": {"state": state, "updated_at": datetime.utcnow()}})
    return {"ok": True}

@router.post("/room/{room_id}/people/{count}")
def set_room_people(room_id: str, count: int):
    rid = ObjectId(room_id)
    rooms.update_one({"_id": rid}, {"$set": {"people_count": count, "updated_at": datetime.utcnow()}})
    if count == 0:
        devices.update_many({"room_id": rid}, {"$set": {"state": "off", "updated_at": datetime.utcnow()}})
    return {"ok": True}
