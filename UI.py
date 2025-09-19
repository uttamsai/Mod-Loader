# UI.py

from Mod_Loader import (
    create_folders, list_mods, load_state, save_state,
    preview_conflicts, scan_mod_files,
    backup_if_needed, copy_in, restore_vanilla,
    unapply_mod, MODS_ROOT, GAME_ROOT, BACKUPS_ROOT
)
import os
import itertools
import tkinter as tk
from tkinter import ttk

# ---------------- Window ----------------
root = tk.Tk()
root.title("Mod Loader")
root.geometry("1000x640")

root.grid_columnconfigure(0, weight=0) 
root.grid_columnconfigure(1, weight=1)
root.grid_columnconfigure(2, weight=1)
root.grid_rowconfigure(0, weight=1)

# Sidebar 
sidebar = ttk.Frame(root, padding=12)
sidebar.grid(row=0, column=0, sticky="ns")

ttk.Label(sidebar, text="Actions", font=("Segoe UI", 12, "bold")).pack(anchor="w", pady=(0, 8))

apply_btn = ttk.Button(sidebar, text="Apply Selected")   # wired below
apply_btn.pack(fill="x", pady=4)

unapply_btn = ttk.Button(sidebar, text="Unapply Selected")  # wired below
unapply_btn.pack(fill="x", pady=4)

restore_btn = ttk.Button(sidebar, text="Restore Vanilla")
restore_btn.pack(fill="x", pady=4)

ttk.Button(sidebar, text="Refresh", command=lambda: refresh_lists()).pack(fill="x", pady=4)

# Status log
ttk.Label(sidebar, text="Status (log)", font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(12, 4))

log_frame = ttk.Frame(sidebar)
log_frame.pack(fill="both", expand=True)

status_scroll = ttk.Scrollbar(log_frame, orient="vertical")
status_scroll.pack(side="right", fill="y")

status = tk.Text(
    log_frame,
    width=28,
    height=18,
    wrap="word",           # word wrap (no mid-word breaks)
    state="disabled"       # read-only for the user
)
status.pack(side="left", fill="both", expand=True)
status.configure(yscrollcommand=status_scroll.set)
status_scroll.configure(command=status.yview)

def _status_enable():
    status.configure(state="normal")

def _status_disable():
    status.configure(state="disabled")

def log(msg: str):
    """Append a line to the read-only status box."""
    _status_enable()
    status.insert("end", str(msg).rstrip() + "\n")
    status.see("end")
    _status_disable()

def clear_log():
    _status_enable()
    status.delete("1.0", "end")
    _status_disable()

ttk.Button(sidebar, text="Clear Log", command=clear_log).pack(fill="x", pady=(6, 0))

def run_and_refresh(fn):
    try:
        fn()
        log("[OK]")
    except Exception as e:
        log(f"[ERROR] {e}")
    finally:
        refresh_lists()

# Panels 
panelL = ttk.Frame(root, padding=12)
panelR = ttk.Frame(root, padding=12)
panelL.grid(row=0, column=1, sticky="nsew")
panelR.grid(row=0, column=2, sticky="nsew")

# left: available mods
ttk.Label(panelL, text="Mods (available)", font=("Segoe UI", 12, "bold")).pack(anchor="w")
mods_list = tk.Listbox(panelL, exportselection=False, selectmode=tk.EXTENDED)
mods_list.pack(fill="both", expand=True, pady=(8, 0))

# right: applied mods
ttk.Label(panelR, text="Applied Mods", font=("Segoe UI", 12, "bold")).pack(anchor="w")
applied_list = tk.Listbox(panelR, exportselection=False, selectmode=tk.EXTENDED)
applied_list.pack(fill="both", expand=True, pady=(8, 0))

# Helpers 
def _collect_selected(listbox: tk.Listbox) -> list[str]:
    return [listbox.get(i) for i in listbox.curselection()]

def _mods_touch_map(mods: list[str]) -> dict[str, set[str]]:
    """Map mod -> set of relative file paths it touches."""
    out = {}
    for m in mods:
        folder = os.path.join(MODS_ROOT, m)
        out[m] = set(scan_mod_files(folder)) if os.path.isdir(folder) else set()
    return out

