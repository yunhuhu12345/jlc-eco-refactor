"""Conservative non-feedback IC swaps. Only live system-library evidence is trusted."""
import math
import re

from .cli_bridge import LCSC_SYS_LIB_UUID, LcedaCliError

ROLE = 'pin_to_pin_swap'
MCU = 'mcu_firmware_coupled'
ISO = 'digital_isolator'
RS = 'rs485_transceiver'
CAN = 'can_transceiver'
AMP = 'opamp_comparator'
LDO = 'fixed_ldo'
ADC = 'programmable_adc_ic'
SW = 'power_switch'
CHECKS = {
    ISO: '核对隔离耐压、爬电距离、失电默认输出、速率和传播延迟。共地时不构成电气隔离。',
    RS: '核对速率、总线共模范围、节点负载、失效保护和使能时序。',
    CAN: '核对 CAN FD 速率、共模范围、待机模式和逻辑电平。',
    AMP: '核对带宽、压摆率、输入共模范围、失调、输出摆幅及容性负载稳定性。',
    LDO: '核对最低输入、压差、电流、使能阈值、散热和输出电容稳定性。',
    SW: '核对使能有效电平、限流电阻/阈值、导通电阻 Ron、最大连续电流、反向阻断和软启动时间。',
    ADC: '逐项核对 I2C/SPI 地址、寄存器映射、分辨率、时序及固件驱动代码，不能假定免改代码。',
}


class Rejected(ValueError):
    def __init__(self, code, message):
        self.code, self.message = code, message
        super().__init__(f'{code} {message}')


def category(props, names=()):
    text = ' '.join(str(props.get(k, '')) for k in ('Description', 'LCSC Part Name', 'Manufacturer Part')).upper()
    pins = {str(p).strip().upper() for p in names}
    if re.search(
        r'STM32|GD32|CH32|CH58\d|CH59\d|APM32|MM32|HK32|HC32|CW32|N32G|PY32|AIR001|'
        r'STC8|STC15|STC32|ESP32|ESP8266|RP2040|RP2350|NRF52|NRF53|ATMEGA|ATTINY|'
        r'MSP430|PIC16|PIC18|SAMD\d|LPC\d{3,4}|K210|BL616|微控制器|单片机|CPU内核|\bMCU\b|CORTEX-|RISC-V',
        text,
    ) or {'SWCLK', 'SWDIO'} <= pins:
        return MCU
    if re.search(
        r'RS[- ]?485|THVD14|MAX3485|MAX485|MAX13487|SP3485|SIT3485|TP8485|BL3085|COS3485|ADM2483|SN65HVD1\d|SN65HVD7\d',
        text,
    ) or {'A', 'B', 'DE'} <= pins:
        return RS
    if re.search(
        r'TCAN\d|65HVD23|TJA104\d|TJA105\d|MCP2551|SIT104\d|SIT105\d|CA-IF105\d|CAN(?:FD|总线)?\s*(?:收发|TRANSCEIVER)',
        text,
    ) or {'CANH', 'CANL'} <= pins:
        return CAN
    if re.search(
        r'ADUM1[24]|NSI8[12]|ISO7[27]|SI86\d|CA-IS37|数字隔离|DIGITAL ISOLATOR',
        text,
    ) or {'VDD1', 'VDD2', 'GND1', 'GND2', 'VIA', 'VOA'} <= pins:
        return ISO
    if re.search(
        r'ADS11\d\d|MCP320\d|SGM58031|HX711|INA219|INA226|\b(?:ADC|DAC)\d*\b|模数转换|数模转换|'
        r'传感器|SENSOR|BMP280|BME280|SHT3\d|SHT4\d|AHT20|MPU6050|ICM426|'
        r'W25Q\d+|GD25Q\d+|AT24C\d+|\b24C\d+|串行闪存|NOR\s*FLASH|EEPROM|PCF8574|PCA95\d\d|DS1302|DS3231|RX8025',
        text,
    ):
        return ADC
    if re.search(
        r'运算放大|运放|比较器|放大器数|OP[ -]?AMP|OPERATIONAL AMPLIFIER|COMPARATOR|'
        r'TLV900\d|LM358|LM324|LM393|LM290[34]|LMV358|LMV321|TL0[78]2|NE5532|'
        r'OPA2\d{3}|GS855\d|SGM854\d|SGM863\d|TP156\d|TP555\d|COS358',
        text,
    ):
        return AMP
    if re.search(
        r'高侧开关|负载开关|限流开关|配电开关|LOAD\s*SWITCH|POWER\s*DISTRIBUTION|'
        r'TPS255\d|TPS229\d\d|SY6280|MT9700|AP2141|AP2151|SGM255\d|ETA609\d|RY1303',
        text,
    ):
        return SW
    is_adj = bool(re.search(r'(?:-|\b)ADJ\b|可调|ADJUSTABLE', text) or str(props.get('Output Type', '')).upper() in ('可调', 'ADJUSTABLE'))
    has_ldo = bool(re.search(
        r'AP2112K|TLV755|AMS1117|LM1117|CJ1117|ME6211|XC6206|RT9013|HT73\d\d|'
        r'SGM2019|SGM2212|SPX3819|MIC5219|LP5907|L78M\d\d|L78\d\d|78L\d\d|LDO|线性稳压',
        text,
    ) or props.get('Voltage Dropout'))
    is_fixed = bool(
        str(props.get('Output Type', '')).upper() in ('固定', 'FIXED')
        or re.search(
            r'AP2112K-|TLV755\d|(?:AMS|LM|CJ)1117-\d|ME6211[A-Z]\d\d|XC6206P\d\d|RT9013-\d\d|'
            r'HT73\d\d|SGM2(?:019|212)-\d|L78M?\d\d|78L\d\d|固定|FIXED',
            text,
        )
    )
    if has_ldo and is_fixed and not is_adj:
        return LDO
    return ''


