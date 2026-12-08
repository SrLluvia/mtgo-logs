"""Combat damage, estimated from attackers, blockers and P/T (the log never records it).

Follows the two damage steps of the rules: if any attacker or blocker has first strike or
double strike, those creatures deal damage first, creatures that die then deal none, and the
rest (plus double strikers, again) deal damage in the regular step.
"""
from __future__ import annotations

from collections import Counter

from .model import WARN, Obj


class CombatMixin:
    """Mixed into GameEngine (see engine.py for the shared state)."""

    # ------------------------------------------------------------------ combat
    def _strikes_in(self, o: Obj, step: str, two_steps: bool) -> bool:
        if not two_steps:
            return True
        double = self.has_keyword(o, "DOUBLE_STRIKE")
        first = double or self.has_keyword(o, "FIRST_STRIKE")
        return first if step == "first" else (double or not first)

    def _lifelink(self, o: Obj) -> bool:
        return self.has_keyword(o, "LIFELINK") or "lifelink" in self.info(o.name).text.lower()

    def combat_damage(self):
        if self.combat_done or not self.combat:
            self.combat_done = True
            return
        self.combat_done = True
        fighters = []
        for c in self.combat:
            fighters.append(self.objs.get(c["att"]))
            fighters += [self.objs.get(b) for b in c["blockers"]]
        two_steps = any(o is not None and o.zone == "battlefield" and
                        (self.has_keyword(o, "FIRST_STRIKE") or self.has_keyword(o, "DOUBLE_STRIKE"))
                        for o in fighters)
        dealt_to_player = Counter()
        for step in (("first", "regular") if two_steps else ("regular",)):
            self._damage_step(step, two_steps, dealt_to_player)
        for player, dmg in dealt_to_player.items():
            self.change_life(player, -dmg, "combat damage, estimated", approx=True)
        for o in self.objs.values():
            o.attacking = False

    def _damage_step(self, step: str, two_steps: bool, dealt_to_player: Counter):
        hits = []          # (creature dealt damage, amount, source), applied together: damage is simultaneous
        for c in self.combat:
            att = self.objs.get(c["att"])
            if att is None or att.zone != "battlefield":
                continue
            blockers = [self.objs[b] for b in c["blockers"] if self.objs[b].zone == "battlefield"]
            for b in blockers:
                if self._strikes_in(b, step, two_steps):
                    bp, _ = self.power_toughness(b)
                    if bp and bp > 0:
                        hits.append((att, bp, b))
            if not self._strikes_in(att, step, two_steps):
                continue
            p, _ = self.power_toughness(att)
            trample = self.has_keyword(att, "TRAMPLE")
            if c["blockers"]:
                if not blockers and not trample:
                    continue        # blocked, and the blockers are gone: no damage
                if p is None or p <= 0:
                    continue
                rest = p
                deathtouch = self.has_keyword(att, "DEATHTOUCH")
                for b in blockers:
                    _, bt = self.power_toughness(b)
                    lethal = 1 if deathtouch else max(0, (bt or 0) - b.damage)
                    dmg = rest if (b is blockers[-1] and not trample) else min(rest, lethal)
                    if dmg <= 0:
                        continue
                    rest -= dmg
                    hits.append((b, dmg, att))
                if trample and rest > 0:
                    self._hit_defender(att, c["def"], rest, dealt_to_player)
                continue
            if p is None:
                if step == "regular" or not self.has_keyword(att, "DOUBLE_STRIKE"):
                    self.note(f"{WARN} damage of {att.label()} unknown (variable power)")
                self.players[c["def"][1] if c["def"][0] == "player" else self.opponent(att.controller)].life_approx = True
                continue
            if p > 0:
                self._hit_defender(att, c["def"], p, dealt_to_player)
        for o, n, src in hits:
            o.damage += n
            if self._lifelink(src):
                self.change_life(src.controller, n, f"lifelink of {src.label()}", approx=True)
        for o, n, src in hits:
            if o.zone != "battlefield":
                continue
            _, t = self.power_toughness(o)
            if (t is not None and o.damage >= t) or self.has_keyword(src, "DEATHTOUCH"):
                if o.attacking:
                    self.destroy(o, "died in combat (estimate)", False)
                else:
                    self.destroy(o, f"blocked {src.label()} (combat estimate)", False)

    def _hit_defender(self, att: Obj, defender: tuple, n: int, dealt_to_player: Counter):
        if defender[0] == "player":
            dealt_to_player[defender[1]] += n
            if self._lifelink(att):
                self.change_life(att.controller, n, f"lifelink of {att.label()}", approx=True)
        else:
            pw = self.objs.get(defender[1])
            if pw is not None and pw.zone == "battlefield":
                self.damage_permanent(pw, n, att.label())
