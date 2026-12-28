import json, os, stat, sys, tempfile, unittest, zipfile, zlib
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from datetime import date
from archivecore.core import Archive, extract_pdf_text, run_ocr, tokenize


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.arc = Archive(os.path.join(self.tmp, "data"))

    def make(self, name, content):
        p = os.path.join(self.tmp, name)
        mode = "wb" if isinstance(content, bytes) else "w"
        with open(p, mode, **({} if mode == "wb" else {"encoding": "utf-8"})) as f:
            f.write(content)
        return p

    def test_import_txt_extracts_text(self):
        d = self.arc.import_file(self.make("合同.txt", "租房合同 月租三千"))
        self.assertFalse(d["duplicate"])
        self.assertIn("租房合同", d["text"])
        self.assertTrue(os.path.exists(os.path.join(self.arc.files_dir, d["stored_name"])))

    def test_duplicate_hash_detected(self):
        p = self.make("a.txt", "同一份内容")
        d1 = self.arc.import_file(p)
        p2 = self.make("b.txt", "同一份内容")
        d2 = self.arc.import_file(p2)
        self.assertTrue(d2["duplicate"])
        self.assertEqual(d1["id"], d2["id"])
        self.assertEqual(self.arc.stats()["documents"], 1)

    def test_import_missing_file(self):
        with self.assertRaises(ValueError):
            self.arc.import_file(os.path.join(self.tmp, "不存在.txt"))

    def test_pdf_crude_extract(self):
        stream = zlib.compress(b"BT (Hello Archive) Tj ET")
        pdf = (b"%PDF-1.4\n1 0 obj<</Length " + str(len(stream)).encode()
               + b"/Filter/FlateDecode>>stream\n" + stream + b"\nendstream endobj\n%%EOF")
        p = self.make("doc.pdf", pdf)
        self.assertIn("Hello Archive", extract_pdf_text(p))
        d = self.arc.import_file(p)
        self.assertIn("Hello", d["text"])

    def test_pdf_no_text_honest_status(self):
        d = self.arc.import_file(self.make("scan.pdf", b"%PDF-1.4 garbage no streams"))
        self.assertEqual(d["text"], "")
        self.assertIn("未提取到文本", d["text_status"])

    def test_ocr_missing_honest(self):
        text, status = run_ocr(self.make("x.png", b"\x89PNG"), ocr_cmd="/nonexistent/tesseract")
        self.assertIsNone(text)
        self.assertIn("未安装", status)
        arc = Archive(os.path.join(self.tmp, "d2"), ocr_cmd="/nonexistent/tesseract")
        d = arc.import_file(self.make("y.png", b"\x89PNG123"))
        self.assertEqual(d["text"], "")
        self.assertIn("未安装", d["text_status"])

    def test_ocr_fake_tesseract_real_subprocess(self):
        # 假 tesseract 用 .py 脚本：Windows 不能直接 exec 无扩展名 shell 脚本，
        # run_ocr 对 .py 以当前解释器调用，三平台同一真子进程路径。
        fake = self.make("fake-tesseract.py",
                         "import sys; sys.stdout.reconfigure(encoding='utf-8');"
                         " print('识别出的发票文字')\n")
        os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
        arc = Archive(os.path.join(self.tmp, "d3"), ocr_cmd=fake)
        d = arc.import_file(self.make("发票.png", b"\x89PNGfake"))
        self.assertIn("识别出的发票文字", d["text"])
        self.assertIn("OCR 完成", d["text_status"])

    def test_search_chinese_bigram_and_ranking(self):
        self.arc.import_file(self.make("发票报销.txt", "发票 发票 报销流程"))
        self.arc.import_file(self.make("纪要.txt", "提到了发票一次"))
        self.arc.import_file(self.make("无关.txt", "今天天气不错"))
        results = self.arc.search("发票")
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["title"], "发票报销")  # 标题+多次命中排前
        self.assertIn("发票", results[0]["snippet"])

    def test_search_english_and_tokenize(self):
        self.assertIn("发票", tokenize("发票报销 invoice"))
        self.arc.import_file(self.make("a.txt", "quarterly invoice report"))
        self.assertEqual(len(self.arc.search("invoice")), 1)
        self.assertEqual(self.arc.search("不存在词xyz"), [])

    def test_tags_type_correspondent_filter_update(self):
        d = self.arc.import_file(self.make("c.txt", "内容"), tags=["合同"],
                                 doc_type="合同", correspondent="某公司")
        self.assertEqual(len(self.arc.list_docs(tag="合同")), 1)
        self.assertEqual(len(self.arc.list_docs(doc_type="合同", correspondent="某公司")), 1)
        self.assertEqual(self.arc.list_docs(tag="财务"), [])
        self.arc.update_doc(d["id"], tags=["合同", "重要"], correspondent="另一家")
        self.assertEqual(self.arc.all_tags(), ["合同", "重要"])
        self.assertEqual(self.arc.all_correspondents(), ["另一家"])

    def test_rule_auto_tag_on_import(self):
        self.arc.add_rule("发票", field="any", add_tags=["财务"], set_type="发票")
        d = self.arc.import_file(self.make("一月发票.txt", "金额一百"))
        self.assertIn("财务", d["tags"])
        self.assertEqual(d["doc_type"], "发票")
        d2 = self.arc.import_file(self.make("普通.txt", "正文里有发票二字"))
        self.assertIn("财务", d2["tags"])  # content 也命中
        with self.assertRaises(ValueError):
            self.arc.add_rule("", field="any")

    def test_export_zip_contents_and_filter(self):
        self.arc.import_file(self.make("a.txt", "甲"), tags=["财务"])
        self.arc.import_file(self.make("b.txt", "乙"), tags=["其他"])
        dest = os.path.join(self.tmp, "out.zip")
        r = self.arc.export_zip(dest, tag="财务")
        self.assertEqual(r["count"], 1)
        with zipfile.ZipFile(dest) as z:
            names = z.namelist()
            self.assertIn("files/a.txt", names)
            meta = json.loads(z.read("metadata.json"))
            self.assertEqual(meta[0]["tags"], ["财务"])

    def test_delete_and_persistence_and_stats(self):
        d = self.arc.import_file(self.make("a.txt", "甲"), tags=["x"])
        arc2 = Archive(os.path.join(self.tmp, "data"))
        self.assertEqual(arc2.stats()["documents"], 1)
        arc2.delete_doc(d["id"])
        self.assertEqual(arc2.stats()["documents"], 0)
        self.assertFalse(os.path.exists(os.path.join(arc2.files_dir, d["stored_name"])))
        with self.assertRaises(KeyError):
            arc2.delete_doc(d["id"])

    def test_trash_restore_purge(self):
        d = self.arc.import_file(self.make("a.txt", "甲"), tags=["x"])
        self.arc.trash_doc(d["id"])
        self.assertEqual(self.arc.stats()["documents"], 0)
        self.assertEqual(self.arc.search("甲"), [])
        self.assertEqual(len(self.arc.list_trash()), 1)
        self.arc.restore_doc(d["id"])
        self.assertEqual(self.arc.stats()["documents"], 1)
        self.arc.trash_doc(d["id"]); self.arc.delete_doc(d["id"])
        self.assertEqual(self.arc.list_trash(), [])

    def test_favorite_notes_dates_custom_and_search(self):
        d = self.arc.import_file(self.make("合同.txt", "租房合同"))
        self.arc.update_doc(d["id"], favorite=True, notes="押金已付", doc_date="2026-01-01",
                            expiry_date="2026-12-31", custom_fields={"金额": "3000"})
        got = self.arc.get(d["id"])
        self.assertTrue(got["favorite"]); self.assertEqual(got["custom_fields"]["金额"], "3000")
        self.assertEqual(len(self.arc.list_docs(favorite=True)), 1)
        self.assertEqual(len(self.arc.search("押金")), 1)  # 备注可搜
        self.assertEqual(len(self.arc.search("3000")), 1)  # 自定义字段可搜
        with self.assertRaises(ValueError):
            self.arc.update_doc(d["id"], expiry_date="2026/12/31")
        self.arc.set_custom_field(d["id"], "金额", None)
        self.assertEqual(self.arc.get(d["id"])["custom_fields"], {})

    def test_expiring_and_untriaged(self):
        a = self.arc.import_file(self.make("a.txt", "甲"))
        b = self.arc.import_file(self.make("b.txt", "乙"), tags=["财务"])
        self.arc.update_doc(a["id"], expiry_date="2026-12-25")
        self.arc.update_doc(b["id"], expiry_date="2027-06-01")
        exp = self.arc.expiring(30, today=date(2026, 12, 23))
        self.assertEqual([d["id"] for d in exp], [a["id"]]); self.assertEqual(exp[0]["days_left"], 2)
        self.assertEqual([d["id"] for d in self.arc.untriaged()], [a["id"]])

    def test_saved_views(self):
        self.arc.import_file(self.make("发票.txt", "发票金额"), tags=["财务"])
        self.arc.import_file(self.make("纪要.txt", "会议"))
        self.arc.add_view("财务发票", query="发票", tag="财务")
        self.assertEqual(len(self.arc.run_view("财务发票")), 1)
        self.arc.add_view("财务发票", tag="财务")  # 同名覆盖
        self.assertEqual(len(self.arc.views()), 1)
        self.arc.delete_view("财务发票")
        with self.assertRaises(KeyError):
            self.arc.run_view("财务发票")

    def test_related_docs(self):
        a = self.arc.import_file(self.make("a.txt", "发票 报销 财务 金额"))
        self.arc.import_file(self.make("b.txt", "发票 报销 流程 财务"))
        self.arc.import_file(self.make("c.txt", "天气 晴朗 出游"))
        rel = self.arc.related(a["id"])
        self.assertEqual(rel[0]["title"], "b"); self.assertGreater(rel[0]["similarity"], 0)

    def test_import_dir_subdir_tags_and_duplicates(self):
        sub = os.path.join(self.tmp, "inbox", "2026发票"); os.makedirs(sub)
        with open(os.path.join(sub, "一月.txt"), "w", encoding="utf-8") as f: f.write("发票一")
        with open(os.path.join(self.tmp, "inbox", "说明.txt"), "w", encoding="utf-8") as f: f.write("说明")
        r = self.arc.import_dir(os.path.join(self.tmp, "inbox"))
        self.assertEqual(len(r["imported"]), 2); self.assertEqual(r["errors"], [])
        self.assertEqual(len(self.arc.list_docs(tag="2026发票")), 1)
        r2 = self.arc.import_dir(os.path.join(self.tmp, "inbox"))
        self.assertEqual(len(r2["duplicates"]), 2)

    def test_verify_detects_corrupt_and_missing(self):
        a = self.arc.import_file(self.make("a.txt", "甲"))
        b = self.arc.import_file(self.make("b.txt", "乙"))
        self.assertEqual(len(self.arc.verify()["ok"]), 2)
        with open(os.path.join(self.arc.files_dir, a["stored_name"]), "w",
                  encoding="utf-8") as f: f.write("篡改")
        os.remove(os.path.join(self.arc.files_dir, b["stored_name"]))
        v = self.arc.verify()
        self.assertEqual(v["corrupt"], [a["id"]]); self.assertEqual(v["missing"], [b["id"]])

    def test_bulk_update_atomic(self):
        a = self.arc.import_file(self.make("a.txt", "甲"), tags=["旧"])
        b = self.arc.import_file(self.make("b.txt", "乙"))
        self.arc.bulk_update([a["id"], b["id"]], add_tags=["财务"], remove_tags=["旧"], favorite=True)
        self.assertEqual(len(self.arc.list_docs(tag="财务", favorite=True)), 2)
        with self.assertRaises(KeyError):
            self.arc.bulk_update([a["id"], "不存在"], add_tags=["不该加上"])
        self.assertNotIn("不该加上", self.arc.get(a["id"])["tags"])

    def test_find_duplicates_fuzzy_never_deletes(self):
        self.arc.import_file(self.make("a.txt", "增值税发票 金额 1280 元 开票方 某科技有限公司 日期 2026年1月"))
        self.arc.import_file(self.make("b.txt", "增值税发票 金额 1280 元 开票方 某科技有限公司 日期 2026年1月 扫描件"))
        self.arc.import_file(self.make("c.txt", "完全不同的天气预报 明天晴天"))
        self.arc.import_file(self.make("d.bin", ""))
        r = self.arc.find_duplicates(60)
        self.assertEqual(len(r["fuzzy"]), 1); self.assertGreaterEqual(r["fuzzy"][0]["ratio"], 60)
        self.assertEqual(len(r["skipped_no_text"]), 1)
        self.assertEqual(self.arc.stats()["documents"], 4)  # 只报告不删
        with self.assertRaises(ValueError): self.arc.find_duplicates(0)

    TEMPLATE = ("invoice template header company address tax registration number payment terms "
                "bank account details thank you for your business please retain this document "
                "for your records total amount due currency issued signature stamp page")

    def test_duplicates_boilerplate_template_not_false_positive(self):
        # >=4 篇同模板、不同金额/编号/客户：原始相似度高，但样板降权后不应误报
        for i, (amt, no, name) in enumerate([(1280, "inv001", "alice"), (2560, "inv002", "bob"),
                                             (999, "inv003", "carol"), (4500, "inv004", "dave"),
                                             (730, "inv005", "erin")]):
            self.arc.import_file(self.make(f"inv{i}.txt", f"{self.TEMPLATE} {amt} {no} {name}"))
        r = self.arc.find_duplicates(85)
        self.assertTrue(r["boilerplate_applied"]); self.assertEqual(r["fuzzy"], [])
        low = self.arc.find_duplicates(30)["fuzzy"]  # 放低阈值看原始 vs 加权口径
        self.assertTrue(low)
        self.assertGreaterEqual(low[0]["similarity"], 85)       # raw 高（旧口径会误报）
        self.assertLess(low[0]["similarity_weighted"], 85)      # weighted 低
        self.assertGreater(low[0]["shared_boilerplate_tokens"], 0)
        self.assertEqual(self.arc.stats()["documents"], 5)  # 只报告不删

    def test_duplicates_boilerplate_true_near_duplicate_still_reported(self):
        # >=4 篇中真近重复（正文几乎相同仅小改）降权后仍须报出，且只有这一对
        body = " ".join(f"bodyword{i}" for i in range(30))
        docs = [f"{self.TEMPLATE} {body} 1280 inv001 alice",
                f"{self.TEMPLATE} {body} 1280 inv001 alice scanned",
                f"{self.TEMPLATE} 2560 inv002 bob",
                f"{self.TEMPLATE} 999 inv003 carol",
                f"{self.TEMPLATE} 4500 inv004 dave"]
        for i, content in enumerate(docs):
            self.arc.import_file(self.make(f"d{i}.txt", content))
        r = self.arc.find_duplicates(85)
        self.assertTrue(r["boilerplate_applied"])
        self.assertEqual(len(r["fuzzy"]), 1)
        self.assertEqual({r["fuzzy"][0]["a_title"], r["fuzzy"][0]["b_title"]}, {"d0", "d1"})
        self.assertGreaterEqual(r["fuzzy"][0]["similarity_weighted"], 85)
        self.assertGreater(r["fuzzy"][0]["shared_boilerplate_tokens"], 0)

    def test_duplicates_boilerplate_not_applied_below_four_docs(self):
        self.arc.import_file(self.make("a.txt", f"{self.TEMPLATE} 1280 inv001 alice"))
        self.arc.import_file(self.make("b.txt", f"{self.TEMPLATE} 2560 inv002 bob"))
        r = self.arc.find_duplicates(30)
        self.assertFalse(r["boilerplate_applied"])  # 有文本 <4 份明示未降权
        self.assertEqual(r["fuzzy"][0]["similarity_weighted"], r["fuzzy"][0]["similarity"])
        self.assertEqual(r["fuzzy"][0]["shared_boilerplate_tokens"], 0)


    # ---------- 规则对已有文档手动重跑 ----------
    def _index_bytes(self):
        with open(self.arc.path, "rb") as f:
            return f.read()

    def test_rules_apply_preview_does_not_write(self):
        d = self.arc.import_file(self.make("一月.txt", "增值税发票 金额一百"))
        self.arc.add_rule("发票", add_tags=["财务"], set_type="发票", set_correspondent="某公司")
        before = self._index_bytes()
        r = self.arc.apply_rules_to_existing()  # 默认 dry_run 预览
        self.assertTrue(r["dry_run"]); self.assertFalse(r["saved"])
        self.assertEqual((r["scanned"], r["matched"], r["changed"]), (1, 1, 1))
        c = r["changes"][0]
        self.assertEqual(c["added_tags"], ["财务"])
        self.assertEqual(c["type_change"], {"from": "", "to": "发票", "overwrite": False})
        self.assertEqual(c["correspondent_change"]["to"], "某公司")
        got = self.arc.get(d["id"])  # 预览不改内存也不写盘
        self.assertEqual((got["tags"], got["doc_type"], got["correspondent"]), ([], "", ""))
        self.assertEqual(self._index_bytes(), before)

    def test_rules_apply_yes_applies_and_no_change_no_write(self):
        d = self.arc.import_file(self.make("一月.txt", "增值税发票"))
        self.arc.add_rule("发票", add_tags=["财务"], set_type="发票")
        r = self.arc.apply_rules_to_existing(dry_run=False)
        self.assertTrue(r["applied"] and r["saved"]); self.assertEqual(r["changed"], 1)
        arc2 = Archive(os.path.join(self.tmp, "data"))  # 落盘可重读
        self.assertEqual(arc2.get(d["id"])["tags"], ["财务"])
        self.assertEqual(arc2.get(d["id"])["doc_type"], "发票")
        before = self._index_bytes()
        r2 = self.arc.apply_rules_to_existing(dry_run=False)  # 再跑无变化
        self.assertEqual(r2["changed"], 0); self.assertFalse(r2["saved"])
        self.assertEqual(r2["changes"], [])
        self.assertEqual(self._index_bytes(), before)  # 无变化不写盘

    def test_rules_apply_conservative_no_overwrite(self):
        d = self.arc.import_file(self.make("一月.txt", "增值税发票"),
                                 doc_type="凭证", correspondent="原公司")
        self.arc.add_rule("发票", add_tags=["财务"], set_type="发票", set_correspondent="新公司")
        r = self.arc.apply_rules_to_existing()
        c = r["changes"][0]
        self.assertEqual(c["added_tags"], ["财务"])  # 标签仍合并
        self.assertIsNone(c["type_change"]); self.assertIsNone(c["correspondent_change"])
        self.assertEqual({s["field"] for s in c["skipped"]}, {"doc_type", "correspondent"})
        self.assertEqual({s["existing"] for s in c["skipped"]}, {"凭证", "原公司"})
        self.arc.apply_rules_to_existing(dry_run=False)
        got = self.arc.get(d["id"])
        self.assertEqual((got["doc_type"], got["correspondent"]), ("凭证", "原公司"))
        self.assertEqual(got["tags"], ["财务"])

    def test_rules_apply_overwrite_covers_and_preview_marks(self):
        d = self.arc.import_file(self.make("一月.txt", "增值税发票"),
                                 doc_type="凭证", correspondent="原公司")
        self.arc.add_rule("发票", set_type="发票", set_correspondent="新公司")
        c = self.arc.apply_rules_to_existing(overwrite=True)["changes"][0]
        self.assertEqual(c["type_change"], {"from": "凭证", "to": "发票", "overwrite": True})
        self.assertEqual(c["correspondent_change"]["overwrite"], True)
        self.assertEqual(c["skipped"], [])
        self.arc.apply_rules_to_existing(dry_run=False, overwrite=True)
        got = self.arc.get(d["id"])
        self.assertEqual((got["doc_type"], got["correspondent"]), ("发票", "新公司"))

    def test_rules_apply_skips_trashed_and_counts(self):
        keep = self.arc.import_file(self.make("a.txt", "发票甲"))
        gone = self.arc.import_file(self.make("b.txt", "发票乙"))
        self.arc.add_rule("发票", add_tags=["财务"])
        self.arc.trash_doc(gone["id"])
        r = self.arc.apply_rules_to_existing(dry_run=False)
        self.assertEqual(r["skipped_trashed"], 1)
        self.assertEqual(r["skipped_trashed_ids"], [gone["id"]])
        self.assertEqual(r["scanned"], 1); self.assertEqual(r["changed"], 1)
        self.assertEqual(self.arc.get(keep["id"])["tags"], ["财务"])
        self.assertEqual(self.arc.get(gone["id"])["tags"], [])  # 回收站未被改

    def test_rules_apply_single_rule_and_invalid_params(self):
        d = self.arc.import_file(self.make("a.txt", "发票与合同"))
        self.arc.add_rule("发票", add_tags=["财务"])
        self.arc.add_rule("合同", add_tags=["法务"])
        r = self.arc.apply_rules_to_existing(rule_index=1, dry_run=False)
        self.assertEqual(r["rules_applied"], [1])
        self.assertEqual(self.arc.get(d["id"])["tags"], ["法务"])  # 只跑单条
        for bad in (2, -1, "0", 1.5, True):
            with self.assertRaises(ValueError):
                self.arc.apply_rules_to_existing(rule_index=bad)
        with self.assertRaises(ValueError):
            self.arc.apply_rules_to_existing(dry_run="yes")

    def test_rules_apply_cli_preview_then_yes_and_conflict(self):
        import contextlib, io
        from archivecore.cli import main
        d = self.arc.import_file(self.make("一月.txt", "增值税发票"), doc_type="凭证")
        self.arc.add_rule("发票", add_tags=["财务"], set_type="发票")
        base = ["--data-dir", os.path.join(self.tmp, "data"), "rules", "apply"]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(base), 0)  # 默认预览
        text = out.getvalue()
        self.assertIn("预览（未写入", text); self.assertIn("新增标签 财务", text)
        self.assertIn("跳过类型", text)  # 已有类型明示跳过
        self.assertEqual(self.arc.get(d["id"])["tags"], [])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(base + ["--yes"]), 0)
        self.assertIn("已应用", out.getvalue())
        arc2 = Archive(os.path.join(self.tmp, "data"))
        self.assertEqual(arc2.get(d["id"])["tags"], ["财务"])
        self.assertEqual(arc2.get(d["id"])["doc_type"], "凭证")  # CLI 默认保守
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(base + ["--dry-run", "--yes"]), 1)  # 冲突参数报错
            self.assertEqual(main(base + ["--index", "9", "--yes"]), 1)  # 非法规则号


if __name__ == "__main__":
    unittest.main()
