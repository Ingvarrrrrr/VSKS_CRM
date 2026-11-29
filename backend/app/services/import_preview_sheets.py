"""Общее чтение листов Excel/XLS/DOCX/PDF для мастеров ручного маппинга колонок.
ПРАВИЛО №6: единый модуль предпросмотра и потокового чтения листов без OOM и блокировки event loop.
"""
from io import BytesIO
import zipfile
import xml.etree.ElementTree as ET
from typing import Optional, List, Dict, Any

from fastapi import HTTPException

try:
    from openpyxl import load_workbook
    from openpyxl.reader.excel import ExcelReader
    _orig_read_chartsheet = getattr(ExcelReader, "read_chartsheet", None)
    if _orig_read_chartsheet is not None:
        def _safe_read_chartsheet(self, sheet, rel):
            try:
                from openpyxl.xml.functions import fromstring
                from openpyxl.chartsheet.chartsheet import Chartsheet
                sheet_path = rel.target
                with self.archive.open(sheet_path, "r") as src:
                    xml = src.read()
                node = fromstring(xml)
                cs = Chartsheet.from_tree(node)
                cs._parent = self.wb
                cs.title = sheet.name
                self.wb._add_sheet(cs)
            except Exception:
                pass
        ExcelReader.read_chartsheet = _safe_read_chartsheet
except ImportError:
    load_workbook = None

try:
    import xlrd as _xlrd
except ImportError:
    _xlrd = None


def read_sheet_names(content: bytes, filename: str) -> List[str]:
    fname = (filename or "").lower()
    if fname.endswith((".xlsx", ".xlsm")):
        try:
            with zipfile.ZipFile(BytesIO(content)) as z:
                rels_map = {}
                if "xl/_rels/workbook.xml.rels" in z.namelist():
                    rels_tree = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
                    for rel in rels_tree.findall(".//{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"):
                        rid = rel.get("Id")
                        target = rel.get("Target")
                        type_ = rel.get("Type")
                        if rid and target:
                            rels_map[rid] = (target, type_)

                if "xl/workbook.xml" in z.namelist():
                    wb_tree = ET.fromstring(z.read("xl/workbook.xml"))
                    sheets_elem = wb_tree.find(".//{http://schemas.openxmlformats.org/spreadsheetml/2006/main}sheets")
                    names = []
                    if sheets_elem is not None:
                        for sheet in sheets_elem.findall("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}sheet"):
                            name = sheet.get("name")
                            r_id = sheet.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
                            if r_id and r_id in rels_map:
                                target, type_ = rels_map[r_id]
                                if "chartSheet" in type_ or "chartsheet" in target.lower():
                                    continue
                            if name:
                                names.append(name)
                        if names:
                            return names
        except Exception:
            pass

        if load_workbook is not None:
            try:
                wb = load_workbook(BytesIO(content), read_only=True, data_only=True)
                names = [s for s in wb.sheetnames if not getattr(wb[s], '_chartsheet', False)]
                wb.close()
                if names:
                    return names
                return wb.sheetnames
            except Exception:
                pass

    elif fname.endswith(".xls"):
        if _xlrd is not None:
            try:
                wb = _xlrd.open_workbook(file_contents=content, on_demand=True)
                names = wb.sheet_names()
                wb.release_resources()
                return names
            except Exception:
                pass

    elif fname.endswith(".csv"):
        return ["CSV"]

    if load_workbook is not None:
        try:
            wb = load_workbook(BytesIO(content), read_only=True, data_only=True)
            names = wb.sheetnames
            wb.close()
            return names
        except Exception:
            pass
    return ["Лист1"]


def detect_header_row(rows: list, hints: tuple, max_scan: int = 20) -> int:
    best_score, best_idx = 0, 0
    for ri, row in enumerate(rows[:max_scan]):
        norm = [str(h).strip().lower() if h is not None else "" for h in row]
        score = sum(1 for h in norm if h and any(x in h for x in hints))
        if score > best_score:
            best_score = score
            best_idx = ri
    return best_idx


