"""Fail-closed host partitioning, independent of agent runtime imports."""


def is_local(server):
    """Only a missing target (legacy) or the exact local marker is local."""
    return server.get("execution_target", "local") == "local"


def local_servers(servers):
    return [server for server in servers if is_local(server)]


def unavailable_snapshot(server, agents):
    """Do not infer process state or contact another host for a saved target."""
    target = server.get("execution_target")
    agent = next((item for item in agents if item["id"] == target), None)
    hosted_on = agent["ip"] if agent else "Unavailable agent"
    return {
        **server,
        "hosted_on": hosted_on,
        "status": "unavailable",
        "pid": None,
        "logs": [],
        "metrics": {"enabled": False, "values": {}},
        "standby_pending": False,
        "standby_error": "",
        "error": "Remote target routing is not enabled. No local execution was attempted.",
    }
