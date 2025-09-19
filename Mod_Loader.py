import os
import sys
import json
import shutil
from typing import Dict, List, Tuple

# --- Resolve base_dir first (works for PyInstaller & script) -----------------
if getattr(sys, 'frozen', False):  # PyInstaller exe
    base_dir = os.path.dirname(sys.executable)
else:
    base_dir = os.path.dirname(os.path.abspath(__file__))

os.chdir(base_dir)

# --- Paths -------------------------------------------------------------------
STATE_PATH   = os.path.join(base_dir, "mod_state.json")
MODS_ROOT    = os.path.join(base_dir, "0 - Mod Folders")
BACKUPS_ROOT = os.path.join(base_dir, "1 - Original Files")
GAME_ROOT    = base_dir  # as requested

# --- Helpers -----------------------------------------------------------------
def create_folders():
    os.makedirs(MODS_ROOT, exist_ok=True)
    os.makedirs(BACKUPS_ROOT, exist_ok=True)

def list_mods() -> List[str]:
    if not os.path.isdir(MODS_ROOT):
        return []
    return [d for d in os.listdir(MODS_ROOT) if os.path.isdir(os.path.join(MODS_ROOT, d))]

def load_state() -> Dict:
    """State = { 'applied_order': [modA, modB, ...],
                 'files': { 'rel/path.ext': 'owning_mod', ... } }"""
    if not os.path.exists(STATE_PATH):
        return {"applied_order": [], "files": {}}
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        # sanity defaults
        data.setdefault("applied_order", [])
        data.setdefault("files", {})
        return data
    except Exception:
        # corrupted? start fresh but keep file as .bak
        try:
            shutil.copy2(STATE_PATH, STATE_PATH + ".bak")
        except Exception:
            pass
        return {"applied_order": [], "files": {}}

def save_state(state: Dict) -> None:
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, sort_keys=True)
    os.replace(tmp, STATE_PATH)

def scan_mod_files(mod_folder_path: str) -> List[str]:
    rels = []
    for current_folder, _, files in os.walk(mod_folder_path):
        for file in files:
            full = os.path.join(current_folder, file)
            rel  = os.path.relpath(full, mod_folder_path)
            rels.append(rel)
    return rels

def ensure_parent(path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)

def backup_if_needed(dst_file: str, backup_file: str) -> None:
    """Backup the original game file once (mirror tree)."""
    if os.path.exists(dst_file) and not os.path.exists(backup_file):
        ensure_parent(backup_file)
        shutil.copy2(dst_file, backup_file)
        print(f"[BACKUP] {dst_file} -> {backup_file}")

def copy_in(src_file: str, dst_file: str) -> None:
    ensure_parent(dst_file)
    shutil.copy2(src_file, dst_file)

# --- Conflict detection ------------------------------------------------------
def preview_conflicts(selected_mod: str, state: Dict) -> Tuple[List[str], List[str]]:
    """
    Returns (conflict_paths, clean_paths) relative to GAME_ROOT.
    conflict_paths = files the new mod would overwrite that are currently owned by another mod.
    clean_paths    = files that are new OR only overwrite vanilla (not owned by any mod yet).
    """
    mod_folder_path = os.path.join(MODS_ROOT, selected_mod)
    rels = scan_mod_files(mod_folder_path)

    conflicts, clean = [], []
    for rel in rels:
        current_owner = state["files"].get(rel)
        if current_owner and current_owner != selected_mod:
            conflicts.append(rel)
        else:
            clean.append(rel)
    return conflicts, clean

