"""
GameAI.py - INF1771 Desafio dos Drones

States:
  EXPLORE  - walk to the next safe, unvisited cell
  FARM     - walk to a cell with treasure
  COLLECT  - pick an item
  EVADE    - turn 90 degrees, then run
  FLEE     - run away; treasures in reach considered taken
  WAIT     - nothing to do: idle near the next treasure to respawn (idling costs nothing)
"""

import functools
import math
import random
import threading
import time
from collections import deque

try:
    from Map.Position import Position
except Exception: #simulator
    class Position:
        def __init__(self, x=0, y=0):
            self.x, self.y = x, y


#Configuration
class Config:
    WIDTH, HEIGHT = 59, 34

    TREASURE_RESPAWN_GUESS = 15.0 
    RESPAWN_GROWTH = 1.25
    RESPAWN_MAX = 90.0

    POWERUP_ENERGY_THRESHOLD = 80
    LOW_ENERGY = 50
    MAX_PICK_TRIES = 2 

    ENEMY_TAKEN_RADIUS = 7
    TICKS_PER_RANGE = 1
    FLEE_MAX_PATH = 10
    FLEE_MIN_TICKS = 6

    HIT_BURST_MIN, HIT_BURST_MAX = 1, 5

    SHOOT_ENEMY_IN_SIGHT = False
    SHOOT_MAX_DIST = 3

    HIT_SIDESTEP_FIRST = True    
    HIT_REPEAT_WINDOW = 10    
    FLEE_LINE_OF_SIGHT = True  
    LOS_PENALTY_CELL = 6     
    LOS_PENALTY_PATH = 1.5     
    LOS_PENALTY_BACKUP = 2    
    FLEE_EARLY = True        
    EARLY_KNOWN_CELLS = 200 
    FLEE_MAX_PATH_EARLY = 15
    FRONTIER_FLEE_BONUS = 2
    STEPS_CLEAR_TICKS = 4  
    DANGER_MAP = True     
    DANGER_TTL = 25.0
    DANGER_RADIUS = 8
    DANGER_WEIGHT = 6             
    HEALTH_MANAGEMENT = True
    EARLY_GAME_SECONDS = 120
    POWERUP_THRESHOLD_EARLY = 95
    CAUTIOUS_ENERGY = 30        
    SHOOT_WHEN_CORNERED = True
    CORNERED_STEPS = 3
    VERIFIED_ESCAPE = True
    ESCAPE_BUMP_COOLDOWN = 12

    STEPS_MODE = "manhattan2"

    NEW_MATCH_GAP = 20.0

    STALE_OBS_TICKS = 3
    VERBOSE = True


DIRS = {"north": (0, -1), "east": (1, 0), "south": (0, 1), "west": (-1, 0)}
ORDER = ["north", "east", "south", "west"]

DIR_ALIASES = {"n": "north", "norte": "north", "s": "south", "sul": "south", "e": "east", "l": "east",
               "leste": "east", "w": "west", "o": "west", "oeste": "west"}

#Types of houses
UNKNOWN = 0
SAFE    = 1
VISITED = 2
WALL    = 3
SUSPECT = 4


def locked(fn):
    @functools.wraps(fn)
    def wrapper(self, *a, **k):
        with self._lock:
            return fn(self, *a, **k)
    return wrapper

CELL_CHAR = {
    UNKNOWN : " ",
    SAFE    : ".",
    VISITED : ":",
    WALL    : "#",
    SUSPECT : "?"
}


def turn_right(d):
    return ORDER[(ORDER.index(d) + 1) % 4]


def turn_left(d):
    return ORDER[(ORDER.index(d) - 1) % 4]


def opposite(d):
    return ORDER[(ORDER.index(d) + 2) % 4]


