"""The money-saving governor (change money-saving-governor; requirements S4b): while Home
Assistant's selector is at "Money-saving governor", it sets room heating on or off and the
leaving-water shift to what the newest served room heating plan (shadow service) gives for
the current hour; a plan arrives about 20 minutes into its hour, and until then the step of
the hour before holds (step_at). It adds no rule of its own to the plan. Before a write it
only lowers a shift to a limit: the shift's range, the unit's 25-37 °C, and for
RESTART_WINDOW after room heating came back on the screed's limit (limit_shift). All writes
go through writer.py.

When it cannot control (Home Assistant or the unit unreadable, no plan for PLAN_MAX_AGE, a
failed write, the write budget used up) it writes nothing and stops marking itself alive
(ALIVE); Home Assistant then puts the unit into its safe state after 30 minutes
(homeassistant/packages/governor.yaml). It carries on by itself: at once when the inputs or
a plan are back, at the next full hour after a failed write, on the next local day after the
budget was used up (principal, 2026-12-28).
"""
import datetime as dt
import json
import math

import writer

UTC = dt.timezone.utc
SELECTOR = "input_select.heat_pump_control"
SAVING = "Money-saving governor"
OUTDOOR = "sensor.altherma_climatecontrol_aussentemperatur"
ALIVE = "input_datetime.heat_pump_saving_alive"  # stamped each pass in which it controls; in a dry run, each pass
NOTIFY = ("notify", "energymanager")
BACK_ACTION = "EM_BACK_TO_UNIT"
DASHBOARD = "/energy-manager/room-heating-plan"
PLAN_MAX_AGE = dt.timedelta(hours=3)        # a plan is followed this long after it was made (principal, 2026-12-28)
PLAN_WAIT = dt.timedelta(minutes=30)        # into an hour, the step before holds this long while the hour's plan is not there (step_at)
RESTART_WINDOW = dt.timedelta(hours=2)      # the screed's limit holds this long after a restart
RESTART_RISE_K = 10.0                       # the water at most this far above the floor at the restart
REPEAT_AFTER = dt.timedelta(minutes=15)     # the same value is written again to an entity only after this
LOWER_AT_ONCE = 3                           # per restart: writes that lower a shift above the screed's limit without that wait
LEFT_OFF_MAX_AGE = dt.timedelta(hours=48)   # a dry run: how long a live "off" counts as left by the governor
UNKNOWN_MAX = dt.timedelta(minutes=15)      # recorded as "unavailable" for longer: room heating may have been off (on_since)

SCHEMA = """
CREATE TABLE IF NOT EXISTS hour (
    time TEXT NOT NULL,             -- UTC, when the governor first acted on this step of this plan
    step TEXT NOT NULL,             -- the step's start, UTC
    plan_made_at TEXT NOT NULL,
    plan_on INTEGER NOT NULL,
    plan_shift REAL,
    shift INTEGER,                  -- the shift after the limits; NULL while off
    floor_c REAL,                   -- the floor at the restart, while the screed's limit holds
    limited TEXT,                   -- which limit changed the shift, else NULL
    dry_run INTEGER NOT NULL
);
"""


class CannotControl(Exception):
    """Nothing can be written this pass; kind is 'inputs' or 'plan'."""

    def __init__(self, kind, why):
        super().__init__(why)
        self.kind = kind


def iso(t):
    return t.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def utc(text):
    t = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    return t.replace(tzinfo=UTC) if t.tzinfo is None else t.astimezone(UTC)


def newest_plan(conn):
    """The plan made last (shadow record), as {"made_at", "steps", "estimate"}, or None."""
    row = conn.execute("SELECT made_at, payload FROM plan WHERE payload IS NOT NULL"
                       " ORDER BY made_at DESC LIMIT 1").fetchone()
    if row is None:
        return None
    p = json.loads(row[1])
    return {"made_at": utc(row[0]), "steps": p["steps"], "estimate": p.get("estimate") or {}}


def floor_before(conn, t):
    """The floor's estimated temperature in the newest plan made at or before t, or None."""
    row = conn.execute("SELECT payload FROM plan WHERE payload IS NOT NULL AND made_at <= ?"
                       " ORDER BY made_at DESC LIMIT 1", (iso(t),)).fetchone()
    if row is None:
        return None
    return (json.loads(row[0]).get("estimate") or {}).get("floor_c")


ON_STATES = ("heat", "cool", "heat_cool")   # the climate entity's states with room heating on, as control() takes them
SILENT = "not recorded"                     # recorded(): a time from which the recorder wrote nothing


