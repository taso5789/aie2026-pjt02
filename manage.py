"""日次データと講座マスタを編集し、新しい版のレポートをローカルに保存する。"""
import argparse
import csv
from datetime import date
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from build import render
from data02 import FILES, _master, _read_files, load_data

MASTER = "course_master.csv"
LABELS = {
    "course_id": "講座 ID",
    "course_name": "講座名",
    "landing_page": "LP パス",
    "term_id": "募集回 ID",
    "term_name": "募集回名",
    "recruitment_start": "募集開始日",
    "recruitment_end": "募集終了日",
    "course_start": "開講日",
    "target_applications": "目標申込数",
    "ad_budget_jpy": "広告予算（円）",
}
TARGET = "target_applications"


def replace_daily(files, source):
    """3 表をまとめて差し替える。更新元のマスタは取り込まない。"""
    return {MASTER: files[MASTER], **{
        name: (source / name).read_bytes() for name in FILES if name != MASTER
    }}


def edit_master(files, fields, term_id=None):
    """ID を指定した場合は目標のみ変更。新規の場合はマスタの列構成を引き継ぐ。"""
    terms = _master(files)
    reader = csv.DictReader(StringIO(files[MASTER].decode("utf-8-sig"), newline=""))
    header = reader.fieldnames
    rows = list(reader)
    values = {}
    for key in ([TARGET] if term_id is not None else header):
        value = fields.get(key, "").strip()
        if not value or value.startswith(("=", "+", "-", "@")) or "\n" in value or "\r" in value:
            raise ValueError(f"{LABELS.get(key, key)} の入力を確認してください。")
        if key in (TARGET, "ad_budget_jpy"):
            if not value.isascii() or not value.isdecimal() or (key == TARGET and int(value) < 1):
                raise ValueError("目標は 1 以上、予算は 0 以上の半角整数で入力してください。")
        if key in ("course_start", "recruitment_start", "recruitment_end"):
            try:
                if date.fromisoformat(value).isoformat() != value:
                    raise ValueError
            except ValueError as exc:
                raise ValueError(f"{LABELS[key]} を YYYY-MM-DD 形式で入力してください。") from exc
        values[key] = value

    if term_id is None:
        rows.append(values)
    else:
        if term_id not in terms:
            raise ValueError(f"募集回がありません（{term_id}）")
        for row in rows:
            if row["term_id"].strip() == term_id:
                row[TARGET] = values[TARGET]

    output = StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=header)
    writer.writeheader()
    writer.writerows(rows)
    updated = {**files, MASTER: output.getvalue().encode("utf-8")}
    _master(updated)  # ID の重複・募集期間の矛盾等があれば変更前の状態を保つ。
    return updated


def save_snapshot(files, parent):
    """検証と描画が済んだ新しいフォルダだけを残す。前の版には書き込まない。"""
    with TemporaryDirectory(dir=parent) as scratch:
        stage = Path(scratch) / "snapshot"
        stage.mkdir()
        for name in FILES:
            (stage / name).write_bytes(files[name])
        data = load_data(stage)
        if not any(term["days"] for term in data["terms"]):
            raise ValueError("募集期間に該当するデータがありません。")
        (stage / "dashboard.html").write_text(render(data), encoding="utf-8")
        target = parent / f"募集状況_{data['asOf']}_{Path(scratch).name[3:]}"
        if target.exists():
            raise FileExistsError("同名のフォルダが見つかりました。もう一度保存してください。")
        stage.rename(target)
    return target, data