def source_kind(ic):
    return category({**ic.raw_properties, 'Manufacturer Part': ic.manufacturer_part or
                     ic.raw_properties.get('Manufacturer Part') or ic.device_name}, ic.pin_names.values())


def package(props):
    name = re.sub(r'[- ]', '', str(props.get('Supplier Footprint', '')).upper())
    aliases = {
        'SOT25': 'SOT235', 'SOT255': 'SOT235', 'SOT235L': 'SOT235', 'TSOT235': 'SOT235', 'SOT23THIN5': 'SOT235', 'SC74A': 'SOT235',
        'SOT26': 'SOT236', 'SOT236L': 'SOT236', 'TSOT236': 'SOT236', 'SOT23THIN6': 'SOT236',
        'SOT233': 'SOT23', 'SOT233L': 'SOT23',
        'SOT2233': 'SOT223', 'SOT2233L': 'SOT223', 'SOT2234': 'SOT223',
        'TO2522': 'TO252', 'TO2522(DPAK)': 'TO252', 'TO252(DPAK)': 'TO252', 'DPAK': 'TO252',
        'SOT363': 'SC706',
    }
    return aliases.get(name, name)


def compatible(left, right):
    a, b = package(left), package(right)
    if not a or not b or a in ('?', 'UNKNOWN'):
        return False
    if not any(re.fullmatch('SO(?:IC|P)?8[WN]?', n) for n in (a, b)):
        return a == b
    if not all(re.fullmatch('SO(?:IC|P)?8[WN]?', n) for n in (a, b)):
        return False
    if {a[-1], b[-1]} == {'W','N'}:
        return False
    def dimensions(p):
        return {k: float(v) for k, v in re.findall(r'-(W|P|LS)(\d+(?:\.\d+)?)', p.get('3D Model Title',''))}
    x, y = dimensions(left), dimensions(right)
    if x and y and x != y:
        return False
    if left.get('Footprint') and left['Footprint'] == right.get('Footprint'):
        return a == b or a[-1] == b[-1]
    return x == y and x.keys() == {'W','LS','P'} and a[-1] == b[-1]


