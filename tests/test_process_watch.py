"""win32.ProcessWatch: the running ZBrush processes without a process snapshot on every look (issue #212)."""
import os
import subprocess
import sys

import pytest

import paths
import radiald
import win32 as W


class FakeProcs:
    """Stands in for the snapshot and the process handles: which pids run, which can be opened, which have ended."""

    def __init__(self, monkeypatch):
        self.running = set()
        self.refused = set()        # pids OpenProcess refuses (a ZBrush running as administrator)
        self.ended = set()
        self.snapshots = 0
        self.open = {}              # handle -> pid
        self.now = 0.0
        monkeypatch.setattr(W, "pids_named", self._pids_named)
        monkeypatch.setattr(W, "OpenProcess", self._open)
        monkeypatch.setattr(W, "WaitForSingleObject", self._wait)
        monkeypatch.setattr(W, "CloseHandle", lambda h: self.open.pop(h) is not None)

    def _pids_named(self, name):
        assert name == "zbrush.exe"
        self.snapshots += 1
        return sorted(self.running)

    def _open(self, access, inherit, pid):
        assert access == W.SYNCHRONIZE
        if pid in self.refused or pid not in self.running:
            return None
        h = 1000 + len(self.open) + 100 * self.snapshots
        self.open[h] = pid
        return h

    def _wait(self, h, ms):
        assert ms == 0
        return W.WAIT_OBJECT_0 if self.open[h] in self.ended else 0x102     # WAIT_TIMEOUT

    def end(self, pid):
        self.running.discard(pid)
        self.ended.add(pid)

    def watch(self):
        return W.ProcessWatch("ZBrush.exe", rescan_s=30.0, clock=lambda: self.now)


@pytest.fixture
def procs(monkeypatch):
    return FakeProcs(monkeypatch)


def test_one_snapshot_then_none_while_nothing_changes(procs):
    procs.running = {12, 7}
    watch = procs.watch()
    assert watch.pids() == [7, 12]
    for _ in range(20):
        procs.now += 1
        assert watch.pids() == [7, 12]
    assert procs.snapshots == 1


def test_an_ended_process_is_seen_at_once(procs):
    procs.running = {12, 7}
    watch = procs.watch()
    watch.pids()
    procs.end(12)
    assert watch.pids() == [7]
    assert procs.snapshots == 2
    assert list(procs.open.values()) == [7]           # the ended one's handle is closed


def test_a_snapshot_that_still_lists_an_ended_process_leaves_it_out(procs):
    procs.running = {12}
    watch = procs.watch()
    watch.pids()
    procs.ended.add(12)                                # ended, but still in the snapshot
    assert watch.pids() == []
    assert not procs.open


def test_an_ended_process_still_listed_is_never_counted(procs):
    procs.running = {12, 7}
    procs.ended = {12}                                 # gone, but another program still holds it open
    watch = procs.watch()
    assert watch.pids() == [7]
    assert list(procs.open.values()) == [7]


def test_a_new_process_is_found_by_the_rescan_or_a_poke(procs):
    watch = procs.watch()
    assert watch.pids() == []
    procs.running = {5}
    procs.now = 29.0
    assert watch.pids() == []                          # behind other windows: not looked for yet
    procs.now = 30.0
    assert watch.pids() == [5]
    procs.running.add(9)
    watch.poke()                                       # a new ZBrush window came to the front
    assert watch.pids() == [5, 9]
    assert watch.known(9) and not watch.known(3)


def test_a_process_that_cannot_be_opened_means_a_snapshot_on_every_look(procs):
    procs.running = {5, 6}
    procs.refused = {6}
    watch = procs.watch()
    assert watch.pids() == [5, 6]
    assert watch.pids() == [5, 6]
    assert procs.snapshots == 2
    procs.end(6)
    assert watch.pids() == [5]
    assert watch.pids() == [5]
    assert procs.snapshots == 3                        # watchable again: no more snapshots


def test_close_lets_go_of_every_handle(procs):
    procs.running = {5, 6}
    watch = procs.watch()
    watch.pids()
    watch.close()
    assert not procs.open


def test_a_real_process_is_watched_until_it_ends():
    exe = os.path.basename(sys.executable)
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    watch = W.ProcessWatch(exe, rescan_s=3600)
    try:
        assert os.getpid() in watch.pids() and child.pid in watch.pids()
        assert child.pid in watch._handles             # this user's own process can be opened
        child.kill()
        child.wait()
        assert child.pid not in watch.pids()
        assert os.getpid() in watch.pids()
    finally:
        child.kill()
        watch.close()


# --- the app's 3 s tick ---------------------------------------------------------------------------

class StubWatch:
    def __init__(self, pids=()):
        self.list = list(pids)
        self.pokes = 0

    def pids(self):
        return list(self.list)

    def known(self, pid):
        return pid in self.list

    def poke(self):
        self.pokes += 1


@pytest.fixture
def app(monkeypatch):
    a = radiald.App(paths.DEFAULT_MENUS)
    a.zbrush = StubWatch()
    monkeypatch.setattr(radiald, "_trim_log", lambda: None)
    monkeypatch.setattr(radiald, "log", lambda line: None)
    monkeypatch.setattr(a.activity, "note_elevated", lambda on: None)
    monkeypatch.setattr(W, "pids_named", lambda name: pytest.fail("the tick took a process snapshot"))
    monkeypatch.setattr(W, "running_exe_names", lambda: pytest.fail("the tick took a process snapshot"))
    monkeypatch.setattr(W, "process_image", lambda pid: "C:/Apps/ZBrush/ZBrush.exe")
    monkeypatch.setattr(W, "process_elevated", lambda pid: False)
    return a


def test_the_tick_exits_with_zbrush_without_a_snapshot(app, monkeypatch):
    quits = []
    monkeypatch.setattr(W, "PostQuitMessage", quits.append)
    monkeypatch.setattr(app, "_front_pid", lambda: 0)
    app.exit_with_target = True
    app.zbrush.list = [40]
    app._watch_target()
    app.zbrush.list = []
    app._watch_target()
    assert not quits                                   # one miss is not enough
    app._watch_target()
    assert quits == [0]


def test_a_new_zbrush_in_front_makes_the_watch_look_again_once(app, monkeypatch):
    monkeypatch.setattr(app, "_front_pid", lambda: 77)
    app._watch_target()
    app._watch_target()
    assert app.zbrush.pokes == 1


def test_another_app_in_front_does_not(app, monkeypatch):
    monkeypatch.setattr(app, "_front_pid", lambda: 78)
    monkeypatch.setattr(W, "process_image", lambda pid: "C:/Windows/notepad.exe")
    app._watch_target()
    assert app.zbrush.pokes == 0


def test_the_library_check_uses_the_watch(app, monkeypatch):
    import brushes
    seen = []
    monkeypatch.setattr(brushes, "dirs_signature", lambda pids=None: seen.append(pids) or (None, None))
    app.zbrush.list = [40, 41]
    app._check_library_folders()
    assert seen == [[40, 41]]