def main():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="?", type=Path, help="CSV フォルダまたは配布 ZIP")
    args = parser.parse_args()
    root = tk.Tk()
    root.title("講座の募集状況 ｜ データ更新")
    frame = ttk.Frame(root, padding=18)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(4, weight=1)
    files = None
    dirty = False
    source_text = tk.StringVar(value="4 表を読み込むか、前回の保存フォルダを選んでください。")
    status = tk.StringVar(value="読み込み待ち")

    def heading(text, row):
        ttk.Label(frame, text=text, font=("Yu Gothic UI", 12, "bold")).grid(
            row=row, column=0, sticky="w", pady=(6, 6))
        bar = ttk.Frame(frame)
        bar.grid(row=row + 1, column=0, sticky="ew")
        return bar

    sources = heading("1　更新元を選択", 0)
    ttk.Label(sources, textvariable=source_text, wraplength=400).pack(side="right", padx=6)
    actions = heading("2　必要な変更を反映", 2)
    table = ttk.Treeview(frame, columns=("id", "name", "period", "target"),
                         show="headings", height=9, selectmode="browse")
    for column, title, width in [
        ("id", "募集回 ID", 135), ("name", "講座名", 180),
        ("period", "募集期間", 230), ("target", "目標申込数", 100)
    ]:
        table.heading(column, text=title)
        table.column(column, width=width, anchor="e" if column == "target" else "w")
    scroll = ttk.Scrollbar(frame, orient="vertical", command=table.yview)
    table.configure(yscrollcommand=scroll.set)
    table.grid(row=4, column=0, sticky="nsew", pady=10)
    scroll.grid(row=4, column=1, sticky="ns", pady=10)
    outputs = heading("3　検証して保存", 5)
    ttk.Label(outputs, text="元のファイルを残し、選んだ場所に 4 表と HTML をまとめて保存します。").pack(side="right")
    ttk.Separator(frame).grid(row=7, column=0, sticky="ew", pady=10)
    ttk.Label(frame, textvariable=status, foreground="#096c59", wraplength=650).grid(
        row=8, column=0, sticky="w")

    def confirm_leave():
        return not dirty or messagebox.askyesno("未保存の変更", "未保存の変更を破棄しますか？")

    def refresh(new_files, note, changed=True):
        nonlocal files, dirty
        terms = _master(new_files)
        files, dirty = new_files, changed
        table.delete(*table.get_children())
        for tid, term in terms.items():
            period = f"{term['recruitment_start']} 〜 {term['recruitment_end']}"
            table.insert("", "end", values=(tid, term["course_name"], period,
                                             f"{term[TARGET]:,}"))
        for button in controls:
            button.configure(state="normal")
        status.set(("未保存　" if dirty else "") + note)

    def open_source(path):
        if path and confirm_leave():
            refresh(_read_files(Path(path)), "マスタ読込済み。日次データは保存時に検証します。", False)
            source_text.set(str(path))

    def daily():
        path = filedialog.askdirectory(title="全期間を含む新しい日次 3 表のフォルダ", mustexist=True)
        if path:
            refresh(replace_daily(files, Path(path)), f"日次 3 表を差し替えました。更新元　{path}")

    def edit(adding):
        term_id = None
        if adding:
            keys = next(csv.reader(StringIO(files[MASTER].decode("utf-8-sig"))))
        else:
            if not table.selection():
                raise ValueError("目標を変更する募集回の行を選択してください。")
            term_id = table.set(table.selection()[0], "id")
            keys = [TARGET]
        dialog = tk.Toplevel(root)
        dialog.title("講座・募集回を追加" if adding else f"目標を変更 ｜ {term_id}")
        dialog.transient(root)
        dialog.grab_set()
        panel = ttk.Frame(dialog, padding=16)
        panel.pack(fill="both", expand=True)
        entries = {}
        for row, key in enumerate(keys):
            ttk.Label(panel, text=LABELS.get(key, key)).grid(row=row, column=0, sticky="w", pady=4)
            entry = ttk.Entry(panel, width=32)
            entry.grid(row=row, column=1, padx=12)
            entries[key] = entry
        if not adding:
            entries[TARGET].insert(0, str(_master(files)[term_id][TARGET]))
            entries[TARGET].selection_range(0, "end")
        entries[keys[0]].focus_set()
        tip = "日付は YYYY-MM-DD 形式。ID と LP は日次データに合わせます。" if adding else "1 以上の半角整数を入力します。"
        ttk.Label(panel, text=tip).grid(row=len(keys), columnspan=2, sticky="w", pady=10)

        def apply_edit():
            fields = {k: entry.get() for k, entry in entries.items()}
            refresh(edit_master(files, fields, term_id), "マスタを変更しました。保存すると反映されます。")
            table.see(table.get_children()[-1 if adding else list(_master(files)).index(term_id)])
            dialog.destroy()

        ttk.Button(panel, text="キャンセル", command=dialog.destroy).grid(row=len(keys)+1, column=0)
        ttk.Button(panel, text="反映", command=guard(apply_edit, dialog)).grid(
            row=len(keys)+1, column=1, sticky="e", padx=12)

    def save():
        nonlocal dirty
        path = filedialog.askdirectory(title="新規フォルダの保存先を選択", mustexist=True)
        if path:
            target, data = save_snapshot(files, Path(path))
            dirty = False
            source_text.set(str(target))
            note = f"{data['asOf']} 時点　募集 {len(data['terms'])} 回　欠測の記録 {len(data['warnings'])} 件"
            status.set("保存済み　" + note)
            messagebox.showinfo("保存しました", f"{note}\n\n{target}\n\ndashboard.html を開いて、基準日と欠測を確認してください。")

    def guard(action, parent=root):
        def run():
            try:
                action()
            except (OSError, ValueError, csv.Error, RuntimeError) as exc:
                messagebox.showerror("入力と保存先をご確認ください", str(exc), parent=parent)
        return run

    def button(bar, label, action, state="normal"):
        item = ttk.Button(bar, text=label, command=guard(action), state=state)
        item.pack(side="left", padx=(0, 8))
        return item

    button(sources, "CSV フォルダを選ぶ", lambda: open_source(filedialog.askdirectory(mustexist=True)))
    button(sources, "配布 ZIP を選ぶ", lambda: open_source(
        filedialog.askopenfilename(filetypes=[("ZIP", "*.zip")])))
    controls = [
        button(actions, "日次 3 表を更新", daily, "disabled"),
        button(actions, "目標を変更", lambda: edit(False), "disabled"),
        button(actions, "講座・募集回を追加", lambda: edit(True), "disabled"),
        button(outputs, "別フォルダに保存", save, "disabled"),
    ]
    root.protocol("WM_DELETE_WINDOW", lambda: root.destroy() if confirm_leave() else None)
    if args.source:
        guard(lambda: open_source(args.source))()
    root.mainloop()


if __name__ == "__main__":
    main()
