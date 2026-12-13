"""Extract conservative, auditable regulator facts from library data and datasheets."""

from __future__ import annotations

from dataclasses import dataclass, field
import io
from pathlib import Path
import ipaddress
import re
from typing import Any
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import zlib

MAX_DOCUMENT_BYTES = 16 * 1024 * 1024
MAX_EXCERPT_CHARS = 3200
_NUMBER = r"[-+]?(?:\d+(?:\.\d+)?|\.\d+)"
_VREF = re.compile(r"\b(?:feedback(?: reference)? voltage|reference voltage|v[_ ]?(?:ref|fb))\b", re.I)
_VIN = re.compile(r"\b(?:supply (?:input )?voltage|input (?:supply )?voltage|v[_ ]?in)\b", re.I)
_VOLTAGE = re.compile(rf"({_NUMBER})\s*V\b", re.I)
_RANGE = re.compile(rf"({_NUMBER})\s*V?\s*(?:to|[~–—～])\s*({_NUMBER})\s*V\b", re.I)
_RANGE_HYPHEN = re.compile(rf"({_NUMBER})\s*V?\s*-\s*({_NUMBER})\s*V\b", re.I)
_ABS = re.compile(r"\babs(?:olute)?\.?\s+max(?:imum)?(?: ratings)?\b|绝对最大", re.I)
_OPERATING = re.compile(r"recommended operating|operating conditions|推荐工作", re.I)
_OTHER_SECTION = re.compile(r"^(?:electrical characteristics|pin (?:descriptions?|configuration)|typical application)", re.I)
_PACKAGE = re.compile(r"\b(?:SOT|TSOT|SOIC|ESOP|SOP|SSOP|TSSOP|DFN|QFN|WSON|MSOP|TO)[- ]?\d+(?:[- ]\d+)?\b", re.I)
_PIN_ROW = re.compile(r"^(?:pin\s*)?(\d{1,3})\s*(?:[|:.,)]\s*|\s+)([A-Z][A-Z0-9_+#/-]{0,15})(?=\W|$)", re.I)
_LIMIT_LABEL = re.compile(
    r"^\s*(?:pin\s+)?(?:(\d{1,3})\s*[|:.,)]?\s+)?"
    r"(supply (?:input )?voltage|input (?:supply )?voltage|v[_ ]?in|in|"
    r"enable(?: input)?|v[_ ]?en|en|feedback(?: voltage)?|v[_ ]?fb|fb|"
    r"bst|boot|bs|sw|lx|vcc|vdd|pg|comp|ss)(?=\W|$)",
    re.I,
)
_SECTION_NOTE = re.compile(r"\b(?:note|注)\s*\d+\b", re.I)
_PIN_ALIASES = {
    "IN": "VIN", "INPUT": "VIN", "SUPPLYINPUTVOLTAGE": "VIN", "SUPPLYVOLTAGE": "VIN",
    "INPUTVOLTAGE": "VIN", "INPUTSUPPLYVOLTAGE": "VIN",
    "ENABLE": "EN", "ENABLEINPUT": "EN", "VEN": "EN",
    "FEEDBACK": "FB", "FEEDBACKVOLTAGE": "FB", "VFB": "FB",
    "BS": "BST", "BOOT": "BST", "LX": "SW",
}


def normalize_pin(name: str) -> str:
    key = re.sub(r"[^A-Z0-9+#/-]", "", name.strip().upper())
    return _PIN_ALIASES.get(key, key)


@dataclass
class DatasheetFacts:
    vref_v: float | None = None
    vin_min_v: float | None = None
    vin_max_v: float | None = None
    pin_abs_max: dict[str, float] = field(default_factory=dict)
    pin_names: dict[str, str] = field(default_factory=dict)
    package: str = ""
    summary_excerpt: str = ""
    source: str = ""
    warnings: list[str] = field(default_factory=list)