def recorded(conn, entity, since, now):
    """The entity's states in Home Assistant's recorder database from the one in force at since
    until now, in order: [(time, state)]. Where the recorder wrote no row of any entity for
    longer than UNKNOWN_MAX (Home Assistant or the host down, a power cut), the entity's state
    is not known: the list has (the start of that time, SILENT)."""
    q = ("SELECT s.last_updated_ts, s.state FROM states s JOIN states_meta m ON s.metadata_id = m.metadata_id"
         " WHERE m.entity_id = ? AND s.last_updated_ts {} ? ORDER BY s.last_updated_ts {}")
    t0 = since.timestamp()
    rows = (conn.execute(q.format("<=", "DESC LIMIT 1"), (entity, t0)).fetchall()
            + conn.execute(q.format(">", "ASC"), (entity, t0)).fetchall())
    last = t0
    for (t,) in conn.execute("SELECT last_updated_ts FROM states WHERE last_updated_ts > ? AND last_updated_ts <= ?"
                             " ORDER BY last_updated_ts", (t0, now.timestamp())).fetchall() + [(now.timestamp(),)]:
        if t - last > UNKNOWN_MAX.total_seconds():
            rows.append((last, SILENT))
        last = t
    # at the same time, a state before the silence that begins with it
    rows.sort(key=lambda r: (r[0], r[1] == SILENT))
    return [(dt.datetime.fromtimestamp(t, UTC), s) for t, s in rows]


def on_since(states, now):
    """When room heating, on now, last came on, from its recorded states ([(time, state)] in
    order, the first one in force RESTART_WINDOW ago): the first "on" after the last "off".
    On throughout: RESTART_WINDOW ago, so the screed's limit is over. Any state that is
    neither on nor "off" ("unavailable", "unknown", SILENT) for up to UNKNOWN_MAX (Home
    Assistant restarting, the cloud away) is no off period; for longer, or in force at the
    window's start, room heating may have been off meanwhile and the "on" after it counts as
    a restart. None if the states do not reach back that far."""
    start = now - RESTART_WINDOW
    if not states or states[0][0] > start:
        return None
    since, gap = start, None
    off = states[0][1] not in ON_STATES  # not known to be on at the window's start
    for t, state in states:
        if state != "off" and state not in ON_STATES:
            gap = t if gap is None else gap
            continue
        if state == "off":
            off = True
        elif off or (gap is not None and t - gap > UNKNOWN_MAX):
            since, off = max(t, start), False
        gap = None
    if off or (gap is not None and now - gap > UNKNOWN_MAX):
        return now  # the record ends without the "on" seen now: it has just come on, or is not yet recorded
    return since


def step_at(plan, now, carried_out=None):
    """The plan's step to carry out now, or None. A step is carried out from when its hour's
    plan arrives (about 20 past) until the next plan arrives: in the first PLAN_WAIT of an
    hour, while the newest plan is from before the hour, the step of the hour before holds
    if it is the one being carried out (carried_out: that step's start). Otherwise each hour
    would begin on the older plan's next step and change again 20 minutes later (principal,
    2026-12-31). In every other case it is the step of the hour that contains now: after
    PLAN_WAIT without a new plan, and when the governor starts or is selected within the
    wait, so that it does not begin with an hour that is over."""
    hour = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    steps = {utc(s["start"]): s for s in plan["steps"]}
    before = hour - dt.timedelta(hours=1)
    if (plan["made_at"] < hour and now - hour < PLAN_WAIT and carried_out is not None
            and utc(carried_out) == before and before in steps):
        return steps[before]
    return steps.get(hour)


def shift_bounds(curve_c):
    """The whole shifts the unit takes at this value of the heating curve: within the entity's
    range and with the target within the unit's limits."""
    lo = max(writer.SHIFT_RANGE[0], math.ceil(writer.LEAVING_WATER[0] - curve_c - 1e-9))
    hi = min(writer.SHIFT_RANGE[1], math.floor(writer.LEAVING_WATER[1] - curve_c + 1e-9))
    return lo, hi


def restart_cap(floor_c, curve_c, margin_k):
    """The highest whole shift that keeps the water within RESTART_RISE_K of the floor at the
    restart: the target stays margin_k lower, since the water settles that far above a target
    (requirements S4b, items 204, 209)."""
    return math.floor(floor_c + RESTART_RISE_K - margin_k - curve_c + 1e-9)