def read_preview_sheets(
    content: bytes,
    filename: str,
    hints: tuple,
    sample_rows: int = 5,
    header_row: Optional[int] = None,
) -> dict:
    fname = (filename or "").lower()

    def _detect_hdr(rows):
        if header_row is not None and header_row >= 1:
            return min(header_row - 1, max(len(rows) - 1, 0))
        return detect_header_row(rows, hints)

    sheets: list = []
    try:
        if fname.endswith(".pdf"):
            try:
                import pdfplumber
            except ImportError:
                raise HTTPException(500, "pdfplumber не установлен")
            pdf = pdfplumber.open(BytesIO(content))
            all_rows = []
            for page in pdf.pages:
                for t in (page.extract_tables() or []):
                    if t:
                        all_rows.extend([[str(c).strip() if c else "" for c in row] for row in t])
            pdf.close()
            if not all_rows:
                raise HTTPException(400, "Не удалось извлечь таблицы из PDF")
            hdr_idx = _detect_hdr(all_rows)
            headers = [str(h).strip() if h else f"Столбец {j+1}" for j, h in enumerate(all_rows[hdr_idx])]
            data = all_rows[hdr_idx + 1:]
            sample = [[str(c) if c else "" for c in r] for r in data[:sample_rows]]
            return {"sheets": [{"name": "PDF", "headers": headers, "sample": sample, "total_rows": len(data), "header_row_offset": hdr_idx}]}

        if fname.endswith((".docx", ".doc")):
            try:
                from docx import Document as _DDoc
            except ImportError:
                raise HTTPException(500, "python-docx не установлен")
            doc = _DDoc(BytesIO(content))
            all_rows = []
            for table in doc.tables:
                for row in table.rows:
                    all_rows.append([cell.text.strip() for cell in row.cells])
            if not all_rows:
                for para in doc.paragraphs:
                    text = para.text.strip()
                    if text:
                        all_rows.append([text])
            if not all_rows:
                raise HTTPException(400, "Не удалось извлечь данные из документа")
            hdr_idx = _detect_hdr(all_rows)
            headers = [str(h).strip() if h else f"Столбец {j+1}" for j, h in enumerate(all_rows[hdr_idx])]
            data = all_rows[hdr_idx + 1:]
            sample = [[str(c) if c else "" for c in r] for r in data[:sample_rows]]
            return {"sheets": [{"name": "Document", "headers": headers, "sample": sample, "total_rows": len(data), "header_row_offset": hdr_idx}]}

        if fname.endswith(".xls"):
            if _xlrd is None:
                raise HTTPException(500, "xlrd не установлен")
            wb_xls = _xlrd.open_workbook(file_contents=content, on_demand=True)
            for sheet_name in wb_xls.sheet_names():
                ws_xls = wb_xls.sheet_by_name(sheet_name)
                all_rows = [list(ws_xls.row_values(i)) for i in range(min(ws_xls.nrows, 200))]
                if not all_rows:
                    continue
                hdr_idx = _detect_hdr(all_rows)
                hdr_rows = all_rows[hdr_idx:]
                if not hdr_rows:
                    continue
                headers = [str(c).strip() if c else f"Столбец {j+1}" for j, c in enumerate(hdr_rows[0])]
                sample = [[str(c).strip() if c is not None else "" for c in row] for row in hdr_rows[1:min(sample_rows + 1, len(hdr_rows))]]
                sheets.append({"name": sheet_name, "headers": headers, "sample": sample,
                               "total_rows": max(0, ws_xls.nrows - hdr_idx - 1), "header_row_offset": hdr_idx})
            wb_xls.release_resources()

        else:
            if load_workbook is None:
                raise HTTPException(500, "openpyxl не установлен")
            wb = load_workbook(BytesIO(content), read_only=True, data_only=True)
            try:
                for sheet_name in wb.sheetnames:
                    ws = wb[sheet_name]
                    if not hasattr(ws, "iter_rows"):
                        continue
                    all_rows = []
                    for r in ws.iter_rows(values_only=True, max_row=200):
                        all_rows.append(list(r))
                    if not all_rows:
                        continue
                    hdr_idx = _detect_hdr(all_rows)
                    hdr_rows = all_rows[hdr_idx:]
                    if not hdr_rows:
                        continue
                    headers = [str(c).strip() if c else f"Столбец {j+1}" for j, c in enumerate(hdr_rows[0])]
                    sample = [[str(c).strip() if c is not None else "" for c in row] for row in hdr_rows[1:min(sample_rows + 1, len(hdr_rows))]]
                    total_approx = (ws.max_row - hdr_idx - 1) if ws.max_row else len(all_rows)
                    sheets.append({"name": sheet_name, "headers": headers, "sample": sample,
                                   "total_rows": max(0, total_approx), "header_row_offset": hdr_idx})
            finally:
                wb.close()

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, f"Не удалось прочитать файл ({filename}): {e}")

    if not sheets:
        raise HTTPException(400, "Файл не содержит листов с данными")

    return {"sheets": sheets}


