"""Excel export with real Code 128 barcode images (encoding the exact GIT number)."""
from datetime import date, datetime
from io import BytesIO

from barcode import Code128
from barcode.writer import ImageWriter
from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, OneCellAnchor
from openpyxl.drawing.xdr import XDRPositiveSize2D
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.properties import PageSetupProperties
from openpyxl.utils.units import pixels_to_EMU

NAVY = "12306B"
GOLD = "C9A227"
ZEBRA = "F3F6FC"

# (header, student-row key, column width)
COLUMNS = [
    ("Full Name", "full_name", 30),
    ("Mother's Name", "mother_name", 26),
    ("EN No.", "en_no", 16),
    ("Class", "class_name", 8),
    ("Branch", "branch", 14),
    ("Student Mobile", "student_mobile", 16),
    ("Parent Mobile", "parent_mobile", 16),
    ("Date of Birth", "date_of_birth", 14),
    ("Blood Group", "blood_group", 12),
    ("Address", "address", 44),
    ("Photo No.", "photo_no", 12),
    ("Admission Year", "admission_year", 11),
    ("GIT No.", "git_no", 14),
    ("Barcode", None, 36),
]
BARCODE_COL = len(COLUMNS)           # 1-based column index of "Barcode"
BARCODE_SCALE = 0.8                  # display size relative to the generated PNG
BARCODE_PAD_PX = 6


def make_barcode_png(git_no: str) -> BytesIO:
    """Render a Code 128 barcode of exactly ``git_no`` as a PNG (2 px per module, 10 px/mm)."""
    buffer = BytesIO()
    Code128(git_no, writer=ImageWriter()).write(
        buffer,
        options={
            "module_width": 0.2,   # mm -> 2 px at 254 dpi (crisp, integer module width)
            "module_height": 10.0,
            "quiet_zone": 2.5,
            "write_text": False,
            "dpi": 254,
            "background": "white",
            "foreground": "black",
        },
    )
    buffer.seek(0)
    return buffer


def _set_text(cell, value):
    """Store text as a literal string so values like '=1+1' can never run as formulas."""
    cell.value = value
    cell.data_type = "s"


def build_students_workbook(students, class_name=None) -> BytesIO:
    """Create separate class sheets, sorted by branch and surname."""

    wb = Workbook()
    wb.remove(wb.active)

    wb.properties.creator = "GITM Student Information Management"
    wb.properties.title = "GITM Student Records"

    classes = ["FE", "SE", "MCA", "MMS"]

    if class_name:
        classes = [class_name]

    thin = Side(style="thin", color="B8C2D9")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    header_border = Border(
        left=thin, right=thin, top=thin, bottom=Side(style="medium", color=GOLD)
    )
    header_fill = PatternFill("solid", fgColor=NAVY)
    zebra_fill = PatternFill("solid", fgColor=ZEBRA)

    for class_value in classes:
        class_students = [
            s for s in students
            if str(s["class_name"]).upper() == class_value
        ]

        # Sort by branch, then surname (first word of full name)
        class_students.sort(
            key=lambda s: (
                (s["branch"] or "").casefold(),
                (s["full_name"] or "").split()[0].casefold()
                if (s["full_name"] or "").split() else ""
            )
        )

        ws = wb.create_sheet(title=class_value)

        for idx, (title, _key, width) in enumerate(COLUMNS, start=1):
            cell = ws.cell(row=1, column=idx, value=title)
            cell.font = Font(bold=True, color="FFFFFF", size=11)
            cell.fill = header_fill
            cell.border = header_border
            cell.alignment = Alignment(
                horizontal="center", vertical="center", wrap_text=True
            )
            ws.column_dimensions[get_column_letter(idx)].width = width

        ws.row_dimensions[1].height = 30
        max_barcode_px = 0

        for row_idx, student in enumerate(class_students, start=2):
            for col_idx, (_title, key, _width) in enumerate(COLUMNS, start=1):
                cell = ws.cell(row=row_idx, column=col_idx)
                cell.border = border
                cell.alignment = Alignment(
                    vertical="center", wrap_text=(key == "address")
                )

                if row_idx % 2 == 1:
                    cell.fill = zebra_fill

                if key is None:
                    continue

                value = student[key]

                if key == "date_of_birth":
                    cell.value = datetime.strptime(
                        value, "%Y-%m-%d"
                    ).date() if value else None
                    cell.number_format = "DD-MM-YYYY"

                elif key == "admission_year":
                    cell.value = int(value) if value is not None else None

                elif value is None:
                    cell.value = None

                else:
                    _set_text(cell, str(value))

                if key in {
                    "class_name", "blood_group", "student_mobile",
                    "parent_mobile", "photo_no", "git_no", "en_no"
                }:
                    cell.alignment = Alignment(
                        horizontal="center", vertical="center"
                    )

            if student["git_no"]:
                png = make_barcode_png(student["git_no"])
                image = XLImage(png)

                width_px = round(image.width * BARCODE_SCALE)
                height_px = round(image.height * BARCODE_SCALE)
                max_barcode_px = max(max_barcode_px, width_px)

                marker = AnchorMarker(
                    col=BARCODE_COL - 1,
                    row=row_idx - 1,
                    colOff=pixels_to_EMU(BARCODE_PAD_PX),
                    rowOff=pixels_to_EMU(BARCODE_PAD_PX),
                )

                image.anchor = OneCellAnchor(
                    _from=marker,
                    ext=XDRPositiveSize2D(
                        pixels_to_EMU(width_px),
                        pixels_to_EMU(height_px)
                    )
                )

                ws.add_image(image)
                ws.row_dimensions[row_idx].height =(
                    height_px + 2 * BARCODE_PAD_PX
                ) * 0.75

        if max_barcode_px:
            needed = (max_barcode_px + 2 * BARCODE_PAD_PX) / 7 + 1
            letter = get_column_letter(BARCODE_COL)
            ws.column_dimensions[letter].width = max(
                ws.column_dimensions[letter].width, needed
            )

        last_row = max(len(class_students) + 1, 1)
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = (
            f"A1:{get_column_letter(len(COLUMNS))}{last_row}"
        )
        ws.sheet_view.zoomScale = 100
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr = PageSetupProperties(
            fitToPage=True
        )
        ws.print_title_rows = "1:1"

    out = BytesIO()
    wb.save(out)
    out.seek(0)
    return out

def export_filename(today: date = None) -> str:
    return f"GITM_students_{(today or date.today()).isoformat()}.xlsx"
