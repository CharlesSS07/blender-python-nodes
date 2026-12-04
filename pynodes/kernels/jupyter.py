"""Minimal Jupyter messaging client (protocol 5.3) over pyzmq.

Runs one worker thread per kernel. The worker owns every zmq socket; the rest of
the add-on talks to it through a command queue and receives events through the
callback given to the constructor (called from the worker thread, so the callback
must only enqueue).
"""

import datetime
import hashlib
import hmac
import json
import os
import queue
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid

DELIM = b"<IDS|MSG>"
_LIVE = set()  # every kernel/ssh process we started; killed when Blender exits


def _kill_all_at_exit():
    for p in list(_LIVE):
        try:
            if p.stdin is not None:
                p.stdin.close()
            if p.poll() is None:
                p.terminate()
        except Exception:
            pass


import atexit  # noqa: E402

atexit.register(_kill_all_at_exit)


def _json_default(o):
    if isinstance(o, (datetime.date, datetime.datetime)):
        return o.isoformat()
    if isinstance(o, bytes):
        return o.decode("utf8", "replace")
    return str(o)


class Session:
    def __init__(self, key: bytes):
        self.key = key
        self.session = uuid.uuid4().hex

    def sign(self, parts):
        if not self.key:
            return b""
        h = hmac.new(self.key, digestmod=hashlib.sha256)
        for p in parts:
            h.update(p)
        return h.hexdigest().encode()

    def send(self, sock, msg_type, content, metadata=None):
        header = {
            "msg_id": uuid.uuid4().hex,
            "username": "pynodes",
            "session": self.session,
            "date": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "msg_type": msg_type,
            "version": "5.3",
        }
        parts = [json.dumps(x, default=_json_default).encode() for x in (header, {}, metadata or {}, content)]
        sock.send_multipart([DELIM, self.sign(parts)] + parts)
        return header["msg_id"]

    def recv(self, sock):
        import zmq

        frames = sock.recv_multipart(zmq.NOBLOCK)
        i = frames.index(DELIM)
        sig, h, p, m, c = frames[i + 1:i + 6]
        if self.key and not hmac.compare_digest(sig, self.sign([h, p, m, c])):
            raise ValueError("invalid message signature")
        return {
            "header": json.loads(h),
            "parent_header": json.loads(p),
            "metadata": json.loads(m),
            "content": json.loads(c),
        }


def free_ports(n):
    socks, ports = [], []
    for _ in range(n):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        socks.append(s)
        ports.append(s.getsockname()[1])
    for s in socks:
        s.close()
    return ports


def new_connection_info():
    shell, iopub, stdin, control, hb = free_ports(5)
    return {
        "shell_port": shell,
        "iopub_port": iopub,
        "stdin_port": stdin,
        "control_port": control,
        "hb_port": hb,
        "ip": "127.0.0.1",
        "key": uuid.uuid4().hex,
        "transport": "tcp",
        "signature_scheme": "hmac-sha256",
        "kernel_name": "",
    }


class KernelLaunchError(RuntimeError):
    pass


class Request:
    """One execute_request in flight. Done when both the reply and the idle status arrived."""

    __slots__ = ("token", "msg_id", "reply", "idle")

    def __init__(self, token):
        self.token = token
        self.msg_id = None
        self.reply = None
        self.idle = False


