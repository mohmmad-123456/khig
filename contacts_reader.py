"""Read Iranian contacts from XLSX/CSV using only Python's standard library."""
from __future__ import annotations

import csv
import io
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from typing import Iterable

MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"

_DIGIT_MAP = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
    "01234567890123456789",
)


def normalize_phone(value: object) -> str:
    """Normalize common Iranian mobile formats to 09xxxxxxxxx."""
    raw = str(value or "").translate(_DIGIT_MAP).strip()
    digits = re.sub(r"\D", "", raw)
    if digits.startswith("0098") and len(digits) == 14:
        digits = "0" + digits[4:]
    elif digits.startswith("98") and len(digits) == 12:
        digits = "0" + digits[2:]
    elif digits.startswith("9") and len(digits) == 10:
        digits = "0" + digits
    return digits if re.fullmatch(r"09\d{9}", digits) else ""


def _column_index(cell_ref: str) -> int:
    letters = re.match(r"[A-Z]+", cell_ref.upper())
    if not letters:
        return 0
    result = 0
    for char in letters.group(0):
        result = result * 26 + ord(char) - 64
    return result - 1


def _read_shared_strings(archive: zipfile.ZipFile) -> list[str]:
    try:
        root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
    except KeyError:
        return []
    values: list[str] = []
    for item in root.findall(f"{{{MAIN_NS}}}si"):
        values.append("".join(node.text or "" for node in item.iter(f"{{{MAIN_NS}}}t")))
    return values


def _first_sheet_path(archive: zipfile.ZipFile) -> str:
    workbook = ET.fromstring(archive.read("xl/workbook.xml"))
    first_sheet = workbook.find(f".//{{{MAIN_NS}}}sheet")
    if first_sheet is None:
        raise ValueError("در فایل اکسل هیچ برگه‌ای پیدا نشد.")
    rel_id = first_sheet.attrib.get(f"{{{REL_NS}}}id")
    rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    target = None
    for rel in rels.findall(f"{{{PKG_REL_NS}}}Relationship"):
        if rel.attrib.get("Id") == rel_id:
            target = rel.attrib.get("Target")
            break
    if not target:
        return "xl/worksheets/sheet1.xml"
    if target.startswith("/"):
        return target.lstrip("/")
    return posixpath.normpath(posixpath.join("xl", target))


def _read_xlsx_rows(data: bytes) -> list[list[str]]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ValueError("فایل انتخاب‌شده اکسل معتبر نیست.") from exc
    with archive:
        shared = _read_shared_strings(archive)
        sheet_path = _first_sheet_path(archive)
        try:
            sheet_root = ET.fromstring(archive.read(sheet_path))
        except KeyError as exc:
            raise ValueError("برگهٔ اول فایل اکسل خوانده نشد.") from exc
        result: list[list[str]] = []
        sheet_data = sheet_root.find(f"{{{MAIN_NS}}}sheetData")
        if sheet_data is None:
            return result
        for row_node in sheet_data.findall(f"{{{MAIN_NS}}}row"):
            row_values: dict[int, str] = {}
            max_col = -1
            for cell in row_node.findall(f"{{{MAIN_NS}}}c"):
                idx = _column_index(cell.attrib.get("r", "A1"))
                max_col = max(max_col, idx)
                cell_type = cell.attrib.get("t")
                if cell_type == "inlineStr":
                    value = "".join(t.text or "" for t in cell.iter(f"{{{MAIN_NS}}}t"))
                else:
                    value_node = cell.find(f"{{{MAIN_NS}}}v")
                    value = value_node.text if value_node is not None and value_node.text else ""
                    if cell_type == "s" and value:
                        try:
                            value = shared[int(value)]
                        except (ValueError, IndexError):
                            value = ""
                row_values[idx] = value
            result.append([row_values.get(i, "") for i in range(max_col + 1)])
        return result


def _read_csv_rows(data: bytes) -> list[list[str]]:
    text = data.decode("utf-8-sig", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    return [row for row in csv.reader(io.StringIO(text), dialect) if any(cell.strip() for cell in row)]


def _header_indexes(header: Iterable[str]) -> tuple[int, int, bool]:
    cells = [str(x or "").strip().lower() for x in header]
    phone_idx = next((i for i, v in enumerate(cells) if any(k in v for k in ("موبایل", "موبايل", "mobile", "phone", "تلفن"))), None)
    if phone_idx is None:
        phone_idx = next((i for i, v in enumerate(cells) if "شماره" in v), None)
    name_idx = next((i for i, v in enumerate(cells) if "نام" in v or "name" in v), None)
    has_header = phone_idx is not None or name_idx is not None
    if phone_idx is None:
        phone_idx = 1 if len(cells) > 1 else 0
    if name_idx is None:
        name_idx = 0 if phone_idx != 0 else (1 if len(cells) > 1 else 0)
    return name_idx, phone_idx, has_header


def read_contacts(data: bytes, filename: str = "contacts.xlsx") -> tuple[list[dict[str, str]], int, int]:
    """Return (valid unique contacts, invalid_rows, duplicate_rows)."""
    lower_name = filename.lower()
    if lower_name.endswith(".csv"):
        rows = _read_csv_rows(data)
    else:
        rows = _read_xlsx_rows(data)
    if not rows:
        raise ValueError("فایل خالی است یا اطلاعاتی در برگهٔ اول وجود ندارد.")

    name_idx, phone_idx, has_header = _header_indexes(rows[0])
    data_rows = rows[1:] if has_header else rows
    contacts: list[dict[str, str]] = []
    seen: set[str] = set()
    invalid = 0
    duplicates = 0
    for row in data_rows:
        raw_phone = row[phone_idx] if phone_idx < len(row) else ""
        phone = normalize_phone(raw_phone)
        if not phone:
            # Ignore completely empty lines; count lines with a name or phone value.
            raw_name = row[name_idx] if name_idx < len(row) else ""
            if str(raw_name).strip() or str(raw_phone).strip():
                invalid += 1
            continue
        if phone in seen:
            duplicates += 1
            continue
        seen.add(phone)
        name = row[name_idx].strip() if name_idx < len(row) else ""
        contacts.append({"name": name or "متقاضی", "phone": phone})
    return contacts, invalid, duplicates
