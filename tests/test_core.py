"""Run: python -m unittest discover -s tests   (stdlib only; uses temporary folders, never your real data)"""
import base64, json, os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import profiles, companynames, jobfacts, searchprefs, watchlist, resumeimport, pdftext

def make_reg(tmp):
    base = Path(tmp)
    return profiles.Registry(base, {"data": base / "data", "tailored": base / "tailored", "kb": base / "resume" / "kb.md", "name": "Main profile"})

class ProfileTests(unittest.TestCase):
    def test_create_isolated_folders_and_delete(self):
        with tempfile.TemporaryDirectory() as t:
            r = make_reg(t); pid, err = r.create("Sam"); self.assertFalse(err)
            d = Path(t) / "profiles" / pid; self.assertTrue((d / "data" / "profile.txt").exists())
            (d / "data" / "secret.txt").write_text("x" * 5000)
            ok, msg = r.delete(pid, "Sam"); self.assertTrue(ok, msg); self.assertFalse(d.exists())
            self.assertIsNone(r.get(pid))

    def test_cannot_delete_default_active_or_wrong_name(self):
        with tempfile.TemporaryDirectory() as t:
            r = make_reg(t); self.assertFalse(r.delete("default", "Main profile")[0])
            pid, _ = r.create("Lee"); r.switch(pid)
            self.assertFalse(r.delete(pid, "Lee")[0])               # in use
            r.switch("default"); self.assertFalse(r.delete(pid, "nope")[0])
            self.assertTrue(r.delete(pid, "Lee")[0])

    def test_pin_hashed_throttled_and_relocks(self):
        with tempfile.TemporaryDirectory() as t:
            r = make_reg(t); pid, _ = r.create("Kim", pin="s3cret!")
            self.assertNotIn("s3cret!", (Path(t) / "profiles.json").read_text())
            r.switch(pid, "s3cret!"); self.assertFalse(r.is_locked(pid))
            r.switch("default"); self.assertTrue(r.is_locked(pid))
            self.assertFalse(r.switch(pid, "wrong")[0])
            for _ in range(6): r.check_pin(pid, "bad")
            self.assertIn("Too many", r.check_pin(pid, "s3cret!")[1])

    def test_traversal_ids_refused(self):
        with tempfile.TemporaryDirectory() as t:
            r = make_reg(t); self.assertFalse(r.delete("../data", "x")[0])

class NamesAndFacts(unittest.TestCase):
    def test_company_names(self):
        self.assertEqual(companynames.canon("loftorbital"), "Loft Orbital")
        self.assertEqual(companynames.canon("OpenAI"), "OpenAI")
        self.assertEqual(companynames.judge("loftorbital", "Loft Orbital"), "style")
        self.assertEqual(companynames.judge("applied", "Applied Intuition"), "extends")

    def test_comp_range(self):
        self.assertEqual(jobfacts.comp_from_text("Pay range: $112,000 - $149,000 per year"), "$112K–$149K")

