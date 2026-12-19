"""Runs PowerShell commands for Jarvis. Read-only commands run straight away; anything else needs your yes."""
import logging
import re
import subprocess

log = logging.getLogger("powershell")

SAFE_VERBS = {"get", "test", "measure", "select", "where", "sort", "format", "out-string", "convertto", "resolve",
              "group", "compare", "find", "show", "foreach", "%", "?", "write-output", "echo", "dir", "ls", "gci",
              "cat", "type", "hostname", "whoami", "ipconfig", "systeminfo", "tasklist", "ping", "nslookup", "where.exe"}
DANGER = re.compile(r"(>|\bset-|\bremove-|\bstop-|\bstart-|\bnew-|\bclear-|\brestart-|\binstall-|\buninstall-|"
                    r"\binvoke-|\biex\b|\brm\b|\bdel\b|\bformat-volume|\breg\b|\bnetsh\b|\bshutdown\b|-command|"
                    r"\bcopy-|\bmove-|\brename-|\bset\b|\bstop\b|\bkill\b|\btaskkill\b|\bmkdir\b|\bmd\b|"
                    r"downloadstring|webclient|bitsadmin|\bcurl\b|\bwget\b)", re.I)


def is_safe(cmd):
    """True if the command only reads information."""
    if not cmd.strip() or DANGER.search(cmd):
        return False
    for part in re.split(r"[|;]", cmd):
        first = part.strip().split(" ")[0].lower() if part.strip() else ""
        if not first:
            continue
        verb = first.split("-")[0] if "-" in first and first not in SAFE_VERBS else first
        if first not in SAFE_VERBS and verb not in SAFE_VERBS:
            return False
    return True


def run(cmd, timeout=40):
    """Returns (ok, output)."""
    log.info("PS> %s", cmd)
    try:
        p = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                            "-Command", f"[Console]::OutputEncoding=[Text.Encoding]::UTF8; {cmd} | Out-String -Width 160"],
                           capture_output=True, timeout=timeout, creationflags=0x08000000)
        out = (p.stdout or b"").decode("utf-8", "replace").strip()
        err = (p.stderr or b"").decode("utf-8", "replace").strip()
        text = out + (("\nERROR: " + err) if err else "")
        return p.returncode == 0 and not err, text[:4000] or "(no output)"
    except subprocess.TimeoutExpired:
        return False, "Timed out"
    except Exception as e:
        return False, str(e)