def _bounded_read(stream: Any) -> bytes:
    body = stream.read(MAX_DOCUMENT_BYTES + 1)
    if len(body) > MAX_DOCUMENT_BYTES:
        raise ValueError("手册超过 16 MiB")
    return body


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _fetch_pdf(url: str) -> bytes:
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if parsed.scheme not in {"http", "https"} or not host or parsed.username or parsed.password:
        raise ValueError("需要公开 HTTP(S) PDF 直链")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if "." not in host or host.endswith((".local", ".localhost", ".internal")):
            raise ValueError("需要公开 HTTP(S) PDF 直链") from None
    else:
        if not address.is_global:
            raise ValueError("需要公开 HTTP(S) PDF 直链")
    request = Request(url, headers={"Accept": "application/pdf"})
    with build_opener(_NoRedirect()).open(request, timeout=8) as response:
        if response.status != 200:
            raise ValueError(f"HTTP {response.status}")
        body = _bounded_read(response)
    if not body.startswith(b"%PDF-"):
        raise ValueError("响应不是 PDF")
    return body


_PDF_STREAM = re.compile(rb"(?m)^\s*\d+\s+\d+\s+obj\s*(<<(?:(?!endobj).)*?>>)\s*stream\r?\n", re.S)
_PDF_TEXT = re.compile(rb"\bBT\b(.*?)\bET\b", re.S)
_PDF_TOKENS = re.compile(
    rb"\((?:\\[\s\S]|[^\\()])*\)|(?<!<)<[0-9a-fA-F\s]+>(?!>)|"
    rb"\[|\]|Tj|TJ|T\*|Td|TD|Tm|['\"]|[-+]?\d+(?:\.\d*)?"
)
_PDF_ESCAPES = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}


def _pdf_string(token: bytes) -> str:
    data = token[1:-1]
    if token.startswith(b"<"):
        data = re.sub(rb"\s+", b"", data)
        data = bytes.fromhex((data + b"0" * (len(data) % 2)).decode("ascii"))
    else:
        def unescape(match: re.Match[bytes]) -> bytes:
            value = match[1]
            if value[:1] in b"01234567":
                return bytes([int(value, 8) & 255])
            return _PDF_ESCAPES.get(value, b"" if value in (b"\n", b"\r", b"\r\n") else value)

        data = re.sub(rb"\\([0-7]{1,3}|\r\n|[\s\S])", unescape, data)
    if data.startswith((b"\xfe\xff", b"\xff\xfe")):
        return data.decode("utf-16", errors="replace")
    return data.decode("cp1252", errors="replace")


def extract_flate_pdf_text(data: bytes) -> str:
    """Read standard literal text operators in unfiltered or Flate page streams."""
    blocks: list[str] = []
    remaining = MAX_DOCUMENT_BYTES
    for match in _PDF_STREAM.finditer(data):
        dictionary = match[1]
        size = re.search(rb"/Length\s+(\d+)\b(?!\s+\d+\s+R)", dictionary)
        if size is None:
            continue
        raw = data[match.end():match.end() + int(size[1])]
        if re.search(rb"/Filter\s*(?:/FlateDecode\b|\[\s*/FlateDecode\s*\])", dictionary):
            try:
                flate = zlib.decompressobj()
                raw = flate.decompress(raw, remaining + 1)
                if not flate.eof:
                    continue
            except zlib.error:
                continue
        elif b"/Filter" in dictionary:
            continue
        remaining -= len(raw)
        if remaining < 0:
            break
        for text in _PDF_TEXT.findall(raw):
            parts: list[str] = []
            line: list[str] = []
            for token in _PDF_TOKENS.findall(text):
                if token.startswith((b"(", b"<")):
                    line.append(_pdf_string(token))
                elif token in (b"Tj", b"TJ", b"'", b'"', b"Td", b"TD", b"Tm", b"T*") and line:
                    parts.append("".join(line))
                    line.clear()
                elif line and re.fullmatch(rb"-\d+(?:\.\d*)?", token) and float(token) < -150:
                    line.append(" ")
            blocks.extend(parts)
    return "\n".join(blocks)


