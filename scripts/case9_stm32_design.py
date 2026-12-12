"""Case 9 circuit data. Nets are indexed by physical symbol pin, not display order."""

from __future__ import annotations


NAME = "case9_4layer_stm32_dual_bus_node"
POWER = "01_Power"
MCU = "02_MCU_USB"
BUS = "03_Bus_Analog"
PAGES = (POWER, MCU, BUS)
BOARD_SIZE_MM = (70, 50)
BOARD_SIZE_MIL = (2755.9, 1968.5)

NC = "__NC__"
GROUND = "GND"
VIN = "VIN_12V"
PRIMARY = "SYS_3V3"
ANALOG = "VDDA"
AUX = "AUX_1V8"
USB = "USB_3V3"
FB = "DCDC_FB"
SW = "DCDC_SW"
BOOT = "BOOT0"
RESET = "NRST"

# Use exact board rail namespaces; external VBUS only powers the USB service island.
RAIL_LIMITS = {
    "VIN_RAW": 12.6,
    "VIN_FUSED": 12.6,
    VIN: 12.6,
    "EN_3V3": 3.5,
    FB: 0.83,
    PRIMARY: 3.5,
    ANALOG: 3.5,
    AUX: 1.85,
    "USB_VBUS": 5.25,
    USB: 3.45,
    "ADC_IN": 5.0,
}

SKU_100NF = "C466768"
SKU_1UF = "C3015156"
# The same SKUs are placed as ordinary nominal bypass capacitors on all three pages.
COSTDOWN_SKUS = (SKU_100NF, SKU_1UF)
REVIEW_SKU = "C91701"  # 22 pF feedforward across the top feedback arm.

# Pin naming aliases document HRO's internally merged USB-C pads and the shell.
# Native library must independently confirm the actual aliases for the selected part.
USB_PIN_NETS = {
    "A1": GROUND, "A4": "USB_VBUS", "A5": "USB_CC1", "A6": "USB_DP",
    "A7": "USB_DM", "A8": NC, "A9": "USB_VBUS", "A12": GROUND,
    "B1": GROUND, "B4": "USB_VBUS", "B5": "USB_CC2", "B6": "USB_DP",
    "B7": "USB_DM", "B8": NC, "B9": "USB_VBUS", "B12": GROUND,
    "A1B12": GROUND, "B12A1": GROUND, "A12B1": GROUND, "B1A12": GROUND,
    "A4B9": "USB_VBUS", "B9A4": "USB_VBUS", "A9B4": "USB_VBUS", "B4A9": "USB_VBUS",
    "S1": GROUND, "S2": GROUND, "S3": GROUND, "S4": GROUND, "SH": GROUND,
    "1": GROUND, "2": GROUND, "3": GROUND, "4": GROUND,  # native EH shell tabs
}

MCU_PIN_NETS = dict.fromkeys(map(str, range(1, 49)), NC)
MCU_PIN_NETS.update({
    "1": PRIMARY,    # VBAT, no separate backup supply
    "5": "OSC_IN", "6": "OSC_OUT", "7": RESET,
    "8": GROUND, "9": ANALOG, "10": "ADC_PA0",
    "12": "RS485_TX", "13": "RS485_RX",
    "19": "RS485_DE", "20": "BOOT1_PB2",
    "23": GROUND, "24": PRIMARY,
    "30": "USART1_TX", "31": "USART1_RX", "32": "CAN_RX", "33": "CAN_TX",
    "34": "SWDIO", "35": GROUND, "36": PRIMARY, "37": "SWCLK",
    "44": BOOT, "47": GROUND, "48": PRIMARY,
})


def pins(*nets):
    """Convert sequential physical pin IDs to the shared mapping."""
    return {str(number): net for number, net in enumerate(nets, start=1)}


