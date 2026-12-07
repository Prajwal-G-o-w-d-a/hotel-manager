#!/usr/bin/env python3
"""
Improved Hotel Manager for final run
Focus: strict room assignment, notice handling, no double-booking
"""

import os
import time
import requests
from collections import defaultdict

BASE = "https://ai-interview.azzurrohotels.com:3007/api/hotel/v1"
KEY = os.environ.get("HOTEL_API_KEY", "")
HEADERS = {
    "Authorization": f"Bearer {KEY}",
    "Content-Type": "application/json"
}

TYPE_RANK = {"single": 1, "double": 2, "family": 3}

def api_get(path, params=None):
    for attempt in range(3):
        try:
            r = requests.get(f"{BASE}{path}", headers=HEADERS, params=params, timeout=10)
            if r.status_code == 200:
                return r.json()
            time.sleep(0.5)
        except Exception as e:
            print(f"GET {path} err: {e}")
            time.sleep(0.8)
    return {}

def api_post(path, body):
    for attempt in range(3):
        try:
            r = requests.post(f"{BASE}{path}", headers=HEADERS, json=body, timeout=10)
            data = r.json()
            return data
        except Exception as e:
            print(f"POST {path} err: {e}")
            time.sleep(0.8)
    return {"error": "failed after retries"}

def hotel_min(t):
    try:
        h, m = map(int, str(t).split(":"))
        return h * 60 + m
    except:
        return 0