def _pdf_text(data: bytes) -> str:
    try:
        from pypdf import PdfReader

        text = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages)
        if text.strip():
            return text
    except Exception:
        # Optional parser can reject damaged/encrypted PDFs or require a missing codec.
        pass
    return extract_flate_pdf_text(data)


def _voltage(raw: Any) -> float | None:
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw) if 0 < raw < 1000 else None
    if match := _VOLTAGE.search(str(raw)):
        return float(match[1])
    return None


def _voltage_range(line: str) -> tuple[float | None, float | None]:
    match = _RANGE.search(line) or _RANGE_HYPHEN.search(line)
    if match:
        return float(match[1]), float(match[2])
    # Tables may put one unit at the end of a min/max row.
    match = re.search(rf"({_NUMBER})(?:\s+|\s*\|\s*)({_NUMBER})\s*(?:\|\s*)?V\s*$", line, re.I)
    if match:
        return float(match[1]), float(match[2])
    return None, None


def _limit_row(line: str) -> tuple[list[str], float] | None:
    clean = re.sub(r"\([^)]*\)", "", _SECTION_NOTE.sub("", line)).strip(" |#")
    if re.search(r"\b(?:V[_ ]?IN|V[_ ]?CC|V[_ ]?DD|SW|LX|BS)\s*[+-]\s*\d", clean, re.I):
        return None  # Relative limits need a reference rail rather than a scalar.
    match = _LIMIT_LABEL.match(clean)
    if not match:
        number_only = re.fullmatch(rf"(?:pin\s*)?(\d{{1,3}})\s*[:=|]\s*({_NUMBER})\s*V", clean, re.I)
        if number_only:
            return [number_only[1]], float(number_only[2])
        return None
    tail = clean[match.end():]
    _, high = _voltage_range(tail)
    values = _VOLTAGE.findall(tail)
    if high is None:
        high = max(map(float, values)) if values else None
    if high is None:
        return None
    keys = [normalize_pin(match[2])]
    if match[1]:
        keys.append(match[1])
    return keys, high


def _extract_text(text: str, facts: DatasheetFacts) -> None:
    section = ""
    excerpt: list[str] = []
    for raw in text.replace("−", "-").splitlines():
        line = " ".join(raw.strip().split())
        heading = line.strip("# |")
        if not heading:
            continue
        if _ABS.search(heading) and not _VOLTAGE.search(heading):
            section = "absolute"
            excerpt.append(heading)
            continue
        if _OPERATING.search(heading) and not _VOLTAGE.search(heading):
            section = "operating"
            excerpt.append(heading)
            continue
        if _OTHER_SECTION.search(heading):
            section = ""
        if section == "absolute" or _ABS.search(heading):
            # Inline labels may put "abs max" directly after the pin name.
            limit = _limit_row(heading)
            if limit:
                keys, value = limit
                for key in keys:
                    facts.pin_abs_max[key] = min(value, facts.pin_abs_max.get(key, value))
                excerpt.append(heading)
                continue
        if (not facts.package or re.match(r"package\b", heading, re.I)) and (package := _PACKAGE.search(heading)):
            facts.package = package[0]
            excerpt.append(heading)
        if section != "absolute":
            if pin := _PIN_ROW.match(heading):
                facts.pin_names[pin[1]] = normalize_pin(pin[2])
            if _VIN.search(heading) and (section == "operating" or re.search(r"range|operat", heading, re.I)):
                low, high = _voltage_range(heading)
                if low is not None and high is not None and 0 <= low <= high:
                    facts.vin_min_v = low
                    facts.vin_max_v = high
                    excerpt.append(heading)
            refs = list(_VREF.finditer(heading))
            for index, ref in enumerate(refs):
                if re.search(r"threshold|current|accuracy", heading, re.I):
                    continue
                tail = heading[ref.end():refs[index+1].start() if index+1 < len(refs) else None]
                values = re.search(rf"({_NUMBER})[\s|]+({_NUMBER})[\s|]+({_NUMBER})[\s|]*V\b", tail, re.I)
                voltage = float(values[2]) if values else _voltage(tail)
                if voltage is not None and 0.05 <= voltage <= 10:
                    if facts.vref_v is not None and abs(facts.vref_v - voltage) > 1e-6:
                        raise ValueError(f"VREF_CONFLICT: {facts.vref_v} vs {voltage}")
                    facts.vref_v = voltage
                    excerpt.append(heading)
    facts.summary_excerpt = "\n".join(dict.fromkeys(excerpt))[:MAX_EXCERPT_CHARS]


