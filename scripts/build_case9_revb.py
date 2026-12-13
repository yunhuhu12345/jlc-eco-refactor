"""Case 9 Rev.B native source builder. Always start in a fresh scratch directory."""
from pathlib import Path
import argparse
from unittest.mock import patch

import build_case9_stm32_node as base
from case9_stm32_design import MCU, PARTS, MODULES, ANALOG, GROUND, pins

NAME = 'case9_revb_4layer_stm32_dual_bus_node'
PLACEMENT = {
    'Y1': (1350, 695, 0), 'C17': (1210, 661.5, 180), 'C18': (1393.3, 565, 270),
    'C20': (1220, 800, 90), 'R9': (1460, 490, 0), 'C32': (1630, 765, 0),
}
PARTS_B = [(page, ref, 'C2073738' if ref == 'R16' else code, sch, PLACEMENT.get(ref, pcb), nets)
           for page, ref, code, sch, pcb, nets in PARTS] + [
    (MCU, 'C33', 'C15195', (625, 820), (1480, 742, 270), pins(ANALOG, GROUND)),
    (MCU, 'C34', 'C52923', (625, 710), (1515, 742, 270), pins(ANALOG, GROUND)),
]


def build(root):
    from case9_revb_schematic import refine
    from route_case9_revb import plan
    from route_case9_stm32_node import route_case9
    from case9_stm32_silkscreen import apply_silkscreen
    from check_case9_stm32_node import checked_export, design_config
    source = (base.JS_BUILD.replace('45 : 32', '45 : 30').replace('ECO-009', 'ECO-009B')
                     .replace("Version: 'A'", "Version: 'B'").replace('Case 9 STM32 Dual Bus', 'Case 9 Rev.B STM32'))
    updates = {
        '原 3.328': 'MSEUP3458VIR1 设计 0.8 V → 3.328 V，典型 0.807 V → 3.357 V。MT2492 68k / 15k → 3.320 V。',
        '串口经': 'USB 域 CH340 TX → U5 → MCU RX，MCU TX → U5 → CH340 RX。共地，非耐压隔离。',
        'THVD1410': 'THVD1410   R11 120 Ω 仅总线端点装配，中间节点不装；R12/R13 偏置仅一处装。',
        'TCAN332': 'TCAN332   R14 120 Ω 仅 CAN 两端装配，中间节点不装。',
        '输出 1': 'R15/R16 同型号精密 10 kΩ。输出 1 kΩ / 4.7 nF，采样窗需按实测建立时间配置。',
    }
    modules = {page: [(*frame, [next((v for k, v in updates.items() if line.startswith(k)), line)
                                     for line in notes]) for *frame, notes in blocks]
                    for page, blocks in MODULES.items()}
    project = root / NAME
    with patch.multiple(base, PARTS=PARTS_B, JS_BUILD=source, MODULES=modules):
        base.build(project, root / 'evidence')
    refine(project)
    result = route_case9(project, mode='manual', seeds=plan())
    if not result['write']['saved']:
        raise ValueError(result['write']['audit'])
    apply_silkscreen(project, root / 'silkscreen.json')
    result = checked_export(project, root / 'dfm', design_config())
    if result['drc']['sch_warn_count']:
        raise ValueError(result['drc']['sch_warnings'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    build(parser.parse_args().root.resolve())
