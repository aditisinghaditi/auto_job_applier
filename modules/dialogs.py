# Author:     Aditi
# GitHub:     https://github.com/aditisinghaditi/auto_job_applier
# Copyright (C) 2026 Aditi
# License:    GNU Affero General Public License v3.0 (part of a fork of
#             https://github.com/GodsScion/Auto_job_applier_linkedIn)

'''
Native pop-up dialogs that don't crash.

pyautogui.alert / confirm use Tkinter. On macOS the system Python 3.9 ships a deprecated Tk that aborts
the whole process ("Tcl_FindHashEntry on deleted table") after the first dialog. On macOS we use
AppleScript dialogs via `osascript` instead; elsewhere the original pyautogui functions are kept.

Call `install()` once, right after `import pyautogui` and before any `from pyautogui import confirm`.
'''
from __future__ import annotations

import subprocess
import sys


def _esc(s) -> str:
    return str(s).replace("\\", "\\\\").replace('"', '\\"')


def _osascript_dialog(text, title, buttons: list[str]) -> str | None:
    buttons = [str(b) for b in buttons][:3] or ["OK"]          # AppleScript allows max 3 buttons
    btns = ", ".join(f'"{_esc(b)}"' for b in buttons)
    script = (f'tell application "System Events" to activate\n'
              f'tell application "System Events" to display dialog "{_esc(text)}" with title "{_esc(title)}" '
              f'buttons {{{btns}}} default button "{_esc(buttons[-1])}"')
    try:
        out = subprocess.run(["osascript", "-e", script], capture_output=True, text=True).stdout
    except Exception:
        out = ""
    if "button returned:" in out:
        return out.split("button returned:", 1)[1].strip()
    # dialog failed / dismissed -> fall back to the terminal
    return _terminal_dialog(text, title, buttons)


def _terminal_dialog(text, title, buttons: list[str]) -> str | None:
    print(f"\n==== {title} ====\n{text}")
    if len(buttons) == 1:
        try: input(f"Press Enter to {buttons[0]}...")
        except EOFError: pass
        return buttons[0]
    for i, b in enumerate(buttons, 1):
        print(f"  {i}. {b}")
    while True:
        try: choice = input("Choose a number: ").strip()
        except EOFError: return buttons[-1]
        if choice.isdigit() and 1 <= int(choice) <= len(buttons):
            return buttons[int(choice) - 1]


def alert(text="", title="", button="OK", **_) -> str:
    return _osascript_dialog(text, title, [button])


def confirm(text="", title="", buttons=("OK", "Cancel"), **_) -> str | None:
    return _osascript_dialog(text, title, list(buttons))


def install() -> None:
    if sys.platform != "darwin":
        return
    import pyautogui
    pyautogui.alert = alert
    pyautogui.confirm = confirm
    try:
        import pymsgbox
        pymsgbox.alert = alert
        pymsgbox.confirm = confirm
    except ImportError:
        pass


def ask_text(question: str, default: str = "", title: str = "New application question") -> str | None:
    '''Text box prefilled with `default`. Returns the typed answer, or None if the user chose "Skip".'''
    if sys.platform == "darwin":
        script = (f'tell application "System Events" to activate\n'
                  f'tell application "System Events" to display dialog "{_esc(question)}\\n\\n(Your answer is saved and reused for this question.)" '
                  f'with title "{_esc(title)}" default answer "{_esc(default)}" buttons {{"Skip", "Save answer"}} default button "Save answer"')
        try:
            out = subprocess.run(["osascript", "-e", script], capture_output=True, text=True).stdout
            if "button returned:Save answer" in out and "text returned:" in out:
                return out.split("text returned:", 1)[1].rstrip("\n")
            if "button returned:Skip" in out:
                return None
        except Exception:
            pass
    print(f"\n==== {title} ====\n{question}\nSuggested: {default}")
    try:
        ans = input("Your answer (Enter = accept suggestion, '-' = skip): ").strip()
    except EOFError:
        return default
    return None if ans == "-" else (ans or default)


def ask_choice(question: str, options: list[str], default: str | None = None, title: str = "New application question") -> str | None:
    '''Pick-list of `options` with `default` preselected. Returns the chosen option or None.'''
    if sys.platform == "darwin" and options:
        items = ", ".join(f'"{_esc(o)}"' for o in options)
        dflt = f' default items {{"{_esc(default)}"}}' if default in options else ""
        script = (f'tell application "System Events" to activate\n'
                  f'tell application "System Events" to choose from list {{{items}}} with title "{_esc(title)}" '
                  f'with prompt "{_esc(question)}\\n\\n(Your choice is saved and reused.)"{dflt} OK button name "Save answer" cancel button name "Skip"')
        try:
            out = subprocess.run(["osascript", "-e", script], capture_output=True, text=True).stdout.strip()
            if out and out != "false":
                return out
            return None
        except Exception:
            pass
    print(f"\n==== {title} ====\n{question}")
    for i, o in enumerate(options, 1):
        print(f"  {i}. {o}{'  (suggested)' if o == default else ''}")
    try:
        c = input("Number (Enter = suggested, '-' = skip): ").strip()
    except EOFError:
        return default
    if c == "-": return None
    if c.isdigit() and 1 <= int(c) <= len(options): return options[int(c) - 1]
    return default
