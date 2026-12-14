"""Compare effective V3 records and live schematic data across a native ECO."""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
import json
import math

from .eprj3_parser import parse_v3_log_stream, saved_copper_geometry, saved_pad_nets


def violation_key(row):
    if row.get('pad_identity') and row.get('errorType') == 'No Connection':
        fields = {k:row.get(k) for k in ('board','ruleName','layerIds','pad_identity')}
    else:
        # Only the violation's transient ID is disposable. Object IDs, netlist
        # details, actual/required limits and messages all distinguish errors.
        fields = {k:v for k,v in row.items() if k not in ('id','uuid','violationId')}
        if 'layerIds' in fields and isinstance(fields['layerIds'], list):
            fields['layerIds'] = sorted(fields['layerIds'])
    return json.dumps(fields, sort_keys=True)


def compare_schematic(before, after, actions, fresh):
    def connections(info):
        return Counter((net, ep) for net, endpoints in info['nets'].items() for ep in endpoints)
    if connections(before) != connections(after) or before.get('net_boundaries') != after.get('net_boundaries'):
        raise ValueError('SCHEMATIC_NET_DRIFT 全板有效引脚网络发生变化')
    expected = {(a.schematic_name, a.page_name, a.designator): a for a in actions}
    def inventory(info, final):
        untouched = Counter()
        seen = Counter()
        for c in info['components']:
            key = (c['schematicName'], c['pageName'], c['designator'])
            props = c['properties']
            if key not in expected:
                untouched[key, c['primitiveId'], json.dumps(props, sort_keys=True),
                          json.dumps(c.get('pinNets'), sort_keys=True),
                          tuple(sorted(json.dumps(pin,sort_keys=True) for pin in c.get('pinCoords', [])))] += 1
                continue
            seen[key] += 1
            if not final:
                continue
            action = expected[key]
            wanted = fresh[action.new_supplier_part]['otherProperty']
            for name in ('Supplier Part', 'JLCPCB Part Class', 'Value', 'Supplier Footprint',
                         'Manufacturer Part', 'Tolerance', 'Voltage Rating', 'Temperature Coefficient'):
                if name in wanted and props.get(name) != wanted[name]:
                    raise ValueError(f'READBACK_PROPERTY_DRIFT {key} {name}: {props.get(name)!r} != {wanted[name]!r}')
        if seen != Counter(expected.keys()):
            raise ValueError('READBACK_IDENTITY_DRIFT')
        return untouched
    old, new = inventory(before, False), inventory(after, True)
    if old != new:
        raise ValueError(f'UNAPPROVED_PROPERTY_DRIFT {[key[0] for key in old-new][:5]}')


@dataclass(frozen=True)
class Land:
    x: float
    y: float
    width: float
    height: float

    def margin(self, x, y):
        return min(self.width/2 - abs(self.x-x), self.height/2 - abs(self.y-y))


def contact(old, new, endpoints):
    """Project policy in mil for orthogonal rectangular top-side SMT lands."""
    shift = math.hypot(old.x-new.x, old.y-new.y)
    def overlap(a, w, b, h):
        return max(0, min(a+w/2, b+h/2) - max(a-w/2, b-h/2))
    area = overlap(old.x, old.width, new.x, new.width) * overlap(old.y, old.height, new.y, new.height)
    ratio = min(1.0, area / max(old.width*old.height, new.width*new.height))
    margins = [new.margin(x, y) for x,y in endpoints if old.margin(x, y) >= 0]
    if shift > 10 or ratio < .5 or not margins or min(margins) < 1:
        raise ValueError(f'PAD_CONTACT_UNVERIFIED shift={shift:g} overlap={ratio:g} margins={margins}')
    return {'shift_mil':shift, 'overlap':ratio, 'endpoint_margins_mil':margins}


def lands(component, records):
    result = {}
    if component['layerId'] != 1 or component['angle'] % 90:
        raise ValueError('PAD_TRANSFORM_UNSUPPORTED')
    radians = math.radians(component['angle'])
    c, s = math.cos(radians), math.sin(radians)
    for (kind, _), (_, pad) in records.items():
        if kind != 'PAD':
            continue
        shape, number = pad['defaultPad'], str(pad['num'])
        angle = component['angle'] + pad['padAngle']
        if number in result or angle % 90 or shape['padType'] != 'RECT' or pad.get('hole'):
            raise ValueError('PAD_SHAPE_UNSUPPORTED')
        w,h = shape['width'],shape['height']
        if angle % 180:
            w,h = h,w
        x,y = pad['centerX'], pad['centerY']
        result[number] = Land(component['x']+x*c-y*s, component['y']+x*s+y*c, w, h)
    if len(result) < 2:
        raise ValueError('PAD_GEOMETRY_MISSING')
    return result