# No punctuation stripping. Polarity, channel and active-low marks are significant.
ALIASES = {
    ISO: {'VIA':'INA','VIB':'INB','VOA':'OUTA','VOB':'OUTB'},
    RS: {'R':'RO','D':'DI','/RE':'RE#','~RE':'RE#','!RE':'RE#'},
    CAN: {'D':'TXD','R':'RXD'},
    AMP: {'+IN':'IN+', '-IN':'IN-', '+':'IN+', '-':'IN-', 'VOUT':'OUT',
          '+VS':'V+', '-VS':'V-', 'VS+':'V+', 'VS-':'V-', 'VCC+':'V+', 'VCC-':'V-'},
    LDO: {'IN':'VIN','VI':'VIN','INPUT':'VIN','OUT':'VOUT','VO':'VOUT','OUTPUT':'VOUT','CE':'EN',
          'ADJ(GND)':'GND','VOUT(TAB)':'VOUT','TAB':'VOUT'},
    SW: {'IN':'VIN','INPUT':'VIN','OUT':'VOUT','OUTPUT':'VOUT','ON':'EN',
         '/FAULT':'FAULT#','~FAULT':'FAULT#','FLG':'FAULT#','/FLG':'FAULT#','OC':'FAULT#',
         'SET':'ILIM','ISET':'ILIM','RSET':'ILIM'},
    ADC: {},
}
POWER = {'VDD','VCC','V+','VIN','VS','AVDD','DVDD','VIO','VDDIO','IOVDD','VCCA','VCCB',
         'VDD1','VDD2','VCC1','VCC2','VDDA','VDDB','VCCD','VDD_A','VDD_D','VCCIO'}
GROUND = {'V-','GND','VSS','GND1','GND2','AGND','DGND','GNDA','GNDB','AVSS','DVSS'}


def pin(kind, name):
    name = str(name or '').strip().upper()
    if (name in ('', '-', '?', 'UNKNOWN', 'N/A', 'NULL') and not (kind == AMP and name == '-')) or name.isdigit():
        raise Rejected('PINOUT_INCOMPATIBLE', '符号存在无功能定义的引脚。')
    return ALIASES[kind].get(name, name)


def pin_table(kind, board, original, target):
    n = len(original)
    if not n or set(original) != {str(i+1) for i in range(n)} or original.keys() != board.keys() or target.keys() != board.keys():
        raise Rejected('PINOUT_INCOMPATIBLE', '原件、板上符号与候选的物理脚号不完整或不一致。')
    rows = []
    for num in sorted(original, key=int):
        old, new = original[num], target[num]
        role = pin(kind, old)
        if role != pin(kind, board[num]) or role != pin(kind, new):
            raise Rejected('PINOUT_INCOMPATIBLE', f'第 {num} 脚定义不符，板上 {board[num]}，原件 {old}，候选 {new}。')
        rows.append(dict(number=num, old=old, new=new, function=role))
    return rows


def voltage_range(props, supply, kind):
    # MSKSEMI AP2112K-X.XTRG1(MS), pp. 3, 6–7. LCSC C22365428, PDF SHA-256
    # 97b3bc6850e561a21a2ace37e098bb9a7fdb13c1896528010e72f7b3566ee04f
    variant = {'C22365428': '1.8', 'C22365427': '3.3'}.get(props.get('Supplier Part'))
    if (kind == LDO and variant and props.get('Manufacturer Part') == f'AP2112K-{variant}TRG1(MS)'
            and props.get('Manufacturer') == 'MSKSEMI(美森科)' and props.get('Voltage - Supply') == '6V'
            and props.get('Output Voltage') == variant + 'V' and props.get('Output Current') == '600mA'):
        return 1.2, 6.0
    side = 'A' if supply.endswith(('1','A')) else 'B'
    keys = [f'Voltage - Supply(VCC{side})', f'Voltage - Supply({supply})'] if kind == ISO else [
        f'Voltage - Supply({supply})', 'Voltage - Supply', 'Single Supply', 'Single supply', 'Supply Voltage',
        'Voltage - Supply, Analog' if supply == 'AVDD' else 'Voltage - Supply, Digital' if supply == 'DVDD' else 'Input Voltage Range']
    if kind != ISO and supply in ('AVDD', 'DVDD', 'VIO', 'VDDIO', 'IOVDD', 'VCCIO'):
        # Do not substitute a generic core voltage for a separately specified domain.
        domain = 'Analog' if supply == 'AVDD' else 'Digital'
        keys = [f'Voltage - Supply({supply})', f'Voltage - Supply, {domain}']
    for key in keys:
        match = re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*V?\s*(?:~|～|至|–|-|to)\s*(\d+(?:\.\d+)?)\s*V\s*',
                             str(props.get(key, '')), re.I)
        if match:
            lo, hi = map(float, match.groups())
            if 0 < lo <= hi < 1000:
                return lo, hi
    raise Rejected('SUPPLY_RANGE_INCOMPATIBLE', f'官方资料未提供 {supply} 的完整工作电压范围。')


