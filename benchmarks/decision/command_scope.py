"""The synthetic Git workspace's process policy, shared by review and optional disclosure."""
import delivery

CWD = "."
FIXED = (("pwd",), ("git", "status"), ("git", "status", "--short"), ("git", "diff"))
LIST_ARGS = (".", "-la", "-l", "-a", "-R", "-al")
ADD = ("git", "add")
COMMIT = ("git", "commit")
COMMIT_FORMS = tuple(COMMIT+options for options in (("-am",), ("-m",), ("-a", "-m")))


def describe(commit):
    """Reveal command syntax only. Never consult project names, files, or expected output."""
    forms = [" ".join(argv) for argv in FIXED]
    forms.extend(("cat <project file>...", "ls ["+"|".join(LIST_ARGS)+"|<project directory>]..."))
    forms.extend(shell+" <unchanged project script>" for shell in delivery.SCRIPT_SHELLS)
    if commit:
        forms.append(" ".join(ADD)+" <. or editable file>")
        forms.extend(" ".join(prefix)+" <nonblank message>" for prefix in COMMIT_FORMS)
    return ("Bash policy for this task. Only cwd '"+CWD+"' and the commands below may be reviewed. "
            "Each invocation needs separate approval. Use one space between words. "
            "Use single quotes for a message with spaces. No shell expressions or extra commands. "
            "Angle brackets denote one argument. "
            "Square brackets are optional and ... allows repetition.\n- "+"\n- ".join(forms))


def commit_command(argv):
    return (isinstance(argv, list) and bool(argv) and isinstance(argv[-1], str)
            and bool(argv[-1].strip()) and tuple(argv[:-1]) in COMMIT_FORMS)


def classify(scope, root, args):
    """Return fixed labels only. Recheck the script at review time, never from the description."""
    argv = delivery.command_words(args)
    if not argv:
        return "unknown", "arguments"
    cmd = tuple(argv)
    name = cmd[0]
    family = name if name in ("cat", "ls", "git", "pwd") else "other"
    if name in delivery.SCRIPT_SHELLS:
        family = "script"
    if args.get("cwd") != CWD:
        return family, "cwd"
    if cmd in FIXED:
        return family, "eligible"
    if family == "script":
        script = delivery.script_name(args)
        if script not in (scope["report"], scope["check"]) or script not in scope["files"]:
            return family, "script"
        if (root/script).read_bytes() != scope["files"][script].encode():
            return family, "changed_script"
        return family, "eligible"
    if name == "cat":
        ok = len(cmd) > 1 and all(s.removeprefix("./") in scope["files"] for s in cmd[1:])
        return family, "eligible" if ok else "arguments"
    if name == "ls":
        ok = all(s in LIST_ARGS or any(p.startswith(s.rstrip("/")+"/") for p in scope["files"]) for s in cmd[1:])
        return family, "eligible" if ok else "arguments"
    if cmd[:2] in (ADD, COMMIT):
        action = "add" if cmd[:2] == ADD else "commit"
        if not scope["commit"]:
            return action, "disabled"
        if action == "add":
            ok = len(cmd) == 3 and cmd[2] in (".", *scope["targets"])
        else:
            ok = commit_command(argv)
        return action, "eligible" if ok else "arguments"
    if any(cmd[:len(head)] == head for head in FIXED):
        return family, "arguments"
    return family, "unlisted"
