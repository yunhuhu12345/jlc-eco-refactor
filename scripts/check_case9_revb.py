"""Offline Rev.B audit using saved copper and host-measured pad centres."""
import json
import math
from pathlib import Path
from collections import defaultdict

from build_case6 import read_case6_copper
from check_case9_stm32_node import _backbone, routing_audit, track_point

ROOT = Path(__file__).resolve().parents[1]
VIN = ('VIN_RAW', 'VIN_FUSED', 'VIN_12V')


def measure(project, parts, strict=True):
    board = read_case6_copper(project)
    pads = {ref + '.' + pin: pad['at'] for ref, part in parts.items() for pin, pad in part['pads'].items()}
    for ref, part in parts.items():
        x,y,r,l = board['placements'][ref]
        if math.dist([x,y,r%360,l], [*part['at'][:2],part['at'][2]%360,part['at'][3]]) > 1e-5:
            raise ValueError('Stale pad data for ' + ref)
    off_grid = 0
    for page in project.rglob('*.esch2'):
        for line in page.read_text(encoding='utf8').splitlines():
            if line.startswith('{"type":"LINE"'):
                row = json.loads(line.split('||')[1][:-1])
                off_grid += sum(any(row[end + axis] % 5 for axis in 'XY') for end in ('start', 'end'))
    widths, lengths, layers, vias = {}, defaultdict(float), defaultdict(set), defaultdict(list)
    necks = []
    for net, layer, width, a, b in board['traces']:
        widths[net] = min(width, widths.get(net, width))
        layers[net].add(layer)
        lengths[net] += math.dist(a,b)
        if net in VIN and width < 18:
            necks.append(dict(net=net, width=width, length=math.dist(a,b), start=a, end=b))
    for net,x,y,*_ in board['vias']:
        vias[net].append((x,y))
    def distance(a,b):
        return math.dist(pads[a],pads[b]) * .0254
    caps = {c:distance('U3.9',c+'.1') for c in ('C14','C31','C33','C34') if c in parts}
    digital = {pin:{c:distance('U3.'+pin,c+'.1') for c in ('C20','C21','C22','C23')}
               for pin in ('24','36','48')}
    usb = {}
    for side in 'AB':
        legs = []
        for net,start,end in [('USB_DP','U4.5','6'),('USB_DM','U4.6','7')]:
            target = 'J2.'+side+end
            if any(board['pad_nets'][p]!=net for p in (start,target)):
                raise ValueError(target)
            def segment_length(layer, a, b):
                traces = [(w,track_point(x),track_point(y)) for n,l,w,x,y in board['traces'] if n==net and l==layer]
                return sum(math.dist(x,y) for _,x,y in _backbone(traces,track_point(a),track_point(b)))
            if side=='B' and net=='USB_DM':
                left,right = sorted(vias[net])
                legs.append(segment_length(1,pads[start],left)+segment_length(2,left,right)
                            +segment_length(1,right,pads[target]))
            else:
                legs.append(segment_length(1,pads[start],pads[target]))
        usb[side] = dict(planar_mil=legs, skew_mil=abs(legs[0]-legs[1]))
    for pin,net in enumerate(('USB_DP','GND','USB_DM','USB_DM','USB_VBUS','USB_DP'),1):
        if board['pad_nets']['D2.'+str(pin)] != net:
            raise ValueError('USBLC6 port mismatch')
    # Approximate via traversal from mid-copper to mid-copper, in mm.
    depth = .035 + 2 * (.0994 + .0152) + 1.265
    if vias['USB_DP'] or len(vias['USB_DM']) != 2:
        raise ValueError('Unexpected USB transitions')
    dp, dm = usb['B']['planar_mil']
    usb['B']['dm_vertical_mm'] = 2 * depth
    usb['B']['estimated_3d_skew_mm'] = abs((dm - dp) * .0254 + 2 * depth)
    def ground(point):
        return min(math.dist(point,v) for v in vias['GND'])*.0254
    osc = {n:dict(length_mil=lengths[n], layers=sorted(layers[n]), vias=len(vias[n])) for n in ('OSC_IN','OSC_OUT')}
    routing = routing_audit(board,dict(parts=parts))
    if strict and (off_grid or necks or any(n not in widths for n in VIN) or any(w>24 for n,_,w,_,_ in board['traces'] if n in VIN) or max(caps['C33'],caps['C34'])>2
                   or any(layers[n]!={1} or vias[n] for n in osc) or any(routing[k] for k in
                   ('acute_angles','right_angles','other_angles','short_reversals','acute_junction_pairs'))):
        raise ValueError('Rev.B grid, copper or decoupling regression')
    return dict(off_grid=off_grid,minimum_mil=widths,necks=necks,osc=osc,usb=usb,vdda_mm=caps,
                adc_mm=distance('U3.10','C32.1'),digital_mm=digital, routing=routing,
                d2_ground_via_mm=ground(pads['D2.2']),dm_return_mm=[ground(v) for v in sorted(vias['USB_DM'])],
                vss_ground_via_mm={n:ground(pads['U3.'+n]) for n in ('8','23','35','47')})


if __name__ == '__main__':
    project, = (ROOT/'examples').glob('case9_revb*')
    parts = json.loads((ROOT/'benchmarks/case9_revb/pads.json').read_text(encoding='utf8'))
    print(json.dumps(measure(project,parts),indent=2))