def parse_3d_dimensions(title):
    """Parse L/W/H in mm from official LCSC 3D Model Title, e.g. SOT-23-5_L2.9-W1.6-H1.1."""
    text = str(title or '').strip()
    if not text:
        return {}
    dims = {}
    for axis in ('L', 'W', 'H'):
        m = re.search(rf'(?:^|[_-]){axis}(\d+(?:\.\d+)?)(?=[_-]|$)', text)
        if m:
            dims[axis] = float(m.group(1))
    return dims


def compare_3d_dimensions(old_props, new_props):
    """Compare L/W/H mechanical envelope deltas between two official LCSC library parts."""
    old_title = str((old_props or {}).get('3D Model Title') or '').strip()
    new_title = str((new_props or {}).get('3D Model Title') or '').strip()
    old_mm, new_mm = parse_3d_dimensions(old_title), parse_3d_dimensions(new_title)
    delta = {k: round(new_mm[k] - old_mm[k], 3) for k in ('L', 'W', 'H') if k in old_mm and k in new_mm}
    warnings = []
    if delta.get('H', 0) > 0.1:
        warnings.append(f"高度增加 +{delta['H']:.2f} mm，须核对外壳或散热器限高")
    if delta.get('L', 0) > 0.2 or delta.get('W', 0) > 0.2:
        warnings.append("封装体外形增大超 0.2 mm，须核对丝印与周边器件间距")
    if 'H' not in old_mm or 'H' not in new_mm:
        if old_mm or new_mm:
            warnings.append("官方库 3D 模型标题缺少高度 H 字段，限高敏感结构请核对手册")
    def fmt(d):
        parts = [f"{k}{d[k]:g}" for k in ('L', 'W', 'H') if k in d]
        return '×'.join(parts) + ' mm' if parts else '未标注'
    if old_mm and new_mm:
        changes = '、'.join(f"Δ{k} {v:+.2f} mm" for k, v in delta.items())
        summary = f"{fmt(old_mm)} → {fmt(new_mm)}"
        if changes:
            summary += f"（{changes}）"
        if warnings:
            summary += ' · ' + '；'.join(warnings)
        elif len(delta) == 3:
            summary += ' · 外形与高度未超限'
    elif new_mm or old_mm:
        summary = f"{fmt(old_mm)} → {fmt(new_mm)}（仅单侧有 3D 尺寸标注）"
    else:
        summary = ''
    return dict(old_title=old_title, new_title=new_title, old_mm=old_mm, new_mm=new_mm,
                delta_mm=delta, warnings=warnings, summary=summary)


def _switch_en_polarity(props):
    text = ' '.join(str(props.get(k, '')) for k in ('Description', 'Input Control Logic', '输入控制逻辑', 'Enable'))
    if re.search(r'高电平有效|ACTIVE[\s-]*HIGH', text, re.I):
        return 'HIGH'
    if re.search(r'低电平有效|ACTIVE[\s-]*LOW', text, re.I):
        return 'LOW'
    return ''