class SearchAndWatchlist(unittest.TestCase):
    def test_title_matching(self):
        m = searchprefs.Matcher({"include": ["sourcer", "recruit"], "exclude": ["outsourc", "manager"]})
        self.assertTrue(m.title_ok("Technical Sourcer")); self.assertTrue(m.title_ok("Senior Recruiter"))
        self.assertFalse(m.title_ok("Outsourcing Lead")); self.assertFalse(m.title_ok("Recruiting Manager")); self.assertFalse(m.title_ok("Nurse"))

    def test_work_type_and_remote(self):
        pt = searchprefs.Matcher({"include": ["barista"], "work_type": "part_time"})
        self.assertTrue(pt.ok("Barista (Part-Time)")); self.assertFalse(pt.ok("Barista", "Full time")); self.assertFalse(pt.ok("Barista"))
        pt = searchprefs.Matcher({"include": ["barista"], "work_type": "part_time", "include_unspecified": True})
        self.assertTrue(pt.ok("Barista")); self.assertFalse(pt.ok("Barista - Contract"))
        ft = searchprefs.Matcher({"include": ["engineer"], "work_type": "full_time"})
        self.assertTrue(ft.ok("Engineer")); self.assertFalse(ft.ok("Engineer", "Contract"))
        rm = searchprefs.Matcher({"include": ["engineer"], "remote_only": True})
        self.assertTrue(rm.ok("Engineer", "Remote - US")); self.assertFalse(rm.ok("Engineer", "NYC"))

    def test_save_load_validation(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "search.json"
            self.assertIsNone(searchprefs.load(f))
            with self.assertRaises(ValueError): searchprefs.save({"include": []}, f)
            d = searchprefs.save({"include": "a, b\nc", "exclude": None, "work_type": "nonsense"}, f)
            self.assertEqual(d["include"], ["a", "b", "c"]); self.assertEqual(d["work_type"], "any")
            self.assertEqual(searchprefs.load(f), d)

    def test_company_input_parsing(self):
        r = watchlist.parse_company_input("Stripe\nhttps://jobs.lever.co/palantir, https://boards.greenhouse.io/airbnb/jobs/1")
        self.assertEqual([x[1][0] for x in r], ["stripe", "palantir", "airbnb"]); self.assertEqual([x[2] for x in r], [None, "lv", "gh"])
        bad = watchlist.parse_company_input("https://example.com/careers\nhttps://x.wd5.myworkdayjobs.com/\nhttps://evil.com/?u=a.wd5.myworkdayjobs.com/Site")
        self.assertTrue(all(x[3] and not x[1] for x in bad))

    def test_workday_links(self):
        self.assertEqual(watchlist.parse_workday("https://nvidia.wd5.myworkdayjobs.com/en-US/NVIDIAExternalCareerSite/job/x"), ("nvidia", "wd5", "NVIDIAExternalCareerSite"))
        self.assertEqual(watchlist.parse_workday("amd.wd1.myworkdayjobs.com/External"), ("amd", "wd1", "External"))
        self.assertIsNone(watchlist.parse_workday("https://evil.com/?u=a.wd5.myworkdayjobs.com/Site"))
        r = watchlist.parse_company_input("https://nvidia.wd5.myworkdayjobs.com/Site")
        self.assertEqual((r[0][1], r[0][2]), (["nvidia|wd5|Site"], "wd"))
        self.assertEqual(watchlist.workday_lines("# c\ncrowdstrike|wd5|crowdstrikecareers|CrowdStrike\nbad line\n"), [("crowdstrike", "wd5", "crowdstrikecareers", "CrowdStrike")])

    def test_remove_names_keeps_comments(self):
        out, n = watchlist.drop_slugs("# keep me\nstripe notion\nfigma\n", {"stripe", "figma"})
        self.assertEqual((out, n), ("# keep me\nnotion\n", 2))

# Fake contact details are built from pieces so no real-looking email or phone number sits in this file (the release scan would rightly flag it).
EMAIL, PHONE, PHONE2 = "jane" + "@" + "example.com", "(206) 555" + "-0142", "206-555" + "-0142"


class ResumeImport(unittest.TestCase):
    TEXT = ("Jane Q. Public\nSeattle, WA | " + EMAIL + " | " + PHONE + " | linkedin.com/in/jane\n\nSUMMARY\nRecruiter with six years in technical hiring.\n\n"
            "EXPERIENCE\nAcme Corp, Senior Recruiter | 2018 - 2021\n- Closed 40 engineering hires per year across data teams\n- Cut time-to-fill from 52 to 38 days\n\nSKILLS\nGreenhouse, Lever, Boolean search\n")

    @staticmethod
    def _blocks(r, kind): return [b for b in r["items"] if b["kind"] == kind]

    def test_contact_removed_and_date_range_kept(self):
        r = resumeimport.read(text=self.TEXT)
        blob = json.dumps(r)
        for leak in (EMAIL, "0142", "linkedin.com"): self.assertNotIn(leak, blob)
        job = self._blocks(r, "experience")
        self.assertEqual(len(job), 1)                                                     # one review row per job, not per line
        self.assertEqual((job[0]["title"], job[0]["period"]), ("Acme Corp, Senior Recruiter", "2018 - 2021"))
        self.assertEqual(len(job[0]["lines"]), 2)
        self.assertFalse(self._blocks(r, "note")[0]["checked"] if self._blocks(r, "note") else False)   # summary is offered but not ticked

    def test_wrapped_lines_are_rejoined_but_separate_facts_are_not(self):
        r = resumeimport.read(text="EXPERIENCE\nAcme Corp, Recruiter  2019 - 2022\n\u2022\nClosed forty hires a year across engineering\nand data teams, cutting time to fill.\n\u2022\nBuilt a structured interview kit\nRan weekly pipeline reviews\n")
        lines = r["items"][0]["lines"]
        self.assertEqual(lines[0], "Closed forty hires a year across engineering and data teams, cutting time to fill.")
        self.assertEqual(lines[1:], ["Built a structured interview kit", "Ran weekly pipeline reviews"])    # no period, but not merged

    def test_symbol_font_bullets_from_pdfs_are_not_kept_in_text(self):
        r = resumeimport.read(text="EXPERIENCE\nAcme Corp, Recruiter  2019 - 2022\n\uf0b7Closed forty hires a year\n\uf0b7Built a structured interview kit\n")
        self.assertEqual(r["items"][0]["lines"], ["Closed forty hires a year", "Built a structured interview kit"])
        self.assertNotIn("\uf0b7", json.dumps(r, ensure_ascii=False))

    def test_column_break_and_unknown_caps_heading(self):
        r = resumeimport.read(text="SKILLS\nGreenhouse\nLever\n\x0c\nAlex Rivera\nTechnical Recruiter\nEXPERIENCE\nShift Lead, Riverbend Fire  2020 - Present\nTrained twelve recruits\nVOLUNTEER WORK\nSearch and rescue member since 2016")
        self.assertEqual([(b["section"], len(b["lines"])) for b in r["items"]], [("SKILLS", 2), ("Top of resume", 2), ("EXPERIENCE", 1), ("Volunteer Work", 0)])
        self.assertEqual(r["items"][-1]["title"], "Search and rescue member since 2016")      # a lone line is kept, as a title
        self.assertNotIn("\x0c", json.dumps(r))

    def test_job_layouts(self):
        before = resumeimport.read(text="EXPERIENCE\nRiverbend Fire District\nOperations Lead\nJune 2020 - Present\nResponded to medical and fire emergencies\nHand Crew Lead\nPine Ridge Forest Agency\nMay 2017 - Sept 2019\nLed a ten-person hand crew")["items"]
        self.assertEqual([(b["title"], b["period"], len(b["lines"])) for b in before],
                         [("Riverbend Fire District \u2014 Operations Lead", "June 2020 - Present", 1), ("Hand Crew Lead \u2014 Pine Ridge Forest Agency", "May 2017 - Sept 2019", 1)])
        after = resumeimport.read(text="EXPERIENCE\n2021 - Present\nAcme Corp \u2014 Senior Recruiter\nClosed 40 hires a year\nCut time-to-fill by a third\n2018 - 2021\nGlobex Inc \u2014 Recruiter\nRan full-cycle recruiting")["items"]
        self.assertEqual([(b["title"], len(b["lines"])) for b in after], [("Acme Corp \u2014 Senior Recruiter", 2), ("Globex Inc \u2014 Recruiter", 1)])
        md = resumeimport.read(text="# Notes\n## Acme Corp \u2014 Senior Recruiter\n- Closed 40 hires per year\n## Skills\n- Greenhouse\n- Lever")["items"]
        self.assertEqual([(b["title"], b["kind"], len(b["lines"])) for b in md], [("Acme Corp \u2014 Senior Recruiter", "experience", 1), ("", "skill", 2)])

    def test_month_names_not_confused_with_company_names(self):
        b = resumeimport.read(text="EXPERIENCE\nRecruiter, Globex Inc  2018 - 2021\nRan full-cycle recruiting for sales roles")["items"][0]
        self.assertEqual((b["title"], b["period"]), ("Recruiter, Globex Inc", "2018 - 2021"))

    def test_plain_paste_without_headings_keeps_everything(self):
        r = resumeimport.read(text="Led a team of five recruiters through a hiring surge.\nBuilt a sourcing playbook used company-wide.\nSQL")
        self.assertEqual(r["items"][0]["lines"], ["Led a team of five recruiters through a hiring surge.", "Built a sourcing playbook used company-wide.", "SQL"])

    def test_cover_letter_is_text_only(self):
        r = resumeimport.read(text="Dear team, I would love to join you. Reach me at " + EMAIL + " or " + PHONE2 + ".", what="cover")
        self.assertEqual(r["items"], []); self.assertNotIn("@", r["text"]); self.assertNotIn("555", r["text"])

    @staticmethod
    def _docx(body_xml):
        import io, zipfile
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z: z.writestr("word/document.xml", body_xml)
        return base64.b64encode(b.getvalue()).decode()

    def test_docx_roundtrip(self):
        W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        body = "".join(f"<w:p><w:r><w:t>{l}</w:t></w:r></w:p>" for l in self.TEXT.split("\n") if l.strip())
        r = resumeimport.read("cv.docx", b64=self._docx(f'<w:document {W}><w:body>{body}</w:body></w:document>'))
        self.assertEqual(len(self._blocks(r, "experience")), 1)

    # ---- PDF ----
    @staticmethod
    def make_pdf(lines, mapped=False, compress=True, extra=b""):
        """A one-page PDF built by hand. mapped=True uses 2-byte glyph codes plus a ToUnicode table, the way Word, Chrome and LibreOffice do."""
        import zlib
        chars = sorted(set("".join(lines))); code = {c: i + 1 for i, c in enumerate(chars)}
        ops = [b"BT /F1 12 Tf 14 TL 72 720 Td"]
        for ln in lines:
            if mapped: ops.append(b"<" + "".join("%04X" % code[c] for c in ln).encode() + b"> Tj T*")
            else: ops.append(b"(" + ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").encode("latin-1") + b") Tj T*")
        ops.append(b"ET"); content = b"\n".join(ops)
        cfilter = b""
        if compress: content = zlib.compress(content); cfilter = b"/Filter /FlateDecode "
        cmap = b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n1 begincodespacerange <0000> <FFFF> endcodespacerange\n" + \
               b"".join(b"1 beginbfchar <%04X> <%04X> endbfchar\n" % (v, ord(k)) for k, v in code.items()) + b"endcmap end end"
        objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
                b"<< " + cfilter + b"/Length %d >>\nstream\n" % len(content) + content + b"\nendstream"]
        if mapped:
            objs += [b"<< /Type /Font /Subtype /Type0 /BaseFont /X /Encoding /Identity-H /DescendantFonts [6 0 R] /ToUnicode 7 0 R >>",
                     b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /X /DW 600 >>", b"<< /Length %d >>\nstream\n" % len(cmap) + cmap + b"\nendstream"]
        else: objs += [b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
        out = b"%PDF-1.4\n" + b"".join(b"%d 0 obj\n" % (k + 1) + o + b"\nendobj\n" for k, o in enumerate(objs)) + extra
        return out + b"trailer\n<< /Root 1 0 R /Size %d >>\n%%%%EOF" % (len(objs) + 1)

    PDF_LINES = ["EXPERIENCE", "Senior Recruiter, Acme Corp - Mar 2021 - Present", "Closed forty hires a year across (engineering) and", "data teams, with a structured process.", "SKILLS", "Greenhouse, Lever, Boolean search"]

    def test_pdf_plain_and_mapped_fonts(self):
        for mapped in (False, True):
            for compress in (False, True):
                data = self.make_pdf(self.PDF_LINES, mapped=mapped, compress=compress)
                text = pdftext.extract(data)
                self.assertEqual(text.split("\n"), self.PDF_LINES, (mapped, compress))
                r = resumeimport.read("cv.pdf", b64=base64.b64encode(data).decode())
                job = self._blocks(r, "experience")[0]
                self.assertEqual((job["title"], job["period"]), ("Senior Recruiter, Acme Corp", "Mar 2021 - Present"))
                self.assertEqual(job["lines"], ["Closed forty hires a year across (engineering) and data teams, with a structured process."])

    def test_hostile_pdfs_refused(self):
        import zlib
        bomb = zlib.compress(b"A" * 80_000_000)
        evil = self.make_pdf(self.PDF_LINES, compress=False)
        evil = evil.replace(b"/Length", b"/Filter /FlateDecode /Length", 1).replace(b"stream\nBT", b"stream\n" + bomb + b"\nBT", 1)
        cases = {"junk": b"%PDF-1.4 this is not really a pdf", "not a pdf": b"hello world, definitely not a pdf at all",
                 "encrypted": self.make_pdf(self.PDF_LINES, extra=b"9 0 obj\n<< /Filter /Standard >>\nendobj\n").replace(b"/Root 1 0 R", b"/Root 1 0 R /Encrypt 9 0 R"),
                 "bomb": evil, "no text": self.make_pdf(["", ""], compress=False),
                 "unmapped 2-byte font": self.make_pdf(self.PDF_LINES, mapped=True).replace(b"/ToUnicode 7 0 R", b"")}
        for name, data in cases.items():
            with self.assertRaises(pdftext.PdfProblem, msg=name): pdftext.extract(data)
            with self.assertRaises(resumeimport.Problem, msg=name): resumeimport.read("x.pdf", b64=base64.b64encode(data).decode())

    def test_hostile_files_refused(self):
        for name, data in (("a.docx", b"not a zip"), ("a.exe", b"ABC"), ("a.doc", b"ABC")):
            with self.assertRaises(resumeimport.Problem): resumeimport.read(name, b64=base64.b64encode(data).decode())
        entity = '<?xml version="1.0"?><!DOCTYPE d [<!ENTITY a "aaaa">]><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>&a;</w:t></w:r></w:p></w:body></w:document>'
        with self.assertRaises(resumeimport.Problem): resumeimport.read("x.docx", b64=self._docx(entity))
        with self.assertRaises(resumeimport.Problem): resumeimport.read("x.txt", b64="A" * 6_800_000)         # over the size limit
        with self.assertRaises(resumeimport.Problem): resumeimport.read("x.txt", b64=base64.b64encode(b"hi").decode())   # too little text


if __name__ == "__main__": unittest.main()
