"""Private pipes for an isolated hardware-accelerated Whisper worker."""

import json
import os
import subprocess
import sys
from types import SimpleNamespace


class WhisperWorkerError(RuntimeError):
    """The worker failed to start or can no longer run inference."""


class WhisperWorker:
    error_type = WhisperWorkerError
    name = "Whisper worker"         # what an error message calls it

    def __init__(self, module, flag, *args):
        executable = sys.executable
        creationflags = 0
        if sys.platform == "win32":
            creationflags = subprocess.CREATE_NO_WINDOW
            # The installed Windows app runs under pythonw.exe. Its sibling
            # python.exe uses the same embedded site-packages and has stdio.
            if os.path.basename(executable).lower() == "pythonw.exe":
                executable = os.path.join(os.path.dirname(executable), "python.exe")
        command = [executable]
        cwd = None
        if not getattr(sys, "frozen", False):
            command += ["-m", module]
            # Find PAD from any launch directory, including in a source run.
            cwd = os.path.dirname(os.path.dirname(os.path.dirname(
                os.path.abspath(__file__))))
        self.process = subprocess.Popen(
            [*command, flag, *args], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, text=True, encoding="utf-8", cwd=cwd,
            creationflags=creationflags)
        try:
            self._receive()
        except BaseException:
            self.close()
            raise

    def _receive(self):
        try:
            line = self.process.stdout.readline()
            if not line:
                status = self.process.wait()
                raise self.error_type(f"{self.name} exited with status {status}")
            reply = json.loads(line)
        except (OSError, ValueError) as exc:
            raise self.error_type(f"Could not read from the {self.name}: {exc}") from exc
        if "fatal" in reply:
            raise self.error_type(reply["fatal"])
        return reply

    def request(self, payload):
        try:
            self.process.stdin.write(json.dumps(payload) + "\n")
            self.process.stdin.flush()
        except OSError as exc:
            raise self.error_type(f"Could not send request to the {self.name}: {exc}") from exc
        return self._receive()

    def transcribe(self, path, **options):
        reply = self.request([os.path.abspath(path), options])
        if "error" in reply:
            raise RuntimeError(reply["error"])
        return ([SimpleNamespace(text=text) for text in reply["segments"]],
                SimpleNamespace(duration=reply["duration"]))

    def hear(self, path, apart=(), **options):
        """The words said in *path* as they are found: yields
        ``(seconds heard so far, [(start, end, word, how sure), ...])``.
        *apart*: the ``(start, end)`` of sounds in it that have nothing to do with each other."""
        reply = self.request({"hear": os.path.abspath(path), "options": options, "apart": list(apart)})
        while not reply.get("done"):
            if "error" in reply:
                raise RuntimeError(reply["error"])
            yield reply["end"], [tuple(word) for word in reply["words"]]
            reply = self._receive()

    def close(self):
        try:
            self.process.stdin.close()
        except OSError:             # Windows says EINVAL when it is gone already
            pass
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        finally:
            self.process.stdout.close()


def send_reply(**reply):
    print(json.dumps(reply), flush=True)