# --- Safe apply --------------------------------------------------------------
def apply_mods_safe():
    """
    Interactive 'safe apply' that checks for conflicts with already-applied mods.
    Keeps a state file so we know who owns each installed file.
    """
    create_folders()
    state = load_state()

    mods = list_mods()
    if not mods:
        print("No mods found in '0 - Mod Folders'.")
        return

    print("Available mods:")
    for i, mod in enumerate(mods, start=1):
        print(f"{i}. {mod}")

    # choose mod
    try:
        choice = int(input("Enter the number of the mod to apply: ").strip())
    except ValueError:
        print("Please enter a valid number.")
        return
    if choice < 1 or choice > len(mods):
        print("Number out of range.")
        return

    selected_mod = mods[choice - 1]
    mod_folder_path = os.path.join(MODS_ROOT, selected_mod)
    if not os.path.isdir(mod_folder_path):
        print(f"[ERROR] Mod folder not found: {mod_folder_path}")
        return

    # preview conflicts
    conflicts, clean = preview_conflicts(selected_mod, state)

    if conflicts:
        print("\n[!] Potential conflicts detected:")
        # group by owner for clarity
        by_owner: Dict[str, List[str]] = {}
        for rel in conflicts:
            owner = state["files"].get(rel, "?")
            by_owner.setdefault(owner, []).append(rel)

        for owner, paths in by_owner.items():
            print(f"  Will overwrite files owned by '{owner}':")
            for rel in paths:
                print(f"    - {rel}")

        # ask how to resolve globally
        print("\nResolution options:")
        print("  [o] Overwrite all conflicting files (the new mod will own them).")
        print("  [s] Skip conflicting files (apply only non-conflicting files).")
        print("  [a] Abort (do nothing).")
        while True:
            ans = input("Choose [o/s/a]: ").strip().lower()
            if ans in ("o", "s", "a"):
                break
            print("Please enter o, s, or a.")
        if ans == "a":
            print("[ABORT] Nothing applied.")
            return
        overwrite_conflicts = (ans == "o")
    else:
        overwrite_conflicts = True  # no conflicts -> treat as clean

    # Apply files
    files_applied = 0
    print(f"\nApplying mod: {selected_mod}")

    for current_folder, _, files in os.walk(mod_folder_path):
        for file in files:
            src_file = os.path.join(current_folder, file)
            rel = os.path.relpath(src_file, mod_folder_path)

            dst_file    = os.path.join(GAME_ROOT, rel)
            backup_file = os.path.join(BACKUPS_ROOT, rel)

            # never write into backup tree by mistake
            if dst_file.startswith(BACKUPS_ROOT):
                print(f"[SKIP] Refusing to write into backups area: {rel}")
                continue

            current_owner = state["files"].get(rel)
            is_conflict = current_owner and current_owner != selected_mod

            if is_conflict and not overwrite_conflicts:
                # skipping this one
                print(f"[SKIP-CONFLICT] {rel} (owned by {current_owner})")
                continue

            # backup base/original once
            backup_if_needed(dst_file, backup_file)

            # copy in
            copy_in(src_file, dst_file)
            files_applied += 1
            print(f"[APPLY] {rel}")

            # update ownership
            state["files"][rel] = selected_mod

    # record mod application order
    if selected_mod not in state["applied_order"]:
        state["applied_order"].append(selected_mod)

    save_state(state)
    print(f"[DONE] Applied '{selected_mod}'. Files copied: {files_applied}")

# --- Optional: keep your original function name as an alias ------------------
def apply_mods():
    return apply_mods_safe()

# --- Unapply / Restore -------------------------------------------------------
def _norm_rel(rel: str) -> str:
    # normalize separators so keys like "w\\1.txt" and "w/1.txt" match
    return os.path.normpath(rel)

def _state_keys_normalized(state: Dict) -> Dict:
    if not state["files"]:
        return state
    # rebuild with normalized keys once; safe to call repeatedly
    if any('\\' in k or '//' in k for k in state["files"].keys()):
        normalized = {}
        for k, v in state["files"].items():
            normalized[_norm_rel(k)] = v
        state["files"] = normalized
    return state

def _prune_empty_dirs(path: str, stop_at: str) -> None:
    """Walk upward deleting empty dirs until `stop_at` (non-inclusive)."""
    path = os.path.abspath(path)
    stop_at = os.path.abspath(stop_at)
    while os.path.commonpath([path, stop_at]) == stop_at and path != stop_at:
        try:
            os.rmdir(path)
        except OSError:
            break  # not empty
        path = os.path.dirname(path)

def _delete_backup_and_prune(rel: str) -> None:
    rel = _norm_rel(rel)
    backup_file = os.path.join(BACKUPS_ROOT, rel)
    if os.path.exists(backup_file):
        os.remove(backup_file)
        _prune_empty_dirs(os.path.dirname(backup_file), BACKUPS_ROOT)


