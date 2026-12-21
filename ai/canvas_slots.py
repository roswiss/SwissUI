"""Materialise native component trees without sharing mutable children across instances."""
from copy import deepcopy
import hashlib
import re

from canvas_workbook import check

MAX_NODES = 2000
MAX_LINKS = 16
MAX_TOTAL = 16000
OVERRIDES = ("overrides", "transitionOverrides", "fieldOverrides")
ID = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")


def native_id(value):
    check(isinstance(value, str) and len(value) <= 64 and ID.fullmatch(value),
          "Ebenen-ID in Kleinbuchstaben und höchstens 64 Zeichen erwartet")
    return value


def descendant_id(owner, source_key):
    """Retain existing IDs for short paths. Never truncate away the distinguishing suffix."""
    candidate = owner + "-" + source_key.replace("/", "-")
    if len(candidate) > 64:
        suffix = hashlib.sha256((owner + "/" + source_key).encode()).hexdigest()[:16]
        candidate = candidate[:47].rstrip("-") + "-" + suffix
    return native_id(candidate)


def has_master(ref, master):
    return ref["master"] == master or master in ref.get("slots", {}).values()


def remap(value, ids):
    if isinstance(value, dict):
        if value.get("$type") == "Ref" and value.get("node") in ids:
            value["node"] = ids[value["node"]]
        for child in value.values():
            remap(child, ids)
    elif isinstance(value, list):
        for child in value:
            remap(child, ids)


def limits(nodes):
    for i, pair in enumerate(nodes, 1):
        check(i <= MAX_NODES, "Komponente zu gross (höchstens 2000 Ebenen)")
        yield pair


def children_of(master, refs):
    """Namespaced source keys keep two occurrences of the same component independent."""
    import rui_canvas as c
    keys, slots = {}, {}
    for node, _ in limits(c.tree([master])):
        slot = node["id"]
        ref = refs.get(slot)
        if not ref:
            continue
        slots[slot] = (ref["master"], ref.get("name") or node["name"])
        for relative, native in ref["map"].items():
            if native != slot:
                keys[native] = slot + "/" + relative
        for info in ref.get("availableSlots", {}).values():
            slots[info["node"]] = (info["master"], info["name"])
    return keys, slots


def preserve_placement(template, destination):
    for field in ("Position", "LayoutOrder"):
        if field in template.get("properties", {}):
            destination.setdefault("properties", {})[field] = deepcopy(template["properties"][field])


def counterpart(old, new, ref, mapping, slots, moved):
    """Register like-named variant children in tree order within the same slot."""
    previous = ref.get("map", {})
    switched = previous.get(ref["master"]) != mapping[ref["master"]]
    replaced = {path for path, info in slots.items()
                if ref.get("availableSlots", {}).get(path, {}).get("master") != info["master"]}
    def translated(key):
        if key in moved:
            return moved[key]
        parent, _, child = key.rpartition("/")
        if parent in moved:
            return moved[parent] + "/" + child
        return key
    retained = {translated(key) for key in previous}
    lookup = {}
    for key, native in mapping.items():
        if key in retained or key == ref["master"]:
            continue
        n = new[native]
        lookup.setdefault((key.rpartition("/")[0], n["className"], n["name"]), []).append(key)
    matches = {}
    for key, native in previous.items():
        n = old.get(native)
        if not n:
            continue
        current = translated(key)
        if current in mapping:
            target = current
        elif native == mapping[ref["master"]]:
            target = ref["master"]
        elif switched or current.rpartition("/")[0] in replaced:
            group = (current.rpartition("/")[0], n.get("className"), n.get("name"))
            candidate = lookup.get(group, [])
            target = candidate.pop(0) if candidate else None
        else:
            # Deleting a layer must not transfer its edits to an unrelated sibling.
            target = None
        if target and new[mapping[target]]["className"] == n.get("className"):
            matches[key] = target
    return matches