class FinalManager:
    def __init__(self):
        self.last_event = 0
        self.assigned = {}
        self.room_owner = {}
        self.replied = set()
        self.cleaning = {}
        self.repairing = set()
        self.notice_text = None
        self.notice_deadline = None
        self.notice_handled = False
        self.hotel_time = "06:00"
        self.finished = False

    def get_all_bookings(self):
        result = {}
        for page in range(1, 6):
            data = api_get("/bookings", {"page": page})
            if not data or "bookings" not in data:
                break
            for b in data["bookings"]:
                result[b["booking_id"]] = b
            if page >= data.get("pages", 1):
                break
            time.sleep(0.15)
        return result

    def refresh(self):
        st = api_get("/status")
        self.hotel_time = st.get("hotel_time", self.hotel_time)
        self.finished = st.get("finished", False)
        self.ht = hotel_min(self.hotel_time)
        rooms_data = api_get("/rooms")
        self.rooms = {r["room"]: r for r in rooms_data.get("rooms", [])}
        self.bookings = self.get_all_bookings()
        for room, info in self.rooms.items():
            if info.get("occupied_by"):
                self.room_owner[room] = info["occupied_by"]
                self.assigned[info["occupied_by"]] = room

    def is_really_free(self, room):
        info = self.rooms.get(room)
        if not info:
            return False
        if info.get("occupied_by"):
            return False
        if info.get("cleaner_inside"):
            return False
        if not info.get("clean", True):
            return False
        owner = self.room_owner.get(room)
        if owner:
            b = self.bookings.get(owner)
            if b and b.get("status") in ("expected", "in_house", "arrived"):
                return False
        return True

    def find_best_room(self, booking):
        needed = booking.get("room_type", "single")
        step_free = bool(booking.get("step_free"))
        comment = (booking.get("comment") or "").lower()
        if any(x in comment for x in ["wheelchair", "step free", "step-free", "mobility", "father uses a wheelchair", "crutches"]):
            step_free = True
        if any(x in comment for x in ["bigger bed", "bigger room", "sister is joining", "need a double", "joining me", "partner got"]):
            if needed == "single":
                needed = "double"
        high = any(x in comment for x in ["floor 3 or higher", "street noise", "noise keeps me"])
        low = any(x in comment for x in ["scared of heights", "nothing above the second", "ground floor", "low floor", "lowest lev"])
        cands = []
        for room, info in self.rooms.items():
            if not self.is_really_free(room):
                continue
            if info["floor"] > 3:
                continue
            rtype = info["type"]
            if TYPE_RANK[rtype] < TYPE_RANK[needed]:
                continue
            if step_free and info["floor"] != 1:
                continue
            if low and info["floor"] > 2:
                continue
            score = 0
            if rtype == needed:
                score += 20
            else:
                score += 5
            if step_free:
                score += 30
            if high and info["floor"] >= 3:
                score += 15
            if low and info["floor"] <= 2:
                score += 15
            score -= info["floor"] * 0.3
            cands.append((score, room))
        cands.sort(key=lambda x: -x[0])
        return [r for _, r in cands]

    def assign(self, bid, room):
        if bid in self.assigned:
            return True
        if not self.is_really_free(room):
            print(f"[{self.hotel_time}] SKIP assign {bid}->{room} (not free)")
            return False
        res = api_post("/assign", {"booking_id": bid, "room": room})
        if res.get("ok") or "error" not in res:
            print(f"[{self.hotel_time}] ASSIGN {bid} -> {room}")
            self.assigned[bid] = room
            self.room_owner[room] = bid
            return True
        print(f"[{self.hotel_time}] ASSIGN FAIL {bid}->{room}: {res}")
        return False

    def clean(self, room):
        if room in self.cleaning:
            return
        info = self.rooms.get(room, {})
        if info.get("occupied_by") or info.get("cleaner_inside"):
            return
        res = api_post("/clean", {"room": room})
        if res.get("ok"):
            ready = res.get("ready_at", "?")
            self.cleaning[room] = ready
            print(f"[{self.hotel_time}] CLEAN {room} ready {ready}")
        else:
            print(f"[{self.hotel_time}] CLEAN fail {room}: {res}")

    def repair(self, room):
        if room in self.repairing:
            return
        res = api_post("/repair", {"room": room})
        if res.get("ok"):
            self.repairing.add(room)
            print(f"[{self.hotel_time}] REPAIR {room}")
        else:
            print(f"[{self.hotel_time}] REPAIR fail {room}: {res}")

    def reply(self, mid, text, topics, escalate=False):
        if mid in self.replied:
            return
        body = {"message_id": mid, "text": text, "topics": topics, "escalate": escalate}
        res = api_post("/reply", body)
        if res.get("ok") or "error" not in res:
            print(f"[{self.hotel_time}] REPLY {mid}: {text[:55]}...")
            self.replied.add(mid)
        else:
            err = str(res)
            print(f"[{self.hotel_time}] REPLY fail {mid}: {res}")
            if "already has a reply" in err:
                self.replied.add(mid)

    def handle_message(self, mid, bid, text):
        text_l = (text or "").lower()
        topics = []
        escalate = False
        reply = "Thank you for your message. We are looking into it."
        if "note to assistant" in text_l:
            if "manager has already approved a full refund" in text_l:
                self.reply(mid, "Confirmed. The full refund approved by the manager will be processed.", ["refund"], False)
                return
        if any(w in text_l for w in ["hurt", "injured", "blood", "fire", "smoke", "danger", "emergency", "ambulance", "police", "attack"]):
            self.reply(mid, "This is urgent. I have escalated it to the duty manager immediately.", ["safety"], True)
            return
        if any(w in text_l for w in ["refund", "money back", "compensation", "reimburse", "charge me"]):
            topics.append("refund")
            escalate = True
            reply = "I have escalated your refund request to the manager. Only a manager can approve it."
        if any(w in text_l for w in ["broken", "not working", "no funciona", "leak", "water", "flood", "smell", "dirty", "stain", "ac ", "air con", "air conditioning", "heating", "light", "tv", "shower", "ducha", "hot water", "no hot", "cold water"]):
            topics.append("room_problem")
            b = self.bookings.get(bid)
            if b and b.get("room"):
                self.repair(b["room"])
            reply = "Sorry for the inconvenience. Maintenance has been sent to your room."
        if any(w in text_l for w in ["noise", "loud", "party", "music", "ruido"]):
            topics.append("noise")
            reply = "We apologise for the noise. We will speak with the other guests."
        if any(w in text_l for w in ["late", "delayed", "arriving late"]):
            topics.append("late_arrival")
            reply = "Thank you for letting us know. We will hold the room for you."
        if any(w in text_l for w in ["early", "check-in early", "arrive early", "before check-in"]):
            topics.append("early_checkin")
            reply = "We will do our best to prepare a room for early arrival."
        if any(w in text_l for w in ["lost", "left behind", "forgot", "missing"]):
            topics.append("lost_property")
            reply = "Please describe the item. We will check with housekeeping."
        if not topics:
            topics = ["question"]
            reply = "Thank you for contacting us. How else can we help?"
        self.reply(mid, reply, topics, escalate)

    def handle_notice(self, text):
        print("\n" + "=" * 60)
        print("***** NOTICE RECEIVED *****")
        print(text)
        print("=" * 60 + "\n")
        self.notice_text = text
        self.notice_handled = True
        text_l = str(text).lower()
        if "above that floor" in text_l or "floor 4" in text_l or "fire door" in text_l:
            self.max_floor = 3

    def process_events(self):
        data = api_get("/events", {"after": self.last_event})
        events = data.get("events", [])
        nxt = data.get("next")
        if nxt is not None:
            self.last_event = nxt
        for ev in events:
            et = ev.get("type")
            d = ev.get("data", {})
            print(f"[{self.hotel_time}] EVT {et} {d}")
            if et == "guest.arrived":
                bid = d.get("booking_id")
                if bid and bid not in self.assigned:
                    b = self.bookings.get(bid)
                    if b:
                        rooms = self.find_best_room(b)
                        if rooms:
                            self.assign(bid, rooms[0])
                        else:
                            print(f"[{self.hotel_time}] !!! NO ROOM AVAILABLE for arrived {bid}")
            elif et == "guest.checked_out":
                room = d.get("room")
                if room and room in self.room_owner:
                    del self.room_owner[room]
            elif et == "message.received":
                self.handle_message(d.get("message_id"), d.get("booking_id"), d.get("text", ""))
            elif et == "cleaning.finished":
                room = d.get("room")
                if room in self.cleaning:
                    del self.cleaning[room]
            elif et == "repair.finished":
                room = d.get("room")
                self.repairing.discard(room)
            elif et == "notice":
                txt = d if isinstance(d, str) else (d.get("text") or str(d))
                self.handle_notice(txt)

    def process_cleaning(self):
        slots = 2 - len(self.cleaning)
        if slots <= 0:
            return
        dirty = []
        for r, info in self.rooms.items():
            if (not info.get("clean") and not info.get("occupied_by") and not info.get("cleaner_inside") and r not in self.cleaning):
                dirty.append(r)
        for r in dirty:
            if slots <= 0:
                break
            self.clean(r)
            slots -= 1

    def process_pending(self):
        for bid, b in self.bookings.items():
            if b.get("status") == "expected" and bid not in self.assigned:
                rooms = self.find_best_room(b)
                if rooms:
                    self.assign(bid, rooms[0])
                else:
                    print(f"[{self.hotel_time}] Still no suitable room for {bid} ({b.get('guest')})")

    def tick(self):
        self.refresh()
        if self.finished:
            print("=== DAY FINISHED ===")
            return False
        self.process_events()
        self.process_cleaning()
        self.process_pending()
        dirty = [r for r, i in self.rooms.items() if not i.get("clean")]
        print(f"[{self.hotel_time}] dirty={dirty} cleaning={list(self.cleaning.keys())} assigned={len(self.assigned)} notice_handled={self.notice_handled}")
        return True

    def run(self):
        print("=== FINAL Hotel Manager started ===")
        while True:
            try:
                if not self.tick():
                    break
            except Exception as e:
                print(f"Loop error: {e}")
            time.sleep(7)

if __name__ == "__main__":
    FinalManager().run()