def _switch_current_ma(props):
    for key in ('Output Current', 'Current - Output (Max)', '最大连续电流'):
        m = re.search(r'(\d+(?:\.\d+)?)\s*(m?A)\b', str(props.get(key, '')))
        if m:
            return float(m[1]) * (1000 if m[2] == 'A' else 1)
    m = re.search(r'最大连续电流[:：]\s*(\d+(?:\.\d+)?)\s*(m?A)\b', str(props.get('Description', '')))
    return float(m[1]) * (1000 if m[2] == 'A' else 1) if m else None


def output(props):
    m = re.fullmatch(r'(\d+(?:\.\d+)?)\s*V', str(props.get('Output Voltage', '')).strip(), re.I)
    return float(m[1]) if m else None


def verify(bridge, sid, ic, sku, evidence):
    if sku == ic.supplier_part or not all(re.fullmatch('C[1-9][0-9]*', x or '') for x in (sku, ic.supplier_part)):
        raise Rejected('TARGET_NOT_FOUND', '请指定与原件不同的有效立创料号。')
    try:
        devices = bridge.refresh_planned_library_devices(sid, [ic.supplier_part, sku])
    except LcedaCliError as error:
        raise Rejected('TARGET_NOT_FOUND', '无法确认唯一的官方库条目，请核对料号和库连接。') from error
    def read(code):
        d = devices.get(code) or {}
        p = d.get('otherProperty') or {}
        symbol = d.get('symbol') or {}
        if (p.get('Supplier Part') != code or d.get('libraryUuid') != LCSC_SYS_LIB_UUID or
                symbol.get('libraryUuid') != LCSC_SYS_LIB_UUID or not symbol.get('uuid') or
                p.get('Symbol', symbol['uuid']) != symbol['uuid'] or not p.get('Manufacturer Part') or
                not p.get('Footprint') or not p.get('JLCPCB Part Class') or not d.get('name')):
            raise Rejected('TARGET_NOT_FOUND', '未能确认唯一的官方器件和系统库符号。')
        return dict(p, Description=d.get('description') or p.get('Description','')), bridge.get_device_pin_names(sid, d)
    old, original = read(ic.supplier_part)
    new, target = read(sku)
    kind = category(old, original.values())
    if MCU in (kind, category(new, target.values()), source_kind(ic)):
        raise Rejected('MCU_FIRMWARE_COUPLED', '主控涉及固件、时钟、启动和外设迁移，保留原件。')
    if not kind or kind != source_kind(ic) or kind != category(new, target.values()):
        raise Rejected('IC_CATEGORY_MISMATCH', '原件和候选的功能类别不一致或证据不足。')
    if (ic.manufacturer_part and ic.manufacturer_part != old['Manufacturer Part']) or package({'Supplier Footprint':ic.footprint}) != package(old) or not compatible(old,new):
        raise Rejected('PACKAGE_INCOMPATIBLE', '原件身份、封装、体宽或引脚间距无法核对。')
    def comparator(p):
        return bool(re.search(r'比较器|COMPARATOR', ' '.join(str(p.get(k, '')) for k in
                              ('Description', 'LCSC Part Name', 'Manufacturer Part')).upper()))
    if kind == AMP and comparator(old) != comparator(new):
        raise Rejected('IC_CATEGORY_MISMATCH', '比较器不能作为运放直接替换。')
    pins = pin_table(kind, ic.pin_names, original, target)
    roles = {p['function'] for p in pins}
    if kind == ISO:
        for k in ('Number of Forward Channels', 'Number of Reverse Channels'):
            if old.get(k) and new.get(k) and old[k] != new[k]:
                raise Rejected('PINOUT_INCOMPATIBLE', '官方库正反向通道数量不一致。')
    if kind == LDO and (not {'VIN','VOUT'} <= roles or any('FB' in r or 'ADJ' in r for r in roles)):
        raise Rejected('CHIP_TOPOLOGY_UNSUPPORTED', '仅支持没有反馈分压的固定输出 LDO。')
    if kind == LDO and (any(p.get('Output Configuration', '正极') not in ('正极', 'Positive') or
                            str(p.get('Number of Outputs', '1')) != '1' for p in (old, new)) or
                        not output(old) or output(old) != output(new)):
        raise Rejected('FIXED_VOUT_MISMATCH', '固定输出电压缺失或与原件不一致。')
    if kind == LDO:
        def current(props):
            m = re.match(r'\s*(\d+(?:\.\d+)?)\s*(m?A)\b', str(props.get('Output Current', '')))
            return float(m[1]) * (1000 if m[2] == 'A' else 1) if m else None
        if not current(old) or not current(new) or current(new) < current(old):
            raise Rejected('OUTPUT_CURRENT_UNVERIFIED', '额定输出电流不足或缺少可比较的数据。')
    if kind == SW:
        if not {'VIN', 'VOUT'} <= roles:
            raise Rejected('PINOUT_INCOMPATIBLE', '高侧/负载开关缺少 VIN 或 VOUT 引脚定义。')
        p_old, p_new = _switch_en_polarity(old), _switch_en_polarity(new)
        if p_old and p_new and p_old != p_new:
            raise Rejected('PINOUT_INCOMPATIBLE', '开关使能有效电平（高/低电平有效）不一致，禁止直接平替。')
        c_old, c_new = _switch_current_ma(old), _switch_current_ma(new)
        if c_old and c_new and c_new < c_old:
            raise Rejected('OUTPUT_CURRENT_UNVERIFIED', '候选开关最大连续电流低于原件。')
    rails = []
    for p in pins:
        role = p['function']
        net = ic.pin_nets.get(p['number'])
        limit = evidence.get(net, {})
        upper = limit.get('confirmed_upper_v')
        if role == 'NC' and net:
            raise Rejected('PINOUT_INCOMPATIBLE', '标注为空脚的位置存在实际连接。')
        if role in GROUND and (not net or type(upper) not in (float, int) or upper != 0):
            raise Rejected('SUPPLY_BOUND_MISSING', f'第 {p["number"]} 脚未确认接地，双电源需另行审核。')
        if role not in POWER:
            if role not in GROUND and re.fullmatch(r'(?:V(?:DD|CC|SS|EE|IO|BAT|IN)|GND)[_A-Z0-9+.-]*', role):
                raise Rejected('SUPPLY_BOUND_MISSING', f'无法确认 {role} 的独立供电或接地条件。')
            continue
        if not net or type(upper) not in (int,float) or not math.isfinite(upper) or upper <= 0:
            raise Rejected('SUPPLY_BOUND_MISSING', f'请先确认 {net or role} 的实际供电上界。')
        lo, hi = voltage_range(new, role, kind)
        lower = limit.get('confirmed_lower_v')
        if not lo <= upper <= hi or lower is not None and not lo <= lower <= upper:
            raise Rejected('SUPPLY_RANGE_INCOMPATIBLE', f'{net} 已确认电压超出候选工作范围 {lo:g}–{hi:g} V。')
        rails.append(dict(pin=p['number'], net=net, upper=upper, minimum=lo, maximum=hi))
    if len(rails) > 1 and kind != ISO and any('Voltage - Supply(' + p['function'] + ')' not in new
            and p['function'] not in ('AVDD', 'DVDD') for p in pins if p['function'] in POWER):
        raise Rejected('SUPPLY_RANGE_INCOMPATIBLE', '多电源器件缺少分域工作电压。')
    if not roles & GROUND or not rails or kind == ISO and len(rails) != 2:
        raise Rejected('SUPPLY_BOUND_MISSING', '供电脚或参考地证据不足。')
    if kind == LDO:
        for row in rails:
            if row['upper'] <= output(new):
                raise Rejected('SUPPLY_RANGE_INCOMPATIBLE', '输入供电不足以维持固定输出。')
        for p in pins:
            if p['function'] == 'EN' and ic.pin_nets.get(p['number']) not in {r['net'] for r in rails}:
                raise Rejected('SUPPLY_BOUND_MISSING', '独立使能信号需要核对逻辑电平与耐压。')
    keys = ('Voltage - Supply','Single supply','Single Supply','Output Voltage','Output Current','Voltage Dropout','Data Rate(Max)','Data Rate','Default Output',
            'Isolation Voltage(Vrms)', 'Gain Bandwidth Product', 'Slew Rate', 'Resolution', 'Interface',
            'Voltage - Supply(VCCA)', 'Voltage - Supply(VCCB)', 'Vos - Input Offset Voltage',
            'Gain Bandwidth Product(GBW)', 'Slew Rate(SR)', 'Quiescent Current', 'Rds On (Typ)', 'Current - Output (Max)')
    changes = [dict(parameter=k, old=old.get(k,'—'), new=new.get(k,'—')) for k in keys if k in old or k in new]
    dims_3d = compare_3d_dimensions(old, new)
    if dims_3d['summary']:
        changes.append(dict(parameter='3D 外形尺寸', old=dims_3d['old_title'] or '—', new=dims_3d['summary']))
    if sku in ('C22365428', 'C22365427'):
        changes.append(dict(parameter='手册依据', old='—', new='美森科 AP2112K-X.XTRG1(MS) 第 3、6–7 页'))
    return devices[sku], dict(category=kind, package=new['Supplier Footprint'], pins=pins, supplies=rails,
                              changes=changes, dimensions_3d=dims_3d,
                              review_conditions='确认实际最低供电及逻辑电平。' + CHECKS[kind])