def extract_datasheet(
    path: str | Path | None = None,
    properties: dict[str, Any] | None = None,
    *,
    fetch_pdf: bool = False,
) -> DatasheetFacts:
    """Merge library metadata with the supplied local manual or optional public PDF."""
    props = properties or {}
    fields = {k.strip().lower().replace("_", " "): v for k, v in props.items()}
    facts = DatasheetFacts(
        source="立创系统库属性" if props else "",
        package=str(fields.get("supplier footprint") or fields.get("package") or ""),
    )
    for field_name in ("reference voltage", "feedback voltage", "vref", "vref v", "vfb"):
        if (value := _voltage(fields.get(field_name))) is not None:
            if facts.vref_v is not None and abs(facts.vref_v - value) > 1e-6:
                raise ValueError("VREF_CONFLICT")
            facts.vref_v = value
    for field_name in ("voltage - supply", "input voltage range", "operating input voltage"):
        low, high = _voltage_range(str(fields.get(field_name) or ""))
        if low is not None and high is not None and 0 <= low <= high:
            facts.vin_min_v, facts.vin_max_v = low, high
            break
    for property_name, target in (("vin min v", "vin_min_v"), ("vin max v", "vin_max_v")):
        if (value := _voltage(fields.get(property_name))) is not None:
            setattr(facts, target, value)
    if isinstance(fields.get("pin abs max"), dict):
        for name, raw_value in fields["pin abs max"].items():
            if (value := _voltage(raw_value)) is not None:
                facts.pin_abs_max[normalize_pin(str(name))] = value
    if isinstance(fields.get("pinout"), dict):
        facts.pin_names = {
            str(n): normalize_pin(str(name)) for n, name in fields["pinout"].items() if str(n).isdigit()
        }
    library_summary = "\n".join(
        f"{key}: {value}" for key, value in props.items()
        if key.strip().lower().replace("_", " ") in {
            "voltage - supply", "input voltage range", "operating input voltage",
            "output voltage", "reference voltage", "feedback voltage", "vref", "vref v", "vfb",
            "vin min v", "vin max v", "pin abs max", "supplier footprint", "package", "pinout",
        }
    )
    text = ""
    if path is not None:
        file = Path(path)
        with file.open("rb") as stream:
            data = _bounded_read(stream)
        text = _pdf_text(data) if data.startswith(b"%PDF-") or file.suffix.lower() == ".pdf" else data.decode("utf-8-sig")
        facts.source = file.name
    elif fetch_pdf and fields.get("datasheet"):
        try:
            text = _pdf_text(_fetch_pdf(str(fields["datasheet"])))
            facts.source = "立创 Datasheet PDF"
        except (OSError, ValueError) as exc:
            status = f"HTTP {exc.code}" if hasattr(exc, "code") else str(exc) if isinstance(exc, ValueError) else type(exc).__name__
            facts.warnings.append(f"Datasheet 获取降级（{status}），可改传本地 --datasheet。")
    if facts.source and facts.source != "立创系统库属性" and not text.strip():
        facts.warnings.append("PDF 未提取到文本，可传入可搜索 PDF 或本地文本 --datasheet。")
    _extract_text(text, facts)
    facts.summary_excerpt = "\n".join(filter(None, (facts.summary_excerpt, library_summary)))[:MAX_EXCERPT_CHARS]
    return facts