def manhattan(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


#Game AI
class GameAI:
    player = Position()
    state  = "ready"
    dir    = "north"
    score  = 0
    energy = 0

    def __init__(self, clock=None, rng=None, config=Config):
        self.configuration = config
        self._lock = threading.RLock()
        self.last_decision_time = None
        self._warned_dir = False
        self.clock = clock or time.time
        self.rng = rng or random.Random()
        self.player = Position()
        self.dir = "north"
        self.state = "ready"
        self.score = 0
        self.energy = 100
        self.reset_world()

    # world
    def reset_world(self):
        W, H = self.configuration.WIDTH, self.configuration.HEIGHT
        self.grid = [[UNKNOWN] * H for _ in range(W)]
        self.treasures = {}
        self.sensors = set()
        self.enemy_ahead = None 
        self.pending_hit = False
        self.pending_blocked = False
        self.obs_fresh = False
        self.stale_ticks = 0
        self.last_action = None
        self.last_target_cell = None
        self.last_move_from = None 
        self.last_bump_tick = -999
        self.mode = "EXPLORE"
        self.flee_target = None
        self.flee_ticks = 0
        self.threat_zones = []
        self.hit_burst = 0
        self.burst_action = "andar"
        self.last_hit_tick = -999
        self.last_hit_reaction = None
        self.last_enemy_tick = -999
        self.last_threat = None
        self.threat_in_line = False
        self.cornered = False
        self.threat_candidates = None  
        self.sightings = []
        self.start_time = None
        self.pick_tries = 0
        self.pick_cell = None
        self.tick = 0
        self.stats = {
            "picks": 0,
            "flees": 0,
            "evades": 0,
            "shots": 0
        }

    def in_bounds(self, c):
        return (0 <= c[0] < self.configuration.WIDTH) and (0 <= c[1] < self.configuration.HEIGHT)

    def cell(self, c):
        if self.in_bounds(c):
            return self.grid[c[0]][c[1]]
        else:
            return WALL

    def set_cell(self, c, v):
        if self.in_bounds(c):
            self.grid[c[0]][c[1]] = v

    def neighbours(self, c):
        for dx, dy in DIRS.values():
            n = (c[0] + dx, c[1] + dy)

            if self.in_bounds(n):
                yield n

    def passable(self, c):
        return self.cell(c) in (SAFE, VISITED)

    @property
    def pos(self):
        return (self.player.x, self.player.y)

    def ahead(self, d=None, steps=1):
        dx, dy = DIRS[d or self.dir]

        return (self.pos[0] + dx * steps, self.pos[1] + dy * steps)

    # devkit interface
    @locked
    def SetStatus(self, x, y, dir, state, score, energy):
        self.SetPlayerPosition(int(x), int(y))
        d = str(dir).strip().lower()
        d = DIR_ALIASES.get(d, d)

        if d not in DIRS:
            if not self._warned_dir:
                print(f"!! unknown direction '{dir}' from the server - map it in DIR_ALIASES")
                self._warned_dir = True
            d = self.dir
        
        self.dir = d
        new_state = str(state).lower()

        if new_state in ("ready", "gameover") and self.state == "game":
            self.reset_world()
        
        self.state  = new_state
        self.score  = int(score)
        self.energy = int(energy)

    def GetPlayerPosition(self):
        return Position(self.player.x, self.player.y)

    def SetPlayerPosition(self, x, y):
        self.player.x, self.player.y = x, y

    def NextPosition(self):
        a = self.ahead()

        return Position(a[0], a[1])

    def GetAllAdjacentPositions(self):
        return [Position(n[0], n[1]) for n in self.neighbours(self.pos)]

    def GetCurrentObservableAdjacentPositions(self):
        return self.GetAllAdjacentPositions()

    @locked
    def GetObservations(self, o):
        events_only = True
        new_sensors = set()
        enemy       = None

        for raw in o:
            s = raw.strip()
            low = s.lower()

            if not low:
                continue

            if low.startswith("damage"):
                self.pending_hit = True
            elif low.startswith("hit"):
                self.log("  >> our shot hit an enemy")
            elif low == "blocked":
                self.pending_blocked = True
                events_only = False
            elif low.startswith("enemy"):
                events_only = False
                try:
                    enemy = int(low.split("#")[1])
                except Exception:
                    enemy = 5
            else:
                events_only = False
                new_sensors.add(low)

        if not events_only:
            self.sensors = new_sensors
            self.enemy_ahead = enemy
            self.obs_fresh = True

    @locked
    def GetObservationsClean(self):
        self.sensors = set()
        self.enemy_ahead = None
        self.pending_blocked = False
        self.obs_fresh = True

    #inference
    def update_model(self):
        p = self.pos
        #only if we did not move, otherwise the move worked and "blocked" belongs to something else
        if self.pending_blocked and self.last_target_cell is not None and p == self.last_move_from:
            self.set_cell(self.last_target_cell, WALL)
            self.last_bump_tick = self.tick
            self.log(f"  blocked -> wall at {self.last_target_cell}")
        
        self.pending_blocked = False

        self.set_cell(p, VISITED)
        danger_signal = "breeze" in self.sensors or "flash" in self.sensors

        for n in self.neighbours(p):
            st = self.cell(n)

            if st in (WALL, VISITED):
                continue

            if not danger_signal:
                self.set_cell(n, SAFE)
            
            elif st == UNKNOWN:
                self.set_cell(n, SUSPECT)

        now = self.clock()
        if (("bluelight" in self.sensors) or ("weaklight" in self.sensors)):
            kind = "blue"
        else:
            if "redlight" in self.sensors:
                kind = "red"
            else:
                kind = None

        if kind and (p not in self.treasures):
            self.treasures[p] = {
                "next" : now,
                "est"  : self.configuration.TREASURE_RESPAWN_GUESS,
                "kind" : kind
            }

            self.log(f"  new {'treasure' if kind == 'blue' else 'power-up'} spot {p} (known spots: {len(self.treasures)})")

    def at_light(self):
        s = self.sensors
        
        if "bluelight" in s or "weaklight" in s:
            return True
        
        if "redlight" in s and self.energy < self.powerup_threshold():
            return True
        
        return False

    def powerup_threshold(self):
        configuration = self.configuration

        if configuration.HEALTH_MANAGEMENT and self.start_time is not None \
                and self.clock() - self.start_time < configuration.EARLY_GAME_SECONDS:
            return configuration.POWERUP_THRESHOLD_EARLY
        
        return configuration.POWERUP_ENERGY_THRESHOLD

    def known_count(self):
        return sum(1 for col in self.grid for v in col if v in (SAFE, VISITED))

    def in_fire_line(self, c, threat):
        if c[0] != threat[0] and c[1] != threat[1]:
            return False
        
        dx = (threat[0] > c[0]) - (threat[0] < c[0])
        dy = (threat[1] > c[1]) - (threat[1] < c[1])
        p = c

        while p != threat:
            p = (p[0] + dx, p[1] + dy)
            if p != threat and self.cell(p) == WALL:
                return False
        
        return True

    def danger(self, c):
        configuration = self.configuration

        if not configuration.DANGER_MAP or not self.sightings:
            return 0.0
        
        now = self.clock()
        self.sightings = [(p, t) for p, t in self.sightings if now - t < configuration.DANGER_TTL]
        total = 0.0

        for p, t in self.sightings:
            d = manhattan(c, p)
            if d < configuration.DANGER_RADIUS:
                total += (1 - d / configuration.DANGER_RADIUS) * (1 - (now - t) / configuration.DANGER_TTL)
        
        return total

    def danger_weight(self):
        w = self.configuration.DANGER_WEIGHT
        
        if self.configuration.HEALTH_MANAGEMENT and self.energy <= self.configuration.CAUTIOUS_ENERGY:
            w *= 3
        
        return w

    #planning
    def unverified_ok(self):
  
        #Under fire one such gamble is fine, but not right after we just bumped.
        if not self.configuration.VERIFIED_ESCAPE:
            return True

        return (self.tick - self.last_bump_tick) > self.configuration.ESCAPE_BUMP_COOLDOWN

    def escape_ok(self, c):
        st = self.cell(c)

        return st == VISITED or (st == SAFE and self.unverified_ok())

    def bfs(self, start, max_depth=None, careful=False):

        dist = {start: 0}
        parent = {start: None}
        q = deque([start])
        gamble = careful and self.unverified_ok()

        while q:
            c = q.popleft()
            if max_depth is not None and dist[c] >= max_depth:
                continue

            if careful and self.cell(c) != VISITED:
                continue

            for n in self.neighbours(c):
                if n in dist:
                    continue

                st = self.cell(n)

                if st == VISITED or (st == SAFE and ((not careful) or gamble)):
                    dist[n] = dist[c] + 1
                    parent[n] = c
                    q.append(n)

        return dist, parent

    @staticmethod
    def first_step(parent, start, target):
        c = target

        while parent[c] is not None and parent[c] != start:
            c = parent[c]
        return c

    def step_towards(self, nxt):
        d = (nxt[0] - self.pos[0], nxt[1] - self.pos[1])
        want = next(k for k, v in DIRS.items() if v == d)

        if want == self.dir:
            return self.move("andar", nxt)
        
        if want == opposite(self.dir):
            return self.move("andar_re", nxt)
        
        if want == turn_right(self.dir):
            return "virar_direita"
        else:
            return "virar_esquerda"

    def move(self, action, target):
        self.last_target_cell = target
        self.last_move_from = self.pos

        return action

    def go_to(self, target, dist, parent):
        if target == self.pos:
            return None

        return self.step_towards(self.first_step(parent, self.pos, target))

    # behaviours
    def add_threat_zone(self, centre):
        for z in self.threat_zones:
            if z["centre"] == centre:
                z["born"] = self.tick # same spot seen again
                z["marked"] = set()
                return

        self.threat_zones.append({"centre": centre, "born": self.tick, "marked": set()})

    def update_threat_zones(self):
        now = self.clock()
        alive = []

        for z in self.threat_zones:
            elapsed = self.tick - z["born"]
            radius = min(self.configuration.ENEMY_TAKEN_RADIUS, elapsed // self.configuration.TICKS_PER_RANGE)
            
            for c, t in self.treasures.items():
                if c not in z["marked"] and manhattan(c, z["centre"]) <= radius:
                    z["marked"].add(c)
                    t["next"] = max(t["next"], now + t["est"])
                    self.log(f"  enemy from {z['centre']} could reach {c} (range {radius}) -> considered taken")
            
            if radius < self.configuration.ENEMY_TAKEN_RADIUS:
                alive.append(z)

        self.threat_zones = alive

    def adjacent_enemy_candidates(self):
        ahead = self.ahead()
        return [n for n in self.neighbours(self.pos) if self.cell(n) != WALL and n != ahead]

    def start_flee(self):
        self.threat_candidates = None

        if self.enemy_ahead is not None:
            threat, in_line = self.ahead(steps=self.enemy_ahead), True
        else:
            threat  = self.pos
            in_line = False

            if self.configuration.STEPS_MODE == "adjacent":
                cands = self.adjacent_enemy_candidates()

                if len(cands) == 1:
                    threat  = cands[0]
                    in_line = True
                elif cands:
                    self.threat_candidates = cands

        self.add_threat_zone(threat)
        self.last_enemy_tick = self.tick
        self.last_threat, self.threat_in_line = threat, in_line

        if self.configuration.DANGER_MAP:
            self.sightings.append((threat, self.clock()))
    
        self.plan_flee()

    def plan_flee(self):
        configuration = self.configuration

        threat, in_line = self.last_threat, self.threat_in_line
        threats = self.threat_candidates or [threat]

        exposed_to = lambda c: any(self.in_fire_line(c, t) for t in threats)
        early = configuration.FLEE_EARLY and self.known_count() < configuration.EARLY_KNOWN_CELLS

        depth = configuration.FLEE_MAX_PATH_EARLY if early else configuration.FLEE_MAX_PATH
        dist, parent = self.bfs(self.pos, depth, careful=configuration.VERIFIED_ESCAPE)

        if len(dist) == 1:
            dist, parent = self.bfs(self.pos, depth)

        behind = self.ahead(opposite(self.dir))

        best, best_score = None, -1e9
        self.cornered = in_line

        for c, d in dist.items():
            if d == 0:
                continue

            exposed = exposed_to(c)

            if in_line and not exposed and d <= configuration.CORNERED_STEPS:
                self.cornered = False

            sc = min(manhattan(c, t) for t in threats) - 0.4 * d

            if configuration.FLEE_LINE_OF_SIGHT:
                if exposed:
                    sc -= configuration.LOS_PENALTY_CELL

                p, k = parent[c], 0

                while p is not None and p != self.pos:
                    k += exposed_to(p)
                    p = parent[p]

                sc -= configuration.LOS_PENALTY_PATH * k
                first = self.first_step(parent, self.pos, c)

                if in_line and first == behind and exposed_to(first):
                    sc -= configuration.LOS_PENALTY_BACKUP

            elif in_line and (c[0] == threat[0] or c[1] == threat[1]):
                sc -= 4
            
            if early and (self.cell(c) == SAFE or any(self.cell(n) == SAFE for n in self.neighbours(c))):
                sc += configuration.FRONTIER_FLEE_BONUS
            
            if sc > best_score:
                best, best_score = c, sc
    
        self.flee_target = best
        self.flee_ticks = configuration.FLEE_MIN_TICKS

    def react_to_hit(self):
        configuration = self.configuration
        repeat = self.tick - self.last_hit_tick <= configuration.HIT_REPEAT_WINDOW
        self.last_hit_tick = self.tick

        if configuration.SHOOT_WHEN_CORNERED and self.enemy_ahead is not None:
            self.last_threat, self.threat_in_line = self.ahead(steps=self.enemy_ahead), True
            self.plan_flee()

            if self.cornered:
                self.stats["shots"] += 1
                return "atacar", f"hit, cornered, enemy {self.enemy_ahead} ahead: shooting back"
        
        if configuration.HIT_SIDESTEP_FIRST and self.enemy_ahead is None and not (repeat and self.last_hit_reaction == "move"):

            moves = [(act, self.ahead(d)) for act, d in (("andar", self.dir), ("andar_re", opposite(self.dir)))]
            def not_visited(m):
                destination_position = m[1]
                cell_state = self.cell(destination_position)
    
                if cell_state != VISITED:
                    return True   
                else:
                    return False  

            moves.sort(key=not_visited)
            for act, cell in moves:
                if self.escape_ok(cell):
                    self.last_hit_reaction = "move"
                    self.burst_action = act
                    self.hit_burst = self.rng.randint(configuration.HIT_BURST_MIN, configuration.HIT_BURST_MAX) - 1
                    self.flee_target = None
                    self.stats["evades"] += 1
                    self.log(f"  HIT! no enemy ahead -> {act} at once, then {self.hit_burst} more step(s)")

                    return self.move(act, cell), "hit: leaving a side shooter's line"

        self.last_hit_reaction = "turn"
        self.burst_action = "andar"
        why = "hit again: shooter ahead/behind" if repeat else "took damage"

        return self.evade_hit(), why

    def evade_hit(self):
        cx, cy = (self.configuration.WIDTH - 1) / 2, (self.configuration.HEIGHT - 1) / 2
        vx, vy = cx - self.pos[0], cy - self.pos[1]

        dist = math.hypot(vx, vy)
        dmax = math.hypot(cx, cy)

        far = min(1.0, dist / dmax) if dmax else 0.0
        ldx, ldy = DIRS[turn_left(self.dir)]

        if dist > 0:
            align_left = (ldx * vx + ldy * vy) / dist
        else:
            align_left = 0.0

        p_left = 0.5 + 0.5 * far * align_left
        go_left = self.rng.random() < p_left

        def rank(d): 
            st = self.cell(self.ahead(d))

            if st == VISITED:
                return 2
            if st == SAFE and self.unverified_ok():
                return 1
            if st == WALL:
                return -1
            return 0

        rl, rr = rank(turn_left(self.dir)), rank(turn_right(self.dir))

        if self.configuration.VERIFIED_ESCAPE and rl != rr:
            go_left = rl > rr 

        self.hit_burst = self.rng.randint(self.configuration.HIT_BURST_MIN, self.configuration.HIT_BURST_MAX)
        self.flee_target = None
        self.stats["evades"] += 1
        self.log(f"  HIT! dist-to-centre factor={far:.2f} P(left)={p_left:.2f} -> {'left' if go_left else 'right'}, then {self.hit_burst} step(s)")

        if go_left:
            return "virar_esquerda"
        else:
            return "virar_direita"

    def pick_treasure_target(self, dist):
        now = self.clock()
        want_power = self.energy < self.powerup_threshold()
        low = self.energy <= self.configuration.LOW_ENERGY
        w = self.danger_weight()
        ready = []

        for c, d in dist.items():
            t = self.treasures.get(c)
            if ((not t) or (t["next"] > now)):
                continue
            if t["kind"] == "red":
                if not want_power:
                    continue

                if low:
                    d = d * 0.3

            ready.append((d + w * self.danger(c), c))

        if ready:
            return min(ready)[1] 
        else:
            return None

    def frontier_target(self, dist):
        best = None
        w = self.danger_weight()

        for c, d in dist.items():

            if self.cell(c) == SAFE:
                d = d + w * self.danger(c)

                if best is None or d < best[0]:
                    best = (d, c)

        if best:
            return best[1]
        else:
            return None

    def wait_target(self, dist):
        known = [(t["next"], c) for c, t in self.treasures.items() if c in dist and t["kind"] == "blue"]

        if known:
            return min(known)[1]     
        else:
            None

    #Decision
    @locked
    def GetDecision(self):
        now = self.clock()

        if self.last_decision_time is not None and now - self.last_decision_time > self.configuration.NEW_MATCH_GAP:
            self.log(f"== no decision requested for {now - self.last_decision_time:.0f}s: new match, clearing the map")
            self.reset_world()
        
        self.last_decision_time = now
        self.tick += 1

        if self.state == "dead":
            return ""

        if (
            (not self.obs_fresh) and
            (self.stale_ticks < self.configuration.STALE_OBS_TICKS) and
            (not self.pending_hit)
        ):
            self.stale_ticks += 1
            return ""
        
        self.stale_ticks = 0
        self.obs_fresh = False

        if self.start_time is None:
            self.start_time = self.clock()

        self.update_model()
        self.update_threat_zones()
        action, why = self.decide()
        self.last_action = action
        
        if action not in ("andar", "andar_re"):
            self.last_target_cell = None
        
        self.log(f"[{self.tick:5d}] {self.mode:7s} pos={self.pos} {self.dir:5s} E={self.energy:3d} "
                 f"S={self.score:6d} sens={','.join(sorted(self.sensors)) or '-'} -> {action or 'idle'} ({why})")
        
        return action

    def decide(self):
        configuration = self.configuration
        now = self.clock()
        enemy_seen = (("steps" in self.sensors) or (self.enemy_ahead is not None))

        if self.at_light(): #is on the same house as an item
            if self.pick_cell != self.pos:
                self.pick_cell, self.pick_tries = self.pos, 0
            
            if self.pick_tries < configuration.MAX_PICK_TRIES:
                self.pick_tries += 1
                self.mode = "COLLECT"

                if self.pos in self.treasures:
                    t = self.treasures[self.pos]
                    t["next"] = now + t["est"]
                self.stats["picks"] += 1
                note = ""

                if enemy_seen:
                    self.stats["flees"] += 1
                    self.start_flee()
                    self.mode = "FLEE"
                    note = ", enemy near: fleeing next"
    
                if self.pending_hit:
                    note += ", hit pending: evading next"

                if "redlight" in self.sensors:
                    return "pegar_powerup", "power-up under us" + note
                
                return "pegar_ouro", "treasure under us" + note
        elif ((self.pos in self.treasures) and (self.pick_cell != self.pos)):
            t = self.treasures[self.pos]

            if t["next"] <= now:
                t["est"] = min(configuration.RESPAWN_MAX, t["est"] * configuration.RESPAWN_GROWTH)
                t["next"] = now + t["est"] * 0.5
                self.pick_cell = self.pos
                self.log(f"  spot {self.pos} empty, respawn estimate now {t['est']:.0f}s")

        if self.pending_hit: #was hit
            self.pending_hit = False
            self.mode = "EVADE"

            return self.react_to_hit()
        if self.hit_burst > 0:
            self.hit_burst -= 1

            d = self.dir if self.burst_action == "andar" else opposite(self.dir)

            if self.escape_ok(self.ahead(d)):
                return self.move(self.burst_action, self.ahead(d)), f"post-hit sprint ({self.hit_burst} left)"
            
            self.hit_burst = 0

        if (
            enemy_seen and
            (configuration.SHOOT_ENEMY_IN_SIGHT) and
            (self.enemy_ahead is not None) and
            (self.enemy_ahead <= configuration.SHOOT_MAX_DIST)
        ):
            return "atacar", f"enemy {self.enemy_ahead} ahead"
        
        if enemy_seen:
            if self.mode != "FLEE":
                self.stats["flees"] += 1
            self.mode = "FLEE"
            self.start_flee()

            if configuration.SHOOT_WHEN_CORNERED and self.enemy_ahead is not None and self.cornered:
                self.stats["shots"] += 1
                return "atacar", f"cornered, enemy {self.enemy_ahead} ahead: shooting"
            
        if self.mode == "FLEE":
            self.flee_ticks -= 1
            recent = (
                configuration.FLEE_EARLY and
                ((self.tick - self.last_enemy_tick) < configuration.STEPS_CLEAR_TICKS)
            )

            if self.flee_target and self.flee_target != self.pos:
                dist, parent = self.bfs(self.pos, careful=configuration.VERIFIED_ESCAPE)

                if self.flee_target not in dist:
                    dist, parent = self.bfs(self.pos) #target only reachable through unverified cells

                if self.flee_target in dist:
                    return self.go_to(self.flee_target, dist, parent), f"fleeing to {self.flee_target}"

            if enemy_seen and self.escape_ok(self.ahead(opposite(self.dir))):
                return self.move("andar_re", self.ahead(opposite(self.dir))), "backing off"
            
            if self.flee_ticks > 0 and enemy_seen:
                return self.step_random_safe(), "no flee path, shuffling"
            
            if recent:
                return "", "holding position until the area is clear"
            
            self.mode = "EXPLORE"

        dist, parent = self.bfs(self.pos)

        #farm loop
        tgt = self.pick_treasure_target(dist)
        if tgt and tgt != self.pos:
            self.mode = "FARM"
            return self.go_to(tgt, dist, parent), f"treasure loop -> {tgt}"

        #explore frontier
        tgt = self.frontier_target(dist)
        if tgt:
            self.mode = "EXPLORE"
            return self.go_to(tgt, dist, parent), f"exploring -> {tgt}"

        tgt = self.wait_target(dist)
        self.mode = "WAIT"
        if tgt and tgt != self.pos:
            return self.go_to(tgt, dist, parent), f"heading to next respawn {tgt}"
        return "", "waiting for respawn"

    def step_random_safe(self):
        opts = [n for n in self.neighbours(self.pos) if self.escape_ok(n)]

        if not opts:
            opts = [n for n in self.neighbours(self.pos) if self.passable(n)]

        if not opts:
            return "virar_direita"
        return self.step_towards(self.rng.choice(opts))

    # debug
    def log(self, msg):
        if self.configuration.VERBOSE:
            print(msg)

    def render(self):
        rows = []
        for y in range(self.configuration.HEIGHT):
            row = ""

            for x in range(self.configuration.WIDTH):
                if (x, y) == self.pos:
                    row += "@"
                elif (x, y) in self.treasures:
                    row += "T"
                else:
                    row += CELL_CHAR[self.grid[x][y]]
            rows.append(row)
        return "\n".join(rows)
