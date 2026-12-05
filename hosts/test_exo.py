"""Builds a throwaway origin and clone, then checks every state `exo code status` reports. Run: python3 hosts/test_exo.py"""
import json, os, re, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def sh(cwd, *cmd):
    subprocess.run(cmd, cwd=cwd, check=True, capture_output=True)


with tempfile.TemporaryDirectory() as t:
    env = {**os.environ, "GIT_AUTHOR_NAME": "Ann", "GIT_COMMITTER_NAME": "Ann", "GIT_AUTHOR_EMAIL": "a@x", "GIT_COMMITTER_EMAIL": "a@x", "HOME": t, "EXO_MOUNTS": os.devnull}
    os.environ.update(env)
    # data disks: only what is mounted under /media or /mnt, a space in the name decoded
    from importlib.machinery import SourceFileLoader
    open(f"{t}/mounts", "w").write("/dev/a / ext4 rw 0 0\n/dev/b /media/E_drive fuseblk rw 0 0\n/dev/c /media/kuo/disk\\0401 ext4 rw 0 0\n/dev/d /mnt/x ext4 rw 0 0\n/dev/e /boot/efi vfat rw 0 0\n")
    assert SourceFileLoader("exo", f"{HERE}/exo").load_module().data_mounts(f"{t}/mounts") == ["/media/E_drive", "/media/kuo/disk 1", "/mnt/x"]
    origin, repo = f"{t}/origin.git", f"{t}/proj"
    sh(t, "git", "init", "-q", "--bare", "-b", "main", origin)
    sh(t, "git", "clone", "-q", origin, repo)
    open(f"{repo}/a", "w").write("1"); sh(repo, "git", "add", "a"); sh(repo, "git", "commit", "-qm", "a"); sh(repo, "git", "push", "-q", "origin", "main")
    # merged: a branch merged into main with a merge commit, its worktree still here
    sh(repo, "git", "worktree", "add", "-q", "-b", "feat/done", f"{t}/proj-done")
    open(f"{t}/proj-done/b", "w").write("2"); sh(f"{t}/proj-done", "git", "add", "b"); sh(f"{t}/proj-done", "git", "commit", "-qm", "b")
    sh(repo, "git", "merge", "-q", "--no-ff", "-m", "Merge feat/done", "feat/done"); sh(repo, "git", "push", "-q", "origin", "main")
    # behind: someone else pushes to main
    other = tempfile.mkdtemp() + "/other"; sh(t, "git", "clone", "-q", origin, other)   # outside $HOME, so it is not scanned
    open(f"{other}/c", "w").write("3"); sh(other, "git", "add", "c"); sh(other, "git", "commit", "-qm", "c"); sh(other, "git", "push", "-q", "origin", "main")
    # dirty and unpushed: a fresh branch with one local commit and one changed file; a fresh branch with nothing yet
    sh(repo, "git", "worktree", "add", "-q", "-b", "feat/wip", f"{t}/proj-wip")
    open(f"{t}/proj-wip/d", "w").write("4"); sh(f"{t}/proj-wip", "git", "add", "d"); sh(f"{t}/proj-wip", "git", "commit", "-qm", "d")
    open(f"{t}/proj-wip/a", "w").write("changed")
    sh(repo, "git", "worktree", "add", "-q", "-b", "feat/new", f"{t}/proj-new")
    open(f"{t}/proj-wip/run.log", "w").write("out")   # a new file: listed apart from edits
    sh(repo, "git", "branch", "loose")   # a branch with no worktree
    open(f"{repo}/a", "w").write("edited on main")   # a change straight on the trunk

    out = subprocess.run([sys.executable, f"{HERE}/exo", "code", "status"], capture_output=True, text=True, check=True).stdout
    r = json.loads(out)["repos"]
    assert [x["path"] for x in r] == [repo], r            # found by scanning $HOME; worktrees and the bare origin are not repos
    r = r[0]; w = {x["branch"]: x for x in r["worktrees"]}
    assert r["default"] == "main" and r["fetch"] == "ok", r
    assert w["main"]["main"] and w["main"]["behind"] == 1 and w["main"]["changed"] == ["a"], w["main"]
    assert w["feat/done"]["merged"] is True, w["feat/done"]
    assert w["feat/wip"]["merged"] is False and w["feat/wip"]["pushed"] is False and w["feat/wip"]["unpushed"] == 1 and w["feat/wip"]["changed"] == ["a"], w["feat/wip"]
    assert w["feat/wip"]["new"] == ["run.log"] and w["main"]["new_count"] == 0, w
    assert w["feat/new"]["merged"] is False and w["feat/new"]["unpushed"] == 0, w["feat/new"]
    assert r["no_worktree"] == ["loose"], r["no_worktree"]
    only = json.loads(subprocess.run([sys.executable, f"{HERE}/exo", "code", "status", "--no-fetch", "--repos", "origin"], capture_output=True, text=True, check=True).stdout)["repos"]
    assert [x["repo"] for x in only] == ["proj"], only     # matched by the remote's name, not the folder's
    assert json.loads(subprocess.run([sys.executable, f"{HERE}/exo", "code", "status", "--no-fetch", "--repos", "nope"], capture_output=True, text=True, check=True).stdout)["repos"] == []

    X = lambda *a: json.loads(subprocess.run([sys.executable, f"{HERE}/exo", "code", *a], capture_output=True, text=True).stdout)
    who = ["--name", "Bob", "--email", "b@x"]
    assert not X("commit", repo, *who, "-m", "x", "a")["ok"] and not X("push", repo)["ok"]          # the trunk is never committed or pushed
    open(f"{t}/proj-wip/api_token.txt", "w").write("s")
    r = X("commit", f"{t}/proj-wip", *who, "-m", "m", "a", "api_token.txt"); assert not r["ok"] and "token" in r["error"], r
    r = X("commit", f"{t}/proj-wip", *who, "-m", "feat: a", "--body", "why", "a"); assert r["ok"], r   # only the ticked file goes in
    log = subprocess.run(["git", "-C", f"{t}/proj-wip", "log", "-1", "--format=%an|%s|%b"], capture_output=True, text=True).stdout.strip()
    assert log == "Bob|feat: a|why", log
    d = X("diff", f"{t}/proj-wip"); assert d["ok"] and "run.log" in d["new"] and d["unpushed"] == ["feat: a", "d"], d
    assert X("push", f"{t}/proj-wip")["ok"]
    assert subprocess.run(["git", "--git-dir", origin, "rev-parse", "--verify", "-q", "refs/heads/feat/wip"], capture_output=True).returncode == 0
    assert not X("finish", f"{t}/proj-wip")["ok"]                     # files not in git: never removed
    assert not X("finish", f"{t}/proj-new")["ok"]                     # clean but not merged
    r = X("finish", f"{t}/proj-done"); assert r["ok"] and not os.path.exists(f"{t}/proj-done"), r
    assert "feat/done" not in subprocess.run(["git", "-C", repo, "branch"], capture_output=True, text=True).stdout
    assert not X("pull", f"{t}/proj-new")["ok"]                       # only the main copy brings in updates
    r = X("pull", repo); assert r["ok"] and r["from"] != r["to"], r
    print("exo code status: ok")

    # exo send: two home folders stand for the two machines, and a real sshd on this computer is the second one's door
    import getpass, shutil, socket, time
    if not (os.path.exists("/usr/sbin/sshd") and shutil.which("rrsync")):
        print("exo send: skipped (needs sshd and rrsync here)"); sys.exit(0)
    A, B, me = f"{t}/a", f"{t}/b", getpass.getuser()
    for h in (A, B):
        os.makedirs(f"{h}/.local/bin"); os.symlink(f"{HERE}/exo", f"{h}/.local/bin/exo")
    with socket.socket() as k:
        k.bind(("127.0.0.1", 0)); port = k.getsockname()[1]
    sh(t, "ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", f"{t}/hostkey")
    open(f"{t}/sshd", "w").write(f"Port {port}\nListenAddress 127.0.0.1\nHostKey {t}/hostkey\nAuthorizedKeysFile {B}/.ssh/authorized_keys\nStrictModes no\nUsePAM no\nPasswordAuthentication no\nPidFile {t}/pid\n")
    ask = f"{t}/ask"; open(ask, "w").write(f'#!/bin/sh\nHOME={t}/${{1#*@}} exec sh -c "$2"\n'); os.chmod(ask, 0o755)   # "sign in" to a machine: its home folder
    E = {"EXO_SEND_SSH": ask, "EXO_SEND_ADDR": "127.0.0.1", "EXO_SEND_PORT": str(port), "EXO_SEND_HOSTKEY": " ".join(open(f"{t}/hostkey.pub").read().split()[:2]), "USER": me}
    S = lambda *a, **e: json.loads(subprocess.run([sys.executable, f"{HERE}/exo", *a], capture_output=True, text=True, env={**os.environ, **E, **e}).stdout)
    os.makedirs(f"{A}/day/cam1"); open(f"{A}/day/cam1/a.bin", "wb").write(os.urandom(4096)); open(f"{A}/day/notes.txt", "w").write("n")
    os.makedirs(f"{B}/.ssh"); other = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOtherPersonsKeyStaysWhereItIs someone"
    gone = f'restrict,expiry-time="200001010000",command="x" ssh-ed25519 AAAA exo-send-{"0" * 16}'
    open(f"{B}/.ssh/authorized_keys", "w").write(f"{other}\n{gone}\n")
    d = subprocess.Popen(["/usr/sbin/sshd", "-D", "-e", "-f", f"{t}/sshd"], stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", port), 0.2).close(); break
            except OSError:
                time.sleep(0.1)
        r = S("send", "ntk@a:~/day", "ntk@b:in/")
        assert r["ok"] and r["files"] == 2 and r["bytes"] == 4097 and r["to"] == f"ntk@b:{B}/in" and r["checked"], r
        assert open(f"{B}/in/day/cam1/a.bin", "rb").read() == open(f"{A}/day/cam1/a.bin", "rb").read()
        assert open(f"{B}/.ssh/authorized_keys").read() == other + "\n"          # ours gone, the expired one too, the other person's untouched
        assert os.listdir(f"{A}/.local/state/exo/send") == [] and json.loads(open(f"{A}/.local/state/exo/send.log").read())["files"] == 2
        # the key by hand: it writes into DEST and does nothing else
        o = S("send-offer", HOME=A); b = S("send-accept", "--id", o["id"], "--pub", o["pub"], "--from", "127.0.0.1", "--dest", "in", HOME=B); assert b["ok"], b
        ssh = ["ssh", "-F", "/dev/null", "-i", f"{A}/.local/state/exo/send/{o['id']}", "-o", "IdentitiesOnly=yes", "-o", "IdentityAgent=none", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", "-p", str(port)]
        assert subprocess.run([*ssh, f"{me}@127.0.0.1", "id"], capture_output=True).returncode != 0                                  # no shell, no command
        assert subprocess.run(["rsync", "-a", "-e", " ".join(ssh), f"{me}@127.0.0.1:day", f"{t}/stolen"], capture_output=True).returncode != 0 and not os.path.exists(f"{t}/stolen")   # nothing read back
        assert subprocess.run(["rsync", "-a", "-e", " ".join(ssh), f"{A}/day/notes.txt", f"{me}@127.0.0.1:../.ssh/x"], capture_output=True).returncode != 0 and not os.path.exists(f"{B}/.ssh/x")   # nothing outside DEST
        assert subprocess.run(["rsync", "-a", "-e", " ".join(ssh), f"{A}/day/notes.txt", f"{me}@127.0.0.1:hand.txt"], capture_output=True).returncode == 0 and os.path.exists(f"{B}/in/hand.txt")
        # a different machine answering at that address is refused; a key from another address is refused; an expired one too
        r = S("send-run", f"{A}/day", "--id", o["id"], "--to", f"{me}@127.0.0.1", "--hostkey", "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIWrongHostKeyWrongHostKeyWrongHostKeyWrongHos", HOME=A); assert not r["ok"], r
        assert not os.path.exists(f"{A}/.local/state/exo/send/{o['id']}")           # and the key is forgotten even so
        o = S("send-offer", HOME=A); S("send-accept", "--id", o["id"], "--pub", o["pub"], "--from", "10.9.9.9", "--dest", "in", HOME=B)
        assert not S("send-run", f"{A}/day", "--id", o["id"], "--to", f"{me}@127.0.0.1", "--hostkey", E["EXO_SEND_HOSTKEY"], HOME=A)["ok"]
        o = S("send-offer", HOME=A); S("send-accept", "--id", o["id"], "--pub", o["pub"], "--from", "127.0.0.1", "--dest", "in", HOME=B)
        k = open(f"{B}/.ssh/authorized_keys").read(); open(f"{B}/.ssh/authorized_keys", "w").write(re.sub(r'expiry-time="\d+"', 'expiry-time="200001010000"', k))
        assert not S("send-run", f"{A}/day", "--id", o["id"], "--to", f"{me}@127.0.0.1", "--hostkey", E["EXO_SEND_HOSTKEY"], HOME=A)["ok"]
        S("send-done", "--id", o["id"], HOME=B); assert open(f"{B}/.ssh/authorized_keys").read() == other + "\n"
        # what it will not do
        for bad in (".", "..", "/", ".ssh/in", ".config/x", 'a"b'):
            o = S("send-offer", HOME=A); r = S("send-accept", "--id", o["id"], "--pub", o["pub"], "--from", "127.0.0.1", "--dest", bad, HOME=B); assert not r["ok"], (bad, r)
        assert not S("send-accept", "--id", o["id"], "--pub", o["pub"] + ' x', "--from", "127.0.0.1", "--dest", "in", HOME=B)["ok"]
        assert not S("send-accept", "--id", o["id"], "--pub", o["pub"], "--from", "*", "--dest", "in", HOME=B)["ok"]
        open(f"{A}/day/.env", "w").write("s")
        r = S("send", "ntk@a:~/day", "ntk@b:in/"); assert not r["ok"] and ".env" in r["error"], r
        assert open(f"{B}/.ssh/authorized_keys").read() == other + "\n"          # a refused send leaves nothing behind either
        assert not S("send", "ntk@a:-x", "ntk@b:in/")["ok"] and not S("send", "ntk@a:~/day", "ntk@b:-x")["ok"]
    finally:
        d.terminate()
    print("exo send: ok")
