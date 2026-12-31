"""Print the Moodle response fields that no tool shows and the fields that break a tool.

uv run python scripts/moodle_fields/check.py <Moodle source directory> > scripts/moodle_fields/<version>.txt
"""

import asyncio
import copy
import datetime
import json
import logging
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

from mcp.server.mcpserver.exceptions import ToolError

from moodle_mcp import api, moodle
from moodle_mcp.server import mcp

ARGUMENTS = {"courseid": 1, "assignid": 1, "instanceid": 1, "query": "name", "question": "What are my grades?"}
WRITES_FILES = {"download_course_file", "download_course_files"}
VALUES = {
    ("mod_forum_get_forums_by_courses", "[].type"): "news",
    ("core_course_get_contents", "[].modules[].contents[].type"): "file",
}


class FixedDatetime(datetime.datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 1, 1, tzinfo=tz)


def export(source: Path) -> dict:
    root = source / "public" if (source / "public").is_dir() else source
    with tempfile.TemporaryDirectory() as dataroot:
        command = ["php", "-d", "memory_limit=1G", Path(__file__).with_name("export.php"), root, dataroot]
        names = [function.value for function in moodle.APIFunction]
        return json.loads(subprocess.run([*command, *names], check=True, stdout=subprocess.PIPE).stdout)


def example(function: str, node: dict, path: str = ""):
    if "items" in node:
        return [example(function, node["items"], f"{path}[]")]
    if "fields" in node:
        return {name: example(function, child, f"{path}.{name}".lstrip(".")) for name, child in node["fields"].items()}
    numbers = {"int": 1, "float": 1.5, "bool": True}
    return VALUES.get((function, path), numbers.get(node["type"], path.rpartition(".")[2]))


def fields(node: dict, path: str = "", keys: tuple = ()):
    if "items" in node:
        yield from fields(node["items"], f"{path}[]", (*keys, 0))
    for name, child in node.get("fields", {}).items():
        child_path, child_keys = f"{path}.{name}".lstrip("."), (*keys, name)
        yield child_path, child_keys, child
        yield from fields(child, child_path, child_keys)


def changed(value):
    if isinstance(value, dict):
        return {key: changed(item) for key, item in value.items()}
    if isinstance(value, list):
        return [changed(item) for item in value]
    if isinstance(value, bool):
        return not value
    return value + 1 if isinstance(value, (int, float)) else f"{value} changed"


def replaced(response, keys: tuple, change):
    response = copy.deepcopy(response)
    parent = response
    for key in keys[:-1]:
        parent = parent[key]
    change(parent, keys[-1])
    return response


def exists(response, keys: tuple) -> bool:
    for key in keys:
        if isinstance(response, dict) and key not in response:
            return False
        response = response[key]
    return True


class Server:
    def __init__(self, responses: dict):
        self.responses = responses
        self.called: set[str] = set()
        moodle.requests = SimpleNamespace(get=self.answer, post=self.answer, RequestException=OSError)
        api.datetime = FixedDatetime

    def answer(self, url, params=None, data=None, **kwargs):
        function = (params or data)["wsfunction"]
        self.called.add(function)
        body = copy.deepcopy(self.responses[function])
        return SimpleNamespace(status_code=200, json=lambda: body)

    async def run(self, tool: str, arguments: dict):
        api._user_id_cache = None
        self.called = set()
        try:
            return (await mcp.call_tool(tool, arguments)).structured_content
        except ToolError:
            return None


async def calls():
    for tool in await mcp.list_tools():
        if tool.name in WRITES_FILES:
            continue
        schema = tool.input_schema
        known = {name: ARGUMENTS[name] for name in schema.get("properties", {}) if name in ARGUMENTS}
        required = {name: ARGUMENTS[name] for name in schema.get("required", [])}
        yield tool.name, required
        if known != required:
            yield tool.name, known


def report(function: str, path: str, message: str):
    print(f"{function} {path}: {message}")


async def drop_breaking_field(server: Server, structures: dict, tool: str, arguments: dict):
    for function in sorted(server.called):
        response = server.responses[function]
        for path, keys, _ in reversed(list(fields(structures[function]))):
            server.responses[function] = replaced(response, keys, lambda parent, key: parent.pop(key))
            if await server.run(tool, arguments) is not None:
                report(function, path, f"any value breaks {tool}")
                return
        server.responses[function] = response
    sys.exit(f"{tool} fails with a complete Moodle response")


async def check(structures: dict):
    server = Server({name: example(name, node) for name, node in structures.items()})
    tools = [call async for call in calls()]
    for tool, arguments in tools:
        if await server.run(tool, arguments) is None:
            await drop_breaking_field(server, structures, tool, arguments)

    responses = server.responses
    expected = [(tool, arguments, await server.run(tool, arguments), server.called) for tool, arguments in tools]
    for function, structure in structures.items():
        await check_function(server, responses, expected, function, structure)


async def check_function(server: Server, responses: dict, expected: list, function: str, structure: dict):
    users = [(tool, arguments, result) for tool, arguments, result, called in expected if function in called]
    hidden = ()

    async def results(keys, change):
        server.responses = {**responses, function: replaced(responses[function], keys, change)}
        return [await server.run(tool, arguments) for tool, arguments, _ in users]

    for path, keys, node in fields(structure):
        if path.startswith(hidden) or not exists(responses[function], keys):
            continue
        after = await results(keys, lambda parent, key: parent.update({key: changed(parent[key])}))
        if after == [result for _, _, result in users]:
            report(function, path, "not shown")
            hidden += (f"{path}.", f"{path}[")
            continue
        states = {}
        if node["null"]:
            states["null"] = lambda parent, key: parent.update({key: None})
        if node["optional"]:
            states["missing"] = lambda parent, key: parent.pop(key)
        for state, change in states.items():
            after = await results(keys, change)
            broken = sorted({tool for (tool, _, _), result in zip(users, after) if result is None})
            if broken:
                report(function, path, f"{state} breaks {', '.join(broken)}")


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    asyncio.run(check(export(Path(sys.argv[1]))))
