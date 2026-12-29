from concurrent.futures import ThreadPoolExecutor
from threading import Event


def test_restore_waits_for_the_whole_background_activity(instance):
    restore_started = Event()
    activity_ready = Event()

    with instance.client() as client:
        db = client.app.state.database

        def perform_task():
            with db.activity():
                activity_ready.set()
                assert restore_started.wait(timeout=4)
                with db.write() as conn:
                    conn.execute("UPDATE settings SET llm_model = 'completed-task' WHERE id = 1")

        def recover():
            assert activity_ready.wait(timeout=4)
            restore_started.set()
            with db.exclusive() as conn:
                return conn.execute("SELECT llm_model FROM settings WHERE id = 1").fetchone()[0]

        with ThreadPoolExecutor(max_workers=2) as workers:
            task = workers.submit(perform_task)
            recovery = workers.submit(recover)
            task.result(timeout=8)
            assert recovery.result(timeout=8) == "completed-task"