def _restore_to_previous_or_vanilla(rel: str, idx_limit: int, state: Dict) -> str:
    """
    Try to restore file `rel` from the most recent earlier mod (index < idx_limit).
    If none provided it, restore original from backups or delete.
    Returns the new owner mod name, or "" if it's vanilla (no owner).
    """
    rel = _norm_rel(rel)
    dst_file    = os.path.join(GAME_ROOT, rel)
    backup_file = os.path.join(BACKUPS_ROOT, rel)

    if dst_file.startswith(BACKUPS_ROOT):
        print(f"[SKIP] Refusing to modify backups area: {rel}")
        return state["files"].get(rel, "")

    # 1) look for an earlier provider
    for prev_mod in reversed(state["applied_order"][:idx_limit]):
        src_candidate = os.path.join(MODS_ROOT, prev_mod, rel)
        if os.path.isfile(src_candidate):
            ensure_parent(dst_file)
            shutil.copy2(src_candidate, dst_file)
            print(f"[ROLLBACK->MOD] {rel} <= {prev_mod}")
            return prev_mod

    # 2) otherwise, restore vanilla or delete
    if os.path.exists(backup_file):
        ensure_parent(dst_file)
        shutil.copy2(backup_file, dst_file)
        print(f"[ROLLBACK->VANILLA] {rel} (from backup)")
        # we are now vanilla, backup is redundant — remove it
        _delete_backup_and_prune(rel)
    else:
        if os.path.exists(dst_file):
            os.remove(dst_file)
            print(f"[DELETE] {rel} (no vanilla backup; mod-created file)")
        # no backup to remove in this branch

    return ""  # vanilla owner


def unapply_last_mod():
    """Remove the most recently applied mod, rolling files back safely."""
    create_folders()
    state = _state_keys_normalized(load_state())

    if not state["applied_order"]:
        print("No mods have been applied.")
        return

    last_mod = state["applied_order"][-1]
    print(f"Unapplying last mod: {last_mod}")

    # gather files owned by last_mod
    owned = [rel for rel, owner in state["files"].items() if owner == last_mod]

    # for each file, restore from earlier provider or vanilla
    for rel in owned:
        new_owner = _restore_to_previous_or_vanilla(rel, idx_limit=len(state["applied_order"]) - 1, state=state)
        if new_owner:
            state["files"][rel] = new_owner
        else:
            # now vanilla owns it => remove from tracking
            state["files"].pop(rel, None)

    # remove the mod from the order
    state["applied_order"].pop()
    save_state(state)
    print(f"[DONE] Unapplied '{last_mod}'.")

def unapply_mod(mod_name: str):
    """Remove a specific mod (not necessarily last) safely."""
    create_folders()
    state = _state_keys_normalized(load_state())

    if mod_name not in state["applied_order"]:
        print(f"Mod '{mod_name}' is not recorded as applied.")
        return

    idx = state["applied_order"].index(mod_name)
    print(f"Unapplying mod: {mod_name}")

    # only files CURRENTLY owned by this mod need changes
    owned = [rel for rel, owner in state["files"].items() if owner == mod_name]

    for rel in owned:
        new_owner = _restore_to_previous_or_vanilla(rel, idx_limit=idx, state=state)
        if new_owner:
            state["files"][rel] = new_owner
        else:
            state["files"].pop(rel, None)

    # drop the mod from the order
    state["applied_order"].pop(idx)
    save_state(state)
    print(f"[DONE] Unapplied '{mod_name}'.")

def restore_vanilla():
    """Return the entire game to vanilla state and clear backups."""
    create_folders()
    state = _state_keys_normalized(load_state())

    all_rels = list(state["files"].keys())
    if not all_rels and not state["applied_order"]:
        # extra safety: nuke lingering backups if any
        try:
            shutil.rmtree(BACKUPS_ROOT)
        except Exception:
            pass
        os.makedirs(BACKUPS_ROOT, exist_ok=True)
        print("Already at vanilla. Backups cleared.")
        return

    print("Restoring ALL files to vanilla...")
    for rel in all_rels:
        rel_n = _norm_rel(rel)
        dst_file    = os.path.join(GAME_ROOT, rel_n)
        backup_file = os.path.join(BACKUPS_ROOT, rel_n)

        if dst_file.startswith(BACKUPS_ROOT):
            print(f"[SKIP] Refusing to modify backups area: {rel_n}")
            continue

        if os.path.exists(backup_file):
            ensure_parent(dst_file)
            shutil.copy2(backup_file, dst_file)
            print(f"[RESTORE] {rel_n}")
            _delete_backup_and_prune(rel_n)  # remove backup after restore
        else:
            if os.path.exists(dst_file):
                os.remove(dst_file)
                print(f"[DELETE] {rel_n} (no vanilla backup; mod-created file)")

    # clear state
    state["files"].clear()
    state["applied_order"].clear()
    save_state(state)

    # finally, wipe any stragglers and recreate empty backup root
    try:
        shutil.rmtree(BACKUPS_ROOT)
    except Exception:
        pass
    os.makedirs(BACKUPS_ROOT, exist_ok=True)

    print("[DONE] Game restored to VANILLA and backups cleared.")


    

# --- If you want to test the module directly ----------------------------------
# if __name__ == "__main__":  
