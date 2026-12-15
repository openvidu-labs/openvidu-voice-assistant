"""Translation of Hermes run events into Jarvis task events."""

from jarvis_sandbox.tasks import Task, TaskManager


def _manager(tmp_path, monkeypatch):
    monkeypatch.setattr("jarvis_sandbox.tasks.ACTIVITY_LOG", tmp_path / "activity.log")
    return TaskManager(language="en")


def test_steps_and_completion(tmp_path, monkeypatch):
    manager = _manager(tmp_path, monkeypatch)
    task = Task(id="t1", description="open a website")
    queue = manager.subscribe(task)

    assert not manager._translate(task, {"event": "tool.started", "tool": "browser_exec",
                                         "preview": "Opening the website"})
    assert not manager._translate(task, {"event": "message.delta", "delta": "Hello"})
    assert manager._translate(task, {"event": "run.completed", "output": " Done. "})

    events = [queue.get_nowait() for _ in range(queue.qsize())]
    assert events == [
        ("step", {"tool": "browser_exec", "label": "Opening the website"}),
        ("completed", {"result": "Done."}),
    ]
    assert task.status == "completed" and task.result == "Done."
    assert "Opening the website" in (tmp_path / "activity.log").read_text()


def test_failure_and_late_subscriber_replay(tmp_path, monkeypatch):
    manager = _manager(tmp_path, monkeypatch)
    task = Task(id="t2", description="x")
    assert manager._translate(task, {"event": "run.failed", "error": "boom"})
    queue = manager.subscribe(task)  # subscribes after the end: gets the history
    assert queue.get_nowait() == ("failed", {"error": "boom"})
    assert task.summary()["status"] == "failed"


def test_cancel_events(tmp_path, monkeypatch):
    manager = _manager(tmp_path, monkeypatch)
    for kind in ("run.cancelled", "run.interrupted"):
        task = Task(id=kind, description="x")
        assert manager._translate(task, {"event": kind})
        assert task.status == "cancelled"
