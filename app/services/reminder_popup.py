"""交互提醒弹窗（M3 / T10–T12）：常驻置顶窗口，只有点「确认知道了」才关闭。

由 `PopupNotifier` 以子进程拉起：`python -m app.services.reminder_popup ...`。
点「延后」会立即写回提醒策略，并弹出 agent 回复窗确认；到点后调度器会再次弹窗。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from app.services.reminder_actions import apply_reminder_action

BG = "#ffffff"
INK = "#101211"
MUTED = "#4b504c"
LINE = "#e3e5e1"
SOFT = "#f5f6f4"
CRIMSON = "#d93a2b"


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Andy 交互提醒弹窗")
    parser.add_argument("--db-path", required=True)
    parser.add_argument("--task-id", type=int, required=True)
    parser.add_argument("--task-title", required=True)
    parser.add_argument("--kind", choices=["截止提前", "闹铃"], required=True)
    parser.add_argument("--lead-minutes", default="")
    parser.add_argument("--title", required=True)
    parser.add_argument("--message", required=True)
    parser.add_argument("--sound", choices=["默认", "静音"], default="默认")
    return parser.parse_args(argv)


def _lead_minutes(raw: str) -> int | None:
    text = raw.strip()
    if not text:
        return None
    return int(text)


def _beep(sound: str) -> None:
    if sound == "静音":
        return
    try:
        import winsound

        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    except Exception:
        pass


def _place(window: Any, width: int, height: int, index: int = 0) -> None:
    window.update_idletasks()
    screen_w = window.winfo_screenwidth()
    screen_h = window.winfo_screenheight()
    offset = (index % 5) * 24
    x = max(12, screen_w - width - 32 - offset)
    y = max(12, screen_h - height - 80 - offset)
    window.geometry(f"{width}x{height}+{x}+{y}")


def _make_button(parent: Any, text: str, command: Any, *, primary: bool = False) -> Any:
    import tkinter as tk

    return tk.Button(
        parent,
        text=text,
        command=command,
        font=("Microsoft YaHei UI", 10),
        relief="flat",
        bd=0,
        padx=14,
        pady=8,
        cursor="hand2",
        bg=INK if primary else "#ffffff",
        fg="#ffffff" if primary else INK,
        activebackground="#2b2f2c" if primary else SOFT,
        activeforeground="#ffffff" if primary else INK,
        highlightthickness=1,
        highlightbackground=INK if primary else LINE,
    )


def _run_popup(args: argparse.Namespace) -> None:
    import tkinter as tk

    root = tk.Tk()
    root.title(args.title)
    root.configure(bg=BG)
    root.resizable(False, False)
    root.attributes("-topmost", True)

    outer = tk.Frame(root, bg=BG, padx=22, pady=18)
    outer.pack(fill="both", expand=True)

    accent = tk.Frame(outer, bg=INK, height=3)
    accent.pack(fill="x")

    header = tk.Label(
        outer,
        text=args.title,
        bg=BG,
        fg=INK,
        font=("Microsoft YaHei UI", 12, "bold"),
        anchor="w",
        pady=10,
    )
    header.pack(fill="x")

    body = tk.Label(
        outer,
        text=args.message,
        bg=BG,
        fg=INK,
        font=("Microsoft YaHei UI", 11),
        anchor="w",
        justify="left",
        wraplength=448,
    )
    body.pack(fill="x")

    hint = tk.Label(
        outer,
        text="点「确认知道了」后本轮提醒才结束；也可以延后，我会按新时间再弹一次。",
        bg=BG,
        fg=MUTED,
        font=("Microsoft YaHei UI", 9),
        anchor="w",
        justify="left",
        wraplength=448,
        pady=8,
    )
    hint.pack(fill="x")

    status = tk.Label(
        outer,
        text="",
        bg=BG,
        fg=CRIMSON,
        font=("Microsoft YaHei UI", 9),
        anchor="w",
        justify="left",
        wraplength=448,
    )
    status.pack(fill="x", pady=(0, 6))

    buttons = tk.Frame(outer, bg=BG)
    buttons.pack(fill="x", pady=(4, 0))

    action_buttons: list[Any] = []

    def blocked_close() -> None:
        status.configure(
            text="请点「确认知道了」关闭；想稍后再看，可以点「延后 10 分钟」或「延后 1 小时」。"
        )

    root.protocol("WM_DELETE_WINDOW", blocked_close)

    def set_busy(busy: bool) -> None:
        for button in action_buttons:
            button.configure(state="disabled" if busy else "normal")

    def call_action(action: str, snooze_minutes: int | None = None) -> None:
        set_busy(True)
        status.configure(fg=MUTED, text="正在更新提醒策略…")
        root.update_idletasks()
        try:
            result = apply_reminder_action(
                args.db_path,
                task_id=args.task_id,
                kind=args.kind,
                lead_minutes=_lead_minutes(args.lead_minutes),
                action=action,
                snooze_minutes=snooze_minutes,
            )
        except Exception as exc:
            status.configure(fg=CRIMSON, text=f"保存失败：{exc}")
            set_busy(False)
            return

        if not result.get("ok"):
            status.configure(fg=CRIMSON, text=str(result.get("message") or "操作失败"))
            set_busy(False)
            return

        if action == "确认":
            root.destroy()
            return

        # 延后成功：隐藏原提醒，弹出 agent 回复窗；点「确认」才结束
        show_reply(str(result.get("message") or "已调整提醒时间。"))

    def on_confirm() -> None:
        call_action("确认")

    def on_snooze_10() -> None:
        call_action("延后", 10)

    def on_snooze_60() -> None:
        call_action("延后", 60)

    def show_reply(message: str) -> None:
        root.withdraw()
        reply = tk.Toplevel(root)
        reply.title("Andy · 提醒已调整")
        reply.configure(bg=BG)
        reply.resizable(False, False)
        reply.attributes("-topmost", True)
        reply.protocol("WM_DELETE_WINDOW", lambda: None)

        frame = tk.Frame(reply, bg=BG, padx=22, pady=18)
        frame.pack(fill="both", expand=True)
        tk.Frame(frame, bg=INK, height=3).pack(fill="x")
        tk.Label(
            frame,
            text="Andy · 提醒已调整",
            bg=BG,
            fg=INK,
            font=("Microsoft YaHei UI", 12, "bold"),
            anchor="w",
            pady=10,
        ).pack(fill="x")
        tk.Label(
            frame,
            text=message,
            bg=BG,
            fg=INK,
            font=("Microsoft YaHei UI", 11),
            anchor="w",
            justify="left",
            wraplength=448,
        ).pack(fill="x")
        reply_hint = tk.Label(
            frame,
            text="点「确认」关闭这条回复；到新时间我会再弹一次提醒。",
            bg=BG,
            fg=MUTED,
            font=("Microsoft YaHei UI", 9),
            anchor="w",
            justify="left",
            wraplength=448,
            pady=8,
        )
        reply_hint.pack(fill="x")

        def close_reply() -> None:
            reply.destroy()
            root.destroy()

        button_row = tk.Frame(frame, bg=BG)
        button_row.pack(fill="x", pady=(4, 0))
        _make_button(button_row, "确认", close_reply, primary=True).pack(anchor="e")
        _place(reply, 500, 260)
        reply.lift()
        reply.focus_force()

    confirm_btn = _make_button(buttons, "确认知道了", on_confirm, primary=True)
    confirm_btn.pack(side="left")
    snooze10_btn = _make_button(buttons, "延后 10 分钟", on_snooze_10)
    snooze10_btn.pack(side="left", padx=(8, 0))
    snooze60_btn = _make_button(buttons, "延后 1 小时", on_snooze_60)
    snooze60_btn.pack(side="left", padx=(8, 0))
    action_buttons.extend([confirm_btn, snooze10_btn, snooze60_btn])

    _place(root, 500, 270, args.task_id)
    root.after(120, lambda: _beep(args.sound))
    root.lift()
    root.focus_force()
    root.mainloop()


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if not Path(args.db_path).exists():
        return 2
    _run_popup(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
