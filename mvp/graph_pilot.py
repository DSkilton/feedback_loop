from __future__ import annotations

import argparse
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Annotated
from urllib.parse import parse_qsl, unquote

import httpx
from pydantic import BaseModel, ConfigDict, Field

from .entra import EntraConfig
from .teams import GRAPH_ROOT, ClassBinding, GraphClient, GraphFailure, TeamsConfiguration, graph_response, segment, submissions_path

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")]
GraphId = Annotated[str, Field(pattern=r"^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$")]
SharePointHost = Annotated[str, Field(pattern=r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.sharepoint\.com$")]


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    cohort_id: Identifier
    assignment_id: Identifier
    class_id: GraphId
    graph_assignment_id: GraphId
    tutors: list[Identifier] = Field(min_length=1)
    learners: list[Identifier] = Field(min_length=1)


class Pilot(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    tenant_id: GraphId
    client_id: GraphId
    approval: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
    synthetic_only: bool
    sharepoint_hosts: list[SharePointHost]
    assignments: list[Assignment] = Field(min_length=1)


class PilotConfiguration(TeamsConfiguration):
    read_only = True

    def __init__(self, pilot: Pilot, entra: EntraConfig):
        self.entra = entra
        self.allowed_hosts = frozenset(["teams.microsoft.com", "teams.cloud.microsoft", *pilot.sharepoint_hosts])
        mapping = entra.active_mapping()
        identities = {entry["user_id"]: oid for oid, entry in mapping.items()}
        if len(identities) != len(mapping):
            raise ValueError
        assignments, learners, self.tutors = {}, {}, {}
        classes, remote = {}, set()
        for entry in pilot.assignments:
            key = entry.cohort_id, entry.assignment_id
            if key in assignments or entry.graph_assignment_id in remote:
                raise ValueError
            if classes.setdefault(entry.class_id, entry.cohort_id) != entry.cohort_id:
                raise ValueError
            remote.add(entry.graph_assignment_id)
            for ids, target in [(entry.tutors, self.tutors), (entry.learners, learners)]:
                if len(ids) != len(set(ids)):
                    raise ValueError
                target.update({user_id: identities[user_id] for user_id in ids})
            assignments[key] = ClassBinding(entry.class_id, entry.graph_assignment_id, frozenset(entry.tutors), frozenset(entry.learners))
        super().__init__(assignments, learners)
        for key, binding in assignments.items():
            if not all(self._approved(tutor, key, mapping) for tutor in binding.tutors):
                raise ValueError

    def _approved(self, user_id, key, mapping):
        binding = self.assignments[key]

        def active(local, oid, role):
            entry = mapping.get(oid, {})
            return (entry.get("role") == role and entry.get("user_id") == local
                    and entry.get("enabled", True) and ("cohorts" not in entry or key[0] in entry["cohorts"]))

        return (user_id in binding.tutors and active(user_id, self.tutors[user_id], "tutor")
                and all(active(learner, self.learners[learner], "learner") for learner in binding.learners))

    def permits(self, user_id, key):
        try:
            return key in self.assignments and self._approved(user_id, key, self.entra.active_mapping())
        except (ValueError, OSError):
            return False


class ClientCredentials:
    def __init__(self, client, pilot, secret):
        self.client = client
        self.url = f"https://login.microsoftonline.com/{pilot.tenant_id}/oauth2/v2.0/token"
        self.form = {"client_id": pilot.client_id, "client_secret": secret,
                     "scope": "https://graph.microsoft.com/.default", "grant_type": "client_credentials"}
        self.lock = threading.Lock()
        self.expires = 0

    def __call__(self):
        with self.lock:
            now = time.monotonic()
            if now >= self.expires:
                try:
                    data = graph_response(self.client.post(self.url, data=self.form, timeout=10, follow_redirects=False))
                except httpx.RequestError:
                    raise GraphFailure(503) from None
                token, lifetime = data.get("access_token"), data.get("expires_in")
                if not isinstance(token, str) or not token.isascii() or not token.isprintable() or not token or " " in token:
                    raise GraphFailure(422)
                if data.get("token_type") != "Bearer" or type(lifetime) is not int or lifetime <= 0:
                    raise GraphFailure(422)
                self.token = token
                self.expires = now + min(lifetime, 3600) - 60
            return self.token


class ReadOnlyGraph(GraphClient):
    def __init__(self, client, token_provider, config):
        super().__init__(client, token_provider)
        self.paths = frozenset(submissions_path(binding) for binding in config.assignments.values())

    def list(self, path):
        fields = "resource" if path.endswith("/submittedResources") else "id,recipient,status"
        return super().list(path + "?$select=" + fields)

    def request(self, method, path, body=None):
        if method != "GET" or body is not None or "#" in path:
            raise GraphFailure(422)
        endpoint, _, query = path.removeprefix(GRAPH_ROOT).partition("?")
        if endpoint not in self.paths:
            parent, _, resource = endpoint.rpartition("/")
            collection, _, submission_id = parent.rpartition("/")
            if collection not in self.paths or resource != "submittedResources" or segment(unquote(submission_id)) != submission_id:
                raise GraphFailure(422)
        fields = ("id", "id,recipient,status") if endpoint in self.paths else ("resource",)
        for name, value in parse_qsl(query, keep_blank_values=True):
            if name not in ("$skiptoken", "$skip", "$top") and not (name == "$select" and value in fields):
                raise GraphFailure(422)
        return super().request(method, path, body)


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def load_graph_pilot(entra_config: EntraConfig | None, *, transport=None):
    config_path = os.getenv("FEEDBACK_LOOP_GRAPH_PILOT_PATH")
    secret_path = os.getenv("FEEDBACK_LOOP_GRAPH_SECRET_FILE")
    if config_path is None and secret_path is None:
        return None, None
    try:
        if not entra_config or not config_path or not secret_path:
            raise ValueError
        if os.getenv("FEEDBACK_LOOP_DEPLOYMENT_MODE", "local") != "local" or os.getenv("FEEDBACK_LOOP_DEMO_MODE") == "1":
            raise ValueError
        if not Path(config_path).is_absolute() or not Path(secret_path).is_absolute():
            raise ValueError
        raw = json.loads(Path(config_path).read_text(encoding="utf-8"), object_pairs_hook=unique_object)
        pilot = Pilot.model_validate(raw)
        if not pilot.synthetic_only or pilot.tenant_id != entra_config.tenant_id or pilot.client_id == entra_config.client_id:
            raise ValueError
        config = PilotConfiguration(pilot, entra_config)
        secret = Path(secret_path).read_text(encoding="utf-8").rstrip("\r\n")
        if len(secret) < 12 or secret in (entra_config.client_secret, entra_config.session_secret) or not re.fullmatch(r"[!-~]+", secret):
            raise ValueError
    except (ValueError, OSError, KeyError, TypeError, RecursionError):
        raise ValueError("Invalid or unapproved Teams test tenant configuration.") from None
    client = httpx.Client(transport=transport, trust_env=False, follow_redirects=False)
    return ReadOnlyGraph(client, ClientCredentials(client, pilot, secret), config), config


def main(argv=None):
    parser = argparse.ArgumentParser(allow_abbrev=False, description="Validate the synthetic Teams pilot. Offline unless --probe is set.")
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("--cohort-id")
    parser.add_argument("--assignment-id")
    args = parser.parse_args(argv)
    if args.probe != bool(args.cohort_id and args.assignment_id) or (not args.probe and (args.cohort_id or args.assignment_id)):
        parser.error("--probe requires both local identifiers.")
    if os.getenv("FEEDBACK_LOOP_AUTH_MODE") != "entra":
        parser.error("An approved Entra test tenant is required.")
    try:
        graph, config = load_graph_pilot(EntraConfig.from_env())
    except (ValueError, KeyError, OSError):
        parser.error("Invalid Entra or Teams test tenant configuration.")
    if not graph:
        parser.error("Teams pilot is disabled.")
    with graph.client:
        if not args.probe:
            print("Teams pilot configuration validated offline.")
            return
        binding = config.assignments.get((args.cohort_id, args.assignment_id))
        if binding is None:
            parser.error("Unapproved assignment.")
        try:
            result = graph.request("GET", submissions_path(binding) + "?$select=id&$top=1")
            rows = result.get("value")
            if not isinstance(rows, list) or not all(isinstance(row, dict) and row.get("id") for row in rows):
                raise GraphFailure(422)
        except GraphFailure:
            parser.error("Teams read check failed.")
        print("Teams test assignment read succeeded.")


if __name__ == "__main__":
    main()
