"""Local native schematic paths, in 5-unit sheet coordinates (Y up)."""
from hashlib import sha256
import json
from pathlib import Path

# The first coordinate identifies the original pin stub. Branches terminate on
# existing wires. Keep a single visible net label on each local connection.
PATHS = {
    '01_Power': {
        (730,750): [(730,750),(850,750),(850,740),(940,740)], (940,740): [],
        (730,740): [(730,740),(810,740),(810,650),(130,650),(130,565)], (130,565): [],
        (980,740): [(980,740),(1120,740),(1120,750),(1340,750)],
        (1100,755): [(1120,725),(1120,740)], (1420,755): [(1340,725),(1340,750)],
        (660,730): [(660,730),(600,730),(600,670),(1120,670),(1340,670),(1340,685)],
        (1140,755): [(1120,685),(1120,670)], (1460,755): [],
        (1260,755): [(1120,625),(1120,670)], (1300,755): [(1120,585),(1120,545)],
    },
    '02_MCU_USB': {
        (310,875): [(310,875),(215,875),(215,965),(830,965),(830,935),(910,935)],
        (910,935): [(830,935),(830,915),(1105,915),(1105,940)], (1105,940): [],
        (310,865): [(310,865),(195,865),(195,980),(1035,980),(1035,955),(970,955)],
        (970,955): [(1035,955),(1265,955),(1265,940)], (1265,940): [],
        (655,390): [(655,390),(595,390),(595,300),(845,300),(845,350),(925,350)], (925,350): [],
        (655,380): [(655,380),(610,380),(610,315),(830,315),(830,360),(925,360)], (925,360): [],
    },
    '03_Bus_Analog': {
        (480,895): [(480,895),(710,895),(780,895),(780,930),(1130,930)], (1130,930): [],
        (855,920): [(855,920),(815,920),(815,930)], (710,810): [(710,810),(710,895)],
        (480,905): [(480,905),(750,905),(750,965),(980,965),(980,920),(1130,920)], (1130,920): [],
        (895,920): [(895,920),(980,920)], (850,810): [(850,810),(820,810),(820,860),(980,860),(980,920)],
        (495,610): [(495,610),(760,610),(760,630),(1130,630)], (1130,630): [],
        (495,620): [(495,620),(720,620),(720,660),(980,660),(980,620),(1130,620)], (1130,620): [],
        (845,590): [(845,590),(800,590),(800,630)], (885,590): [(885,590),(980,590),(980,620)],
        (190,325): [(190,325),(135,325),(135,375),(270,375),(270,315),(310,315)], (310,315): [],
        (350,315): [(350,315),(420,315),(485,315)], (485,315): [],
        (480,410): [(480,410),(420,410),(420,340),(420,315)],
        (735,340): [(735,340),(420,340)],
        (735,360): [(735,360),(635,360),(635,265),(890,265),(890,340),(805,340)], (805,340): [],
        (980,315): [(980,315),(890,315)], (1020,315): [(1020,315),(1120,315),(1195,315)],
        (1195,315): [(1120,315),(1120,260),(1150,260)],
    },
}


def refine(project):
    root = Path(__file__).resolve().parents[1] / '.jlc_backups'
    if not project.resolve().is_relative_to(root.resolve()):
        raise ValueError('Only refine a scratch build')
    for page, paths in PATHS.items():
        file = project / 'sch' / 'Schematic1' / (page + '.esch2')
        lines = file.read_text(encoding='utf8').splitlines()
        records = []
        prefixes = tuple('{"type":"' + kind + '"' for kind in ('WIRE', 'LINE', 'COMPONENT', 'ATTR'))
        for line in lines:
            if line.startswith(prefixes) and not line.endswith('|||'):
                header, payload = line[:-1].split('||', 1)
                records.append((json.loads(header), json.loads(payload)))
            else:
                records.append(({'type': 'other'}, {}))
        groups = {(v['startX'],v['startY']):v['lineGroup'] for h,v in records if h['type']=='LINE'}
        changed = {groups[key]:points for key,points in paths.items()}
        transforms = {}
        if page == '01_Power':
            for h,v in records:
                if h['type']=='COMPONENT' and v['y']==755 and v['x'] in (1120,1280,1440,1345):
                    transforms[h['id']] = {1120:(1120,705,270),1280:(1120,605,270),
                                           1440:(1340,705,270),1345:(1120,545,0)}[v['x']]
        offsets = {'02_MCU_USB': {(625,755):(60,-75),(690,755):(60,-75)},
                   '03_Bus_Analog': {(1150,315):(0,-55)}}.get(page,{})
        moved = {h['id']:offsets[v['x'],v['y']] for h,v in records if h['type']=='COMPONENT'
                 and (v['x'],v['y']) in offsets}
        if page=='02_MCU_USB':
            for point in [(605,755),(645,755)]:
                moved[groups[point]]=(60,-75)
        output = []
        def emit(header, value):
            output.append('||'.join(json.dumps(x,ensure_ascii=False,separators=(',',':')) for x in (header,value))+'|')
        for raw,(h,v) in zip(lines,records):
            kind = h['type']
            key = h.get('id') if kind=='WIRE' else v.get('lineGroup') if kind=='LINE' else v.get('parentId')
            delta=moved.get(h.get('id')) or moved.get(key)
            if delta:
                for x,y in [('x','y'),('startX','startY'),('endX','endY')]:
                    if v.get(x) is not None:
                        v[x]+=delta[0]
                        v[y]+=delta[1]
                emit(h,v)
                continue
            if key in changed:
                points = changed[key]
                if not points: continue
                if kind=='LINE':
                    for i,(a,b) in enumerate(zip(points,points[1:])):
                        uid = sha256(f'{key}-{i}'.encode()).hexdigest()[:16] if i else h['id']
                        emit(dict(h,id=uid),dict(v,startX=a[0],startY=a[1],endX=b[0],endY=b[1]))
                    continue
                if kind=='ATTR' and v['key']=='NET':
                    a,b=points[:2]
                    emit(h,dict(v,x=(a[0]+b[0])/2,y=(a[1]+b[1])/2,valueVisible=len(points)>2 and a[1]==b[1]))
                    continue
            if kind=='COMPONENT' and h['id'] in transforms:
                x,y,angle=transforms[h['id']]
                emit(h,dict(v,x=x,y=y,rotation=angle))
            elif kind=='ATTR' and key in transforms and v.get('x') is not None:
                x,y,_=transforms[key]
                emit(h,dict(v,x=x+15,y=y+(5 if v['key']=='Designator' else -5)))
            else:
                output.append(raw)
        file.write_text('\n'.join(output)+'\n',encoding='utf8',newline='\n')