# Page, unique reference, official LCSC code, suggested schematic raw anchor,
# suggested PCB mil anchor/rotation, and physical pin identity.
PARTS = (
    (POWER, "J1", "C124375", (130, 940), (110, 1640, 90), pins("VIN_RAW", GROUND)),
    (POWER, "F1", "C2760268", (300, 940), (275, 1770, 0), pins("VIN_RAW", "VIN_FUSED")),
    (POWER, "D1", "C8598", (460, 940), (470, 1770, 0), pins(VIN, "VIN_FUSED")),
    (POWER, "U1", "C49375221", (700, 690), (740, 1470, 0), pins("SW_BST", GROUND, FB, "EN_3V3", VIN, SW)),
    (POWER, "L1", "C207840", (960, 690), (740, 1160, 0), pins(SW, PRIMARY)),
    (POWER, "R1", "C25967", (1120, 710), (930, 1490, 90), pins(PRIMARY, FB)),
    (POWER, "R2", "C25804", (1280, 710), (1030, 1520, 0), pins(FB, GROUND)),
    (POWER, "R3", "C22967", (150, 710), (465, 1340, 0), pins(VIN, "EN_3V3")),
    (POWER, "R4", "C25804", (310, 710), (540, 1280, 0), pins("EN_3V3", GROUND)),
    (POWER, "C1", SKU_100NF, (150, 490), (620, 1520, 90), pins(VIN, GROUND)),
    (POWER, "C2", "C13585", (330, 490), (360, 1540, 90), pins(VIN, GROUND)),
    (POWER, "C4", "C14663", (510, 690), (675, 1360, 180), pins("SW_BST", SW)),
    (POWER, "C6", "C13585", (510, 490), (450, 1540, 90), pins(VIN, GROUND)),
    (POWER, "C7", "C13585", (690, 490), (540, 1540, 90), pins(VIN, GROUND)),
    (POWER, "C8", "C13585", (870, 490), (280, 1340, 90), pins(VIN, GROUND)),
    (POWER, "C9", "C87996", (1050, 490), (1020, 1150, 90), pins(PRIMARY, GROUND)),
    (POWER, "C10", "C11376", (1230, 490), (1050, 980, 0), pins(PRIMARY, GROUND)),
    (POWER, "C13", REVIEW_SKU, (1440, 710), (1010, 1370, 90), pins(PRIMARY, FB)),
    (POWER, "U2", "C176944", (375, 245), (550, 870, 0), pins(PRIMARY, GROUND, PRIMARY, NC, AUX)),
    (POWER, "C11", "C50254", (160, 245), (425, 870, 90), pins(PRIMARY, GROUND)),
    (POWER, "C12", "C50254", (580, 245), (680, 870, 90), pins(AUX, GROUND)),
    (POWER, "L2", "C14709", (820, 275), (870, 885, 0), pins(PRIMARY, ANALOG)),
    (POWER, "C14", "C50254", (1020, 245), (975, 815, 90), pins(ANALOG, GROUND)),
    (POWER, "C16", SKU_1UF, (1220, 245), (570, 1005, 90), pins(PRIMARY, GROUND)),

    (MCU, "U3", "C8734", (395, 760), (1450, 990, 0), MCU_PIN_NETS),
    (MCU, "Y1", "C2875274", (940, 930), (1160, 850, 0), pins("OSC_IN", GROUND, "OSC_OUT", GROUND)),
    (MCU, "C17", "C1647", (1120, 925), (1050, 810, 90), pins("OSC_IN", GROUND)),
    (MCU, "C18", "C1647", (1280, 925), (1200, 725, 90), pins("OSC_OUT", GROUND)),
    (MCU, "C19", "C14663", (940, 710), (1170, 1100, 90), pins(RESET, GROUND)),
    (MCU, "R7", "C25804", (1110, 710), (1100, 1100, 90), pins(PRIMARY, RESET)),
    (MCU, "R8", "C25804", (1270, 710), (1410, 1270, 0), pins(BOOT, GROUND)),
    (MCU, "R9", "C25804", (1430, 710), (1440, 725, 0), pins("BOOT1_PB2", GROUND)),
    (MCU, "J3", "C124378", (940, 570), (1320, 160, 0), pins(PRIMARY, "SWDIO", "SWCLK", GROUND)),
    (MCU, "J4", "C124376", (1200, 570), (1130, 1810, 0), pins(PRIMARY, BOOT, GROUND)),
    (MCU, "J8", "C124375", (1440, 570), (1500, 1810, 0), pins(RESET, GROUND)),
    (MCU, "C20", SKU_100NF, (160, 475), (1350, 725, 90), pins(PRIMARY, GROUND)),
    (MCU, "C21", SKU_100NF, (330, 475), (1720, 950, 0), pins(PRIMARY, GROUND)),
    (MCU, "C22", SKU_100NF, (500, 475), (1610, 1260, 90), pins(PRIMARY, GROUND)),
    (MCU, "C23", SKU_1UF, (670, 475), (1540, 1260, 90), pins(PRIMARY, GROUND)),
    (MCU, "U4", "C84681", (700, 255), (2030, 1330, 180), pins(
        GROUND, "CH340_TX", "CH340_RX", USB, "USB_DP", "USB_DM",
        NC, NC, NC, NC, NC, NC, NC, NC, GROUND, USB,
    )),
    (MCU, "U5", "C579376", (970, 245), (1520, 1540, 0), pins(
        USB, "CH340_RX", "CH340_TX", GROUND, GROUND, "USART1_RX", "USART1_TX", PRIMARY,
    )),
    (MCU, "U6", "C51118", (1210, 245), (2270, 1750, 0), pins("USB_VBUS", GROUND, "USB_VBUS", NC, USB)),
    (MCU, "J2", "C165948", (170, 218), (1980, 1810, 180), USB_PIN_NETS),
    (MCU, "D2", "C7519", (455, 245), (1980, 1570, 180), pins("USB_DP", GROUND, "USB_DM", "USB_DM", "USB_VBUS", "USB_DP")),
    (MCU, "R5", "C23186", (140, 107), (2240, 1860, 0), pins("USB_CC1", GROUND)),
    (MCU, "R6", "C23186", (320, 107), (1775, 1640, 0), pins("USB_CC2", GROUND)),
    (MCU, "C24", "C14663", (530, 125), (1390, 1450, 90), pins(USB, GROUND)),
    (MCU, "C25", "C14663", (710, 125), (1650, 1450, 90), pins(PRIMARY, GROUND)),
    (MCU, "C26", "C50254", (900, 125), (2380, 1850, 90), pins("USB_VBUS", GROUND)),
    (MCU, "C27", "C50254", (1110, 125), (2280, 1560, 90), pins(USB, GROUND)),
    (MCU, "C28", "C14663", (1300, 125), (2165, 1130, 0), pins(USB, GROUND)),

    (BUS, "U7", "C2671345", (445, 880), (2360, 1240, 270), pins(
        "RS485_RX", "RS485_DE", "RS485_DE", "RS485_TX", GROUND, "RS485_A", "RS485_B", PRIMARY,
    )),
    (BUS, "J5", "C124376", (1150, 900), (2650, 1290, 90), pins("RS485_A", "RS485_B", GROUND)),
    (BUS, "R11", "C17437", (875, 900), (2565, 1240, 90), pins("RS485_A", "RS485_B")),
    (BUS, "R12", "C23138", (690, 775), (2570, 1090, 90), pins(PRIMARY, "RS485_A")),
    (BUS, "R13", "C23138", (870, 775), (2570, 1390, 90), pins("RS485_B", GROUND)),
    (BUS, "R17", "C25804", (145, 775), (2070, 1100, 90), pins("RS485_DE", GROUND)),
    (BUS, "C29", SKU_100NF, (330, 775), (2260, 1400, 90), pins(PRIMARY, GROUND)),
    (BUS, "U8", "C73651", (445, 545), (2250, 930, 270), pins(
        "CAN_TX", GROUND, PRIMARY, "CAN_RX", NC, "CANL", "CANH", NC,
    )),
    (BUS, "J6", "C124376", (1150, 550), (2650, 980, 90), pins("CANL", "CANH", GROUND)),
    (BUS, "R14", "C17437", (865, 515), (2520, 930, 90), pins("CANL", "CANH")),
    (BUS, "C30", SKU_1UF, (620, 460), (2070, 930, 90), pins(PRIMARY, GROUND)),
    (BUS, "J7", "C124376", (210, 195), (2650, 540, 90), pins("ADC_IN", GROUND, AUX)),
    (BUS, "U9", "C398363", (770, 240), (2300, 610, 0), pins("ADC_BUF", GROUND, "ADC_DIV", "ADC_BUF", ANALOG)),
    (BUS, "R15", "C2073738", (330, 195), (2530, 525, 0), pins("ADC_IN", "ADC_DIV")),
    (BUS, "R16", "C25804", (505, 195), (2440, 475, 90), pins("ADC_DIV", GROUND)),
    (BUS, "R19", "C21190", (1000, 195), (2100, 600, 0), pins("ADC_BUF", "ADC_PA0")),
    (BUS, "C3", "C22399613", (500, 305), (2375, 465, 90), pins("ADC_DIV", GROUND)),
    (BUS, "C31", "C14663", (760, 340), (2215, 700, 0), pins(ANALOG, GROUND)),
    (BUS, "C32", "C106218", (1210, 195), (2010, 570, 90), pins("ADC_PA0", GROUND)),
)

