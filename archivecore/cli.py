import argparse, json, os, sys, tempfile, zipfile
from .core import Archive, ocr_status


def _demo():
    tmp = tempfile.mkdtemp(prefix="puppy-archive-demo-")
    arc = Archive(os.path.join(tmp, "data"))
    print(f"[演示] 临时目录 {tmp}")
    print("OCR 状态：", ocr_status(),
          "（没装会诚实提示跳过，不假装识别）" if not ocr_status()["installed"] else "")
    arc.add_rule("发票", field="any", add_tags=["财务"], set_type="发票")
    files = {"2026年1月发票.txt": "增值税发票 金额 1280 元 开票方 某科技有限公司",
             "租房合同.md": "# 租房合同\n甲方张三 乙方李四 月租 3000 元 租期一年",
             "会议纪要.txt": "讨论了发票报销流程和下季度预算"}
    for name, content in files.items():
        p = os.path.join(tmp, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(content)
        d = arc.import_file(p)
        print(f"导入 {name} -> id={d['id']} 标签={d['tags']} 类型={d['doc_type'] or '-'} 状态={d['text_status']}")
    dup = arc.import_file(os.path.join(tmp, "租房合同.md"))
    print("重复导入租房合同 -> duplicate =", dup["duplicate"], "（去重提示，不重复存）")
    print("搜索「发票」：")
    for r in arc.search("发票"):
        print(f"  [{r['score']}分] {r['title']} 标签={r['tags']} 摘要：{r['snippet']}")
    print("按标签「财务」筛选：", [d["title"] for d in arc.list_docs(tag="财务")])
    out = os.path.join(tmp, "导出.zip")
    print("导出全部：", arc.export_zip(out), "zip 内容：", zipfile.ZipFile(out).namelist())
    arc.add_view("财务待看", query="发票", tag="财务")
    print("保存视图「财务待看」：", [d["title"] for d in arc.run_view("财务待看")])
    first = arc.list_docs()[0]
    print("相关文档：", [(d["title"], d["similarity"]) for d in arc.related(first["id"])])
    arc.update_doc(first["id"], favorite=True, expiry_date="2026-12-31", custom_fields={"金额": "1280"})
    print("30天内到期/已过期：", [(d["title"], d["days_left"]) for d in arc.expiring(3650)])
    print("完整性校验：", {k: len(v) for k, v in arc.verify().items()})
    arc.trash_doc(first["id"]); print("移入回收站后文档数：", arc.stats()["documents"], "回收站：", len(arc.list_trash()))
    arc.restore_doc(first["id"]); print("恢复后文档数：", arc.stats()["documents"])
    print("统计：", json.dumps(arc.stats(), ensure_ascii=False))
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="puppy-archive", description="小狗文档归档")
    p.add_argument("--data-dir")
    sub = p.add_subparsers(dest="cmd")
    g = sub.add_parser("gui"); g.add_argument("--smoke", action="store_true")
    sub.add_parser("demo"); sub.add_parser("version"); sub.add_parser("stats"); sub.add_parser("ocr-status")
    i = sub.add_parser("import"); i.add_argument("path")
    i.add_argument("--tags", default=""); i.add_argument("--type", default="", dest="doc_type")
    i.add_argument("--correspondent", default=""); i.add_argument("--title")
    i.add_argument("--no-ocr", action="store_true")
    q = sub.add_parser("list"); q.add_argument("--tag"); q.add_argument("--type", dest="doc_type"); q.add_argument("--correspondent")
    q = sub.add_parser("search"); q.add_argument("query"); q.add_argument("--tag"); q.add_argument("--type", dest="doc_type")
    q = sub.add_parser("show"); q.add_argument("id")
    q = sub.add_parser("update"); q.add_argument("id"); q.add_argument("--title")
    q.add_argument("--tags"); q.add_argument("--type", dest="doc_type"); q.add_argument("--correspondent")
    q.add_argument("--favorite", action="store_true"); q.add_argument("--no-favorite", action="store_true")
    q.add_argument("--notes"); q.add_argument("--doc-date"); q.add_argument("--expiry")
    q.add_argument("--custom", action="append", default=[], help="键=值，可重复")
    q = sub.add_parser("delete"); q.add_argument("id"); q.add_argument("--yes", action="store_true", help="确认删除原件")
    r = sub.add_parser("rules"); rs = r.add_subparsers(dest="rcmd")
    rs.add_parser("list")
    q = rs.add_parser("add"); q.add_argument("--keyword", required=True)
    q.add_argument("--field", default="any", choices=["filename", "content", "any"])
    q.add_argument("--tags", default=""); q.add_argument("--type", default="", dest="doc_type")
    q.add_argument("--correspondent", default="")
    q = rs.add_parser("delete"); q.add_argument("index", type=int)
    q = rs.add_parser("apply", help="把规则手动重跑到已有文档（默认只预览，--yes 才写入）")
    q.add_argument("--index", "--rule", type=int, default=None, dest="rule_index",
                   help="只重跑第 N 条规则（0 起），不填=全部")
    q.add_argument("--dry-run", action="store_true", help="只预览不写入（默认行为）")
    q.add_argument("--yes", action="store_true", help="确认写入（不加只预览）")
    q.add_argument("--overwrite", action="store_true",
                   help="覆盖已有非空类型/对应方（默认保守只填空）")
    q = sub.add_parser("import-dir"); q.add_argument("path"); q.add_argument("--tags", default="")
    q.add_argument("--no-recursive", action="store_true"); q.add_argument("--no-subdir-tags", action="store_true")
    q.add_argument("--no-ocr", action="store_true")
    for name in ("trash", "restore", "purge", "related"):
        q = sub.add_parser(name); q.add_argument("id")
        if name == "purge": q.add_argument("--yes", action="store_true")
    sub.add_parser("list-trash"); sub.add_parser("verify"); sub.add_parser("untriaged")
    q = sub.add_parser("duplicates", help="模糊重复检测（只报告不删除）"); q.add_argument("--ratio", type=float, default=85.0)
    q = sub.add_parser("expiring"); q.add_argument("--days", type=int, default=30)
    q = sub.add_parser("bulk"); q.add_argument("ids", nargs="+")
    q.add_argument("--add-tags", default=""); q.add_argument("--remove-tags", default="")
    q.add_argument("--type", dest="doc_type"); q.add_argument("--correspondent")
    q.add_argument("--favorite", action="store_true")
    v = sub.add_parser("views"); vs = v.add_subparsers(dest="vcmd")
    vs.add_parser("list")
    q = vs.add_parser("add"); q.add_argument("name"); q.add_argument("--query", default="")
    q.add_argument("--tag"); q.add_argument("--type", dest="doc_type"); q.add_argument("--correspondent")
    q.add_argument("--favorite-only", action="store_true")
    q = vs.add_parser("run"); q.add_argument("name")
    q = vs.add_parser("delete"); q.add_argument("name")
    e = sub.add_parser("export"); e.add_argument("dest")
    e.add_argument("--tag"); e.add_argument("--type", dest="doc_type"); e.add_argument("--correspondent")
    a = p.parse_args(argv)
    try:
        if a.cmd == "demo":
            return _demo()
        if a.cmd == "version":
            print("puppy-archive 1.0.0"); return 0
        if a.cmd == "ocr-status":
            st = ocr_status()
            print("tesseract 已安装：" + st["path"] if st["installed"]
                  else "tesseract 未安装：图片 OCR 将跳过并诚实提示（不会假装识别）。"
                       "安装：Windows 用 UB-Mannheim 版 / macOS brew install tesseract tesseract-lang / "
                       "Linux apt install tesseract-ocr tesseract-ocr-chi-sim")
            return 0
        arc = Archive(a.data_dir)
        if a.cmd in (None, "gui"):
            from .gui import run_gui
            return run_gui(arc, smoke=getattr(a, "smoke", False))
        elif a.cmd == "import":
            d = arc.import_file(a.path, [t.strip() for t in a.tags.split(",") if t.strip()],
                                a.doc_type, a.correspondent, a.title, run_ocr_flag=not a.no_ocr)
            print(("【重复文件，已有归档】" if d["duplicate"] else "已导入 ")
                  + f"{d['title']} id={d['id']} 标签={d['tags']} 类型={d['doc_type'] or '-'} 状态={d['text_status']}")
        elif a.cmd == "list":
            for d in arc.list_docs(a.tag, a.doc_type, a.correspondent):
                print(f"{d['id']} {'★' if d.get('favorite') else ''}{d['title']} [{d['doc_type'] or '-'}] 标签={','.join(d['tags']) or '-'} "
                      f"对应方={d['correspondent'] or '-'} {d['size']}字节")
        elif a.cmd == "search":
            for r in arc.search(a.query, a.tag, a.doc_type):
                print(f"[{r['score']}分] {r['id']} {r['title']} 摘要：{r['snippet']}")
        elif a.cmd == "show":
            d = arc.get(a.id)
            print(json.dumps({k: v for k, v in d.items() if k != "text"}, ensure_ascii=False, indent=2))
            print("---- 文本 ----\n" + (d["text"][:2000] or "（无提取文本）" + d["text_status"]))
        elif a.cmd == "update":
            tags = [t.strip() for t in a.tags.split(",") if t.strip()] if a.tags is not None else None
            custom = None
            if a.custom:
                custom = dict(arc.get(a.id).get("custom_fields", {}))
                for kv in a.custom:
                    if "=" not in kv: raise ValueError(f"--custom 须为 键=值：{kv}")
                    k, val = kv.split("=", 1); custom[k.strip()] = val
            fav = True if a.favorite else (False if a.no_favorite else None)
            d = arc.update_doc(a.id, a.title, tags, a.doc_type, a.correspondent, favorite=fav,
                               notes=a.notes, doc_date=a.doc_date, expiry_date=a.expiry,
                               custom_fields=custom)
            print("已更新", d["id"], d["title"], d["tags"], "收藏" if d["favorite"] else "",
                  d["custom_fields"] or "")
        elif a.cmd == "delete":
            if not a.yes:
                print("删除会移除归档库中的原件，确认请加 --yes", file=sys.stderr); return 1
            arc.delete_doc(a.id); print("已删除", a.id)
        elif a.cmd == "rules":
            if a.rcmd == "add":
                print("已添加规则", arc.add_rule(a.keyword, a.field,
                      [t.strip() for t in a.tags.split(",") if t.strip()], a.doc_type, a.correspondent))
            elif a.rcmd == "delete":
                arc.delete_rule(a.index); print("已删除规则", a.index)
            elif a.rcmd == "apply":
                if a.dry_run and a.yes:
                    print("错误： --dry-run 与 --yes 不能同时使用", file=sys.stderr); return 1
                r = arc.apply_rules_to_existing(rule_index=a.rule_index,
                                                dry_run=not a.yes, overwrite=a.overwrite)
                labels = {"doc_type": "类型", "correspondent": "对应方"}
                for c in r["changes"]:
                    parts = []
                    if c["added_tags"]:
                        parts.append("新增标签 " + ",".join(c["added_tags"]))
                    for key, label in (("type_change", "类型"), ("correspondent_change", "对应方")):
                        ch = c[key]
                        if ch:
                            parts.append(f"{label} {ch['from'] or '(空)'} -> {ch['to']}"
                                         + ("（覆盖已有值）" if ch["overwrite"] else "（填空）"))
                    for s in c["skipped"]:
                        parts.append(f"跳过{labels[s['field']]}：已有「{s['existing']}」，"
                                     f"规则拟设「{s['proposed']}」，默认不覆盖（加 --overwrite 才覆盖）")
                    print(f"{c['id']} {c['title']} [命中规则 {c['matched_rules']}] "
                          + "；".join(parts))
                if not r["changes"]:
                    print("无文档将变更。")
                verb = "预览（未写入，加 --yes 才写入）" if r["dry_run"] else "已应用"
                print(f"{verb}：扫描 {r['scanned']} 份，命中 {r['matched']} 份，"
                      f"{'将变更' if r['dry_run'] else '已变更'} {r['changed']} 份，"
                      f"无变化 {r['unchanged']} 份，回收站跳过 {r['skipped_trashed']} 份"
                      + ("；无变化，未写盘" if not r["dry_run"] and not r["saved"] else ""))
            else:
                for idx, rule in enumerate(arc.rules()):
                    print(idx, json.dumps(rule, ensure_ascii=False))
        elif a.cmd == "import-dir":
            r = arc.import_dir(a.path, recursive=not a.no_recursive,
                               tags=[t.strip() for t in a.tags.split(",") if t.strip()],
                               subdir_tags=not a.no_subdir_tags, run_ocr_flag=not a.no_ocr)
            print(f"批量导入：新导入 {len(r['imported'])}，重复跳过 {len(r['duplicates'])}，失败 {len(r['errors'])}")
            for e in r["errors"]: print("  失败", e["path"], e["error"])
        elif a.cmd == "trash":
            arc.trash_doc(a.id); print("已移入回收站（可 restore 恢复）", a.id)
        elif a.cmd == "restore":
            arc.restore_doc(a.id); print("已恢复", a.id)
        elif a.cmd == "list-trash":
            for d in arc.list_trash(): print(d["id"], d["title"], "删除于", d["trashed_at"])
        elif a.cmd == "purge":
            if not a.yes:
                print("彻底删除不可恢复，确认请加 --yes", file=sys.stderr); return 1
            arc.delete_doc(a.id); print("已彻底删除", a.id)
        elif a.cmd == "related":
            for d in arc.related(a.id): print(f"[{d['similarity']}] {d['id']} {d['title']}")
        elif a.cmd == "duplicates":
            r = arc.find_duplicates(a.ratio)
            print(f"完全相同（同哈希）{len(r['exact'])} 组：{r['exact']}")
            print("样板降权：" + (f"已启用（有文本 {r['documents_with_text']} 份，样板词 {r['boilerplate_token_count']} 个，判定以加权相似度为准）"
                                   if r["boilerplate_applied"] else
                                   f"未启用（有文本 {r['documents_with_text']} 份 <4，加权相似度=原始相似度）"))
            for f in r["fuzzy"]:
                print(f"[原始相似 {f['similarity']}% / 加权相似 {f['similarity_weighted']}% / "
                      f"共享样板词 {f['shared_boilerplate_tokens']} 个] "
                      f"{f['a']} {f['a_title']} <-> {f['b']} {f['b_title']}")
            print(f"模糊重复 {len(r['fuzzy'])} 对；无文本无法比对 {len(r['skipped_no_text'])} 份。只报告，未删除任何文档。")
        elif a.cmd == "verify":
            r = arc.verify(); print(f"校验：正常 {len(r['ok'])}，原件缺失 {r['missing']}，哈希不符 {r['corrupt']}")
        elif a.cmd == "untriaged":
            for d in arc.untriaged(): print(d["id"], d["title"], "（待整理：无标签无类型）")
        elif a.cmd == "expiring":
            for d in arc.expiring(a.days): print(d["id"], d["title"], "到期", d["expiry_date"], f"剩 {d['days_left']} 天")
        elif a.cmd == "bulk":
            docs = arc.bulk_update(a.ids,
                add_tags=[t.strip() for t in a.add_tags.split(",") if t.strip()],
                remove_tags=[t.strip() for t in a.remove_tags.split(",") if t.strip()],
                doc_type=a.doc_type, correspondent=a.correspondent,
                favorite=True if a.favorite else None)
            print(f"已批量更新 {len(docs)} 份")
        elif a.cmd == "views":
            if a.vcmd == "add":
                print("已保存视图", arc.add_view(a.name, a.query, a.tag, a.doc_type,
                                                  a.correspondent, a.favorite_only))
            elif a.vcmd == "delete":
                arc.delete_view(a.name); print("已删除视图", a.name)
            elif a.vcmd == "run":
                for d in arc.run_view(a.name): print(d["id"], d["title"], d["tags"])
            else:
                for v in arc.views(): print(json.dumps(v, ensure_ascii=False))
        elif a.cmd == "export":
            print(arc.export_zip(a.dest, a.tag, a.doc_type, a.correspondent))
        elif a.cmd == "stats":
            print(json.dumps(arc.stats(), ensure_ascii=False, indent=2))
    except (ValueError, KeyError, OSError) as e:
        print("错误：", e, file=sys.stderr); return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