class JupyterKernel:
    """A kernel process (local, ssh, kernelspec) or an existing kernel (connection file).

    spec keys:
      kind: 'PYTHON' | 'KERNELSPEC' | 'SSH' | 'CONNECTION'
      python, argv, env, host, remote_python, connection_file, cwd, interrupt_mode
    emit(event_tuple) is called from the worker thread.
    """

    def __init__(self, spec, emit, env=None):
        self.spec = dict(spec)
        self.emit = emit
        self.base_env = env or os.environ.copy()
        self.cmds = queue.Queue()
        self.proc = None
        self.log_path = None
        self.thread = None
        self.info = None
        self.session_id = uuid.uuid4().hex
        self.alive = False
        self.ready = False
        self.language = "python"
        self._shutdown_requested = False
        self._tmpdir = tempfile.mkdtemp(prefix="pynodes-kernel-")

    # ---------------------------------------------------------------- launch
    def start(self):
        kind = self.spec.get("kind", "PYTHON")
        if kind == "CONNECTION":
            path = os.path.expanduser(self.spec["connection_file"])
            with open(path) as f:
                self.info = json.load(f)
        else:
            self.info = new_connection_info()
            self._launch(kind)
        self.alive = True
        self.thread = threading.Thread(target=self._run, name="pynodes-kernel", daemon=True)
        self.thread.start()

    def _launch(self, kind):
        conn_path = os.path.join(self._tmpdir, "connection.json")
        with open(conn_path, "w") as f:
            json.dump(self.info, f)
        os.chmod(conn_path, 0o600)
        self.log_path = os.path.join(self._tmpdir, "kernel.log")
        log = open(self.log_path, "wb")
        env = dict(self.base_env)
        for k in ("PYTHONHOME", "PYTHONPATH", "PYTHONNOUSERSITE", "PYTHONSAFEPATH"):
            env.pop(k, None)
        env.update(self.spec.get("env") or {})
        # ipykernel polls this pid and exits when Blender is gone (even after a crash)
        env["JPY_PARENT_PID"] = str(os.getpid())
        cwd = self.spec.get("cwd") or None
        if cwd and not os.path.isdir(os.path.expanduser(cwd)):
            cwd = None
        if cwd:
            cwd = os.path.expanduser(cwd)
        stdin = subprocess.DEVNULL
        if kind == "PYTHON":
            argv = [self.spec["python"], "-m", "ipykernel_launcher", "-f", conn_path]
        elif kind == "KERNELSPEC":
            argv = [a.replace("{connection_file}", conn_path) for a in self.spec["argv"]]
        elif kind == "SSH":
            ports = [self.info[k] for k in ("shell_port", "iopub_port", "stdin_port", "control_port", "hb_port")]
            remote_py = self.spec.get("remote_python") or "python3"
            rcwd = self.spec.get("remote_cwd") or ""
            # The connection info arrives as one line on stdin. stdin then stays open: when the ssh link
            # closes for any reason (shutdown, Blender quit or crash, network loss) the wrapper sees EOF
            # and kills the kernel, so nothing is left running on the remote machine.
            script = "umask 077; f=$(mktemp); IFS= read -r line; printf '%s' \"$line\" > \"$f\"; "
            if rcwd:
                script += f"cd {shlex.quote(rcwd)} || exit 1; "
            script += (f"JPY_PARENT_PID=$$ {remote_py} -m ipykernel_launcher -f \"$f\" </dev/null & k=$!; "
                       "cat >/dev/null; kill $k 2>/dev/null; sleep 1; kill -9 $k 2>/dev/null; rm -f \"$f\"")
            remote = "exec sh -c " + shlex.quote(script)
            argv = [self.spec.get("ssh") or "ssh", "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes",
                    "-o", "ServerAliveInterval=30"]
            for p in ports:
                argv += ["-L", f"{p}:127.0.0.1:{p}"]
            argv += [self.spec["host"], remote]
            stdin = subprocess.PIPE
            cwd = None
        else:
            raise KernelLaunchError(f"unknown kernel kind {kind}")
        try:
            popen_kw = {}
            if os.name == "posix":
                popen_kw["start_new_session"] = True
            self.proc = subprocess.Popen(argv, stdin=stdin, stdout=log, stderr=subprocess.STDOUT, cwd=cwd, env=env,
                                         **popen_kw)
        except OSError as e:
            raise KernelLaunchError(f"could not start {argv[0]}: {e}") from e
        _LIVE.add(self.proc)
        if stdin is subprocess.PIPE:
            self.proc.stdin.write(json.dumps(self.info).encode() + b"\n")
            self.proc.stdin.flush()  # kept open: closing it tells the remote wrapper to stop the kernel

    def log_tail(self, n=2000):
        if not self.log_path or not os.path.exists(self.log_path):
            return ""
        with open(self.log_path, "rb") as f:
            data = f.read()
        return data[-n:].decode("utf8", "replace")

    # ---------------------------------------------------------------- api (any thread)
    def execute(self, token, code, silent=False, user_expressions=None, store_history=None):
        self.cmds.put(("execute", token, code, silent, user_expressions or {},
                       (not silent) if store_history is None else store_history))

    def interrupt(self):
        mode = self.spec.get("interrupt_mode", "signal")
        if self.proc is not None and self.spec.get("kind") in ("PYTHON", "KERNELSPEC") and mode == "signal":
            try:
                if os.name == "posix":
                    os.kill(self.proc.pid, signal.SIGINT)
                else:
                    self.cmds.put(("interrupt",))
            except OSError:
                pass
        else:
            self.cmds.put(("interrupt",))

    def shutdown(self):
        self._shutdown_requested = True
        self.cmds.put(("shutdown",))

    # ---------------------------------------------------------------- worker
    def _run(self):
        try:
            self._loop()
        except Exception as e:  # never let the worker die silently
            import traceback

            self.emit(("died", f"kernel client crashed: {e}\n{traceback.format_exc()}"))
        finally:
            self.alive = False
            self._kill()

    def _kill(self):
        if self.proc is not None:
            _LIVE.discard(self.proc)
            if self.proc.stdin is not None:
                try:
                    self.proc.stdin.close()
                except Exception:
                    pass
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.terminate()
                self.proc.wait(3)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass

    def _loop(self):
        import zmq

        info = self.info
        key = info.get("key", "")
        session = Session(key.encode() if isinstance(key, str) else key)
        ctx = zmq.Context()
        ip = info.get("ip", "127.0.0.1")
        transport = info.get("transport", "tcp")

        def url(port):
            return f"{transport}://{ip}:{port}" if transport == "tcp" else f"{transport}://{ip}-{port}"

        shell = ctx.socket(zmq.DEALER)
        control = ctx.socket(zmq.DEALER)
        iopub = ctx.socket(zmq.SUB)
        for s in (shell, control, iopub):
            s.linger = 0
        iopub.setsockopt(zmq.SUBSCRIBE, b"")
        shell.connect(url(info["shell_port"]))
        control.connect(url(info["control_port"]))
        iopub.connect(url(info["iopub_port"]))
        poller = zmq.Poller()
        poller.register(shell, zmq.POLLIN)
        poller.register(iopub, zmq.POLLIN)
        poller.register(control, zmq.POLLIN)

        # --- handshake: kernel_info until a reply arrives
        timeout = float(self.spec.get("startup_timeout", 90))
        t0 = time.time()
        last_send = 0
        info_id = None
        while not self.ready:
            if self.proc is not None and self.proc.poll() is not None:
                self.emit(("died", "kernel process exited during startup:\n" + self.log_tail()))
                return
            if time.time() - t0 > timeout:
                self.emit(("died", f"kernel did not answer within {timeout:.0f}s:\n" + self.log_tail()))
                return
            if time.time() - last_send > 1.0:
                info_id = session.send(shell, "kernel_info_request", {})
                last_send = time.time()
            # commands that arrive during startup wait in the queue; shutdown is honored
            if self._shutdown_requested:
                return
            events = dict(poller.poll(100))
            if shell in events:
                msg = session.recv(shell)
                if msg["header"]["msg_type"] == "kernel_info_reply":
                    content = msg["content"]
                    self.language = (content.get("language_info") or {}).get("name", "python")
                    self.ready = True
                    # drain iopub so the subscription is live before the first execute
                    time.sleep(0.2)
                    self.emit(("ready", content))
            if iopub in events:
                try:
                    session.recv(iopub)
                except Exception:
                    pass

        inflight = {}  # msg_id -> Request
        last_check = time.time()
        while True:
            # commands
            while True:
                try:
                    cmd = self.cmds.get_nowait()
                except queue.Empty:
                    break
                if cmd[0] == "execute":
                    _, token, code, silent, uexpr, store = cmd
                    req = Request(token)
                    req.msg_id = session.send(shell, "execute_request", {
                        "code": code, "silent": silent, "store_history": store,
                        "user_expressions": uexpr, "allow_stdin": False, "stop_on_error": True,
                    })
                    inflight[req.msg_id] = req
                elif cmd[0] == "interrupt":
                    session.send(control, "interrupt_request", {})
                elif cmd[0] == "shutdown":
                    try:
                        session.send(control, "shutdown_request", {"restart": False})
                        t1 = time.time()
                        while time.time() - t1 < 1.5:
                            if dict(poller.poll(100)).get(control):
                                session.recv(control)
                                break
                    except Exception:
                        pass
                    for req in inflight.values():
                        self.emit(("aborted", req.token, "kernel shut down"))
                    ctx.destroy(0)
                    return

            events = dict(poller.poll(30))
            if iopub in events:
                for _ in range(500):
                    try:
                        msg = session.recv(iopub)
                    except zmq.Again:
                        break
                    except ValueError:
                        continue
                    pid = msg["parent_header"].get("msg_id")
                    req = inflight.get(pid)
                    if req is None:
                        continue
                    mt = msg["header"]["msg_type"]
                    c = msg["content"]
                    if mt == "status":
                        if c.get("execution_state") == "idle":
                            req.idle = True
                    elif mt in ("stream", "display_data", "update_display_data", "execute_result", "error",
                                "clear_output"):
                        self.emit(("iopub", req.token, mt, c, msg.get("metadata") or {}))
                    if req.idle and req.reply is not None:
                        del inflight[pid]
                        self.emit(("done", req.token, req.reply))
            if shell in events:
                for _ in range(100):
                    try:
                        msg = session.recv(shell)
                    except zmq.Again:
                        break
                    except ValueError:
                        continue
                    pid = msg["parent_header"].get("msg_id")
                    req = inflight.get(pid)
                    if req is None:
                        continue
                    if msg["header"]["msg_type"] == "execute_reply":
                        req.reply = msg["content"]
                        if req.idle:
                            del inflight[pid]
                            self.emit(("done", req.token, req.reply))
            if control in events:
                try:
                    session.recv(control)
                except Exception:
                    pass
            if time.time() - last_check > 0.5:
                last_check = time.time()
                if self.proc is not None and self.proc.poll() is not None:
                    for req in inflight.values():
                        self.emit(("aborted", req.token, "kernel died"))
                    self.emit(("died", "kernel process exited (code %s):\n%s" % (self.proc.returncode,
                                                                                 self.log_tail())))
                    ctx.destroy(0)
                    return