def read_full_sheet_rows(
    content: bytes, filename: str, sheet_name: Optional[str], fill_merged: bool = False,
) -> list:
    """Потоковое чтение ОДНОГО листа (.xlsx/.xls) через read_only=True без OOM.
    При fill_merged=True парсит XML mergedCells из zipfile без отключения read_only."""
    fname = (filename or "").lower()
    if fname.endswith(".xls"):
        if _xlrd is None:
            raise HTTPException(500, "xlrd не установлен")
        wb = _xlrd.open_workbook(file_contents=content, on_demand=True)
        ws_names = wb.sheet_names()
        target = sheet_name if sheet_name in ws_names else ws_names[0]
        ws = wb.sheet_by_name(target)
        rows = [tuple(ws.row_values(i)) for i in range(ws.nrows)]
        wb.release_resources()
        return rows

    if load_workbook is None:
        raise HTTPException(500, "openpyxl не установлен")

    wb = load_workbook(BytesIO(content), read_only=True, data_only=True)
    try:
        ws_names = wb.sheetnames
        target = sheet_name if sheet_name in ws_names else (ws_names[0] if ws_names else None)
        if not target:
            return []
        ws = wb[target]

        raw_rows = []
        for row in ws.iter_rows(values_only=True):
            r_list = list(row)
            while r_list and (r_list[-1] is None or str(r_list[-1]).strip() == ""):
                r_list.pop()
            raw_rows.append(r_list)

        while raw_rows and not any(r for r in raw_rows[-1]):
            raw_rows.pop()

        merged_ranges = []
        if fill_merged:
            try:
                with zipfile.ZipFile(BytesIO(content)) as z:
                    rels_map = {}
                    if "xl/_rels/workbook.xml.rels" in z.namelist():
                        rels_tree = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
                        for rel in rels_tree.findall(".//{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"):
                            rid = rel.get("Id")
                            target_path = rel.get("Target")
                            if rid and target_path:
                                rels_map[rid] = target_path

                    sheet_path = None
                    if "xl/workbook.xml" in z.namelist():
                        wb_tree = ET.fromstring(z.read("xl/workbook.xml"))
                        sheets_elem = wb_tree.find(".//{http://schemas.openxmlformats.org/spreadsheetml/2006/main}sheets")
                        if sheets_elem is not None:
                            for s in sheets_elem.findall("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}sheet"):
                                if s.get("name") == target:
                                    r_id = s.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
                                    if r_id and r_id in rels_map:
                                        tp = rels_map[r_id].lstrip("/")
                                        sheet_path = tp if tp.startswith("xl/") else f"xl/{tp}"
                                        break
                    if not sheet_path:
                        sheet_idx = ws_names.index(target) if target in ws_names else 0
                        sheet_path = f"xl/worksheets/sheet{sheet_idx+1}.xml"

                    if sheet_path in z.namelist():
                        sheet_tree = ET.fromstring(z.read(sheet_path))
                        merge_elems = sheet_tree.find(".//{http://schemas.openxmlformats.org/spreadsheetml/2006/main}mergeCells")
                        if merge_elems is not None:
                            for mc in merge_elems.findall("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}mergeCell"):
                                ref = mc.get("ref")
                                if ref:
                                    parts = ref.split(":")
                                    if len(parts) == 2:
                                        from openpyxl.utils import coordinate_to_tuple
                                        min_row, min_col = coordinate_to_tuple(parts[0])
                                        max_row, max_col = coordinate_to_tuple(parts[1])
                                        merged_ranges.append((min_row, min_col, max_row, max_col))
            except Exception:
                pass

    finally:
        wb.close()

    if fill_merged and merged_ranges:
        for min_row, min_col, max_row, max_col in merged_ranges:
            top_r_idx = min_row - 1
            top_c_idx = min_col - 1
            if top_r_idx < len(raw_rows) and top_c_idx < len(raw_rows[top_r_idx]):
                top_val = raw_rows[top_r_idx][top_c_idx]
                if top_val is not None:
                    for r in range(min_row, max_row + 1):
                        r_idx = r - 1
                        while len(raw_rows) <= r_idx:
                            raw_rows.append([])
                        for c in range(min_col, max_col + 1):
                            c_idx = c - 1
                            while len(raw_rows[r_idx]) <= c_idx:
                                raw_rows[r_idx].append(None)
                            raw_rows[r_idx][c_idx] = top_val

    return raw_rows
