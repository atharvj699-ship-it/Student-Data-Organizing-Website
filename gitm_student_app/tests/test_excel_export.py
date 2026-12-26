import zipfile
from io import BytesIO

from openpyxl import load_workbook

from services.excel_service import COLUMNS, make_barcode_png
from tests.base import BaseTestCase

EXPECTED_HEADERS = [
    "Full Name", "Mother's Name", "EN No.", "Class", "Branch", "Student Mobile", "Parent Mobile",
    "Date of Birth", "Blood Group", "Address", "Photo No.", "Admission Year", "GIT No.", "Barcode",
]


class ExcelExportTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.login()
        # Added out of alphabetical order on purpose; "Zaveri" and "Abhyankar" test sorting.
        self.add_student(full_name="Patil Rohan Anil", en_no="EN26000002", class_name="SE", branch="Civil")
        self.add_student(full_name="Zaveri Meera Kiran", en_no="EN26000003", class_name="MCA", branch="Cyber")
        self.add_student(full_name="abhyankar Neel Dilip", en_no="EN26000004", class_name="MMS", branch="ENTC")
        self.add_student(full_name="Joshi Atharv Sunil", en_no="EN26000001", address="=HYPERLINK(\"http://x\",\"hi\") Nagpur")
        sid = self.query("SELECT id FROM students WHERE en_no='EN26000001'")[0]["id"]
        self.client.post(f"/students/{sid}/photo-no", data={"photo_no": "P-77"})

    def export(self):
        response = self.client.post("/export/students.xlsx")
        self.assertEqual(response.status_code, 200)
        return response

    def test_download_headers(self):
        response = self.export()
        self.assertIn("spreadsheetml.sheet", response.mimetype)
        self.assertIn("attachment", response.headers["Content-Disposition"])
        self.assertIn(".xlsx", response.headers["Content-Disposition"])

    def test_export_requires_login_and_post(self):
        anon = self.app.test_client()
        self.assertEqual(anon.post("/export/students.xlsx").status_code, 302)
        self.assertEqual(self.client.get("/export/students.xlsx").status_code, 405)

    def test_columns_and_database_fields_match(self):
        wb = load_workbook(BytesIO(self.export().data))
        ws = wb.active
        self.assertEqual([c.value for c in ws[1]], EXPECTED_HEADERS)
        self.assertEqual([c[0] for c in COLUMNS], EXPECTED_HEADERS)
        row = {h: ws.cell(row=2, column=i + 1).value for i, h in enumerate(EXPECTED_HEADERS)}
        self.assertEqual(row["Full Name"], "abhyankar Neel Dilip")
        self.assertEqual(row["EN No."], "EN26000004")
        self.assertEqual(row["Student Mobile"], "9876543210")

    def test_sorted_by_surname_a_to_z(self):
        ws = load_workbook(BytesIO(self.export().data)).active
        surnames = [ws.cell(row=r, column=1).value.split()[0] for r in range(2, ws.max_row + 1)]
        self.assertEqual(surnames, ["abhyankar", "Joshi", "Patil", "Zaveri"])

    def test_exports_all_rows_not_only_visible_page(self):
        self.client.post("/dashboard/filter", data={"q": "zaveri"})
        ws = load_workbook(BytesIO(self.export().data)).active
        self.assertEqual(ws.max_row, 5)

    def test_barcode_image_embedded_for_every_student_and_aligned(self):
        data = self.export().data
        with zipfile.ZipFile(BytesIO(data)) as z:
            media = [n for n in z.namelist() if n.startswith("xl/media/")]
            self.assertEqual(len(media), 4)
            self.assertEqual(z.testzip(), None)
            for name in media:
                self.assertTrue(z.read(name).startswith(b"\x89PNG"))
        ws = load_workbook(BytesIO(data)).active
        self.assertEqual(len(ws._images), 4)
        anchor_rows = sorted(img.anchor._from.row for img in ws._images)
        self.assertEqual(anchor_rows, [1, 2, 3, 4])           # zero-based rows 2..5
        self.assertTrue(all(img.anchor._from.col == 13 for img in ws._images))  # column N
        self.assertGreater(ws.row_dimensions[2].height, 30)

    def test_barcode_png_is_generated_from_exact_git_number(self):
        png = make_barcode_png("GIT26259")
        self.assertTrue(png.read(8).startswith(b"\x89PNG"))
        from barcode import Code128
        self.assertEqual(Code128("GIT26259").get_fullcode(), "GIT26259")

    def test_gitno_and_photo_no_and_year_exported(self):
        ws = load_workbook(BytesIO(self.export().data)).active
        joshi = [r for r in ws.iter_rows(min_row=2, values_only=True) if r[2] == "EN26000001"][0]
        self.assertEqual(joshi[10], "P-77")
        self.assertEqual(joshi[11], 2026)
        self.assertEqual(joshi[12], self.git_no_of("EN26000001"))

    def test_workbook_formatting(self):
        ws = load_workbook(BytesIO(self.export().data)).active
        self.assertEqual(ws.freeze_panes, "A2")
        self.assertEqual(ws.auto_filter.ref, "A1:N5")
        self.assertTrue(ws["A1"].font.bold)
        self.assertEqual(ws["A1"].fill.fgColor.rgb[-6:], "12306B")
        self.assertGreater(ws.column_dimensions["J"].width, 30)

    def test_formula_injection_is_neutralised(self):
        ws = load_workbook(BytesIO(self.export().data)).active
        joshi_row = [r for r in range(2, ws.max_row + 1) if ws.cell(row=r, column=3).value == "EN26000001"][0]
        cell = ws.cell(row=joshi_row, column=10)
        self.assertNotEqual(cell.data_type, "f")
        self.assertTrue(str(cell.value).startswith("=HYPERLINK"))

    def test_no_credentials_in_export(self):
        data = self.export().data
        with zipfile.ZipFile(BytesIO(data)) as z:
            blob = b"".join(z.read(n) for n in z.namelist() if n.endswith(".xml"))
        self.assertNotIn(b"password", blob.lower())
        self.assertNotIn(b"scrypt", blob.lower())
        self.assertNotIn(b"testadmin", blob)

    def test_empty_database_exports_valid_workbook(self):
        fresh = self.app.test_client()
        self.login(client=fresh)
        conn = self.connect()
        conn.execute("DELETE FROM students")
        conn.close()
        ws = load_workbook(BytesIO(fresh.post("/export/students.xlsx").data)).active
        self.assertEqual(ws.max_row, 1)
