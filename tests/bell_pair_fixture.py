import json
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from floor.http import create_floor_server
from judging.http import create_judging_server
from tests.http_fixture import RelayHandler, RequestGate, request_json, running, server_url


def serve(factory, args, kwargs, ready):
    with ready:
        with factory(*args, **kwargs) as server:
            ready.send(server.server_port)
            ready.close()
            server.serve_forever()


@contextmanager
def service_process(factory, *args, **kwargs):
    context = get_context("spawn")
    receive, send = context.Pipe(duplex=False)
    with receive, send:
        worker = context.Process(target=serve, args=(factory, args, kwargs, send))
        worker.start()
        send.close()
        try:
            if not receive.poll(8):
                raise RuntimeError(f"{factory.__name__} did not report a listening port")
            try:
                port = receive.recv()
            except EOFError as error:
                raise RuntimeError(f"{factory.__name__} exited before listening") from error
            yield f"http://127.0.0.1:{port}"
        finally:
            if worker.is_alive():
                worker.terminate()
            worker.join(5)
            if worker.is_alive():
                worker.kill()
                worker.join(5)
            worker.close()


@contextmanager
def relay_to(target):
    relay = ThreadingHTTPServer(("127.0.0.1", 0), RelayHandler)
    relay.target = target
    relay.gate = None
    relay.drop_ack = None
    with running(relay):
        yield relay


def expect(url, method, path, status=200, body=None):
    observed, payload = request_json(url, method, path, body)
    if observed != status:
        raise AssertionError(f"{method} {path}: expected {status}, got {observed}: {payload}")
    return payload


def read_bells(floor, meet_id):
    return expect(floor, "GET", "/bells?" + urlencode({"meet_id": meet_id}))["events"]


def show_original_bells(deny_before_observation):
    with TemporaryDirectory() as work:
        floor_db = Path(work) / "floor.sqlite3"
        judge_db = Path(work) / "judge.sqlite3"
        with service_process(create_floor_server, floor_db) as floor, relay_to(floor) as relay:
            with service_process(create_judging_server, judge_db, server_url(relay)) as judge:
                version = expect(floor, "GET", "/standard-format")["version"]
                for meet_id in ("A", "B"):
                    expect(floor, "POST", "/meets", 201, {"meet_id": meet_id, "version": version})
                    expect(floor, "POST", "/turns/start", 201,
                           {"meet_id": meet_id, "turn_id": "R1", "at": 0})
                appeal = {"meet_id": "B", "turn_id": "R1", "appeal_id": "B1"}
                expect(judge, "POST", "/appeals", body={**appeal, "reason": "麦克风掉线"})
                for meet_id, phase in (("A", "finished"), ("B", "paused")):
                    state = expect(floor, "POST", "/clock",
                                   body={"meet_id": meet_id, "turn_id": "R1", "at": 8})
                    if state["phase"] != phase:
                        raise AssertionError(state)
                initial = read_bells(floor, "A") + read_bells(floor, "B")
                if [row["meet_id"] for row in initial] != ["A"]:
                    raise AssertionError(initial)
                expect(judge, "POST", "/rulings", body={**appeal, "kind": "deny"})
                if deny_before_observation:
                    expect(judge, "POST", "/deliveries", body={**appeal, "at": 8})
                seen = [row["meet_id"] for row in read_bells(floor, "A") + read_bells(floor, "B")]
                if not deny_before_observation:
                    expect(judge, "POST", "/deliveries", body={**appeal, "at": 8})
        with service_process(create_floor_server, floor_db) as floor:
            bells = [(row["meet_id"], row["turn_id"], row["finished_at"])
                     for row in read_bells(floor, "A") + read_bells(floor, "B")]
        if seen != (["A", "B"] if deny_before_observation else ["A"]):
            raise AssertionError(seen)
        if bells != [("A", "R1", 8), ("B", "R1", 8)]:
            raise AssertionError(bells)
        return {"before_observation": deny_before_observation, "visible": seen, "original_bells": bells}


def main():
    print(json.dumps([show_original_bells(True), show_original_bells(False)], ensure_ascii=False))


if __name__ == "__main__":
    main()