# ---------------------------------------------------------------- kernelspecs

def jupyter_data_dirs():
    dirs = []
    for p in os.environ.get("JUPYTER_PATH", "").split(os.pathsep):
        if p:
            dirs.append(p)
    home = os.path.expanduser("~")
    if sys.platform == "darwin":
        dirs.append(os.path.join(home, "Library", "Jupyter"))
    elif os.name == "nt":
        dirs.append(os.path.join(os.environ.get("APPDATA", home), "jupyter"))
    else:
        dirs.append(os.path.join(os.environ.get("XDG_DATA_HOME", os.path.join(home, ".local", "share")), "jupyter"))
    dirs += ["/usr/local/share/jupyter", "/usr/share/jupyter", "/opt/homebrew/share/jupyter"]
    return dirs


def find_kernelspecs():
    """Return {name: {'display_name', 'argv', 'language', 'interrupt_mode', 'env', 'dir'}}."""
    specs = {}
    for d in jupyter_data_dirs():
        kd = os.path.join(d, "kernels")
        if not os.path.isdir(kd):
            continue
        for name in sorted(os.listdir(kd)):
            path = os.path.join(kd, name, "kernel.json")
            if name in specs or not os.path.isfile(path):
                continue
            try:
                with open(path) as f:
                    js = json.load(f)
                argv = [a.replace("{resource_dir}", os.path.join(kd, name)) for a in js["argv"]]
                specs[name] = {
                    "display_name": js.get("display_name", name),
                    "argv": argv,
                    "language": js.get("language", ""),
                    "interrupt_mode": js.get("interrupt_mode", "signal"),
                    "env": js.get("env") or {},
                    "dir": os.path.join(kd, name),
                }
            except Exception:
                continue
    return specs
