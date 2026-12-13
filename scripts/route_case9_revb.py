"""Regenerate Rev.B fixed copper from the frozen Case 9 route plan."""
import json
from pathlib import Path


def plan():
    seeds = json.loads(Path(__file__).with_name('case9_stm32_routes.json').read_text(encoding='utf8'))
    routes, vias = [], []
    moved = {'C17','C18','Y1','C20','R9','C32'}
    removed = set()
    for r in seeds['routes']:
        net, pts = r['net'], r['points']
        if isinstance(pts[0], str) and pts[0].split('.')[0] in moved:
            removed.add(tuple(pts[-1]))
            continue
        if net in ('OSC_IN','OSC_OUT') or (net=='VDDA' and pts[0][0] in (2175,1515,1450,1080,1500)):
            continue
        if net=='AUX_1V8' and pts[0][0] in (1035,1065): continue
        if net=='NRST' and pts[0][0] in (1460,1440) and pts[0][1]<930: continue
        if net=='BOOT1_PB2' and r['layer']==2: continue
        if net=='ADC_PA0' and r['layer']==1 and pts[0][0]!=2085: continue
        if net.startswith('VIN_'): r['width']=18
        routes.append(r)
    for v in seeds['vias']:
        if v['net'] not in ('OSC_IN','OSC_OUT') and tuple(v['at']) not in removed | {(1440,685),(1410,710)}:
            vias.append(v)

    def line(net,*points,layer=1):
        routes.append(dict(net=net,layer=layer,width=6,points=points))

    def via(net, at):
        vias.append(dict(net=net,at=at,hole=12,diameter=24))

    for key, xy in [('C17.2',(1150,661.5)),('C18.2',(1383,527.1)),
                    ('Y1.4',(1306.7,755)),('C20.2',(1188,827.6)),('C32.2',(1690,765)),
                    ('C33.2',(1456,725.5)),('R9.2',(1489.7,460)),
                    ('C20.1',(1188,772.4))]:
        net = 'SYS_3V3' if key=='C20.1' else 'GND'
        via(net,xy);line(net,key,xy)
    via('GND',(1380,632))
    line('GND','Y1.2',(1393.3,645.3),(1380,632))
    line('GND','C33.2','C34.2')
    line('OSC_IN','U3.5',(1420.5,793),(1408.5,781),(1275,781),(1260,766),(1260,661.5))
    line('OSC_IN','C17.1','Y1.1')
    line('OSC_OUT','U3.6',(1440.2,788),(1393.3,741.1),'Y1.3')
    line('OSC_OUT','Y1.3',(1421,728.5),(1432,717.5),(1432,620),(1404.6,592.6),'C18.1')
    via('NRST',(1454,916));line('NRST','U3.7',(1459.8,850),(1454,855.8),(1454,916))
    line('NRST',(1454,916),(1440,930),layer=2)
    via('BOOT1_PB2',(1430.3,457));line('BOOT1_PB2','R9.1',(1430.3,457))
    line('BOOT1_PB2',(1510,950),(1510,865),(1485,840),(1485,540),(1430.3,485.3),(1430.3,457),layer=2)
    line('AUX_1V8',(1035,665),(1050,650),(1050,450),(1100,400),(1790,400),(2025,635),(2175,635))
    line('VDDA',(1005,725),(1070,660),(1070,460),(1110,420),(1540,420),(1600,480),(1600,680),(1635,715),(2175,715))
    line('VDDA','C33.1','C34.1',(1530,758.5),(1538,750.5),(1538,700),(1558,680),(1600,680))
    line('VDDA','U3.9',(1499.2,758.5))
    line('ADC_PA0','U3.10',(1518.9,790),(1527.9,781),(1571,781),(1587,765),'C32.1')
    line('ADC_PA0',(1565,735),(1565,781))
    line('ADC_PA0',(1995,555),(2085,555))
    # Land inside both SOT-23-6 variants, including a Top track from EN via.
    line('EN_3V3',(660,1505),(684,1505))
    shifts = {(775,1425):(782,1432),(670,1425):(683,1432),(670,1385):(683,1398),
              (670,1505):(660,1505),(520,1355):(510,1355),(435,1805):(432,1808),(360,1805):(363,1808),(310,1640):(305,1635),(310,1525):(305,1530),
              (335,1370):(340,1375),(335,1450):(340,1450),(696,1480):(696,1473),(635,1480):(635,1473),(1560,740):(1565,735)}
    routes = [r for r in routes if r['points'] != [[520,1355],[510,1355]]]
    for v in vias:
        v["at"] = shifts.get(tuple(v["at"]), v["at"])
    for r in routes:
        r['points'] = [shifts.get(tuple(x),x) for x in r['points']]
    return dict(routes=routes,vias=vias)
