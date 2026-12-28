"""小狗文档归档核心：导入去重、文本提取、OCR 对接 tesseract、标签/类型/对应方、
全文倒排搜索（中文 bigram）、归档规则、导出 zip。OCR 没装诚实提示，绝不假装识别。
"""
import hashlib, json, math, os, re, shutil, subprocess, sys, uuid, zipfile, zlib
from collections import Counter
from datetime import date, datetime, timedelta

TEXT_EXTS = {".txt", ".md", ".csv", ".log", ".json", ".rst"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".gif"}


def _now():
    return datetime.now().isoformat(timespec="seconds")


def tokenize(text):
    """英文/数字词 + 中文 bigram（及单字）。"""
    text = (text or "").lower()
    tokens = re.findall(r"[a-z0-9]+", text)
    for run in re.findall(r"[一-鿿]+", text):
        tokens.extend(list(run))
        tokens.extend(run[i:i + 2] for i in range(len(run) - 1))
    return tokens


def extract_pdf_text(path):
    """标准库粗提取：解 FlateDecode 流，取 (...) Tj / [...] TJ 里的字符串。提取不到返回 ''。"""
    with open(path, "rb") as f:
        data = f.read()
    chunks = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        raw = m.group(1).strip(b"\r\n")
        try:
            raw = zlib.decompress(raw)
        except Exception:
            pass
        for s in re.findall(rb"\(((?:\\.|[^()\\])*)\)\s*(?:Tj|TJ|'|\")", raw):
            try:
                chunks.append(s.decode("utf-8", "replace").replace("\\(", "(").replace("\\)", ")"))
            except Exception:
                pass
        for arr in re.findall(rb"\[(.*?)\]\s*TJ", raw, re.S):
            for s in re.findall(rb"\(((?:\\.|[^()\\])*)\)", arr):
                chunks.append(s.decode("utf-8", "replace"))
    return " ".join(c for c in chunks if c.strip()).strip()


def _ocr_argv_prefix(cmd):
    """按脚本类型拼调用前缀：.py 用当前解释器、.bat/.cmd 经 cmd.exe、
    .sh 经 bash，其余直接执行。Windows 不能直接 exec 无扩展名脚本。"""
    low = str(cmd).lower()
    if low.endswith(".py"):
        return [sys.executable, str(cmd)]
    if low.endswith((".bat", ".cmd")):
        return [os.environ.get("COMSPEC", "cmd"), "/c", str(cmd)]
    if low.endswith(".sh"):
        return ["bash", str(cmd)]
    return [str(cmd)]


def ocr_status(ocr_cmd=None):
    cmd = ocr_cmd or shutil.which("tesseract")
    path_like = cmd and ("/" in str(cmd) or "\\" in str(cmd))
    return {"installed": bool(cmd) and not (path_like and not os.path.exists(cmd)),
            "path": cmd}


def run_ocr(path, ocr_cmd=None):
    """真调用本地 tesseract；没装返回 (None, 诚实提示)。"""
    cmd = ocr_cmd or shutil.which("tesseract")
    # 路径形态判断不能只看 os.sep：Windows 上 "/nonexistent/x" 不含反斜杠，
    # 旧判断会漏过并以 WinError 2 冒充“调用失败”而非“未安装”。
    if not cmd or (("/" in str(cmd) or "\\" in str(cmd))
                   and not os.path.exists(cmd)):
        return None, "未安装 tesseract，OCR 跳过（未识别）。安装后重新导入即可识别。"
    for lang in ("chi_sim+eng", "eng", None):
        args = _ocr_argv_prefix(cmd) + [path, "stdout"] + (["-l", lang] if lang else [])
        try:
            r = subprocess.run(args, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=120)
        except (FileNotFoundError, NotADirectoryError):
            return None, "未安装 tesseract，OCR 跳过（未识别）。安装后重新导入即可识别。"
        except Exception as e:
            return None, f"OCR 调用失败：{e}"
        if r.returncode == 0:
            return r.stdout.strip(), f"tesseract OCR 完成（语言 {lang or '默认'}）"
    return None, f"OCR 失败：{r.stderr.strip()[:200]}"


