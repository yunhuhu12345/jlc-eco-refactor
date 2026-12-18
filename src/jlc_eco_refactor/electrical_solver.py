"""确定性电气工程计算引擎 (`electrical_solver.py`).

原则：大模型只做电路拓扑语义与角色识别，绝不让大模型心算工程数学。
本模块负责：
1. 工程单位解析与格式化（如 `4k7`、`100nF`、`2R2`、`50V`、`±1%`）；
2. 多电压轨电容耐压安全降额计算与候选物料合规性硬门禁核验；
3. DCDC / LDO 跨反馈基准电压（Vref）芯片平替时的最优 E24/E96 基础库分压电阻对精确求解；
4. 嘉立创 SMT 扩展库转基础库换料费（飞达费）节省金额核算。
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Any

# 嘉立创 SMT 扩展库单种物料标准换料费估算（元/种）
JLC_EXTENDED_FEEDER_FEE_CNY = 20.0

# 嘉立创 SMT 基础库最高频覆盖的 E24 + 常用 E96 1% 贴片电阻标称基数（1.0 ~ 9.76 区间）
COMMON_BASIC_R_MANTISSAS: tuple[float, ...] = (
    1.0,
    1.1,
    1.2,
    1.3,
    1.5,
    1.6,
    1.8,
    2.0,
    2.2,
    2.4,
    2.7,
    3.0,
    3.3,
    3.6,
    3.9,
    4.3,
    4.7,
    4.99,
    5.1,
    5.6,
    6.2,
    6.8,
    7.5,
    8.2,
    9.1,
)

# 极高频首选阻值基数（同误差下优先命中立创基础库常备爆款阻值）
PREFERRED_E12_MANTISSAS: frozenset[float] = frozenset(
    {1.0, 1.2, 1.5, 1.8, 2.0, 2.2, 2.7, 3.3, 4.7, 5.1, 6.8, 8.2}
)

_UNIT_MULTIPLIERS: dict[str, float] = {
    "p": 1e-12,
    "n": 1e-9,
    "u": 1e-6,
    "μ": 1e-6,
    "µ": 1e-6,
    "m": 1e-3,
    "": 1.0,
    "r": 1.0,
    "k": 1e3,
    "M": 1e6,
    "G": 1e9,
}


@dataclass(frozen=True)
class DividerSolution:
    """DCDC / LDO 反馈分压电阻对求解结果."""

    r_top_ohms: float
    r_bot_ohms: float
    r_top_label: str
    r_bot_label: str
    v_target: float
    v_ref: float
    v_actual: float
    error_pct: float


@dataclass(frozen=True)
class SafetyCheckResult:
    """候选立创物料的电气安全边界核验结果."""

    passed: bool
    reason: str
    required_min_voltage: float = 0.0
    candidate_voltage: float = 0.0
    code: str | None = None
    stress_status: str | None = None



@dataclass(frozen=True)
class ChipPinLimit:
    number: str
    name: str
    absolute_max_v: float | None
    operating_max_v: float | None = None


@dataclass(frozen=True)
class ChipKnowledge:
    model: str
    pin_functions: tuple[str, ...]
    pin_limits: tuple[ChipPinLimit, ...] = ()
    vref_v: float | None = None
    vref_25c_v: tuple[float, float, float] | None = None
    switching_hz: float | None = None
    source: str = ""


CHIP_KNOWLEDGE: dict[str, ChipKnowledge] = {
    # --- SOT-23-6 家族 A: (BST, GND, FB, EN, VIN, SW) ---
    # C89358 WJ202107 / Aerosemi MT2492 V2.1 pp. 2–3: VIN operation 16 V, abs max 17 V.
    "C89358": ChipKnowledge(
        "MT2492",
        ("BST", "GND", "FB", "EN", "VIN", "SW"),
        (ChipPinLimit("3", "FB", 6.0), ChipPinLimit("4", "EN", 17.0), ChipPinLimit("5", "VIN", 17.0, 16.0)),
        vref_v=0.6, vref_25c_v=(0.588, 0.600, 0.612), switching_hz=600_000,
        source="Aerosemi MT2492 Rev1.0/V2.1 C89358 WJ202107 pp.2–3, TA=25°C, VIN 4.5–16 V (operating)",
    ),
    "C49375221": ChipKnowledge(
        "MSEUP3458VIR1",
        ("BST", "GND", "FB", "EN", "VIN", "SW"),
        (ChipPinLimit("3", "FB", 6.0), ChipPinLimit("4", "EN", 36.0), ChipPinLimit("5", "VIN", 36.0, 30.0)),
        vref_v=0.8, vref_25c_v=(0.791, 0.807, 0.823), switching_hz=1_400_000,
        source="MSKSEMI MSEUP3458VIR1 C49375221 PDF pp.3–4, TA=25°C, VIN 4–18 V (feedback test)",
    ),
    "C14259": ChipKnowledge(
        "MP2359DJ-LF-Z",
        ("BST", "GND", "FB", "EN", "VIN", "SW"),
        (ChipPinLimit("3", "FB", 6.0), ChipPinLimit("4", "EN", 26.0), ChipPinLimit("5", "VIN", 26.0, 24.0)),
        vref_v=0.81, vref_25c_v=(0.794, 0.810, 0.826), switching_hz=1_400_000,
        source="MPS MP2359DJ-LF-Z C14259 官方库引脚核验, VIN 4.5–24 V (operating), abs max 26 V",
    ),
    "C185109": ChipKnowledge(
        "JW5026SOTB#TRPBF",
        ("BST", "GND", "FB", "EN", "VIN", "SW"),
        (ChipPinLimit("3", "FB", 6.0), ChipPinLimit("4", "EN", 42.0), ChipPinLimit("5", "VIN", 42.0, 40.0)),
        vref_v=0.8, vref_25c_v=(0.784, 0.800, 0.816), switching_hz=1_100_000,
        source="Joulwatt JW5026 C185109 官方库引脚核验, VIN 4.7–40 V (operating), abs max 42 V",
    ),
    # --- SOT-23-6 家族 B: (GND, SW, VIN, FB, EN, BST) ---
    "C558426": ChipKnowledge(
        "TPMP1470GJ-Z",
        ("GND", "SW", "VIN", "FB", "EN", "BST"),
        (ChipPinLimit("4", "FB", 6.0), ChipPinLimit("5", "EN", 18.0), ChipPinLimit("3", "VIN", 18.0, 16.0)),
        vref_v=0.8,
        source="TPMP1470GJ-Z C558426 官方库引脚核验, Vref 0.8 V",
    ),
    "C116592": ChipKnowledge(
        "TPS563201DDCR",
        ("GND", "SW", "VIN", "FB", "EN", "BST"),
        (ChipPinLimit("4", "FB", 6.0), ChipPinLimit("5", "EN", 19.0), ChipPinLimit("3", "VIN", 19.0, 17.0)),
        vref_v=0.768, vref_25c_v=(0.753, 0.768, 0.783), switching_hz=580_000,
        source="TI TPS563201DDCR C116592 官方库引脚核验, VIN 4.5–17 V (operating), Vref 0.768 V",
    ),
    "C49208507": ChipKnowledge(
        "MSTPS563201DDCR",
        ("GND", "SW", "VIN", "FB", "EN", "BST"),
        (ChipPinLimit("4", "FB", 6.0), ChipPinLimit("5", "EN", 18.0), ChipPinLimit("3", "VIN", 18.0, 16.0)),
        vref_v=0.8, vref_25c_v=(0.784, 0.800, 0.816), switching_hz=580_000,
        source="MSKSEMI MSTPS563201DDCR C49208507 官方库引脚核验, VIN 4–16 V (operating), Vref 0.8 V",
    ),
    # --- SOT-23-6 家族 C: (FB, EN, VIN, GND, SW, BST) ---
    "C2071044": ChipKnowledge(
        "AP63201WU-7",
        ("FB", "EN", "VIN", "GND", "SW", "BST"),
        (ChipPinLimit("1", "FB", 6.0), ChipPinLimit("2", "EN", 35.0), ChipPinLimit("3", "VIN", 35.0, 32.0)),
        vref_v=0.8, vref_25c_v=(0.788, 0.800, 0.812), switching_hz=500_000,
        source="DIODES AP63201WU-7 C2071044 官方库引脚核验, VIN 3.8–32 V (operating), abs max 35 V",
    ),
    # --- SOT-23-5 低压 5V Buck 家族: (EN, GND, SW, VIN, FB), Vref=0.6 V ---
    "C141836": ChipKnowledge(
        "TLV62569DBVR",
        ("EN", "GND", "SW", "VIN", "FB"),
        (ChipPinLimit("5", "FB", 6.0), ChipPinLimit("1", "EN", 6.0), ChipPinLimit("4", "VIN", 6.0, 5.5)),
        vref_v=0.6, vref_25c_v=(0.591, 0.600, 0.609), switching_hz=1_500_000,
        source="TI TLV62569DBVR C141836 官方库引脚核验, VIN 2.5–5.5 V (operating), 2 A",
    ),
    "C479074": ChipKnowledge(
        "SY8089A1AAC",
        ("EN", "GND", "SW", "VIN", "FB"),
        (ChipPinLimit("5", "FB", 6.0), ChipPinLimit("1", "EN", 6.0), ChipPinLimit("4", "VIN", 6.0, 5.5)),
        vref_v=0.6, vref_25c_v=(0.588, 0.600, 0.612), switching_hz=1_000_000,
        source="Silergy SY8089A1AAC C479074 官方库引脚核验, VIN 2.5–5.5 V (operating), 2 A",
    ),
    "C79313": ChipKnowledge(
        "SY8088AAC",
        ("EN", "GND", "SW", "VIN", "FB"),
        (ChipPinLimit("5", "FB", 6.0), ChipPinLimit("1", "EN", 6.0), ChipPinLimit("4", "VIN", 6.0, 5.5)),
        vref_v=0.6, vref_25c_v=(0.588, 0.600, 0.612), switching_hz=1_500_000,
        source="Silergy SY8088AAC C79313 官方库引脚核验, VIN 2.5–5.5 V (operating), 1 A",
    ),
    "C83223": ChipKnowledge(
        "MT3410L",
        ("EN", "GND", "SW", "VIN", "FB"),
        (ChipPinLimit("5", "FB", 6.0), ChipPinLimit("1", "EN", 6.5), ChipPinLimit("4", "VIN", 6.5, 6.0)),
        vref_v=0.6, vref_25c_v=(0.588, 0.600, 0.612), switching_hz=1_500_000,
        source="Aerosemi MT3410L C83223 官方库引脚核验, VIN 2.3–6.0 V (operating), 1.3 A",
    ),
    "C883494": ChipKnowledge(
        "MT3410LB",
        ("EN", "GND", "SW", "VIN", "FB"),
        (ChipPinLimit("5", "FB", 6.0), ChipPinLimit("1", "EN", 7.5), ChipPinLimit("4", "VIN", 7.5, 7.0)),
        vref_v=0.6, vref_25c_v=(0.588, 0.600, 0.612), switching_hz=1_500_000,
        source="Aerosemi MT3410LB C883494 官方库引脚核验, VIN 2.3–7.0 V (operating), 1.3 A",
    ),
    # --- SOIC-8 降压芯片 ---
    # MPS MP1584 datasheet p. 2: VIN operation 28 V, abs max 30 V.
    "C454188": ChipKnowledge(
        "MP1584EN",
        ("SW", "EN", "COMP", "FB", "GND", "FREQ", "VIN", "BST"),
        (
            ChipPinLimit("2", "EN", 6.0),
            ChipPinLimit("3", "COMP", 6.0),
            ChipPinLimit("4", "FB", 6.0),
            ChipPinLimit("6", "FREQ", 6.0),
            ChipPinLimit("7", "VIN", 30.0, 28.0),
        ),
        vref_v=0.8,
    ),
}


@dataclass(frozen=True)
class ChipPinOvervoltage:
    pin: ChipPinLimit
    net: str
    voltage_v: float
    maximum_v: float
    absolute_limit: bool


def find_chip_pin_overvoltages(
    chip: ChipKnowledge, pin_nets: dict[str, str], rail_voltages: dict[str, float]
) -> list[ChipPinOvervoltage]:
    """按目标器件的物理脚号检查已知直流网络电压。"""
    violations: list[ChipPinOvervoltage] = []
    for pin in chip.pin_limits:
        net = pin_nets.get(pin.number) or pin_nets.get(pin.name)
        if not net:
            continue
        voltage = rail_voltages.get(net)
        if voltage is None or not math.isfinite(voltage):
            continue
        if pin.absolute_max_v is not None and voltage > pin.absolute_max_v:
            violations.append(ChipPinOvervoltage(pin, net, voltage, pin.absolute_max_v, absolute_limit=True))
        elif pin.operating_max_v is not None and voltage > pin.operating_max_v:
            violations.append(ChipPinOvervoltage(pin, net, voltage, pin.operating_max_v, absolute_limit=False))
    return violations


def estimate_ldo_dissipation_w(vin_v: float, vout_v: float, load_a: float) -> float:
    """估算 LDO 线性压差功耗 (VIN − VOUT) × ILOAD，单位 W。"""
    if not all(math.isfinite(value) for value in (vin_v, vout_v, load_a)):
        raise ValueError("电压和负载电流必须是有限数值")
    if vin_v < vout_v or vout_v < 0.0 or load_a < 0.0:
        raise ValueError("LDO 功耗估算要求 VIN ≥ VOUT ≥ 0，且负载电流 ≥ 0")
    return (vin_v - vout_v) * load_a


def parse_resistance_ohms(raw: str) -> float | None:
    """解析电阻阻值字符串为欧姆 (Ω)，支持 `10k`、`4.7kΩ`、`4k7`、`2R2`、`100R`、`1M`."""
    s = raw.strip().replace("Ω", "").replace("ohm", "").replace("OHM", "").replace(" ", "")
    if not s:
        return None
    if re.fullmatch(r"[Rr][0-9]+", s):
        return float("0." + s[1:])
    # 处理 4k7 / 2R2 / 1M5 内嵌小数点格式
    m_embed = re.fullmatch(r"(\d+)([rRkKmM])(\d+)", s)
    if m_embed:
        int_part, prefix, frac_part = m_embed.groups()
        mult = _UNIT_MULTIPLIERS[prefix if prefix in ("m", "M") else prefix.lower()]
        return float(f"{int_part}.{frac_part}") * mult

    m = re.fullmatch(r"(\d+(?:\.\d+)?)([rRkKmMG]?)", s)
    if not m:
        return None
    val_str, unit = m.groups()
    if unit == "K":
        unit = "k"
    elif unit == "R":
        unit = "r"
    elif unit == "m":
        # 毫欧 (mΩ) vs 兆欧 (MΩ)：在贴片分压/常规电阻中保留毫欧语义 1e-3
        mult = 1e-3
        return float(val_str) * mult
    return float(val_str) * _UNIT_MULTIPLIERS[unit]


def parse_capacitance_farads(raw: str) -> float | None:
    """解析电容容值字符串为法拉 (F)，支持 `100nF`、`0.1uF`、`10μF`、`4u7`、`22pF`."""
    s = raw.strip().replace(" ", "")
    if not s:
        return None
    if s.lower().endswith("f"):
        s = s[:-1]
    m_embed = re.fullmatch(r"(\d+)([pPnNuUμµmM])(\d+)", s)
    if m_embed:
        int_part, prefix, frac_part = m_embed.groups()
        key = prefix.lower() if prefix not in ("μ", "µ") else "u"
        return float(f"{int_part}.{frac_part}") * _UNIT_MULTIPLIERS[key]

    m = re.fullmatch(r"(\d+(?:\.\d+)?)([pPnNuUμµmM])", s)
    if not m:
        return None
    val_str, prefix = m.groups()
    key = prefix.lower() if prefix not in ("μ", "µ") else "u"
    return float(val_str) * _UNIT_MULTIPLIERS[key]


def parse_voltage_volts(raw: str) -> float | None:
    """解析额定电压字符串为伏特 (V)，如 `50V`、`6.3VDC`、`100V`."""
    if not raw:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*[vV](?:[dD][cC])?", raw.strip())
    return float(m.group(1)) if m else None


def parse_tolerance_pct(raw: str) -> float | None:
    """解析精度百分比，如 `±1%`、`5%`、`±10%` -> `1.0`、`5.0`、`10.0`."""
    if not raw:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*%", raw.strip())
    return float(m.group(1)) if m else None


def format_resistance_label(ohms: float) -> str:
    """格式化标准阻值标签以匹配立创系统库搜索词，如 `10000` -> `10k`，`4700` -> `4.7k`，`100` -> `100R`."""
    if ohms >= 1e6:
        val = ohms / 1e6
        return f"{val:g}M"
    if ohms >= 1e3:
        val = ohms / 1e3
        return f"{val:g}k"
    return f"{ohms:g}R"


def format_capacitance_label(farads: float) -> str:
    """格式化标准容值标签，如 `1e-7` -> `100nF`，`1e-5` -> `10uF`，`2.2e-11` -> `22pF`."""
    if farads >= 0.999e-6:
        return f"{farads * 1e6:g}uF"
    if farads >= 0.999e-9:
        return f"{farads * 1e9:g}nF"
    return f"{farads * 1e12:g}pF"


def compute_required_capacitor_voltage(rail_voltage_v: float, derating_factor: float = 1.8) -> float:
    """根据所在电源轨最高工作电压计算 MLCC 安全额定耐压下限.

    工程准则：兼顾直流偏压降容（DC-Bias）与浪涌余量，要求额定耐压 >= max(1.8 * V_rail, V_rail + 3V, 6.3V)。
    例如：
    - 3.3V 轨 -> >= 6.3V (10V/16V/50V 均安全)
    - 5.0V 轨 -> >= 9.0V (拦截 6.3V 电容，至少选 10V/16V+)
    - 12V  轨 -> >= 21.6V (拦截 16V 电容，至少选 25V/35V/50V)
    - 24V  轨 -> >= 43.2V (拦截 16V/25V/35V 电容，强制选 50V/100V)
    """
    v = abs(float(rail_voltage_v))
    return round(max(v * derating_factor, v + 3.0, 6.3), 2)


_DIELECTRIC_FIELDS = ("Temperature Coefficient", "Description", "LCSC Part Name", "Manufacturer Part")
_CLASS_ONE_DIELECTRIC = re.compile(r"C0G|NP[0O]", re.IGNORECASE)
_CLASS_TWO_OR_THREE_DIELECTRIC = re.compile(r"[XYZ][4-9][ABCDEFPRSTUV]", re.IGNORECASE)
_PRECISION_CAPACITOR_ROLES = {"signal_coupling", "compensation", "crystal_load", "feedback_feedforward", "startup_reset_rc"}


def _capacitor_dielectric(properties: dict[str, Any]) -> tuple[str | None, str | None]:
    # Codes can be embedded in a manufacturer part number, e.g. CGA0603C0G151J500JT.
    values = " ".join(str(properties.get(field) or "") for field in _DIELECTRIC_FIELDS)
    class_one = _CLASS_ONE_DIELECTRIC.search(values)
    class_two_or_three = _CLASS_TWO_OR_THREE_DIELECTRIC.search(values)
    return (
        class_one.group().upper() if class_one else None,
        class_two_or_three.group().upper() if class_two_or_three else None,
    )


def compatible_dielectric(old, class_one, new):
    # EIA temperature bounds and worst absolute percentage drift.
    low = {"X": -55, "Y": -30, "Z": 10}
    high = {"4": 65, "5": 85, "6": 105, "7": 125, "8": 150, "9": 200}
    drift = dict(A=1, B=1.5, C=2.2, D=3.3, E=4.7, F=7.5, P=10, R=15, S=22, T=33, U=56, V=82)
    if not old:
        return False
    if class_one:
        return not new and high[old[1]] <= 125
    return bool(new and low[new[0]] <= low[old[0]] and high[new[1]] >= high[old[1]]
                and drift[new[2]] <= drift[old[2]])


def polarized_capacitor(properties: dict[str, Any], footprint: str = "") -> bool:
    fields = ("Supplier Footprint", "FootprintName", "Package", "Description",
              "LCSC Part Name", "Manufacturer Part", "Component Type")
    text = " ".join([footprint, *(str(properties.get(k) or "") for k in fields)])
    return bool(re.search(
        r"tantalum|electrolytic|钽电容|鉭電容|铝电解|鋁電解|(?<![a-z])case[-_ ]?[abcd](?![a-z])",
        text, re.IGNORECASE,
    ))


def _part_tolerance(properties: dict[str, Any]) -> float | None:
    for field in ("Tolerance", "LCSC Part Name", "Description"):
        tolerance = parse_tolerance_pct(str(properties.get(field) or ""))
        if tolerance is not None:
            return tolerance
    return None


RESISTOR_POWER_DERATING = 0.5
RESISTOR_VOLTAGE_DERATING = 0.8


def parse_resistor_power_w(raw: str) -> float | None:
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)(?:\s*/\s*([0-9]+(?:\.[0-9]+)?))?\s*(m?w)",
                         raw.strip(), re.IGNORECASE)
    if not match:
        return None
    top, bottom, unit = match.groups()
    divisor = float(bottom or 1)
    if not divisor:
        return None
    watts = float(top) / divisor / (1000 if unit.lower() == "mw" else 1)
    return watts if math.isfinite(watts) and watts > 0 else None


def verify_resistor_stress(resistance_ohm: float, delta_v: float | None,
                           properties: dict[str, Any]) -> SafetyCheckResult:
    if not math.isfinite(resistance_ohm) or resistance_ohm <= 1:
        return SafetyCheckResult(False, "跳线或低阻采样位缺少电流、最大阻值或脉冲/TCR 证据。",
                                 code="CURRENT_EVIDENCE_MISSING", stress_status="insufficient_rating")
    if delta_v is None or not math.isfinite(delta_v):
        return SafetyCheckResult(False, "两端直流压差未证实，保留原件。", code="DELTA_V_UNVERIFIED",
                                 stress_status="skipped_no_delta_v")
    delta_v = abs(delta_v)
    normalized = {re.sub(r"[^a-z0-9]", "", key.lower()): value for key, value in properties.items()}
    power_values = [parse_resistor_power_w(str(normalized.get(key, ""))) for key in
                    ("powerrating", "powerwatts", "ratedpower", "power", "wattage")]
    voltage_values = [parse_voltage_volts(str(normalized.get(key, ""))) for key in
                      ("maximumworkingvoltage", "maxworkingvoltage", "workingvoltage",
                       "limitingelementvoltage", "voltagerating", "voltageworking", "voltagesupplymax")]
    rated_power = min((v for v in power_values if v), default=None)
    rated_voltage = min((v for v in voltage_values if v and v > 0), default=None)
    tolerance = _part_tolerance(properties)
    if tolerance is None:
        tolerance = 20  # conservative screening for conventional resistors
    if not 0 <= tolerance < 100:
        return SafetyCheckResult(False, "阻值公差无效", code="TOLERANCE_UNVERIFIED")
    actual = delta_v**2 / (resistance_ohm * (1 - tolerance / 100))
    stress = f"稳态 ΔV={delta_v:g} V，P={actual:.4g} W"
    if rated_power is not None and actual > RESISTOR_POWER_DERATING * rated_power:
        return SafetyCheckResult(False, f"{stress}，超过额定功率 {rated_power:g} W 的 50%。",
                                 code="RESISTOR_POWER_EXCEEDED", stress_status="verified")
    if rated_voltage is not None and delta_v > RESISTOR_VOLTAGE_DERATING * rated_voltage:
        return SafetyCheckResult(False, f"{stress}，超过最大工作电压 {rated_voltage:g} V 的 80%。",
                                 code="RESISTOR_VOLTAGE_EXCEEDED", stress_status="verified")
    missing = [name for name, value in (("额定功率", rated_power), ("最大工作电压", rated_voltage)) if value is None]
    if missing:
        return SafetyCheckResult(False, f"{stress}，系统库缺少{'、'.join(missing)}，对应门禁未核验。",
                                 code="RESISTOR_RATING_UNVERIFIED", stress_status="insufficient_rating")
    return SafetyCheckResult(True, f"{stress}，满足额定功率 {rated_power:g} W 的 50% "
                             f"和最大工作电压 {rated_voltage:g} V 的 80%。", stress_status="verified")


def verify_candidate_safety(
    *,
    component_kind: str,  # "capacitor" | "resistor" | "other"
    role: str,  # "hv_input_filter" | "decoupling" | "feedback_divider" | "pull_up_down" | ...
    rail_voltage_v: float,
    expected_footprint: str,
    expected_value_str: str,
    candidate_props: dict[str, Any],
    original_props: dict[str, Any] | None = None,
) -> SafetyCheckResult:
    """对候选嘉立创基础库器件执行确定性安全门禁校验."""
    part_class = str(candidate_props.get("JLCPCB Part Class") or "")
    if part_class != "Basic Part":
        return SafetyCheckResult(False, f"非嘉立创基础库物料 ({part_class or '未知类别'})")

    cand_pkg = str(candidate_props.get("Supplier Footprint") or "").strip()
    exp_pkg = expected_footprint.strip()
    if component_kind == "capacitor" and polarized_capacitor(original_props or {}, exp_pkg):
        return SafetyCheckResult(False, "有极性电容需保留原料并人工核对极性、封装及 ESR。",
                                 code="POLARIZED_CAP_PROTECTED")
    if not exp_pkg or not cand_pkg or not re.search(r"(?<![0-9])" + re.escape(exp_pkg) + r"(?![0-9])", cand_pkg, re.I):
        return SafetyCheckResult(False, f"封装不匹配: 期望 {exp_pkg}, 候选为 {cand_pkg}")

    if component_kind == "capacitor":
        req_v = compute_required_capacitor_voltage(rail_voltage_v)
        cand_v = (
            parse_voltage_volts(str(candidate_props.get("Voltage Rating") or ""))
            or parse_voltage_volts(str(candidate_props.get("Voltage Rated") or ""))
            or parse_voltage_volts(str(candidate_props.get("LCSC Part Name") or ""))
            or parse_voltage_volts(str(candidate_props.get("Description") or ""))
        )
        exp_c = parse_capacitance_farads(expected_value_str)
        cand_c = parse_capacitance_farads(str(candidate_props.get("Value") or ""))
        if exp_c is None or cand_c is None:
            return SafetyCheckResult(
                False,
                f"无法解析容值参数: 期望 {expected_value_str}, 候选为 {candidate_props.get('Value')}",
                req_v,
                cand_v or 0.0,
            )
        if not math.isclose(cand_c, exp_c, rel_tol=1e-12):
            return SafetyCheckResult(
                False,
                f"容值不一致: 期望 {expected_value_str}, 候选为 {candidate_props.get('Value')}",
                req_v,
                cand_v or 0.0,
            )
        if original_props is not None:
            original_class_one, original_class_two = _capacitor_dielectric(original_props)
            candidate_class_one, candidate_lower_class = _capacitor_dielectric(candidate_props)
            if original_class_one and (candidate_lower_class or not candidate_class_one):
                candidate_dielectric = candidate_lower_class or "介质未确认"
                return SafetyCheckResult(
                    False,
                    f"电容介质防降级: 原件为 {original_class_one} 一类介质，候选为 {candidate_dielectric}。"
                    "环路补偿与高频精度要求保留 C0G/NP0。",
                    req_v,
                    cand_v or 0.0,
                    code="DIELECTRIC_DOWNGRADE_BLOCKED",
                )

            if not original_class_one and not compatible_dielectric(original_class_two, candidate_class_one, candidate_lower_class):
                return SafetyCheckResult(False, f"介质或温区降级/未知: {original_class_two} → {candidate_lower_class}",
                                         req_v, cand_v or 0.0, code="DIELECTRIC_DOWNGRADE_BLOCKED")
            if role in _PRECISION_CAPACITOR_ROLES:
                original_tol = _part_tolerance(original_props)
                candidate_tol = _part_tolerance(candidate_props)
                if original_tol is not None and original_tol <= 5 and (candidate_tol is None or candidate_tol > 5):
                    return SafetyCheckResult(
                        False,
                        f"电容精度防降级: {role} 原件为 ±{original_tol:g}%，"
                        f"候选精度为 {f'±{candidate_tol:g}%' if candidate_tol is not None else '未知'}。",
                        req_v,
                        cand_v or 0.0,
                        code="CAPACITOR_TOLERANCE_DOWNGRADE_BLOCKED",
                    )

        if cand_v is None:
            return SafetyCheckResult(False, "候选电容缺少额定耐压参数，安全门禁拒绝放行", req_v, 0.0)
        if cand_v + 1e-6 < req_v:
            return SafetyCheckResult(
                False,
                f"耐压降额不足: {rail_voltage_v:g}V 供电轨要求额定耐压 >= {req_v:g}V，候选仅 {cand_v:g}V",
                req_v,
                cand_v,
            )
        return SafetyCheckResult(True, f"通过耐压降额核验 ({cand_v:g}V >= {req_v:g}V)", req_v, cand_v)

    if component_kind == "resistor":
        exp_r = parse_resistance_ohms(expected_value_str)
        cand_r = parse_resistance_ohms(str(candidate_props.get("Value") or ""))
        if exp_r is None or cand_r is None:
            return SafetyCheckResult(
                False,
                f"无法解析阻值参数: 期望 {expected_value_str}, 候选为 {candidate_props.get('Value')}",
            )
        if exp_r == 0.0:
            if cand_r != 0.0:
                return SafetyCheckResult(False, f"0欧姆跨接电阻不匹配: 候选为 {candidate_props.get('Value')}")
        elif not math.isclose(cand_r, exp_r, rel_tol=1e-9, abs_tol=0):
            return SafetyCheckResult(
                False,
                f"阻值不一致: 期望 {expected_value_str}, 候选为 {candidate_props.get('Value')}",
            )
        original_tol = _part_tolerance(original_props or {})
        if original_tol is not None and original_tol <= 1:
            candidate_tol = _part_tolerance(candidate_props)
            if candidate_tol is None or candidate_tol > original_tol:
                return SafetyCheckResult(False, f"原电阻精度 ±{original_tol:g}%，候选精度未知或更宽。",
                                         code="TOLERANCE_DOWNGRADE_BLOCKED")
        if role in ("feedback_divider", "current_sense", "precision_ref"):
            tol = parse_tolerance_pct(str(candidate_props.get("Tolerance") or ""))
            if tol is None or tol > 1.0 + 1e-6:
                return SafetyCheckResult(
                    False,
                    f"精密角色 ({role}) 要求电阻精度 <= 1%，候选精度为 {candidate_props.get('Tolerance') or '未知'}",
                )
        return SafetyCheckResult(True, "通过阻值与精度核验")

    return SafetyCheckResult(True, "通过基础封装与库类别核验")


def solve_feedback_divider(
    *,
    v_target: float,
    v_ref_new: float,
    r_bot_min: float = 3_300.0,
    r_bot_max: float = 100_000.0,
    preferred_r_bot: float = 10_000.0,
    max_error_pct: float = 1.0,
) -> DividerSolution:
    """求解满足 `V_out = V_ref_new * (1 + R_top / R_bot)` 的最优嘉立创基础库分压电阻对."""
    if v_ref_new <= 0 or v_target <= v_ref_new:
        raise ValueError(f"目标输出电压 ({v_target}V) 必须大于芯片反馈基准电压 ({v_ref_new}V)")

    # 生成 1k ~ 1M 区间的标准候选阻值表
    standard_values: list[tuple[float, bool]] = []
    for decade in (1e3, 1e4, 1e5):
        for mantissa in COMMON_BASIC_R_MANTISSAS:
            ohms = round(mantissa * decade, 2)
            is_pref = mantissa in PREFERRED_E12_MANTISSAS
            standard_values.append((ohms, is_pref))

    best: tuple[float, DividerSolution] | None = None
    for r_bot, bot_pref in standard_values:
        if r_bot < r_bot_min or r_bot > r_bot_max:
            continue
        for r_top, top_pref in standard_values:
            v_actual = v_ref_new * (1.0 + r_top / r_bot)
            err_pct = abs(v_actual - v_target) / v_target * 100.0
            if err_pct >= max_error_pct:
                continue
            # 综合评分：误差绝对主导，其次偏好常用 E12 基础库阻值，且使下分压电阻接近推荐静态电流阻抗量级
            pref_penalty = (0.0 if top_pref else 0.06) + (0.0 if bot_pref else 0.06)
            impedance_penalty = abs(math.log10(r_bot / preferred_r_bot)) * 0.05
            score = err_pct + pref_penalty + impedance_penalty
            sol = DividerSolution(
                r_top_ohms=r_top,
                r_bot_ohms=r_bot,
                r_top_label=format_resistance_label(r_top),
                r_bot_label=format_resistance_label(r_bot),
                v_target=round(v_target, 4),
                v_ref=round(v_ref_new, 4),
                v_actual=round(v_actual, 4),
                error_pct=round(err_pct, 4),
            )
            if best is None or score < best[0]:
                best = (score, sol)

    if best is None:
        raise ValueError(
            f"在误差 <= {max_error_pct}% 约束下未找到匹配 V_target={v_target}V, V_ref={v_ref_new}V 的标准电阻组合"
        )
    return best[1]


def estimate_smt_fee_savings(replaced_items: list[dict[str, Any]], *, before_bom=None, after_bom=None) -> dict[str, Any]:
    """Estimate the net change in unique Extended Part feeder charges."""
    def extended(bom):
        return {sku for sku, cls in bom if sku and cls == "Extended Part"}

    if before_bom is None or after_bom is None:
        before_bom = [(item.get("old_supplier_part") or item.get("designator"), item.get("old_part_class"))
                      for item in replaced_items]
        after_bom = [(item.get("new_supplier_part") or item.get("target_lcsc_id") or item.get("designator"),
                      item.get("new_part_class")) for item in replaced_items]
    before, after = extended(before_bom), extended(after_bom)
    eliminated, introduced = before - after, after - before
    net = len(eliminated) - len(introduced)
    return {
        "replaced_component_instances": sum(item.get("old_part_class") == "Extended Part"
                                            and item.get("new_part_class") == "Basic Part"
                                            for item in replaced_items),
        "eliminated_extended_sku_types": len(eliminated),
        "introduced_extended_sku_types": len(introduced),
        "net_eliminated_extended_sku_types": net,
        "estimated_saved_feeder_fee_cny": round(net * JLC_EXTENDED_FEEDER_FEE_CNY, 2),
        "eliminated_skus": sorted(eliminated),
        "introduced_skus": sorted(introduced),
    }


def feeder_sku_summary(savings: dict[str, Any]) -> str:
    removed = savings.get("eliminated_extended_sku_types", 0)
    added = savings.get("introduced_extended_sku_types", 0)
    net = savings.get("net_eliminated_extended_sku_types", removed - added)
    return f"扩展 SKU 消除 {removed} / 新增 {added} / 净减少 {net}"