# Direction is that of the page producing or consuming the signal. The matching
# port is added to a native wire stub instead of assigning a synthetic global label.
PORTS = {
    "C10.1": "OUT", "C12.1": "OUT", "L2.2": "OUT",
    "U3.9": "IN", "U3.10": "IN", "U3.12": "OUT", "U3.13": "IN", "U3.19": "OUT",
    "U3.24": "IN", "U3.32": "IN", "U3.33": "OUT",
    "U7.1": "OUT", "U7.3": "IN", "U7.4": "IN", "U7.8": "IN",
    "U8.1": "IN", "U8.4": "OUT",
    "J7.3": "IN", "U9.5": "IN", "C32.1": "OUT",
}

PAGE_PORTS = {
    page: {
        pin_nets[pin]: PORTS[f"{ref}.{pin}"]
        for part_page, ref, _, _, _, pin_nets in PARTS
        if part_page == page
        for pin in pin_nets
        if f"{ref}.{pin}" in PORTS
    }
    for page in PAGES
}

# x, top-y, width, height; headers and description lines are deliberately separate text primitives.
# A3 landscape leaves room below the modules for the native title area.
BLOCKS = {
    POWER: (
        ((40, 1080, 1540, 230), "01  12 V 受控输入与保护 / INPUT & PROTECTION", (
            "J1: 11.4–12.6 V regulated DC; F1 500 mA / 30 V PTC and D1 reverse-polarity diode.",
            "保护后 VIN 上界 12.6 V；未验收现场浪涌，禁止无验证带电插拔。",
        )),
        ((40, 835, 1540, 450), "02  12 V → 3.3 V 同步 Buck / SYNCHRONOUS BUCK", (
            "EN = VIN × 10k / (27k + 10k); Vout = Vref × (1 + R1/R2).",
            "原 3.328 V；MT2492 配 68k / 15k 为 3.320 V。核对 Cff、偏压、ESR 和环路。",
        )),
        ((40, 370, 1540, 195), "03  1.8 V 辅助 LDO 与 VDDA 滤波 / AUX & ANALOG RAILS", (
            "SYS_3V3 → 02/03; VDDA → 02/03; AUX_1V8 → 03.",
            "VDDA 就近去耦；VSSA 使用完整地平面。AUX_1V8 仅供外部受控轻载。",
        )),
    ),
    MCU: (
        ((40, 1065, 755, 655), "01  STM32F103 与逐脚去耦 / MCU CORE", (
            "VDD_1/2/3 each get a local 100 nF; VBAT shares SYS_3V3.",
            "CAN PA11/PA12；USART2 接 03 的 RS485；ADC PA0 来自 03。",
        )),
        ((815, 1065, 765, 230), "02  8 MHz 外部晶振 / HSE", (
            "CL = (C17 × C18)/(C17 + C18) + Cstray = 9 pF + 3 pF (estimate).",
            "18 pF C0G 对称摆放；实测起振裕量与晶体驱动电平。",
        )),
        ((815, 820, 765, 410), "03  复位、启动与 SWD / RESET, BOOT AND SWD", (
            "BOOT0 高、BOOT1 低；短接 RESET 后释放，以 USART1 ROM loader 下载。",
            "恢复 BOOT0 低并复位运行；J3 调试口 3.3 V 电平。",
        )),
        ((40, 395, 1540, 320), "04  USB Type-C 串口下载 / USB-UART SERVICE", (
            "CC1/CC2 each use 5.1 kΩ Rd; VBUS only powers USB-side LDO/CH340C.",
            "串口经 ADuM1201 双向隔离以防 UART 反灌；共地，不主张系统耐压隔离。",
        )),
    ),
    BUS: (
        ((40, 1065, 1540, 350), "01  RS485 双线接口 / RS485 TRANSCEIVER", (
            "THVD1410, 120 Ω populated; use this board at a terminated endpoint.",
            "只在整条总线的一处启用偏置；DE/RE 默认拉低。数据来自 02 USART2。",
        )),
        ((40, 700, 1540, 280), "02  CAN 双线接口 / CAN TRANSCEIVER", (
            "TCAN332, 3.3 V, 120 Ω populated; termination only at bus endpoints.",
            "CANH/CANL 采用对称路径；02 页负责 CAN 控制，USB 由独立芯片实现。",
        )),
        ((40, 405, 1540, 330), "03  模拟量缓冲与采集 / ANALOG ACQUISITION", (
            "0–5.0 V input, 2:1 divider gives ADC 0–2.50 V nominal; no unpowered drive.",
            "输出 1 kΩ/4.7 nF 约 33.9 kHz；需实测建立时间并配置 ADC 采样周期。",
        )),
    ),
}

