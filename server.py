"""Smash Unite web server: FastAPI + WebSockets.

Run locally:  uvicorn server:app --reload
"""
import asyncio
import json
import random
import string
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

import smash_sim as S
from card_text import fighter_static
from match import Match, Seat, ActionError

ROOT = Path(__file__).parent
app = FastAPI(title="Smash Unite")
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

FIGHTER_LIST = sorted(S.FIGHTERS)
FIGHTER_DATA = {n: fighter_static(n) for n in FIGHTER_LIST}


class Room:
    def __init__(self, code, mode):
        self.code, self.mode = code, mode
        self.clients = [None, None]     # websocket per seat slot (pre-shuffle order)
        self.names = [None, None]
        self.fighters = [None, None]
        self.match = None
        self.seat_of = {}                # slot -> engine seat index
        self.rematch = set()
        self.lock = asyncio.Lock()
        self.cpu_task = None


ROOMS: dict[str, Room] = {}


def new_code():
    while True:
        code = "".join(random.choices(string.ascii_uppercase, k=4))
        if code not in ROOMS:
            return code


@app.get("/")
async def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/fighters")
async def fighters():
    return JSONResponse([{"name": n, "cls": FIGHTER_DATA[n]["cls"], "hp": FIGHTER_DATA[n]["hp"],
                          "tier": FIGHTER_DATA[n]["tier"], "rank": FIGHTER_DATA[n]["rank"]}
                         for n in FIGHTER_LIST])


@app.get("/api/fighter/{name:path}")
async def fighter(name: str):
    if name not in FIGHTER_DATA:
        return JSONResponse({"error": "unknown fighter"}, status_code=404)
    return JSONResponse(FIGHTER_DATA[name])


@app.get("/healthz")
async def healthz():
    return {"ok": True, "rooms": len(ROOMS)}


async def send(ws, msg):
    if ws is None:
        return
    try:
        await ws.send_text(json.dumps(msg))
    except Exception:
        pass


def start_match(room):
    seats = []
    for slot in (0, 1):
        cpu = room.clients[slot] is None and room.mode == "cpu" and slot == 1
        s = Seat(room.names[slot] or ("CPU" if cpu else f"Player {slot + 1}"), room.fighters[slot], cpu=cpu)
        s.slot = slot
        seats.append(s)
    room.match = Match(seats)
    room.seat_of = {s.slot: i for i, s in enumerate(room.match.seats)}
    room.rematch = set()


async def cpu_runner(room):
    """Play the CPU's turn one action at a time so players can watch and react."""
    await asyncio.sleep(0.8)
    while True:
        async with room.lock:
            m = room.match
            if not m or not m.cpu_busy():
                break
            delay = m.cpu_step()
        await broadcast(room)
        await asyncio.sleep(delay)


def ensure_cpu(room):
    m = room.match
    if m and m.cpu_busy() and (room.cpu_task is None or room.cpu_task.done()):
        room.cpu_task = asyncio.create_task(cpu_runner(room))


async def broadcast(room):
    if not room.match:
        return
    for slot in (0, 1):
        ws = room.clients[slot]
        if ws is not None:
            v = room.match.view(room.seat_of[slot])
            v["room"] = room.code
            v["mode"] = room.mode
            v["rematch_waiting"] = slot in room.rematch
            await send(ws, v)


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    room, slot = None, None
    try:
        while True:
            msg = json.loads(await ws.receive_text())
            t = msg.get("t")
            if t == "create":
                fighter_name = msg.get("fighter")
                if fighter_name not in S.FIGHTERS:
                    await send(ws, {"t": "error", "msg": "Pick a fighter first."})
                    continue
                mode = "cpu" if msg.get("mode") == "cpu" else "online"
                room = Room(new_code(), mode)
                ROOMS[room.code] = room
                slot = 0
                room.clients[0] = ws
                room.names[0] = (msg.get("name") or "Player 1")[:20]
                room.fighters[0] = fighter_name
                if mode == "cpu":
                    cpu_f = msg.get("cpu_fighter")
                    room.fighters[1] = cpu_f if cpu_f in S.FIGHTERS else random.choice(FIGHTER_LIST)
                    room.names[1] = "CPU"
                    start_match(room)
                    await broadcast(room)
                    ensure_cpu(room)
                else:
                    await send(ws, {"t": "room", "code": room.code})
            elif t == "join":
                code = (msg.get("code") or "").upper().strip()
                r = ROOMS.get(code)
                if not r or r.mode != "online":
                    await send(ws, {"t": "error", "msg": "Room not found."})
                    continue
                if r.clients[1] is not None or r.match:
                    await send(ws, {"t": "error", "msg": "That room is full."})
                    continue
                if msg.get("fighter") not in S.FIGHTERS:
                    await send(ws, {"t": "error", "msg": "Pick a fighter first."})
                    continue
                room, slot = r, 1
                room.clients[1] = ws
                room.names[1] = (msg.get("name") or "Player 2")[:20]
                room.fighters[1] = msg["fighter"]
                async with room.lock:
                    start_match(room)
                await broadcast(room)
            elif room and room.match:
                async with room.lock:
                    seat = room.seat_of[slot]
                    m = room.match
                    try:
                        if t == "discard":
                            m.discard(seat, msg.get("idx"))
                        elif t == "to_play":
                            m.to_play(seat)
                        elif t == "play":
                            m.play(seat, msg.get("idx"))
                        elif t == "charge":
                            m.charge(seat, msg.get("idx"))
                        elif t == "release":
                            m.release(seat)
                        elif t == "end_turn":
                            m.end_turn(seat)
                        elif t == "react":
                            m.react(seat, msg.get("idx"))
                        elif t == "rematch":
                            if m.phase != "over":
                                raise ActionError("The game isn't over yet.")
                            room.rematch.add(slot)
                            if msg.get("fighter") in S.FIGHTERS:
                                room.fighters[slot] = msg["fighter"]
                            if room.mode == "cpu":
                                if msg.get("cpu_fighter") in S.FIGHTERS:
                                    room.fighters[1] = msg["cpu_fighter"]
                                start_match(room)
                            elif room.rematch == {0, 1}:
                                start_match(room)
                    except ActionError as e:
                        await send(ws, {"t": "error", "msg": str(e)})
                await broadcast(room)
                ensure_cpu(room)
    except WebSocketDisconnect:
        pass
    finally:
        if room is not None and slot is not None:
            room.clients[slot] = None
            other = room.clients[1 - slot]
            if other is not None:
                await send(other, {"t": "opponent_left"})
            if all(c is None for c in room.clients):
                ROOMS.pop(room.code, None)