class Archive:
    def __init__(self, data_dir=None, ocr_cmd=None):
        self.data_dir = os.path.expanduser(data_dir or "~/.puppy-archive")
        self.files_dir = os.path.join(self.data_dir, "files")
        os.makedirs(self.files_dir, exist_ok=True)
        self.ocr_cmd = ocr_cmd
        self.path = os.path.join(self.data_dir, "index.json")
        self.data = {"docs": {}, "rules": [], "views": []}
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as f:
                self.data.update(json.load(f))
        self.data.setdefault("views", [])
        for doc in self.data["docs"].values():  # 旧库补新字段，向后兼容
            doc.setdefault("favorite", False); doc.setdefault("notes", "")
            doc.setdefault("doc_date", ""); doc.setdefault("expiry_date", "")
            doc.setdefault("custom_fields", {}); doc.setdefault("trashed_at", None)

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    # ---------- 导入 ----------
    def import_file(self, path, tags=None, doc_type="", correspondent="", title=None, run_ocr_flag=True):
        path = os.path.expanduser(path)
        if not os.path.isfile(path):
            raise ValueError(f"文件不存在：{path}")
        with open(path, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()
        for doc in self.data["docs"].values():
            if doc["hash"] == digest:
                return {**doc, "duplicate": True}  # 去重提示，不重复存
        ext = os.path.splitext(path)[1].lower()
        text, status = "", ""
        if ext in TEXT_EXTS:
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read()
            status = "文本直接提取"
        elif ext == ".pdf":
            text = extract_pdf_text(path)
            status = "PDF 粗提取成功" if text else "PDF 未提取到文本（可能是扫描件，需 OCR/外部工具，未假装识别）"
        elif ext in IMAGE_EXTS:
            if run_ocr_flag:
                ocr_text, status = run_ocr(path, self.ocr_cmd)
                text = ocr_text or ""
            else:
                status = "图片未做 OCR（已跳过）"
        else:
            status = f"不支持提取文本的格式 {ext or '(无扩展名)'}，仅存原件"
        doc_id = uuid.uuid4().hex[:12]
        safe_name = re.sub(r"[^\w.\-一-鿿]+", "_", os.path.basename(path))
        stored = f"{doc_id}_{safe_name}"
        shutil.copy2(path, os.path.join(self.files_dir, stored))
        doc = {"id": doc_id, "title": title or os.path.splitext(os.path.basename(path))[0],
               "original_name": os.path.basename(path), "stored_name": stored,
               "hash": digest, "size": os.path.getsize(path), "ext": ext,
               "tags": list(tags or []), "doc_type": doc_type, "correspondent": correspondent,
               "favorite": False, "notes": "", "doc_date": "", "expiry_date": "",
               "custom_fields": {}, "trashed_at": None,
               "text": text, "text_status": status, "imported_at": _now(), "duplicate": False}
        self._apply_rules(doc)
        self.data["docs"][doc_id] = doc
        self.save()
        return doc

    @staticmethod
    def _rule_matches(rule, doc):
        kw = rule["keyword"].lower()
        field = rule.get("field", "any")
        hay = {"filename": doc["original_name"].lower(), "content": doc["text"].lower(),
               "any": (doc["original_name"] + " " + doc["text"]).lower()}[field]
        return kw in hay

    def _apply_rules(self, doc):
        for rule in self.data["rules"]:
            if self._rule_matches(rule, doc):
                for t in rule.get("add_tags", []):
                    if t not in doc["tags"]:
                        doc["tags"].append(t)
                if rule.get("set_type") and not doc["doc_type"]:
                    doc["doc_type"] = rule["set_type"]
                if rule.get("set_correspondent") and not doc["correspondent"]:
                    doc["correspondent"] = rule["set_correspondent"]

    # ---------- 规则 ----------
    def add_rule(self, keyword, field="any", add_tags=None, set_type="", set_correspondent=""):
        if not (keyword or "").strip():
            raise ValueError("规则关键词不能为空")
        if field not in ("filename", "content", "any"):
            raise ValueError("field 只能 filename/content/any")
        rule = {"keyword": keyword.strip(), "field": field, "add_tags": list(add_tags or []),
                "set_type": set_type, "set_correspondent": set_correspondent}
        self.data["rules"].append(rule); self.save(); return rule

    def rules(self):
        return list(self.data["rules"])

    def delete_rule(self, index):
        if not (0 <= index < len(self.data["rules"])):
            raise KeyError(f"没有第 {index} 条规则")
        del self.data["rules"][index]; self.save()

    def apply_rules_to_existing(self, rule_index=None, dry_run=True, overwrite=False):
        """把归档规则手动重跑到已有文档（学 Paperless-ngx Workflows：新/改规则不自动
        改已有文档，须手动或 bulk edit 触发）。规则按顺序执行，标签合并新增；
        类型/对应方保守策略：默认只填空、不覆盖已有非空值（跳过项逐条记录），
        overwrite=True 才覆盖并在预览中标注 overwrite。回收站文档跳过并计数。
        dry_run=True（默认）只预览不写盘；dry_run=False 才写入，且无变化不写盘。
        rule_index=None 跑全部规则，整数只跑该条（0 起）。非法参数抛 ValueError。"""
        if not isinstance(dry_run, bool) or not isinstance(overwrite, bool):
            raise ValueError("dry_run/overwrite 须为布尔值")
        if rule_index is None:
            indices = list(range(len(self.data["rules"])))
        elif isinstance(rule_index, bool) or not isinstance(rule_index, int):
            raise ValueError(f"rule_index 须为整数或 None：{rule_index!r}")
        elif not 0 <= rule_index < len(self.data["rules"]):
            raise ValueError(f"没有第 {rule_index} 条规则（共 {len(self.data['rules'])} 条）")
        else:
            indices = [rule_index]
        selected = []
        for idx in indices:
            rule = self.data["rules"][idx]
            if not isinstance(rule, dict) or not str(rule.get("keyword") or "").strip():
                raise ValueError(f"第 {idx} 条规则关键词为空或格式非法")
            if rule.get("field", "any") not in ("filename", "content", "any"):
                raise ValueError(f"第 {idx} 条规则 field 非法：{rule.get('field')!r}")
            selected.append((idx, rule))

        trashed = [d for d in self.data["docs"].values() if d.get("trashed_at")]
        changes, matched, changed = [], 0, 0
        pending = []  # (doc, new_tags, new_type, new_correspondent)，dry_run 时不落
        for doc in self._active():
            tags, doc_type, correspondent = list(doc["tags"]), doc["doc_type"], doc["correspondent"]
            matched_rules, skipped, seen_skip = [], [], set()
            for idx, rule in selected:  # 按规则顺序执行，后条看到前条结果
                if not self._rule_matches(rule, doc):
                    continue
                matched_rules.append(idx)
                for t in rule.get("add_tags", []):
                    if t not in tags:
                        tags.append(t)
                for field_name, current, proposed in (
                        ("doc_type", doc_type, rule.get("set_type") or ""),
                        ("correspondent", correspondent, rule.get("set_correspondent") or "")):
                    if not proposed or proposed == current:
                        continue
                    if current and not overwrite:
                        key = (field_name, proposed)
                        if key not in seen_skip:
                            seen_skip.add(key)
                            skipped.append({"field": field_name, "existing": current,
                                            "proposed": proposed, "rule_index": idx,
                                            "reason": "已有非空值，默认不覆盖"})
                        continue
                    if field_name == "doc_type":
                        doc_type = proposed
                    else:
                        correspondent = proposed
            if not matched_rules:
                continue
            matched += 1
            added_tags = [t for t in tags if t not in doc["tags"]]

            def _change(old, new):
                return ({"from": old, "to": new, "overwrite": bool(old)}
                        if new != old else None)

            entry = {"id": doc["id"], "title": doc["title"],
                     "matched_rules": matched_rules, "added_tags": added_tags,
                     "type_change": _change(doc["doc_type"], doc_type),
                     "correspondent_change": _change(doc["correspondent"], correspondent),
                     "skipped": skipped}
            entry["will_change"] = bool(added_tags or entry["type_change"]
                                        or entry["correspondent_change"])
            if entry["will_change"]:
                changed += 1
                pending.append((doc, tags, doc_type, correspondent))
            if entry["will_change"] or skipped:
                changes.append(entry)

        saved = False
        if not dry_run and pending:
            for doc, tags, doc_type, correspondent in pending:
                doc["tags"], doc["doc_type"], doc["correspondent"] = tags, doc_type, correspondent
            self.save(); saved = True
        scanned = len(self._active())
        return {"dry_run": dry_run, "applied": not dry_run, "saved": saved,
                "overwrite": overwrite, "rule_index": rule_index,
                "rules_applied": indices, "scanned": scanned, "matched": matched,
                "changed": changed, "unchanged": scanned - changed,
                "skipped_trashed": len(trashed),
                "skipped_trashed_ids": [d["id"] for d in trashed],
                "changes": changes}

    # ---------- 文档管理 ----------
    def get(self, doc_id):
        if doc_id not in self.data["docs"]:
            raise KeyError(f"没有这个文档：{doc_id}")
        return self.data["docs"][doc_id]

    def list_docs(self, tag=None, doc_type=None, correspondent=None,
                  include_trashed=False, favorite=None):
        out = list(self.data["docs"].values())
        if not include_trashed:
            out = [d for d in out if not d.get("trashed_at")]
        if favorite is not None:
            out = [d for d in out if bool(d.get("favorite")) == favorite]
        if tag:
            out = [d for d in out if tag in d["tags"]]
        if doc_type:
            out = [d for d in out if d["doc_type"] == doc_type]
        if correspondent:
            out = [d for d in out if d["correspondent"] == correspondent]
        return sorted(out, key=lambda d: d["imported_at"], reverse=True)

    @staticmethod
    def _check_date(value, label):
        if value:
            try:
                date.fromisoformat(value)
            except ValueError:
                raise ValueError(f"{label} 须为 YYYY-MM-DD：{value}")
        return value or ""

    def update_doc(self, doc_id, title=None, tags=None, doc_type=None, correspondent=None,
                   favorite=None, notes=None, doc_date=None, expiry_date=None, custom_fields=None):
        doc = self.get(doc_id)
        if title is not None:
            doc["title"] = title
        if tags is not None:
            doc["tags"] = list(tags)
        if doc_type is not None:
            doc["doc_type"] = doc_type
        if correspondent is not None:
            doc["correspondent"] = correspondent
        if favorite is not None:
            doc["favorite"] = bool(favorite)
        if notes is not None:
            doc["notes"] = notes
        if doc_date is not None:
            doc["doc_date"] = self._check_date(doc_date, "文档日期")
        if expiry_date is not None:
            doc["expiry_date"] = self._check_date(expiry_date, "到期日期")
        if custom_fields is not None:
            if not isinstance(custom_fields, dict):
                raise ValueError("custom_fields 须为字典")
            doc["custom_fields"] = {str(k).strip(): str(v) for k, v in custom_fields.items()
                                    if str(k).strip()}
        self.save(); return doc

    def set_custom_field(self, doc_id, key, value=None):
        doc = self.get(doc_id)
        key = (key or "").strip()
        if not key:
            raise ValueError("自定义字段名不能为空")
        if value is None:
            doc["custom_fields"].pop(key, None)
        else:
            doc["custom_fields"][key] = str(value)
        self.save(); return doc

    def bulk_update(self, doc_ids, add_tags=None, remove_tags=None,
                    doc_type=None, correspondent=None, favorite=None):
        docs = [self.get(i) for i in doc_ids]  # 先全校验，避免改一半
        for doc in docs:
            for t in add_tags or []:
                if t not in doc["tags"]:
                    doc["tags"].append(t)
            doc["tags"] = [t for t in doc["tags"] if t not in (remove_tags or [])]
            if doc_type is not None:
                doc["doc_type"] = doc_type
            if correspondent is not None:
                doc["correspondent"] = correspondent
            if favorite is not None:
                doc["favorite"] = bool(favorite)
        self.save(); return docs

    # ---------- 回收站（软删除，可恢复） ----------
    def trash_doc(self, doc_id):
        doc = self.get(doc_id); doc["trashed_at"] = _now(); self.save(); return doc

    def restore_doc(self, doc_id):
        doc = self.get(doc_id); doc["trashed_at"] = None; self.save(); return doc

    def list_trash(self):
        return sorted([d for d in self.data["docs"].values() if d.get("trashed_at")],
                      key=lambda d: d["trashed_at"], reverse=True)

    def delete_doc(self, doc_id):
        """彻底删除（原件一并移除）；日常删除请用 trash_doc 可恢复。"""
        doc = self.get(doc_id)
        stored = os.path.join(self.files_dir, doc["stored_name"])
        if os.path.exists(stored):
            os.remove(stored)
        del self.data["docs"][doc_id]; self.save()

    def _active(self):
        return [d for d in self.data["docs"].values() if not d.get("trashed_at")]

    def all_tags(self):
        return sorted({t for d in self._active() for t in d["tags"]})

    def all_types(self):
        return sorted({d["doc_type"] for d in self._active() if d["doc_type"]})

    def all_correspondents(self):
        return sorted({d["correspondent"] for d in self._active() if d["correspondent"]})

    def untriaged(self):
        """收件箱：未打标签且未定类型的待整理文档。"""
        return [d for d in self.list_docs() if not d["tags"] and not d["doc_type"]]

    def expiring(self, days=30, today=None):
        today = today or date.today()
        horizon = today + timedelta(days=days)
        out = []
        for d in self._active():
            if d.get("expiry_date"):
                exp = date.fromisoformat(d["expiry_date"])
                if exp <= horizon:
                    out.append({**d, "days_left": (exp - today).days})
        return sorted(out, key=lambda d: d["expiry_date"])

    # ---------- 保存视图 / 智能组 ----------
    def add_view(self, name, query="", tag=None, doc_type=None, correspondent=None,
                 favorite_only=False):
        name = (name or "").strip()
        if not name:
            raise ValueError("视图名不能为空")
        view = {"name": name, "query": query or "", "tag": tag, "doc_type": doc_type,
                "correspondent": correspondent, "favorite_only": bool(favorite_only)}
        self.data["views"] = [v for v in self.data["views"] if v["name"] != name] + [view]
        self.save(); return view

    def views(self):
        return list(self.data["views"])

    def delete_view(self, name):
        before = len(self.data["views"])
        self.data["views"] = [v for v in self.data["views"] if v["name"] != name]
        if len(self.data["views"]) == before:
            raise KeyError(f"没有这个视图：{name}")
        self.save()

    def run_view(self, name):
        for v in self.data["views"]:
            if v["name"] == name:
                if v.get("query"):
                    docs = self.search(v["query"], v.get("tag"), v.get("doc_type"),
                                       v.get("correspondent"))
                else:
                    docs = self.list_docs(v.get("tag"), v.get("doc_type"), v.get("correspondent"))
                if v.get("favorite_only"):
                    docs = [d for d in docs if d.get("favorite")]
                return docs
        raise KeyError(f"没有这个视图：{name}")

    # ---------- 相关文档（词频重叠，非 AI，诚实标注） ----------
    def related(self, doc_id, limit=5):
        base = self.get(doc_id)
        def counter(d):
            return Counter(tokenize(d["title"] + " " + " ".join(d["tags"]) + " " + d["text"]))
        bc = counter(base); bnorm = math.sqrt(sum(c * c for c in bc.values())) or 1
        out = []
        for d in self._active():
            if d["id"] == doc_id:
                continue
            dc = counter(d); dnorm = math.sqrt(sum(c * c for c in dc.values())) or 1
            overlap = sum(bc[t] * dc[t] for t in bc.keys() & dc.keys())
            score = overlap / (bnorm * dnorm)
            if score > 0:
                out.append({**d, "similarity": round(score, 4)})
        return sorted(out, key=lambda d: -d["similarity"])[:limit]

    def find_duplicates(self, ratio=85.0):
        """模糊重复检测（学 Paperless-ngx document_fuzzy_match）：只报告、绝不自动删除。
        exact=同 SHA-256 分组；fuzzy=文本词集 Dice 相似度 >= ratio 的配对（重扫/OCR 略有差异也能抓）。
        样板（boilerplate）降权：有文本文档数 N>=4 时，文档频率 df 超过半数文档的词视为
        同模板样板词（如同格式发票的表头/条款），按 IDF 式权重
        w=ln((N+1)/(df+1))+0.1 计算加权 Dice（similarity_weighted），配对判定以加权为准，
        避免同模板不同金额/编号被样板文字误报；原始相似度 similarity/ratio 仍保留供复核。
        N<4 时样本太少不做降权：similarity_weighted=similarity 且 boilerplate_applied=False。
        无提取文本的文档无法模糊比对，如实计入 skipped_no_text，不冒充已查。"""
        if not 0 < ratio <= 100:
            raise ValueError("ratio 须在 (0, 100] 之间")
        docs = self._active()
        by_hash = {}
        for d in docs:
            by_hash.setdefault(d["hash"], []).append(d["id"])
        exact = [ids for ids in by_hash.values() if len(ids) > 1]
        token_sets = {d["id"]: set(tokenize(d["text"])) for d in docs}
        skipped = [d["id"] for d in docs if not token_sets[d["id"]]]
        usable = [d for d in docs if token_sets[d["id"]]]
        n = len(usable)
        boilerplate_applied = n >= 4
        df = Counter()
        if boilerplate_applied:
            for d in usable:
                df.update(token_sets[d["id"]])
        boilerplate = {t for t, c in df.items() if c > n / 2} if boilerplate_applied else set()

        def weight(tok):
            return math.log((n + 1) / (df[tok] + 1)) + 0.1

        fuzzy = []
        for i, a in enumerate(usable):
            for b in usable[i + 1:]:
                if a["hash"] == b["hash"]:
                    continue  # 已在 exact 里，不重复报
                sa, sb = token_sets[a["id"]], token_sets[b["id"]]
                shared = sa & sb
                score = 200.0 * len(shared) / (len(sa) + len(sb))
                if boilerplate_applied:
                    denom = sum(weight(t) for t in sa) + sum(weight(t) for t in sb)
                    weighted = 200.0 * sum(weight(t) for t in shared) / denom if denom else 0.0
                else:
                    weighted = score
                if weighted >= ratio:
                    fuzzy.append({"a": a["id"], "b": b["id"],
                                  "a_title": a["title"], "b_title": b["title"],
                                  "ratio": round(score, 1),
                                  "similarity": round(score, 1),
                                  "similarity_weighted": round(weighted, 1),
                                  "shared_boilerplate_tokens": len(shared & boilerplate),
                                  "boilerplate_applied": boilerplate_applied})
        fuzzy.sort(key=lambda x: -x["similarity_weighted"])
        return {"exact": exact, "fuzzy": fuzzy, "skipped_no_text": skipped,
                "boilerplate_applied": boilerplate_applied,
                "documents_with_text": n,
                "boilerplate_token_count": len(boilerplate)}

    # ---------- 文件夹批量导入 / 完整性校验 ----------
    def import_dir(self, path, recursive=True, tags=None, subdir_tags=True, run_ocr_flag=True):
        path = os.path.expanduser(path)
        if not os.path.isdir(path):
            raise ValueError(f"文件夹不存在：{path}")
        result = {"imported": [], "duplicates": [], "errors": []}
        for root, dirs, files in os.walk(path):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for name in sorted(files):
                if name.startswith("."):
                    continue
                full = os.path.join(root, name)
                extra = list(tags or [])
                if subdir_tags:
                    rel = os.path.relpath(root, path)
                    if rel != ".":
                        extra += [p for p in rel.split(os.sep) if p]
                try:
                    d = self.import_file(full, tags=extra, run_ocr_flag=run_ocr_flag)
                    result["duplicates" if d["duplicate"] else "imported"].append(d["id"])
                except Exception as e:
                    result["errors"].append({"path": full, "error": str(e)})
            if not recursive:
                break
        return result

    def verify(self):
        ok, missing, corrupt = [], [], []
        for d in self.data["docs"].values():
            stored = os.path.join(self.files_dir, d["stored_name"])
            if not os.path.exists(stored):
                missing.append(d["id"]); continue
            with open(stored, "rb") as f:
                digest = hashlib.sha256(f.read()).hexdigest()
            (ok if digest == d["hash"] else corrupt).append(d["id"])
        return {"ok": ok, "missing": missing, "corrupt": corrupt}

    # ---------- 全文搜索 ----------
    def search(self, query, tag=None, doc_type=None, correspondent=None):
        docs = self.list_docs(tag, doc_type, correspondent)
        q_tokens = tokenize(query)
        if not q_tokens:
            return [{**d, "score": 0, "snippet": d["text"][:80]} for d in docs]
        # 倒排索引
        index = {}
        for d in docs:
            fields = {"title": Counter(tokenize(d["title"] + " " + d["original_name"])),
                      "tag": Counter(tokenize(" ".join(d["tags"] + [d["doc_type"], d["correspondent"],
                                       d.get("notes", "")] +
                                       [f"{k} {v}" for k, v in d.get("custom_fields", {}).items()]))),
                      "text": Counter(tokenize(d["text"]))}
            for field, counter in fields.items():
                for tok, cnt in counter.items():
                    index.setdefault(tok, []).append((d["id"], field, cnt))
        weights = {"title": 3, "tag": 2, "text": 1}
        scores = Counter()
        for tok in q_tokens:
            for doc_id, field, cnt in index.get(tok, []):
                scores[doc_id] += weights[field] * cnt
        by_id = {d["id"]: d for d in docs}
        results = []
        for doc_id, score in scores.most_common():
            d = by_id[doc_id]
            snippet = d["text"][:80]
            low = d["text"].lower()
            for tok in q_tokens:
                pos = low.find(tok)
                if pos >= 0:
                    snippet = ("…" if pos > 30 else "") + d["text"][max(0, pos - 30):pos + 60] + "…"
                    break
            results.append({**d, "score": score, "snippet": snippet})
        return results

    # ---------- 导出/统计 ----------
    def export_zip(self, dest, tag=None, doc_type=None, correspondent=None):
        docs = self.list_docs(tag, doc_type, correspondent)
        dest = os.path.expanduser(dest)
        if os.path.dirname(dest):
            os.makedirs(os.path.dirname(dest), exist_ok=True)
        used = Counter(); meta = []
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
            for d in docs:
                name = re.sub(r"[\\/]+", "_", d["original_name"]).lstrip(".") or d["id"]
                used[name] += 1
                arc = name if used[name] == 1 else f"{os.path.splitext(name)[0]}-{used[name]}{os.path.splitext(name)[1]}"
                z.write(os.path.join(self.files_dir, d["stored_name"]), f"files/{arc}")
                meta.append({k: d.get(k) for k in ("id", "title", "original_name", "hash", "size",
                                                "tags", "doc_type", "correspondent", "imported_at",
                                                "favorite", "notes", "doc_date", "expiry_date",
                                                "custom_fields")})
            z.writestr("metadata.json", json.dumps(meta, ensure_ascii=False, indent=2))
        return {"dest": dest, "count": len(docs)}

    def stats(self):
        docs = self._active()
        return {"documents": len(docs), "total_size": sum(d["size"] for d in docs),
                "tags": self.all_tags(), "types": self.all_types(),
                "correspondents": self.all_correspondents(), "rules": len(self.data["rules"]),
                "with_text": sum(1 for d in docs if d["text"]),
                "favorites": sum(1 for d in docs if d.get("favorite")),
                "trashed": len(self.list_trash()), "views": len(self.data["views"]),
                "untriaged": len(self.untriaged()), "expiring_30d": len(self.expiring(30)),
                "ocr": ocr_status(self.ocr_cmd)}