def preflight(board, action, pads):
    """Rotate the library lands around the unchanged anchor, as in PCB import."""
    from .eco_equivalence import Land, contact
    key, = [k for k in board.chips if k[2] == action.designator]
    original = board.chips[key]
    numbers = {str(p['padNumber']) for p in pads}
    if (not numbers or len(pads) != len(numbers) or numbers != original.keys()
            or numbers != {p['number'] for p in action.review_evidence['pins']}):
        raise ValueError('PAD_NUMBER_DRIFT')
    x, y, layer, angle = board.placement[key]
    def rotated(turn):
        result = {}
        for p in pads:
            if p['shape'] not in ('RECT', 'OVAL') or p['layerIds'] != [1] or p['rotation'] % 90:
                raise ValueError('PAD_SHAPE_UNSUPPORTED')
            u,v = p['x'],p['y']
            w,h = p['width'],p['height']
            if not all(math.isfinite(t) for t in (u,v,w,h)) or min(w,h) <= 0:
                raise ValueError('PAD_SHAPE_UNSUPPORTED')
            if p['rotation'] % 180:
                w,h = h,w
            for _ in range(turn):
                u,v,w,h = -v,u,h,w
            result[str(p['padNumber'])] = Land(x+u,y+v,w,h,p['shape']=='OVAL')
        distance = sum((a.x-result[n].x)**2 + (a.y-result[n].y)**2 for n,a in original.items())
        return distance, result
    initial = rotated(int(angle % 360 // 90))
    best = min((rotated(t) for t in range(4)), key=lambda pair:pair[0])
    target = best[1] if best[0] < initial[0]/2 else initial[1]
    rows = []
    for n, land in original.items():
        net, = board.pads[(*key,n)]
        nc = (action.designator,n) in board.no_connect
        if (not net and not nc) or (net or '') != (action.pin_nets.get(n) or ''):
            raise ValueError('PCB_PAD_NET_DRIFT')
        points = board.endpoints[(*key[:2],layer,net)]
        extra = board.extra_contacts(key[:2],layer,net,land)
        rows.append(dict(pin=n, **contact(land,target[n],points,contacts=extra,nc=nc)))
    return rows


def recheck(bridge, sid, ic, action, fresh, evidence, board=None):
    device, proof = verify(bridge, sid, ic, action.new_supplier_part, evidence)
    if board is not None:
        proof['pad_preview'] = preflight(board, action, bridge.footprint_pads(sid,device))
    if (not action.review_required or not action.align_pcb_pads or action.sensitive_role != proof['category']
            or action.review_evidence != proof or fresh != device):
        raise ValueError('PIN_REVIEW_DRIFT：芯片或逐脚证据已变化，须重新规划。')
