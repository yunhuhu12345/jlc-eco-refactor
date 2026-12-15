"""Static PCB evidence. All positions are in native mil, viewed from the top."""
from html import escape


COLORS = {'未改': '#91a3b4', '基础库': '#087958', '芯片联动': '#225dcc',
          '敏感或指定保留': '#cc680d', '回滚尝试': '#bc3138'}


def _projection(points, width, height, inset):
    xs, ys = zip(*points)
    left, right, bottom, top = min(xs), max(xs), min(ys), max(ys)
    scale = min((width-2*inset)/max(right-left, 1), (height-2*inset)/max(top-bottom, 1))
    return lambda x, y: (width/2+(x-(left+right)/2)*scale, height/2-(y-(bottom+top)/2)*scale)


def _svg(title, width, height, items):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{escape(title)}" '
            f'viewBox="0 0 {width} {height}" width="100%" style="background:#f4f7fb;border-radius:10px">'
            + ''.join(items) + '</svg>')


def _plot(positions, labels):
    project = _projection([(x,y) for _,x,y,_ in positions], 760, 430, 42)
    items = [f'<path d="M{x} 16V414" stroke="#e3e9f1"/>' for x in range(20,760,40)]
    items += [f'<path d="M16 {y}H744" stroke="#e3e9f1"/>' for y in range(15,430,40)]
    used = []
    for ref, x, y, layer in sorted(positions, key=lambda p: p[0] in labels):
        x, y = project(x,y)
        label = labels.get(ref, '未改')
        color = COLORS[label]
        title = escape(f'{ref} · {label} · Layer {layer}')
        items.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{6 if ref in labels else 3.6}" '
                     f'fill="{color}" stroke="white"><title>{title}</title></circle>')
        if ref not in labels:
            continue
        for dx,dy in ((0,-11),(0,21),(22,-9),(-24,20),(0,-30),(0,39)):
            if all(abs(x+dx-a)>36 or abs(y+dy-b)>15 for a,b in used):
                used.append((x+dx,y+dy))
                items.append(f'<text x="{x+dx:.2f}" y="{y+dy:.2f}" text-anchor="middle" font-size="14" '
                             f'font-weight="700" fill="{color}" stroke="white" stroke-width="3" '
                             f'paint-order="stroke">{escape(ref)}</text>')
                break
    return _svg('器件中心分布',760,430,items)


def _detail(chip):
    pads = chip['pads']
    points = [(x+i*w/2, y+j*h/2) for pad in pads for x,y,w,h in (pad['before'],pad['after'])
              for i in (-1,1) for j in (-1,1)]
    project = _projection(points,420,320,30)
    items = []
    for pad in pads:
        for state, style in [('after','fill="#c6dafa" stroke="#225dcc"'),
                             ('before','fill="none" stroke="#344155" stroke-dasharray="5 3"')]:
            x,y,w,h = pad[state]
            a,b = project(x-w/2,y+h/2)
            c,d = project(x+w/2,y-h/2)
            rounding = min(c-a,d-b)/2 if pad.get(state+'_oval') else 0
            items.append(f'<rect rx="{rounding:.3f}" x="{a:.2f}" y="{b:.2f}" width="{c-a:.2f}" height="{d-b:.2f}" '
                         f'{style} stroke-width="1.8"><title>{escape(str(pad["net"]))}</title></rect>')
        for point in pad['ends']:
            x,y = project(*point)
            items.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="4" fill="#006445" stroke="white"/>')
        items.append(f'<text x="{a+5:.2f}" y="{b+16:.2f}" font-size="14" fill="#102841">{escape(str(pad["pin"]))}</text>')
    angle = (chip['angles'][1]-chip['angles'][0]+180)%360-180
    return (f'<h3>{escape(chip["ref"])} · 旋转补偿 {angle:+g}°</h3>' + _svg('焊盘接触叠图',420,320,items)
            + '<p>虚线为原焊盘，蓝色为重开后焊盘，绿点为原同网走线端点。</p>')


def render_map(report):
    data = report.pcb_map
    if not data or report.dry_run:
        return ''
    labels = dict.fromkeys(data['protected'], '敏感或指定保留')
    for action in (report.planned_actions if report.rolled_back else report.verified_actions):
        linked = action.role in ('regulator_chip_swap','pin_to_pin_swap','feedback_divider')
        labels[action.designator] = '回滚尝试' if report.rolled_back else '芯片联动' if linked else '基础库'
    legend = '　'.join(f'<span style="color:{color}">● {label}</span>' for label,color in COLORS.items()
                      if label == '未改' or label in labels.values())
    plots = []
    for board in data['boards']:
        positions = board['positions']
        if not positions:
            continue
        details = ''.join(_detail(chip) for chip in board['chips']) if not report.rolled_back else ''
        note = '已回滚，红点仅表示尝试范围。' if report.rolled_back else '已保存并重开核验。'
        plots.append(f'<div><h3>{len(positions)} 个器件中心 · 顶视</h3>{_plot(positions,labels)}'
                     f'<p>{note}按中心坐标等比投影，不表示板框、封装外形或完整走线。</p></div>')
        if details:
            plots[-1] = '<div class="pcb-layout">'+plots[-1]+'<div>'+details+'</div></div>'
    return '<p>'+legend+'</p>'+''.join(plots) if plots else ''
