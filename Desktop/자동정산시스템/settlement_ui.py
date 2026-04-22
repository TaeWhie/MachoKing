from __future__ import annotations

import sys
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox

from settlement_system import analyze, parse_money_value, normalize_text


RANKS = ["DT", "GD", "RD", "ED", "DD", "SDD", "CDD", "PM", "IM"]


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_data_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS")) / "DATA"
    return get_base_dir() / "DATA"


class SettlementApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("자동 정산 시스템")
        self.root.geometry("980x700")
        self.root.minsize(860, 620)

        self.colors = {
            "bg": "#f2f6fb",
            "panel": "#ffffff",
            "primary": "#0f766e",
            "primary_soft": "#d9f5ef",
            "text": "#0f172a",
            "muted": "#475569",
            "accent": "#0ea5e9",
            "danger": "#b91c1c",
        }

        self.root.configure(bg=self.colors["bg"])
        self._configure_styles()
        self._build_ui()

    def _configure_styles(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")

        style.configure("Card.TFrame", background=self.colors["panel"], relief="flat")
        style.configure("Title.TLabel", background=self.colors["panel"], foreground=self.colors["text"], font=("맑은 고딕", 16, "bold"))
        style.configure("Label.TLabel", background=self.colors["panel"], foreground=self.colors["muted"], font=("맑은 고딕", 10))
        style.configure("Value.TLabel", background=self.colors["panel"], foreground=self.colors["text"], font=("맑은 고딕", 10, "bold"))

        style.configure(
            "Primary.TButton",
            background=self.colors["primary"],
            foreground="#ffffff",
            borderwidth=0,
            focusthickness=3,
            focuscolor="none",
            font=("맑은 고딕", 10, "bold"),
            padding=(14, 10),
        )
        style.map("Primary.TButton", background=[("active", "#0d9488")])

        style.configure(
            "Ghost.TButton",
            background="#e2e8f0",
            foreground=self.colors["text"],
            borderwidth=0,
            font=("맑은 고딕", 10),
            padding=(12, 9),
        )
        style.map("Ghost.TButton", background=[("active", "#cbd5e1")])

    def _build_ui(self) -> None:
        container = tk.Frame(self.root, bg=self.colors["bg"])
        container.pack(fill="both", expand=True, padx=20, pady=20)

        header = tk.Frame(container, bg=self.colors["bg"])
        header.pack(fill="x", pady=(0, 12))

        tk.Label(
            header,
            text="자동 정산 시스템",
            bg=self.colors["bg"],
            fg=self.colors["text"],
            font=("맑은 고딕", 24, "bold"),
        ).pack(anchor="w")
        tk.Label(
            header,
            text="직급과 NV를 입력하면 승급/유지 판정과 보상 내역을 즉시 계산합니다.",
            bg=self.colors["bg"],
            fg=self.colors["muted"],
            font=("맑은 고딕", 10),
        ).pack(anchor="w", pady=(4, 0))

        input_card = ttk.Frame(container, style="Card.TFrame", padding=16)
        input_card.pack(fill="x")

        ttk.Label(input_card, text="입력 정보", style="Title.TLabel").grid(row=0, column=0, sticky="w", columnspan=4)

        ttk.Label(input_card, text="현재 직급", style="Label.TLabel").grid(row=1, column=0, sticky="w", pady=(14, 4))
        self.rank_var = tk.StringVar(value="RD")
        self.rank_combo = ttk.Combobox(input_card, textvariable=self.rank_var, values=RANKS, state="readonly", width=12)
        self.rank_combo.grid(row=2, column=0, sticky="w")

        ttk.Label(input_card, text="NV", style="Label.TLabel").grid(row=1, column=1, sticky="w", padx=(18, 0), pady=(14, 4))
        self.nv_var = tk.StringVar()
        self.nv_entry = ttk.Entry(input_card, textvariable=self.nv_var, width=28)
        self.nv_entry.grid(row=2, column=1, sticky="w", padx=(18, 0))
        self.nv_entry.insert(0, "2500000")

        ttk.Label(
            input_card,
            text="예: 2500000, 250만, 1억 5000만",
            style="Label.TLabel",
        ).grid(row=3, column=1, sticky="w", padx=(18, 0), pady=(4, 0))

        btn_wrap = tk.Frame(input_card, bg=self.colors["panel"])
        btn_wrap.grid(row=2, column=2, sticky="e", padx=(20, 0))

        ttk.Button(btn_wrap, text="정산 계산", style="Primary.TButton", command=self.run_calculation).pack(side="left")
        ttk.Button(btn_wrap, text="초기화", style="Ghost.TButton", command=self.reset_inputs).pack(side="left", padx=(8, 0))

        input_card.grid_columnconfigure(2, weight=1)

        summary_card = ttk.Frame(container, style="Card.TFrame", padding=16)
        summary_card.pack(fill="x", pady=(12, 12))

        ttk.Label(summary_card, text="핵심 결과", style="Title.TLabel").grid(row=0, column=0, sticky="w", columnspan=2)

        self.badge_rank = self._make_badge(summary_card, "현재 직급", "-")
        self.badge_rank.grid(row=1, column=0, sticky="w", pady=(12, 0))

        self.badge_nv = self._make_badge(summary_card, "입력 NV", "-")
        self.badge_nv.grid(row=1, column=1, sticky="w", padx=(10, 0), pady=(12, 0))

        self.badge_judge = self._make_badge(summary_card, "판정", "-")
        self.badge_judge.grid(row=2, column=0, sticky="w", pady=(10, 0))

        self.badge_sales = self._make_badge(summary_card, "매출 장려금", "-")
        self.badge_sales.grid(row=2, column=1, sticky="w", padx=(10, 0), pady=(10, 0))

        detail_card = ttk.Frame(container, style="Card.TFrame", padding=16)
        detail_card.pack(fill="both", expand=True)

        ttk.Label(detail_card, text="상세 결과", style="Title.TLabel").pack(anchor="w")
        self.detail_canvas = tk.Canvas(detail_card, bg="#f8fafc", highlightthickness=0)
        self.detail_canvas.pack(fill="both", expand=True, pady=(10, 0), side="left")

        self.detail_scroll = ttk.Scrollbar(detail_card, orient="vertical", command=self.detail_canvas.yview)
        self.detail_scroll.pack(fill="y", side="right")
        self.detail_canvas.configure(yscrollcommand=self.detail_scroll.set)

        self.detail_body = tk.Frame(self.detail_canvas, bg="#f8fafc")
        self.detail_window = self.detail_canvas.create_window((0, 0), window=self.detail_body, anchor="nw")

        self.detail_body.bind(
            "<Configure>",
            lambda _: self.detail_canvas.configure(scrollregion=self.detail_canvas.bbox("all")),
        )
        self.detail_canvas.bind(
            "<Configure>",
            lambda e: self.detail_canvas.itemconfig(self.detail_window, width=e.width),
        )

        self._render_detail_cards("정산 계산을 실행하면 결과가 여기에 표시됩니다.")

    def _make_badge(self, parent: tk.Widget, title: str, value: str) -> tk.Frame:
        frame = tk.Frame(parent, bg=self.colors["primary_soft"], padx=12, pady=9)
        tk.Label(frame, text=title, bg=self.colors["primary_soft"], fg=self.colors["muted"], font=("맑은 고딕", 9)).pack(anchor="w")
        label = tk.Label(frame, text=value, bg=self.colors["primary_soft"], fg=self.colors["text"], font=("맑은 고딕", 11, "bold"))
        label.pack(anchor="w", pady=(2, 0))
        frame.value_label = label  # type: ignore[attr-defined]
        return frame

    def _set_badge(self, badge: tk.Frame, value: str) -> None:
        badge.value_label.configure(text=value)  # type: ignore[attr-defined]

    def reset_inputs(self) -> None:
        self.rank_var.set("RD")
        self.nv_var.set("")
        self._set_badge(self.badge_rank, "-")
        self._set_badge(self.badge_nv, "-")
        self._set_badge(self.badge_judge, "-")
        self._set_badge(self.badge_sales, "-")
        self._render_detail_cards("정산 계산을 실행하면 결과가 여기에 표시됩니다.")

    def _clear_detail_cards(self) -> None:
        for widget in self.detail_body.winfo_children():
            widget.destroy()

    def _parse_sections(self, text: str) -> list[tuple[str, list[str]]]:
        sections: list[tuple[str, list[str]]] = []
        current_title = "결과"
        current_items: list[str] = []

        for raw in text.splitlines():
            line = raw.strip()
            if not line:
                continue
            if line.startswith("[") and line.endswith("]"):
                if current_items:
                    sections.append((current_title, current_items))
                current_title = line.strip("[]")
                current_items = []
                continue
            current_items.append(line)

        if current_items:
            sections.append((current_title, current_items))

        if not sections:
            sections.append(("안내", [text.strip()]))
        return sections

    def _render_detail_cards(self, text: str) -> None:
        self._clear_detail_cards()
        sections = self._parse_sections(text)

        for title, items in sections:
            card = tk.Frame(self.detail_body, bg="#ffffff", padx=12, pady=12, highlightbackground="#e2e8f0", highlightthickness=1)
            card.pack(fill="x", padx=4, pady=6)

            tk.Label(
                card,
                text=title,
                bg="#ffffff",
                fg=self.colors["primary"],
                font=("맑은 고딕", 11, "bold"),
            ).pack(anchor="w")

            for item in items:
                body = item[2:].strip() if item.startswith("- ") else item
                key, sep, value = body.partition(":")
                row = tk.Frame(card, bg="#ffffff")
                row.pack(fill="x", pady=(6, 0))

                if sep:
                    tk.Label(
                        row,
                        text=key.strip(),
                        bg="#ffffff",
                        fg=self.colors["muted"],
                        font=("맑은 고딕", 9, "bold"),
                        width=24,
                        anchor="w",
                    ).pack(side="left")
                    tk.Label(
                        row,
                        text=value.strip(),
                        bg="#ffffff",
                        fg=self.colors["text"],
                        font=("맑은 고딕", 9),
                        anchor="w",
                        justify="left",
                        wraplength=560,
                    ).pack(side="left", fill="x", expand=True)
                else:
                    tk.Label(
                        row,
                        text=body,
                        bg="#ffffff",
                        fg=self.colors["text"],
                        font=("맑은 고딕", 9),
                        anchor="w",
                        justify="left",
                        wraplength=780,
                    ).pack(side="left", fill="x", expand=True)

    def run_calculation(self) -> None:
        rank = normalize_text(self.rank_var.get())
        nv_text = self.nv_var.get().strip()

        nv = parse_money_value(nv_text)
        if nv is None:
            messagebox.showerror("입력 오류", "NV를 숫자 또는 금액 형식으로 입력해주세요.\n예: 2500000, 250만")
            self.nv_entry.focus_set()
            return

        data_dir = get_data_dir()
        if not data_dir.exists():
            messagebox.showerror("데이터 오류", f"DATA 폴더를 찾을 수 없습니다.\n경로: {data_dir}")
            return

        try:
            result = analyze(rank, float(nv), data_dir)
        except Exception as exc:
            messagebox.showerror("실행 오류", f"정산 계산 중 오류가 발생했습니다.\n{exc}")
            return

        self._render_detail_cards(result)
        self._set_badge(self.badge_rank, rank)
        self._set_badge(self.badge_nv, f"{int(nv):,}원")

        judge = "판정 정보 확인"
        sales = "미적용"
        for line in result.splitlines():
            if (
                line.startswith("- 승급 판정:")
                or line.startswith("- 강등 판정:")
                or line.startswith("- 유지 판정:")
                or line.startswith("- 승급/유지 판정:")
            ):
                judge = line.split(":", 1)[1].strip()
            if line.startswith("- 매출 장려금:"):
                sales = "적용" if "적용 (" in line else "미적용"

        self._set_badge(self.badge_judge, judge)
        self._set_badge(self.badge_sales, sales)


def main() -> None:
    root = tk.Tk()
    app = SettlementApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