@dataclass
class Board:
    placement: dict = field(default_factory=dict)
    untouched: dict = field(default_factory=dict)
    chips: dict = field(default_factory=dict)
    endpoints: dict = field(default_factory=lambda: defaultdict(list))
    fills: set = field(default_factory=set)
    pads: dict = field(default_factory=dict)
    copper: dict = field(default_factory=dict)

    @classmethod
    def capture(cls, files, actions, preserve=False):
        board = cls()
        board.copper = saved_copper_geometry(files, include_rebuilt=preserve)
        approved = {a.designator for a in actions}
        chips = {a.designator for a in actions if a.role == 'regulator_chip_swap'}
        names = {None}
        for path in files:
            docs = parse_v3_log_stream(path.read_text(encoding='utf-8'))
            footprints = {d.doc_uuid:d.records for d in docs if d.doc_type == 'FOOTPRINT'}
            for doc in docs:
                if doc.doc_type != 'PCB':
                    continue
                attrs = defaultdict(dict)
                for (kind, uid), (_, row) in doc.records.items():
                    if kind == 'ATTR':
                        attrs[row['parentId']][row['key']] = row.get('value')
                    elif kind == 'LINE':
                        key = (path, doc.doc_uuid, row['layerId'], row.get('netName'))
                        board.endpoints[key].extend([(row['startX'],row['startY']), (row['endX'],row['endY'])])
                    elif kind == 'POURED':
                        owner = json.loads(uid)[1]
                        if ('POUR',owner) not in doc.records or not row.get('pourFill') or any(
                                not shape.get('path') for shape in row['pourFill']):
                            raise ValueError('INVALID_PLANE_FILL')
                        board.fills.add((path, doc.doc_uuid, owner))
                for (kind, uid), (_, row) in doc.records.items():
                    if kind != 'COMPONENT':
                        continue
                    ref = attrs[uid].get('Designator')
                    names.add(ref)
                    key = (path,doc.doc_uuid,ref or uid)
                    if key in board.placement:
                        raise ValueError(f'AMBIGUOUS_PCB_COMPONENT {ref}')
                    board.placement[key] = (row['x'],row['y'],row['layerId'],row['angle'] % 360)
                    if ref not in approved:
                        board.untouched[key] = (row, attrs[uid])
                    if ref in chips:
                        board.chips[key] = lands(row, footprints[attrs[uid]['Footprint']])
        board.pads = saved_pad_nets(files, names)
        if files and not approved <= {k[2] for k in board.placement}:
            raise ValueError('MISSING_PCB_COMPONENT')
        return board

    def picture(self, protected, new=None):
        """One plot per native PCB document. Never serialize local source paths."""
        boards = {}
        for key, (x,y,layer,angle) in self.placement.items():
            doc, ref = key[:2], key[2]
            board = boards.setdefault(doc, {'positions': [], 'chips': []})
            board['positions'].append([ref,x,y,layer])
            if new is None or key not in self.chips:
                continue
            pads = []
            for pin, old in self.chips[key].items():
                net, = self.pads[(*key,pin)]
                points = self.endpoints[(*doc,layer,net)]
                after = new.chips[key][pin]
                pads.append({'pin':pin, 'net':net, 'before':[old.x,old.y,old.width,old.height],
                             'after':[after.x,after.y,after.width,after.height],
                             'ends':sorted({(x,y) for x,y in points if old.margin(x,y) >= 0})})
            board['chips'].append({'ref':ref,'angles':[angle,new.placement[key][3]],'pads':pads})
        return {'boards':list(boards.values()),'protected':sorted(protected)}

    def verify(self, new):
        if self.pads != new.pads:
            raise ValueError('PCB_PAD_NET_DRIFT')
        if self.copper != new.copper or self.fills != new.fills:
            raise ValueError('COPPER_OR_PLANE_DRIFT')
        if self.placement.keys() != new.placement.keys() or self.chips.keys() != new.chips.keys():
            raise ValueError('PCB_COMPONENT_DRIFT')
        metrics = []
        for key, before in self.placement.items():
            after = new.placement[key]
            if before[:3] != after[:3] or (key not in self.chips and before != after):
                raise ValueError(f'PCB_PLACEMENT_DRIFT {key[2]}')
            if key not in self.chips:
                continue
            if self.chips[key].keys() != new.chips[key].keys():
                raise ValueError('PAD_NUMBER_DRIFT')
            for num, old in self.chips[key].items():
                net, = self.pads[(*key,num)]
                points = self.endpoints[(*key[:2],before[2],net)]
                metrics.append({'ref':key[2], 'pin':num, **contact(old, new.chips[key][num], points)})
        if self.untouched != new.untouched:
            changed = [k[2] for k,v in self.untouched.items() if v != new.untouched.get(k)]
            raise ValueError(f'UNAPPROVED_PCB_DRIFT {changed[:5]}')
        return {'components':len(self.placement), 'pad_nets':sum(map(len,self.pads.values())),
                'fills':len(self.fills), 'chip_contacts':metrics, 'verified':True}
