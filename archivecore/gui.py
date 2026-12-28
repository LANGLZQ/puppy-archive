"""tkinter GUI：文档列表+全文搜索+标签筛选+详情+导入/导出/删除确认。"""
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from .core import Archive, ocr_status

ACCENT = "#2e7d5b"


def run_gui(archive=None, smoke=False):
    arc = archive or Archive()
    root = tk.Tk(); root.title("小狗文档归档"); root.geometry("1080x640")
    top = ttk.Frame(root); top.pack(fill="x", padx=10, pady=8)
    ttk.Label(top, text="小狗文档归档", font=("", 16, "bold"), foreground=ACCENT).pack(side="left")
    status = tk.StringVar()
    ttk.Label(top, textvariable=status).pack(side="left", padx=12)
    row = ttk.Frame(root); row.pack(fill="x", padx=10)
    q = tk.StringVar(); tag = tk.StringVar(value="全部标签")
    ttk.Entry(row, textvariable=q, width=30).pack(side="left")
    tag_box = ttk.Combobox(row, textvariable=tag, values=["全部标签"], width=14, state="readonly")
    tag_box.pack(side="left", padx=4)
    body = ttk.Frame(root); body.pack(fill="both", expand=True, padx=10, pady=6)
    lst = tk.Listbox(body, width=44, font=("", 11)); lst.pack(side="left", fill="y")
    detail = tk.Text(body, wrap="word", font=("", 11)); detail.pack(side="left", fill="both", expand=True, padx=8)
    ids = []

    def refresh(*_):
        docs = arc.search(q.get(), tag=None if tag.get() == "全部标签" else tag.get())
        lst.delete(0, "end"); ids.clear()
        for d in docs:
            ids.append(d["id"])
            score = f"[{d['score']}分] " if q.get().strip() else ""
            lst.insert("end", f"{score}{'★' if d.get('favorite') else ''}{d['title']} [{d['doc_type'] or '-'}] {','.join(d['tags'])}")
        tag_box.configure(values=["全部标签"] + arc.all_tags())
        s = arc.stats()
        ocr = "OCR 已就绪" if ocr_status()["installed"] else "OCR 未安装 tesseract（图片将跳过识别）"
        status.set(f"共 {s['documents']} 份 · ★{s['favorites']} · 待整理 {s['untriaged']} · 30天到期 {s['expiring_30d']} · 回收站 {s['trashed']} · {ocr}")

    def show(_=None):
        if not lst.curselection():
            return
        d = arc.get(ids[lst.curselection()[0]])
        detail.delete("1.0", "end")
        detail.insert("end", f"{d['title']}（{d['id']}）\n原文件 {d['original_name']} · {d['size']} 字节 · "
                             f"导入于 {d['imported_at']}\n类型 {d['doc_type'] or '-'} · 对应方 {d['correspondent'] or '-'} · "
                             f"标签 {', '.join(d['tags']) or '-'}"
                             + (f"\n文档日期 {d['doc_date']}" if d.get('doc_date') else "")
                             + (f" · 到期 {d['expiry_date']}" if d.get('expiry_date') else "")
                             + (f"\n备注：{d['notes']}" if d.get('notes') else "")
                             + (f"\n自定义：{d['custom_fields']}" if d.get('custom_fields') else "")
                             + f"\n文本状态：{d['text_status']}\n\n"
                             + (d["text"] or "（无提取文本）"))

    def imp():
        paths = filedialog.askopenfilenames(title="选择要归档的文件")
        for path in paths:
            try:
                d = arc.import_file(path)
                if d["duplicate"]:
                    messagebox.showinfo("重复文件", f"{d['original_name']} 已在归档库中，未重复存。")
            except Exception as e:
                messagebox.showerror("导入失败", str(e))
        refresh()

    def exp():
        dest = filedialog.asksaveasfilename(defaultextension=".zip", filetypes=[("zip", "*.zip")])
        if dest:
            r = arc.export_zip(dest, tag=None if tag.get() == "全部标签" else tag.get())
            messagebox.showinfo("导出", f"已导出 {r['count']} 份到 {r['dest']}")

    def delete():
        if not lst.curselection():
            return
        doc_id = ids[lst.curselection()[0]]
        if messagebox.askyesno("移入回收站", f"把「{arc.get(doc_id)['title']}」移入回收站？之后可用 CLI restore 恢复。"):
            arc.trash_doc(doc_id); refresh(); detail.delete("1.0", "end")

    def favorite():
        if not lst.curselection():
            return
        d = arc.get(ids[lst.curselection()[0]])
        arc.update_doc(d["id"], favorite=not d.get("favorite")); refresh()

    for label, fn in [("搜索", refresh), ("导入文件…", imp), ("导出 zip", exp), ("收藏/取消", favorite), ("移入回收站", delete)]:
        ttk.Button(row, text=label, command=fn).pack(side="left", padx=3)
    q.trace_add("write", refresh); tag.trace_add("write", refresh)
    lst.bind("<<ListboxSelect>>", show)
    refresh()
    if smoke:
        root.update_idletasks(); root.update(); root.destroy(); return 0
    root.mainloop()
    return 0