MODULES = {
    page: tuple((*frame, title, lines) for frame, title, lines in blocks)
    for page, blocks in BLOCKS.items()
}

DATASHEETS = {
    "input_ptc": "https://www.lcsc.com/product-detail/C2760268.html",
    "input_diode": "https://datasheet.lcsc.com/lcsc/1809140216_Jiangsu-Changjing-Electronics-Technology-Co---Ltd--B5819W-SL_C8598.pdf",
    "buck_original": "https://atta.szlcsc.com/upload/public/pdf/source/20250730/39BD8BA42063BB80832CC0F20F2E9C59.pdf",
    "buck_target": "https://datasheet.lcsc.com/lcsc/221210133_XI-AN-Aerosemi-Tech-MT2492_C89358.pdf",
    "buck_target_cff": "https://pdf.voron.ua/files/pdf/AEROSEMI/MT2492.pdf#page=1",
    "mcu": "https://www.st.com/resource/en/datasheet/stm32f103c8.pdf",
    "mcu_hse": "https://www.st.com/resource/en/application_note/an2867-oscillator-design-guide-for-stm8afals-stm32-mcus-and-mpus-stmicroelectronics.pdf",
    "mcu_boot": "https://www.st.com/resource/en/application_note/an2606-introduction-to-system-memory-boot-mode-stmicroelectronics.pdf",
    "crystal": "https://datasheet.lcsc.com/datasheet/pdf/f3aa3ea00a86a0e70b03fbf59e16f9bf.pdf?productCode=C2875274",
    "ldo": "https://www.diodes.com/datasheet/download/AP2112.pdf",
    "type_c": "https://wmsc.lcsc.com/wmsc/upload/file/pdf/v2/lcsc/2410010003_Korean-Hroparts-Elec-TYPE-C-31-M-12_C165948.pdf",
    "uart": "https://datasheet.lcsc.com/lcsc/2304140030_WCH-Jiangsu-Qin-Heng-CH340C_C84681.pdf",
    "uart_barrier": "https://www.analog.com/media/en/technical-documentation/data-sheets/ADuM1200_1201.pdf",
    "rs485": "https://www.ti.com/lit/ds/symlink/thvd1410.pdf",
    "can": "https://www.ti.com/lit/ds/symlink/tcan332.pdf",
    "opamp": "https://www.ti.com/lit/ds/symlink/tlv9001.pdf",
}

# Endpoint identities are part of the acceptance data independent of route implementation.
DIFFERENTIAL_PAIRS = {
    "USB": (("USB_DP", "U4.5", "J2.A6"), ("USB_DM", "U4.6", "J2.A7")),
    "CAN": (("CANH", "U8.7", "J6.2"), ("CANL", "U8.6", "J6.1")),
    "RS485": (("RS485_A", "U7.6", "J5.1"), ("RS485_B", "U7.7", "J5.2")),
}