class Projection:
    """Build one concrete instance. Each replacement creates a private reference scope."""

    def __init__(self, owner, ref, ids, refs, masters, occupied):
        self.owner, self.ref = owner, ref
        self.ids, self.refs, self.masters = ids, refs, masters
        self.occupied = occupied
        self.sources, self.mapping, self.available, self.nodes = {}, {}, {}, {}
        self.aliases, self.old_mount, self.choices = {}, {"": ""}, {}
        self.prior = ref.get("availableSlots", {})
        self.names = {}
        for path, slot in self.prior.items():
            self.names.setdefault((path.rpartition("/")[0], slot["name"]), []).append(path)

    def slot_choice(self, key, default, name, parent_master):
        """Match a renamed variant slot by its public name, never across parents."""
        parent, _, part = key.rpartition("/")
        origin = self.old_mount.get(parent)
        if origin is None:
            return default
        old_path = origin + "/" + part if origin else part
        if old_path not in self.prior:
            changed = (self.prior[origin]["master"] != parent_master if origin else
                       self.ref.get("map", {}).get(parent_master) != self.owner)
            names = self.names.get((origin, name), [])
            if not changed or len(names) != 1:
                return default
            old_path = names[0]
        if old_path in self.aliases:
            return default
        self.old_mount[key] = old_path
        self.aliases[old_path] = key
        choice = self.ref.get("slots", {}).get(old_path, default)
        if choice != default:
            self.choices[key] = choice
        return choice

    def expand(self, master, trail=(), mount="", depth=0):
        check(master in self.masters and master in self.ids, "Komponente fehlt. Instanz zuerst lösen.")
        check(master not in trail, "Zyklische Komponentenverknüpfung")
        check(len(trail) < MAX_LINKS, "Maximal 16 verschachtelte Komponenten")
        source = self.ids[master]
        relative, slots = children_of(source, self.refs)
        local_ids, local_properties = {}, []

        def copy_node(node, chain, level):
            check(level < 100, "Komponentenbaum zu tief")
            source_id = node["id"]
            key = relative.get(source_id, source_id)
            if mount:
                key = mount if node is source else mount + "/" + key
            target = self.owner if not mount and node is source else descendant_id(self.owner, key)
            local_ids[source_id] = target
            if source_id in slots:
                default, name = slots[source_id]
                choice = self.slot_choice(key, default, name, chain[-1])
                check(choice not in chain, "Zyklische Slot-Verknüpfung")
                check(len(chain) < MAX_LINKS, "Maximal 16 verschachtelte Komponenten")
                self.available[key] = {"node":target, "master":choice, "defaultMaster":default, "name":name}
                if choice != default:
                    replacement = self.expand(choice, chain, key, level)
                    preserve_placement(node, replacement)
                    return replacement
                chain = chain + (choice,)
            check(len(self.nodes) < MAX_NODES, "Komponente zu gross (höchstens 2000 Ebenen)")
            check(target not in self.occupied and target not in self.nodes and key not in self.mapping,
                  "Kollision bei erzeugter Ebenen-ID " + target)
            self.sources[target] = source_id
            self.mapping[key] = target
            clone = {k:deepcopy(v) for k,v in node.items() if k != "children"}
            clone["id"] = target
            self.nodes[target] = clone
            local_properties.append(clone)
            if "children" in node:
                clone["children"] = [copy_node(child, chain, level+1) for child in node["children"]]
            return clone

        clone = copy_node(source, trail + (master,), depth)
        # Resolve only the current occurrence. Two replacements may use the same
        # master and must never point to one another's children.
        for target in local_properties:
            for field, value in target.items():
                if field != "children":
                    remap(value, local_ids)
        return clone