def limit_shift(plan_shift, curve_c, cap=None):
    """The plan's shift as it may be written: a whole degree, at most cap (the screed's limit
    after a restart), within shift_bounds. Returns (the base: the plan's shift under the cap,
    before the bounds; the shift to write; what limited it, or None). A cap below the unit's
    lowest target cannot be kept: the lowest target is written and the note says so (item 208)."""
    want = int(math.floor(plan_shift + 0.5))
    lo, hi = shift_bounds(curve_c)
    base, note = want, None
    if cap is not None and want > cap:
        base = cap
        note = f"screed's limit: shift {want:+d} lowered to {cap:+d}"
    out = min(max(base, lo), hi)
    if cap is not None and out > cap:
        note = f"screed's limit not kept: the unit's lowest target needs shift {out:+d}, the limit allows {cap:+d}"
    elif out != base:
        note = (note + "; " if note else "") + f"shift {base:+d} outside what the unit takes, {out:+d} written"
    return base, out, note


class Saver:
    """One pass a minute (tick). record is governor.Record; plans() opens the shadow record
    read-only; curve(outdoor) is the unit's heating curve; margin_k is how far the water
    settles above a target (the unit model's cycle_frac x overshoot); history(entity, since,
    now) gives the entity's recorded states as recorded() does."""

    def __init__(self, ha, record, plans, tz, curve, margin_k, dry_run=True, sleep=None, clock=None, wall=None,
                 history=None):
        self.ha, self.record, self.plans, self.tz, self.curve = ha, record, plans, tz, curve
        self.margin_k, self.dry_run, self.history = margin_k, dry_run, history
        self.now = None
        self.wall = wall or (lambda: self.now)
        kw = {k: v for k, v in (("sleep", sleep), ("clock", clock)) if v is not None}
        self.writer = writer.Writer(ha, lambda e, v, r: record.write(self.wall(), e, v, r),
                                    lambda: record.writes_on(self.wall().astimezone(tz).date()), dry_run,
                                    allowed=self.still_selected, **kw)
        self.reset()

    def reset(self):
        self.paused_until = None    # after a failed write or a used-up budget: no pass before this
        self.cause = None           # why it cannot control, as last recorded: its kind
        self.last = {}              # entity -> (value, time) of the last write tried
        self.was_on = None          # room heating as seen at the last pass that read it
        self.on_since = None        # when room heating came on, as far as known (restart_time)
        self.cap = None             # (restart time, the cap, the floor then) while the screed's limit holds
        self.alive_failed = False
        self.lowered = (None, 0)    # (restart time, shifts lowered at once since it)
        self.virtual = {}           # in a dry run: the state as if its writes had been made
        self.logged = None          # (step, plan made at, shift) last put into the table hour: the step being carried out

    def still_selected(self):
        try:
            return self.ha.state(SELECTOR)["state"] == SAVING
        except Exception as e:
            raise writer.Stop(f"the selector could not be read before a write ({type(e).__name__}: {e})") from e

    def notify(self, message):
        if self.dry_run:
            message = "(Dry run, nothing written.) " + message
        data = {"message": message, "title": "Money-saving governor",
                "data": {"actions": [{"action": BACK_ACTION, "title": "Back to the unit"}],
                         "clickAction": DASHBOARD, "url": DASHBOARD}}
        try:
            self.ha.call(*NOTIFY, data)
        except Exception as e:
            self.record.event(self.wall(), "notification failed",
                              {"message": message, "error": f"{type(e).__name__}: {e}"})

    def cannot(self, kind, why, until=None, tell=False):
        """Record why nothing is written, once per kind in a row; notify for a failed write or
        the budget (the safe state's notification comes from Home Assistant)."""
        self.paused_until = until
        if kind == self.cause:
            return
        self.cause = kind
        t = self.wall()
        self.record.event(t, "saving cannot control", {"kind": kind, "why": why,
                                                       "until": None if until is None else iso(until)},
                          t.astimezone(self.tz).date().isoformat())
        if tell:
            self.notify(f"Not controlling: {why}. It tries again"
                        f" {'at ' + until.astimezone(self.tz).strftime('%H:%M') if until else 'each minute'}."
                        " After 30 minutes Home Assistant puts the unit into its safe state.")

    def tick(self, now):
        self.now = now
        try:
            selected = self.ha.state(SELECTOR)["state"] == SAVING
        except Exception:
            return  # Home Assistant unreadable: nothing is written, and no sign of life
        if not selected:
            self.reset()
            return
        if self.dry_run and not self.left_off():
            # A dry run changes nothing at the unit: Home Assistant must not apply the safe
            # state while the service runs, whatever the dry run finds.
            self.alive()
        if self.paused_until is not None and now < self.paused_until:
            return
        local = now.astimezone(self.tz)
        if not self.dry_run and self.alive_failed:
            # Without the sign of life Home Assistant's safe state and this governor would
            # write over each other: nothing is written until the stamp works again.
            self.alive()
            if self.alive_failed:
                return
        if self.record.writes_on(local.date()) >= writer.MAX_WRITES:
            tomorrow = dt.datetime.combine(local.date() + dt.timedelta(days=1), dt.time(), self.tz)
            self.cannot("budget", f"{writer.MAX_WRITES} writes made today, the most allowed", tomorrow, tell=True)
            return
        try:
            self.control(now)
        except writer.Deselected:
            return
        except CannotControl as e:
            self.cannot(e.kind, str(e))
            return
        except writer.Stop as e:
            next_hour = now.replace(minute=0, second=0, microsecond=0) + dt.timedelta(hours=1)
            self.cannot("write", str(e), next_hour, tell=True)
            return
        if self.cause is not None:
            self.record.event(self.wall(), "saving carried on", {"after": self.cause},
                              local.date().isoformat())
            self.cause = None
        self.paused_until = None
        if not self.dry_run:
            self.alive()

    def alive(self):
        """The sign of life for Home Assistant. Without it Home Assistant applies the safe
        state after 30 minutes; a stamp that fails is recorded and notified once."""
        try:
            self.ha.call("input_datetime", "set_datetime", {"entity_id": ALIVE, "timestamp": self.wall().timestamp()})
            self.alive_failed = False
        except Exception as e:
            if not self.alive_failed:
                self.alive_failed = True
                self.record.event(self.wall(), "saving sign of life failed", {"error": f"{type(e).__name__}: {e}"})
                self.notify(f"Its sign of life could not be written to Home Assistant ({type(e).__name__}); Home"
                            " Assistant will apply the safe state after 30 minutes. After a deploy, Home Assistant"
                            " may need a restart to load the helper.")

    def left_off(self):
        """In a dry run: room heating is really off and the last write made to it was this
        service's "off" (a live governor left it so before the dry run began). Then no sign of
        life is given, so that Home Assistant's safe state switches it on."""
        try:
            if self.ha.state(writer.HEATING)["state"] != "off":
                return False
        except Exception:
            return False
        row = self.record.conn.execute("SELECT value, time FROM write WHERE entity = ? AND result = 'done'"
                                       " ORDER BY rowid DESC LIMIT 1", (writer.HEATING,)).fetchone()
        # an older "off" is not the governor's any more: the safe state has long acted on it
        return row is not None and row[0] == "off" and self.now - utc(row[1]) < LEFT_OFF_MAX_AGE

    def control(self, now):
        try:
            current = writer._number(self.ha.state(writer.SHIFT)["state"])
            heating = self.ha.state(writer.HEATING)
            outdoor_c = float(self.ha.state(OUTDOOR)["state"])
            self.ha.state(ALIVE)  # the helper of the sign of life exists: Home Assistant can apply the safe state
            if not math.isfinite(outdoor_c):
                raise ValueError(f"outdoor temperature {outdoor_c}")
            if current is None or heating["state"] not in ("off", "heat", "cool", "heat_cool"):
                raise ValueError(f"shift {current}, room heating {heating['state']}")
        except Exception as e:
            raise CannotControl("inputs", f"Home Assistant or the unit unreadable ({type(e).__name__}: {e})") from e
        is_on = heating["state"] != "off"
        if self.dry_run:
            is_on = self.virtual.get("on", is_on)
            current = self.virtual.get("shift", current)
        # When room heating came on: seen off at the pass before, so now; or, at the first pass
        # with it on, from its recorded states (a later restart of Home Assistant or a spell of
        # "unavailable" then changes nothing).
        if not is_on:
            self.on_since = None
        elif self.was_on is False:
            self.on_since = now
        elif self.on_since is None:
            self.on_since = self.came_on(heating, now)
        self.was_on = is_on
        curve_c = float(self.curve(outdoor_c))
        try:
            conn = self.plans()
        except Exception as e:
            raise CannotControl("plan", f"the plans cannot be read ({type(e).__name__}: {e})") from e
        try:
            plan = newest_plan(conn)
            if plan is None or now - plan["made_at"] > PLAN_MAX_AGE:
                raise CannotControl("plan", "no room heating plan made in the last"
                                    f" {PLAN_MAX_AGE.seconds // 3600} h")
            step = step_at(plan, now, None if self.logged is None else self.logged[0])
            if step is None:
                raise CannotControl("plan", "the newest room heating plan has no step for this time")
            want_on = bool(step["on"])
            base = shift = note = floor_c = None
            if want_on:
                restart = now if not is_on else self.on_since
                cap = None
                if now - restart < RESTART_WINDOW:
                    if self.cap is None or self.cap[0] != restart:
                        floor_c = floor_before(conn, restart)
                        if floor_c is None:
                            raise CannotControl("plan", "no floor estimate in the plan for the screed's limit")
                        self.cap = (restart, restart_cap(float(floor_c), curve_c, self.margin_k), float(floor_c))
                    # The limit is on the target: when it gets colder within the window the
                    # curve rises and the cap falls with it; it does not rise again, so the
                    # shift does not follow the sensor's noise.
                    self.cap = (restart, min(self.cap[1], restart_cap(self.cap[2], curve_c, self.margin_k)), self.cap[2])
                    cap, floor_c = self.cap[1], self.cap[2]
                base, shift, note = limit_shift(float(step["shift_k"]), curve_c, cap)
        except CannotControl:
            raise
        except Exception as e:  # an unreadable record, a plan without the fields
            raise CannotControl("plan", f"the plans cannot be read ({type(e).__name__}: {e})") from e
        finally:
            conn.close()
        key = (step["start"], iso(plan["made_at"]), shift)
        if key != self.logged:
            self.logged = key
            self.record.add("hour", iso(now), step["start"], iso(plan["made_at"]), int(want_on),
                            step.get("shift_k"), shift, floor_c, note, int(self.dry_run))
        if not want_on:
            if is_on and self.may(writer.HEATING, "off"):
                self.writer.set_heating(False)
                self.virtual["on"] = False
                self.on_since, self.was_on = None, False
            return
        # A shift written earlier under a slightly different outdoor temperature stays if it
        # lies between the plan's shift under the cap and the one to write now, and not above
        # the unit's highest: the shift does not follow the sensor's noise. It is never above
        # the cap or the plan's shift.
        keep = min(base, shift) <= current <= max(base, shift) and current <= shift_bounds(curve_c)[1]
        if current != shift and not keep:
            # A shift above the screed's limit is lowered at once, up to LOWER_AT_ONCE times per
            # restart (the unit's schedule or a person set it right after this governor's
            # write); any other write of the same value waits for REPEAT_AFTER.
            restart = None if self.cap is None else self.cap[0]
            if self.lowered[0] != restart:
                self.lowered = (restart, 0)
            if cap is not None and current > cap and self.lowered[1] < LOWER_AT_ONCE:
                self.lowered = (restart, self.lowered[1] + 1)
            elif not self.may(writer.SHIFT, shift):
                return  # room heating is not switched on at another shift than this pass's
            self.last[writer.SHIFT] = (shift, now)
            self.writer.set_shift(shift, curve_c + shift)
            self.virtual["shift"] = float(shift)
        if not is_on and self.may(writer.HEATING, "heat"):
            self.writer.set_heating(True)
            self.virtual["on"] = True
            self.on_since, self.was_on = self.wall(), True
            if self.cap is not None and self.cap[0] == now:
                self.cap = (self.on_since,) + self.cap[1:]
                self.lowered = (self.on_since, self.lowered[1])

    def came_on(self, heating, now):
        """When room heating, found on at this governor's first pass, came on: from its
        recorded states (on_since). A deploy restarts Home Assistant too, which moves the
        entity's last change to that restart; on 2026-12-31 the screed's limit so held for 2 h
        after a deploy although room heating had been on for 9 h (principal, 2026-12-31).
        Without a usable record it is the entity's last change, and the record says why."""
        if self.history is None:
            return self.entity_since(heating, now)
        try:
            since = on_since(self.history(writer.HEATING, now - RESTART_WINDOW, now), now)
            why = "the recorded states do not reach back 2 h"
        except Exception as e:
            since, why = None, f"{type(e).__name__}: {e}"
        if since is not None:
            return since
        since = self.entity_since(heating, now)
        self.record.event(self.wall(), "saving restart time from the entity's last change",
                          {"why": why, "since": iso(since)})
        return since

    @staticmethod
    def entity_since(heating, now):
        """The entity's last change, or now if it cannot be read (the limit then holds anew)."""
        try:
            return utc(heating["last_changed"])
        except Exception:
            return now

    def may(self, entity, value):
        """Whether to write value to entity now: not the same value again within REPEAT_AFTER
        (Onecta's state reaches Home Assistant late, and another's change is written back at
        most that often)."""
        last = self.last.get(entity)
        if last is not None and last[0] == value and self.now - last[1] < REPEAT_AFTER:
            return False
        self.last[entity] = (value, self.now)
        return True
