import ctypes
import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parent))



def main():
    if sys.argv[1:] in (["--assistant-settings"], ["--assistant-observer"]):
        import tkinter as tk
        from witchup_vault.assistant_settings import open_settings
        root = tk.Tk()
        root.withdraw()
        from witchup_vault.analysis_ui import open_observer
        window = open_observer(root) if sys.argv[1] == '--assistant-observer' else open_settings(root)
        window.protocol("WM_DELETE_WINDOW", root.destroy)
        root.mainloop()
        return

    if sys.argv[1:] == ["--sync-skill"]:
        from witchup_vault.skill import sync_skill
        ok, message = sync_skill()
        if sys.stdout is not None:
            print(message)
        raise SystemExit(0 if ok else 1)

    from witchup_vault import background
    if "--service" in sys.argv:
        return background.serve()
    from witchup_vault import hub, projects as pj
    test = "--self-test" in sys.argv
    if not test:
        api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.CreateMutexW.restype = ctypes.c_void_p
        # Also coordinate with the previous executable when sharing its data directory.
        _mutex = api.CreateMutexW(None, False, "Local\\DiskSenseDesktop")
        if ctypes.get_last_error() == 183:
            ctypes.windll.user32.MessageBoxW(
                None, "Witchup Vault 已运行，请检查系统托盘。", "Witchup Vault", 64
            )
            return
    if not test:
        background.ensure()
    root = hub.tk.Tk()
    root.withdraw()
    ui = hub.WitchupVault(root, testing=test)
    if test:
        failed = []
        root.report_callback_exception = lambda t, v, b: failed.append(str(v))
        for page in [*ui.primary, *hub.TOOLS]:
            ui.show(page)
            root.update()
        if failed:
            raise RuntimeError(str(failed))
        if not pj.PNPM.exists():
            raise RuntimeError("missing pnpm")
        if pj.NODE.is_file():
            assert pj.run([pj.NODE, pj.PNPM, "--version"]).startswith("10.")
        from witchup_vault import models

        models.rules()
        root.destroy()
        return
    if "--tray" in sys.argv:
        ui.minimize()
    else:
        root.deiconify()
    root.mainloop()


if __name__ == "__main__":
    main()