def _apply_one_noninteractive(mod_name: str, state: dict) -> int:
    """Apply one mod without interactive prompts. Returns files copied count."""
    mod_folder_path = os.path.join(MODS_ROOT, mod_name)
    if not os.path.isdir(mod_folder_path):
        raise FileNotFoundError(f"Mod folder not found: {mod_folder_path}")

    files_applied = 0
    for rel in scan_mod_files(mod_folder_path):
        src_file = os.path.join(mod_folder_path, rel)
        dst_file = os.path.join(GAME_ROOT, rel)
        backup_file = os.path.join(BACKUPS_ROOT, rel)

        
        if os.path.abspath(dst_file).startswith(os.path.abspath(BACKUPS_ROOT)):
            continue

        
        backup_if_needed(dst_file, backup_file)

        
        copy_in(src_file, dst_file)
        state["files"][rel] = mod_name
        files_applied += 1

    if mod_name not in state["applied_order"]:
        state["applied_order"].append(mod_name)

    return files_applied

# Apply logic 
def apply_selected_mods():
    selected_mods = _collect_selected(mods_list)
    if not selected_mods:
        log("⚠ Select one or more mods on the left, then click Apply Selected.")
        return

    try:
        create_folders()
        state = load_state()

        # 1) Conflicts vs already-applied
        bad_vs_applied = {}
        for m in selected_mods:
            conflicts, _ = preview_conflicts(m, state)
            if conflicts:
                owners = {}
                for rel in conflicts:
                    owner = state["files"].get(rel, "?")
                    owners[owner] = owners.get(owner, 0) + 1
                bad_vs_applied[m] = owners

        if bad_vs_applied:
            lines = ["❌ Some selected mods conflict with already-applied mods:"]
            for m, owners in bad_vs_applied.items():
                own_str = ", ".join(f"{o} ({c})" for o, c in owners.items())
                lines.append(f" - {m} ↔ {own_str}")
            log("\n".join(lines))
            return

        # 2) Cross-conflicts among the selected mods themselves
        touch_map = _mods_touch_map(selected_mods)
        cross_conflicts = []
        for a, b in itertools.combinations(selected_mods, 2):
            overlap = touch_map[a] & touch_map[b]
            if overlap:
                cross_conflicts.append((a, b, len(overlap)))

        if cross_conflicts:
            lines = ["❌ Selected mods are incompatible with each other (same files):"]
            for a, b, n in cross_conflicts:
                lines.append(f" - {a} ↔ {b} ({n} overlapping file(s))")
            log("\n".join(lines))
            return

        # 3) Safe to apply each one (non-interactive, no prompts)
        total_files = 0
        for m in selected_mods:
            applied = _apply_one_noninteractive(m, state)
            total_files += applied
            log(f"[APPLIED] {m} (files: {applied})")

        save_state(state)
        refresh_lists()
        log(f"✅ Applied {len(selected_mods)} mod(s). Files copied total: {total_files}")

    except Exception as e:
        log(f"[ERROR] {e}")

apply_btn.configure(command=apply_selected_mods)

#  Unapply logic 
def unapply_selected_mods():
    selected = _collect_selected(applied_list)
    if not selected:
        log("⚠ Select one or more applied mods on the right, then click Unapply Selected.")
        return

    try:
        for m in selected:
            unapply_mod(m)
            log(f"[UNAPPLIED] {m}")
        refresh_lists()
        log(f"↩ Unapplied {len(selected)} mod(s).")
    except Exception as e:
        log(f"[ERROR] {e}")

unapply_btn.configure(command=unapply_selected_mods)

# Restore vanilla
def _restore_all():
    log("Restoring to VANILLA...")
    try:
        restore_vanilla()
        log("[DONE] Restored to VANILLA and cleared backups.")
    except Exception as e:
        log(f"[ERROR] {e}")
    finally:
        refresh_lists()

restore_btn.configure(command=lambda: _restore_all())

# Refresh Lists
def refresh_lists():
    """Refresh available & applied lists from disk/state."""
    create_folders()
    state = load_state()

    applied = set(state.get("applied_order", []))

    # left list
    mods_list.delete(0, "end")
    for m in sorted(list_mods()):
        if m not in applied:
            mods_list.insert("end", m)

    # right list
    applied_list.delete(0, "end")
    for m in state.get("applied_order", []):
        applied_list.insert("end", m)

    # summary 
    log(f"📦 Available: {mods_list.size()} | ✅ Applied: {applied_list.size()}")


refresh_lists()
root.mainloop()