def rebuild(doc, node, ref, ids, refs, masters):
    import canvas_workbook as book
    import rui_canvas as c
    old = {n["id"]:n for n,_ in c.tree([node])}
    occupied = ids.keys() - old.keys()
    projection = Projection(node["id"], ref, ids, refs, masters, occupied)
    clone = projection.expand(ref["master"])
    preserve_placement(node, clone)
    book.sync_fields(doc, old, projection.sources)
    # Local values win after the default instance inside a master has already
    # inherited and applied its own changes. Discard obsolete keys on deletion.
    changed = counterpart(old, projection.nodes, ref, projection.mapping, projection.available, projection.aliases)
    for field in OVERRIDES:
        original = ref.get(field, {})
        if field in ref:
            ref[field] = {changed[k]:v for k,v in original.items() if k in changed}
    for key,attrs in ref["overrides"].items():
        target = projection.nodes[projection.mapping[key]]
        c.style(target, deepcopy(attrs), doc)
        if "styleLink" in attrs:
            if attrs["styleLink"] is None:
                target.pop("styleLink", None)
            else:
                target["styleLink"] = attrs["styleLink"]
    ref["availableSlots"] = projection.available
    ref["slots"] = projection.choices
    final = {}
    for child, parent in limits(c.tree([clone])):
        if len(child["id"]) > 64 and parent and child["className"].startswith("UI"):
            # Native modifiers introduced by an override inherit a potentially long ID.
            child["id"] = descendant_id(parent["id"], child["className"][2:].lower())
        key = native_id(child["id"])
        check(key not in occupied and key not in final, "Kollision bei erzeugter Ebenen-ID " + key)
        final[key] = child
    # An override may have removed a native style modifier (UIGradient, etc.).
    ref["map"] = {k:v for k,v in projection.mapping.items() if v in final}
    ref["sources"] = {k:v for k,v in projection.sources.items() if k in final}
    for key in old:
        ids.pop(key, None)
    node.clear()
    node.update(clone)
    final[node["id"]] = node
    ids.update(final)
    for key,events in ref.get("transitionOverrides",{}).items():
        for event,op in events.items():
            book.transition(doc, {**op, "event":event, "id":projection.mapping[key]})
    for key, fields in ref.get("fieldOverrides", {}).items():
        target = projection.mapping[key]
        if "link" in fields:
            final[target].setdefault("events", {}).update(deepcopy(fields["link"]))
        if "paintStack" in fields:
            import canvas_paints
            canvas_paints.apply(doc, {**fields["paintStack"], "id":target, "op":"paintStack"})
        if "fx" in fields:
            import canvas_fx
            for effect, patch in fields["fx"].items():
                canvas_fx.apply(doc, {"id":target,"kind":effect,"value":patch})
        if "guides" in fields:
            import canvas_guides
            canvas_guides.apply(doc, {**fields["guides"], "id":target, "op":"guides"})
    return len(final)


def synchronise(doc):
    """Refresh the dependency graph from the leaves up, regardless of insertion order."""
    import rui_canvas as c
    refs, masters = c.canvas_meta(doc,"instances"), c.canvas_meta(doc,"masters")
    if not refs and not masters:
        return
    ids = {}
    for n, _ in c.tree(c.base(doc)):
        check(n["id"] not in ids, "Ebenen-ID bereits belegt: " + n["id"])
        ids[n["id"]] = n
    for key in list(refs):
        if key not in ids:
            c.set_canvas_meta(doc, "instances", key, None)
    for key in list(masters):
        if key not in ids:
            check(not any(has_master(r, key) for r in refs.values()), "Zuerst die Instanzen lösen")
            c.set_canvas_meta(doc, "masters", key, None)
    locked = c.layer_locks(doc)
    visiting, done = set(), set()
    total = 0

    def refresh(instance):
        nonlocal total
        if instance in done:
            return
        check(instance not in visiting, "Zyklische Komponentenverknüpfung")
        check(len(visiting) < MAX_LINKS, "Maximal 16 verschachtelte Komponenten")
        visiting.add(instance)
        ref = refs[instance]
        for master in dict.fromkeys([ref["master"], *ref.get("slots",{}).values()]):
            check(master in masters and master in ids, "Komponente fehlt. Instanz zuerst lösen.")
            for child, _ in limits(c.tree([ids[master]])):
                if child["id"] in refs:
                    refresh(child["id"])
        # Keep a coherent snapshot when a managed descendant is explicitly locked.
        if instance not in locked and not any(key in locked for key in ref["map"].values()):
            total += rebuild(doc, ids[instance], ref, ids, refs, masters)
        else:
            total += sum(1 for _ in limits(c.tree([ids[instance]])))
        check(total <= MAX_TOTAL, "Höchstens 16000 verknüpfte Ebenen pro Seite")
        visiting.remove(instance)
        done.add(instance)

    for instance in refs:
        refresh(instance)
